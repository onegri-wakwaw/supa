#!/usr/bin/env python3
"""
HTTPS API Smoke Test for SUPA M5.2.1 A3 Lab

Validates that the Caddy TLS termination, DNS resolution, and Django API routing
are correctly configured for the isolated A3 lab environment.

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
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


MAX_API_RESPONSE_BYTES = 128 * 1024
DEFAULT_TIMEOUT = 10.0


class SmokeTestError(Exception):
    """Raised when a smoke test check fails."""
    pass


def validate_api_base_url(value: str) -> str:
    from urllib.parse import urlsplit

    parsed = urlsplit(value)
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
    """Make an HTTPS request with certificate verification."""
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
            if expect_json:
                body = json.loads(raw) if raw else {}
            else:
                body = raw.decode("utf-8", errors="replace") if raw else ""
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
        raise SmokeTestError(f"HTTP {error.code}: {body}")
    except urllib.error.URLError as error:
        raise SmokeTestError(f"Network error: {error}") from error


def check_tcp_connectivity(host: str, port: int, timeout: float = 5.0) -> bool:
    """Check if TCP connection can be established."""
    import socket

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (socket.timeout, ConnectionRefusedError, OSError):
        return False


def check_dns_resolution(hostname: str) -> str:
    """Resolve hostname and return IP."""
    import socket

    try:
        return socket.gethostbyname(hostname)
    except socket.gaierror as error:
        raise SmokeTestError(f"DNS resolution failed for {hostname}: {error}") from error


def check_certificate_validation(hostname: str, port: int, ca_file: Path) -> dict[str, Any]:
    """Verify TLS certificate and hostname."""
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


def run_smoke_tests(api_base_url: str, ca_file: Path) -> dict[str, Any]:
    """Run all smoke tests and return results."""
    results = {
        "timestamp": datetime.now(UTC).isoformat(),
        "api_base_url": api_base_url,
        "ca_file": str(ca_file),
        "checks": [],
    }

    parsed = urllib.parse.urlsplit(api_base_url)
    hostname = parsed.hostname
    port = parsed.port or 443

    # Check 1: DNS resolution
    print("1/7 Checking DNS resolution...")
    try:
        resolved_ip = check_dns_resolution(hostname)
        results["checks"].append({
            "name": "dns_resolution",
            "status": "PASS",
            "detail": f"{hostname} -> {resolved_ip}",
        })
        print(f"   PASS: {hostname} resolves to {resolved_ip}")
    except SmokeTestError as error:
        results["checks"].append({
            "name": "dns_resolution",
            "status": "FAIL",
            "detail": str(error),
        })
        print(f"   FAIL: {error}")
        return results

    # Check 2: TCP connectivity
    print("2/7 Checking TCP connectivity...")
    if check_tcp_connectivity(hostname, port):
        results["checks"].append({
            "name": "tcp_connectivity",
            "status": "PASS",
            "detail": f"Connected to {hostname}:{port}",
        })
        print(f"   PASS: TCP connection to {hostname}:{port} successful")
    else:
        results["checks"].append({
            "name": "tcp_connectivity",
            "status": "FAIL",
            "detail": f"Cannot connect to {hostname}:{port}",
        })
        print(f"   FAIL: Cannot connect to {hostname}:{port}")
        return results

    # Check 3: TLS certificate validation
    print("3/7 Checking TLS certificate validation...")
    try:
        cert_info = check_certificate_validation(hostname, port, ca_file)
        results["checks"].append({
            "name": "tls_certificate",
            "status": "PASS",
            "detail": {
                "subject": cert_info["subject"],
                "issuer": cert_info["issuer"],
                "san": cert_info["subject_alt_names"],
            },
        })
        print(f"   PASS: Certificate valid for {hostname}")
        print(f"   Issuer: {cert_info['issuer']}")
        print(f"   SANs: {cert_info['subject_alt_names']}")
    except SmokeTestError as error:
        results["checks"].append({
            "name": "tls_certificate",
            "status": "FAIL",
            "detail": str(error),
        })
        print(f"   FAIL: {error}")
        return results

    # Check 4: API root endpoint (should redirect to login)
    print("4/7 Checking API root endpoint...")
    try:
        status_code, headers, body = make_request(f"{api_base_url}/", ca_file, expect_json=False)
        if status_code in (200, 302, 301):
            results["checks"].append({
                "name": "api_root",
                "status": "PASS",
                "detail": f"HTTP {status_code}, Location: {headers.get('location', 'N/A')}",
            })
            print(f"   PASS: HTTP {status_code}")
            if "via" in (k.lower() for k in headers.keys()):
                print(f"   Via: {[v for k, v in headers.items() if k.lower() == 'via']}")
        else:
            results["checks"].append({
                "name": "api_root",
                "status": "FAIL",
                "detail": f"Unexpected HTTP {status_code}",
            })
            print(f"   FAIL: Unexpected HTTP {status_code}")
    except SmokeTestError as error:
        results["checks"].append({
            "name": "api_root",
            "status": "FAIL",
            "detail": str(error),
        })
        print(f"   FAIL: {error}")

    # Check 5: API schema endpoint
    print("5/7 Checking API schema endpoint...")
    try:
        status_code, headers, body = make_request(f"{api_base_url}/api/schema/", ca_file)
        if status_code == 200 and isinstance(body, dict) and "openapi" in body:
            results["checks"].append({
                "name": "api_schema",
                "status": "PASS",
                "detail": f"OpenAPI {body.get('openapi', 'unknown')}, title: {body.get('info', {}).get('title', 'unknown')}",
            })
            print(f"   PASS: OpenAPI schema available (version {body.get('openapi', 'unknown')})")
        else:
            results["checks"].append({
                "name": "api_schema",
                "status": "FAIL",
                "detail": f"HTTP {status_code}, invalid schema response",
            })
            print(f"   FAIL: HTTP {status_code}, invalid schema")
    except SmokeTestError as error:
        results["checks"].append({
            "name": "api_schema",
            "status": "FAIL",
            "detail": str(error),
        })
        print(f"   FAIL: {error}")

    # Check 6: Protected endpoint rejects unauthenticated requests
    print("6/7 Checking protected endpoint requires authentication...")
    try:
        status_code, headers, body = make_request(f"{api_base_url}/api/v1/me/", ca_file)
        if status_code in (401, 403):
            results["checks"].append({
                "name": "auth_required",
                "status": "PASS",
                "detail": f"HTTP {status_code} - authentication required",
            })
            print(f"   PASS: HTTP {status_code} - endpoint correctly rejects unauthenticated request")
        else:
            results["checks"].append({
                "name": "auth_required",
                "status": "FAIL",
                "detail": f"Expected 401/403, got HTTP {status_code}",
            })
            print(f"   FAIL: Expected 401/403, got HTTP {status_code}")
    except SmokeTestError as error:
        if "HTTP 401" in str(error) or "HTTP 403" in str(error):
            results["checks"].append({
                "name": "auth_required",
                "status": "PASS",
                "detail": "HTTP 401/403 - authentication required",
            })
            print(f"   PASS: HTTP 401/403 - endpoint correctly rejects unauthenticated request")
        else:
            results["checks"].append({
                "name": "auth_required",
                "status": "FAIL",
                "detail": str(error),
            })
            print(f"   FAIL: {error}")

    # Check 7: Device enrollment endpoint rejects unauthenticated requests
    print("7/7 Checking device enrollment endpoint requires token...")
    try:
        status_code, headers, body = make_request(
            f"{api_base_url}/api/v1/device-enrollment/submissions/",
            ca_file,
            method="POST",
            data=json.dumps({"enrollment_token": "invalid", "csr_pem": "invalid"}).encode(),
            headers={"Content-Type": "application/json", "Idempotency-Key": "test-key"},
        )
        if status_code in (400, 403, 404):
            results["checks"].append({
                "name": "enrollment_token_required",
                "status": "PASS",
                "detail": f"HTTP {status_code} - token required",
            })
            print(f"   PASS: HTTP {status_code} - enrollment endpoint correctly validates token")
        else:
            results["checks"].append({
                "name": "enrollment_token_required",
                "status": "FAIL",
                "detail": f"Expected 400/403/404, got HTTP {status_code}",
            })
            print(f"   FAIL: Expected 400/403/404, got HTTP {status_code}")
    except SmokeTestError as error:
        if "HTTP 400" in str(error) or "HTTP 403" in str(error) or "HTTP 404" in str(error):
            results["checks"].append({
                "name": "enrollment_token_required",
                "status": "PASS",
                "detail": "HTTP 400/403/404 - token validation works",
            })
            print(f"   PASS: HTTP 400/403/404 - enrollment endpoint correctly validates token")
        else:
            results["checks"].append({
                "name": "enrollment_token_required",
                "status": "FAIL",
                "detail": str(error),
            })
            print(f"   FAIL: {error}")

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="SUPA M5.2.1 A3 HTTPS API Smoke Test")
    parser.add_argument(
        "--api-base-url",
        default=None,
        help="HTTPS API base URL (e.g., https://supa-api.home.arpa:8443)",
    )
    parser.add_argument(
        "--ca-file",
        type=Path,
        default=None,
        help="Path to Caddy local root CA certificate (PEM)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write JSON results to file",
    )
    args = parser.parse_args()

    api_base_url = args.api_base_url or "https://supa-api.home.arpa:8443"
    ca_file = args.ca_file or Path("/tmp/caddy-local-root.crt")

    # Allow environment variable override
    import os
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

    print(f"SUPA M5.2.1 A3 HTTPS API Smoke Test")
    print(f"API Base URL: {api_base_url}")
    print(f"CA File: {ca_file}")
    print("-" * 60)

    results = run_smoke_tests(api_base_url, ca_file)

    print("-" * 60)
    passed = sum(1 for c in results["checks"] if c["status"] == "PASS")
    failed = sum(1 for c in results["checks"] if c["status"] == "FAIL")
    print(f"Results: {passed} passed, {failed} failed")

    if args.output:
        results["summary"] = {"passed": passed, "failed": failed, "total": len(results["checks"])}
        args.output.write_text(json.dumps(results, indent=2))
        print(f"Results written to: {args.output}")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    import socket
    import urllib.parse

    sys.exit(main())