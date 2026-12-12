#!/usr/bin/env python3
"""Create one short-lived device enrollment authorization through the HTTPS API.

Credentials and the one-time token are never written to disk or command-line
arguments. Run from an interactive terminal; the token is printed once for
immediate entry into the A3 helper's hidden TTY prompt.
"""
from __future__ import annotations

import argparse
import getpass
import http.cookiejar
import json
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path


def _uuid4(value: str, label: str) -> str:
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError) as error:
        raise ValueError(f"{label} must be a UUID v4") from error
    if str(parsed) != value or parsed.version != 4:
        raise ValueError(f"{label} must be a canonical lowercase UUID v4")
    return value


def _cookie(jar: http.cookiejar.CookieJar, name: str) -> str:
    for item in jar:
        if item.name == name:
            return item.value
    raise RuntimeError(f"HTTPS login did not provide the required {name} cookie")


def _open(opener, request):
    try:
        return opener.open(request, timeout=15)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"HTTPS API request was rejected (HTTP {error.code})") from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise RuntimeError(f"HTTPS API transport failed ({type(error).__name__})") from None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base-url", required=True)
    parser.add_argument("--api-ca-file", required=True, type=Path)
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--device-id", required=True)
    args = parser.parse_args()

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("must run directly in an interactive terminal; do not pipe or redirect output")
    parsed = urllib.parse.urlsplit(args.api_base_url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        parser.error("--api-base-url must be an origin-only HTTPS URL")
    if not args.api_ca_file.is_file():
        parser.error("--api-ca-file must point to the exported public Caddy root certificate")
    try:
        _uuid4(args.tenant_id, "--tenant-id")
        _uuid4(args.device_id, "--device-id")
    except ValueError as error:
        parser.error(str(error))

    base = args.api_base_url.rstrip("/")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    context = ssl.create_default_context(cafile=str(args.api_ca_file))
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(jar),
        urllib.request.HTTPSHandler(context=context),
    )

    email = input("Platform Admin email: ").strip()
    password = getpass.getpass("Platform Admin password (hidden): ")
    if not email or not password:
        raise SystemExit("email and password are required")

    login_url = f"{base}/app/login/"
    with _open(
        opener,
        urllib.request.Request(login_url, headers={"Accept": "text/html"}, method="GET"),
    ) as response:
        if response.status != 200 or urllib.parse.urlsplit(response.geturl()).netloc != parsed.netloc:
            raise SystemExit("login page did not return successfully from the configured API origin")

    csrf = _cookie(jar, "csrftoken")
    login_body = urllib.parse.urlencode(
        {
            "username": email,
            "password": password,
            "csrfmiddlewaretoken": csrf,
            "next": "/app/",
        }
    ).encode("utf-8")
    login_request = urllib.request.Request(
        login_url,
        data=login_body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": origin,
            "Referer": login_url,
            "X-CSRFToken": csrf,
            "Accept": "text/html",
        },
        method="POST",
    )
    del password
    with _open(opener, login_request) as response:
        if urllib.parse.urlsplit(response.geturl()).netloc != parsed.netloc:
            raise SystemExit("login redirected outside the configured API origin")
    if not any(cookie.name == "sessionid" for cookie in jar):
        raise SystemExit("login did not establish a session; check the account and Platform Admin status")

    csrf = _cookie(jar, "csrftoken")
    authorization_url = (
        f"{base}/api/v1/platform/tenants/{args.tenant_id}/devices/"
        f"{args.device_id}/enrollment-authorizations/"
    )
    request = urllib.request.Request(
        authorization_url,
        data=b"{}",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Origin": origin,
            "Referer": f"{base}/app/",
            "X-CSRFToken": csrf,
            "Idempotency-Key": f"a3-auth-{uuid.uuid4()}",
        },
        method="POST",
    )
    with _open(opener, request) as response:
        if response.status != 201:
            raise SystemExit(f"authorization endpoint returned HTTP {response.status}")
        raw = response.read(16 * 1024 + 1)
    if len(raw) > 16 * 1024:
        raise SystemExit("authorization response exceeded the expected size")
    try:
        payload = json.loads(raw)
        token = payload["enrollment_token"]
        authorization_id = str(payload["authorization_id"])
        expires_at = datetime.fromisoformat(payload["expires_at"].replace("Z", "+00:00"))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise SystemExit("authorization endpoint returned an invalid response") from None
    if not isinstance(token, str) or not token.startswith("supa1.") or len(token) > 256:
        raise SystemExit("authorization endpoint returned an invalid one-time token")
    if expires_at.tzinfo is None or expires_at <= datetime.now(timezone.utc):
        raise SystemExit("authorization endpoint returned an expired or timezone-naive expiry")
    print(f"Authorization ID: {authorization_id}")
    print(f"Expires at: {expires_at.isoformat()}")
    print("ONE-TIME ENROLLMENT TOKEN (copy directly into the helper's hidden prompt):")
    print(token)
    print("Do not save this token to a file, shell variable, clipboard history, or log.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError) as error:
        raise SystemExit(str(error)) from None
