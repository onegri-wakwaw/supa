#!/usr/bin/env python3
"""
HTTPS API Reachability & Rejection Smoke Test for SUPA M5.2.1 A3 Lab

Validates that the Caddy TLS termination, DNS resolution, and Django API routing
are correctly configured for the isolated A3 lab environment.

This script ONLY proves transport reachability and *rejection* behavior. It does
NOT prove that device enrollment succeeds. A check labelled ``invalid_token_rejection``
only proves that a malformed token is refused; it is not evidence that a valid
token enrolls a device. Positive-path enrollment is proven by the backend
integration tests (``backend/platform_core/tests/test_enrollment_positive_path.py``)
which run against a disposable test database and an ephemeral synthetic CA.

Usage:
    python infrastructure/a3-lab/smoke_test.py \
        --api-base-url https://supa-api.home.arpa:8443 \
        --ca-file /tmp/caddy-local-root.crt

Environment variables:
    SUPA_API_BASE_URL    - Override API base URL
    SUPA_API_CA_FILE     - Override CA file path
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


MAX_API_RESPONSE_BYTES = 128 * 1024
DEFAULT_TIMEOUT = 10.0

# Check categories. A PASS in a rejection category is NOT evidence of enrollment
# success; it only proves the endpoint refuses the request.
CATEGORY_REACHABILITY = "reachability"
CATEGORY_TLS = "tls"
CATEGORY_AUTH_REJECTION = "auth_rejection"
CATEGORY_INVALID_TOKEN_REJECTION = "invalid_token_rejection"
CATEGORY_NOT_RUN = "not_run"


class SmokeTestError(Exception):
    """Raised when a smoke test check fails."""


def validate_api_base_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("API base URL must be a credential-free HTTPS URL")
    return value.rstrip("/")


def make_request(
    url: str,
    ca_file: Path,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    expect_json: bool = True,
) -> tuple[int, dict[str, str], dict[str, Any] | str]:
    """Make an HTTPS request with certificate verification.

    Returns ``(status, headers, body)`` on a 2xx response. Non-2xx responses
    raise :class:`SmokeTestError` carrying the HTTP status, which callers use to
    assert rejection behavior.
    """
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Accept", "application/json")
    if headers:
        for key, value in headers.items():
            request.add_header(key, value)

    context = ssl.create_default_context(cafile=str(ca_file))
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED

    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=context),
    )

    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(MAX_API_RESPONSE_BYTES + 1)
            if len(raw) > MAX_API_RESPONSE_BYTES:
                raise SmokeTestError(f"Response exceeded {MAX_API_RESPONSE_BYTES} bytes")
            body = json.loads(raw) if (expect_json and raw) else (
                raw.decode("utf-8", errors="replace") if raw else ""
            )
            return response.status, dict(response.headers), body
    except urllib.error.HTTPError as error:
        raw = error.read(MAX_API_RESPONSE_BYTES + 1)
        if expect_json:
            try:
                body = json.loads(raw) if raw else {}
            except (json.JSONDecodeError, UnicodeDecodeError):
                body = {"raw": raw.decode("utf-8", errors="replace") if raw else ""}
        else:
            body = raw.decode("utf-8", errors="replace") if raw else ""
        raise SmokeTestError(f"HTTP {error.code}: {body}") from error
    except urllib.error.URLError as error:
        raise SmokeTestError(f"Network error: {error}") from error


def check_tcp_connectivity(host: str, port: int, timeout: float = 5.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (socket.timeout, ConnectionRefusedError, OSError):
        return False


def check_dns_resolution(hostname: str) -> str:
    try:
        return socket.gethostbyname(hostname)
    except socket.gaierror as error:
        raise SmokeTestError(f"DNS resolution failed for {hostname}: {error}") from error


def check_certificate_validation(hostname: str, port: int, ca_file: Path) -> dict[str, Any]:
    context = ssl.create_default_context(cafile=str(ca_file))
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED

    try:
        with socket.create_connection((hostname, port), timeout=DEFAULT_TIMEOUT) as sock:
            with context.wrap_socket(sock, server_hostname=hostname) as ssock:
                cert = ssock.getpeercert()
                return {
                    "subject": dict(x[0] for x in cert.get("subject", [])),
                    "issuer": dict(x[0] for x in cert.get("issuer", [])),
                    "version": cert.get("version"),
                    "serial_number": cert.get("serialNumber"),
                    "not_before": cert.get("notBefore"),
                    "not_after": cert.get("notAfter"),
                    "subject_alt_names": cert.get("subjectAltName", []),
                }
    except ssl.SSLError as error:
        raise SmokeTestError(f"TLS verification failed: {error}") from error
    except socket.timeout as error:
        raise SmokeTestError(f"TLS connection timeout: {error}") from error
    except OSError as error:
        raise SmokeTestError(f"TLS connection error: {error}") from error


def _record(results: dict[str, Any], *, name: str, category: str, status: str, detail: Any):
    results["checks"].append(
        {"name": name, "category": category, "status": status, "detail": detail}
    )
    marker = {"PASS": "PASS", "FAIL": "FAIL", "NOT RUN": "NOT RUN"}[status]
    print(f"   {marker}: {detail}")
    return status


def _rejection_status(error: SmokeTestError, expected: tuple[int, ...]) -> tuple[bool, str]:
    """Return (matched, detail) for a rejection whose HTTP status must be in ``expected``."""
    message = str(error)
    for code in expected:
        if message.startswith(f"HTTP {code}:"):
            return True, message
    return False, message


def run_smoke_tests(api_base_url: str, ca_file: Path) -> dict[str, Any]:
    """Run reachability and rejection checks. Never claims enrollment success."""
    results: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "api_base_url": api_base_url,
        "ca_file": str(ca_file),
        "scope": "reachability_and_rejection_only",
        "positive_path_note": (
            "Valid enrollment submission and certificate-chain retrieval are NOT "
            "exercised here; see backend/platform_core/tests/test_enrollment_positive_path.py"
        ),
        "checks": [],
    }

    parsed = urllib.parse.urlsplit(api_base_url)
    hostname = parsed.hostname
    port = parsed.port or 443

    # Check 1: DNS resolution (reachability)
    print("1/6 Checking DNS resolution (reachability)...")
    try:
        resolved_ip = check_dns_resolution(hostname)
        _record(results, name="dns_resolution", category=CATEGORY_REACHABILITY, status="PASS",
                detail=f"{hostname} -> {resolved_ip}")
    except SmokeTestError as error:
        _record(results, name="dns_resolution", category=CATEGORY_REACHABILITY, status="FAIL",
                detail=str(error))
        return results

    # Check 2: TCP connectivity (reachability)
    print("2/6 Checking TCP connectivity (reachability)...")
    if check_tcp_connectivity(hostname, port):
        _record(results, name="tcp_connectivity", category=CATEGORY_REACHABILITY, status="PASS",
                detail=f"Connected to {hostname}:{port}")
    else:
        _record(results, name="tcp_connectivity", category=CATEGORY_REACHABILITY, status="FAIL",
                detail=f"Cannot connect to {hostname}:{port}")
        return results

    # Check 3: TLS certificate validation (tls)
    print("3/6 Checking TLS certificate validation (tls)...")
    try:
        cert_info = check_certificate_validation(hostname, port, ca_file)
        _record(results, name="tls_certificate", category=CATEGORY_TLS, status="PASS",
                detail={
                    "subject": cert_info["subject"],
                    "issuer": cert_info["issuer"],
                    "san": cert_info["subject_alt_names"],
                })
        print(f"   issuer: {cert_info['issuer']}")
        print(f"   SANs: {cert_info['subject_alt_names']}")
    except SmokeTestError as error:
        _record(results, name="tls_certificate", category=CATEGORY_TLS, status="FAIL",
                detail=str(error))
        return results

    # Check 4: API reachability through the proxy (reachability)
    print("4/6 Checking API reachability through the proxy (reachability)...")
    try:
        status_code, headers, _body = make_request(f"{api_base_url}/", ca_file, expect_json=False)
        if status_code in (200, 301, 302):
            via = next((v for k, v in headers.items() if k.lower() == "via"), "unknown")
            _record(results, name="api_root_reachable", category=CATEGORY_REACHABILITY, status="PASS",
                    detail=f"HTTP {status_code}, via: {via}")
        else:
            _record(results, name="api_root_reachable", category=CATEGORY_REACHABILITY, status="FAIL",
                    detail=f"Unexpected HTTP {status_code}")
    except SmokeTestError as error:
        _record(results, name="api_root_reachable", category=CATEGORY_REACHABILITY, status="FAIL",
                detail=str(error))

    # Check 5: Protected endpoint rejects unauthenticated access (auth_rejection)
    print("5/6 Checking protected endpoint rejects unauthenticated access (auth_rejection)...")
    try:
        status_code, _headers, _body = make_request(f"{api_base_url}/api/v1/me/", ca_file)
        _record(results, name="protected_endpoint_rejects_anonymous",
                category=CATEGORY_AUTH_REJECTION, status="FAIL",
                detail=f"Expected 401/403 but got HTTP {status_code} (endpoint is not protected!)")
    except SmokeTestError as error:
        matched, detail = _rejection_status(error, expected=(401, 403))
        _record(results, name="protected_endpoint_rejects_anonymous",
                category=CATEGORY_AUTH_REJECTION, status="PASS" if matched else "FAIL",
                detail=(f"{detail} (authentication required)" if matched else detail))

    # Check 6: Enrollment endpoint rejects a malformed token (invalid_token_rejection)
    print("6/6 Checking enrollment endpoint rejects a malformed token (invalid_token_rejection)...")
    try:
        status_code, _headers, _body = make_request(
            f"{api_base_url}/api/v1/device-enrollment/submissions/",
            ca_file,
            method="POST",
            data=json.dumps({"enrollment_token": "supa1.invalid", "csr_pem": "not-a-csr"}).encode(),
            headers={"Content-Type": "application/json", "Idempotency-Key": "smoke-invalid-token"},
        )
        _record(results, name="enrollment_rejects_invalid_token",
                category=CATEGORY_INVALID_TOKEN_REJECTION, status="FAIL",
                detail=f"Expected 400/403 but got HTTP {status_code} (malformed token accepted!)")
    except SmokeTestError as error:
        matched, detail = _rejection_status(error, expected=(400, 403))
        _record(results, name="enrollment_rejects_invalid_token",
                category=CATEGORY_INVALID_TOKEN_REJECTION, status="PASS" if matched else "FAIL",
                detail=(f"{detail} (malformed token refused; NOT proof of enrollment success)" if matched else detail))

    # Explicit NOT RUN markers for the checks this script cannot honestly perform.
    _record(results, name="valid_enrollment_submission", category=CATEGORY_NOT_RUN, status="NOT RUN",
            detail="requires a Platform Admin session + valid token; see backend integration tests")
    _record(results, name="certificate_chain_retrieval", category=CATEGORY_NOT_RUN, status="NOT RUN",
            detail="requires an issued intent; see backend integration tests")

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="SUPA M5.2.1 A3 HTTPS API Reachability & Rejection Smoke Test")
    parser.add_argument("--api-base-url", default=None,
                        help="HTTPS API base URL (e.g., https://supa-api.home.arpa:8443)")
    parser.add_argument("--ca-file", type=Path, default=None,
                        help="Path to Caddy local root CA certificate (PEM)")
    parser.add_argument("--output", type=Path, default=None, help="Write JSON results to file")
    args = parser.parse_args()

    api_base_url = args.api_base_url or "https://supa-api.home.arpa:8443"
    ca_file = args.ca_file or Path("/tmp/caddy-local-root.crt")

    if env_url := os.environ.get("SUPA_API_BASE_URL"):
        api_base_url = env_url
    if env_ca := os.environ.get("SUPA_API_CA_FILE"):
        ca_file = Path(env_ca)

    try:
        api_base_url = validate_api_base_url(api_base_url)
    except ValueError as error:
        print(f"ERROR: Invalid API base URL: {error}", file=sys.stderr)
        return 1

    if not ca_file.exists():
        print(f"ERROR: CA file not found: {ca_file}", file=sys.stderr)
        return 1

    print("SUPA M5.2.1 A3 HTTPS API Reachability & Rejection Smoke Test")
    print(f"API Base URL: {api_base_url}")
    print(f"CA File: {ca_file}")
    print("Scope: transport reachability + rejection only (NOT enrollment success)")
    print("-" * 68)

    results = run_smoke_tests(api_base_url, ca_file)

    print("-" * 68)
    passed = sum(1 for c in results["checks"] if c["status"] == "PASS")
    failed = sum(1 for c in results["checks"] if c["status"] == "FAIL")
    not_run = sum(1 for c in results["checks"] if c["status"] == "NOT RUN")
    print(f"Results: {passed} passed, {failed} failed, {not_run} not run")
    print("Positive-path enrollment is proven by backend integration tests, not this script.")

    results["summary"] = {
        "passed": passed, "failed": failed, "not_run": not_run, "total": len(results["checks"])
    }
    if args.output:
        args.output.write_text(json.dumps(results, indent=2))
        print(f"Results written to: {args.output}")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
