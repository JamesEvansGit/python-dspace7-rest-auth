#!/usr/bin/env python3
"""DSpace 7 REST API authentication client."""

import getpass
import sys
import time

import requests

CALL_DELAY = 10  # seconds between consecutive REST API calls


class RateLimitedSession(requests.Session):
    """requests.Session that enforces a minimum delay between calls."""

    def __init__(self, delay: int = CALL_DELAY) -> None:
        super().__init__()
        self._delay = delay
        self._last_call: float = 0.0

    def request(self, method, url, **kwargs):
        elapsed = time.monotonic() - self._last_call
        if self._last_call and elapsed < self._delay:
            wait = self._delay - elapsed
            print(f"  (waiting {wait:.1f}s before next API call...)")
            time.sleep(wait)
        self._last_call = time.monotonic()
        return super().request(method, url, **kwargs)


def prompt_credentials() -> tuple[str, str, str]:
    print("DSpace 7 REST API Authentication")
    print("-" * 35)
    domain = input("Repository domain (e.g. demo.dspace.org): ").strip().rstrip("/")
    username = input("Username: ").strip()
    password = getpass.getpass("Password: ")
    return domain, username, password


def build_base_url(domain: str) -> str:
    if not domain.startswith(("http://", "https://")):
        domain = f"https://{domain}"
    return f"{domain}/server"


def get_csrf_token(session: RateLimitedSession, base_url: str) -> str | None:
    """DSpace 7 requires a CSRF token obtained from a GET before POST login."""
    response = session.get(f"{base_url}/api/authn/status", timeout=10)
    response.raise_for_status()
    return session.cookies.get("DSPACE-XSRF-COOKIE")


def authenticate(base_url: str, username: str, password: str) -> tuple[dict, RateLimitedSession]:
    session = RateLimitedSession()

    csrf_token = get_csrf_token(session, base_url)

    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if csrf_token:
        headers["X-XSRF-TOKEN"] = csrf_token

    response = session.post(
        f"{base_url}/api/authn/login",
        data={"user": username, "password": password},
        headers=headers,
        timeout=10,
    )

    if response.status_code == 200:
        jwt_token = response.headers.get("Authorization", "")
        if jwt_token.startswith("Bearer "):
            jwt_token = jwt_token[len("Bearer "):]

        return {
            "token": jwt_token,
            "authorization_header": response.headers.get("Authorization", ""),
            "dspace_xsrf_token": response.headers.get("DSPACE-XSRF-TOKEN", ""),
            "status_code": response.status_code,
        }, session
    else:
        return {
            "status_code": response.status_code,
            "error": response.text or response.reason,
        }, session


def verify_session(session: RateLimitedSession, base_url: str, token: str) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    response = session.get(
        f"{base_url}/api/authn/status",
        headers=headers,
        timeout=10,
    )
    response.raise_for_status()
    return response.json()


def print_result(token: str, status: dict) -> None:
    print("\nAuthentication successful")
    print("=" * 50)
    print(f"JWT Token:\n  {token}")
    print()
    print("Session status:")
    authenticated = status.get("authenticated", False)
    email = status.get("_embedded", {}).get("eperson", {}).get("email", "unknown")
    name_first = status.get("_embedded", {}).get("eperson", {}).get("firstName", "")
    name_last = status.get("_embedded", {}).get("eperson", {}).get("lastName", "")
    print(f"  Authenticated : {authenticated}")
    print(f"  Email         : {email}")
    if name_first or name_last:
        print(f"  Name          : {name_first} {name_last}".strip())
    print()
    print("To use this token in subsequent requests, add the header:")
    print(f"  Authorization: Bearer {token}")


def main() -> None:
    domain, username, password = prompt_credentials()
    base_url = build_base_url(domain)

    print(f"\nConnecting to {base_url} ...")

    try:
        result, session = authenticate(base_url, username, password)
    except requests.exceptions.ConnectionError as e:
        print(f"Connection error: {e}", file=sys.stderr)
        sys.exit(1)
    except requests.exceptions.HTTPError as e:
        print(f"HTTP error during CSRF fetch: {e}", file=sys.stderr)
        sys.exit(1)

    if "error" in result:
        print(f"\nAuthentication failed (HTTP {result['status_code']}): {result['error']}", file=sys.stderr)
        sys.exit(1)

    token = result["token"]
    if not token:
        print("\nAuthentication failed: no token returned. Check credentials.", file=sys.stderr)
        sys.exit(1)

    try:
        status = verify_session(session, base_url, token)
    except requests.exceptions.RequestException as e:
        print(f"Warning: could not verify session: {e}", file=sys.stderr)
        status = {}

    print_result(token, status)


if __name__ == "__main__":
    main()
