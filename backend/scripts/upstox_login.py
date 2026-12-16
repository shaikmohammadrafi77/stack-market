"""Generate an Upstox OAuth access token and save it to the project root .env.

Usage (from the backend folder, with the venv active):

    python scripts/upstox_login.py

This script is only for the OAuth authorization-code flow. If you use an
Upstox Analytics Token, put it in ``UPSTOX_ACCESS_TOKEN`` in the project root
``.env`` directly and do not run this script.

The script prints the Upstox login URL, asks for the authorization code that
Upstox appends to your redirect URI, exchanges it for an access token, and
updates ``UPSTOX_ACCESS_TOKEN`` in the project root ``.env``. The token and the
API secret are never printed.

OAuth access tokens expire at 3:30 AM IST the following day, so rerun this
script whenever the API starts returning HTTP 401. Analytics Tokens do not
expire daily.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
ENV_PATH = REPO_ROOT / ".env"

LOGIN_URL = "https://api.upstox.com/v2/login/authorization/dialog"
TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"
REQUEST_TIMEOUT_SECONDS = 15


def _load_env() -> None:
    """Load the project root .env (the single authoritative local env file)."""
    load_dotenv(ENV_PATH)


def _extract_code(raw: str) -> str:
    """Accept either a bare auth code or the full redirect URL."""
    value = raw.strip()
    if not value:
        return ""
    if "code=" in value:
        parsed = urlparse(value)
        codes = parse_qs(parsed.query).get("code") or []
        if codes:
            return codes[0].strip()
    return value


def _upsert_env(path: Path, key: str, value: str) -> None:
    """Set key=value in the env file without disturbing other entries."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    prefix = f"{key}="
    for index, line in enumerate(lines):
        if line.strip().startswith(prefix):
            lines[index] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")


def _error_detail(response: requests.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return "unexpected non-JSON response"
    if isinstance(payload, dict):
        for key in ("error_description", "message", "error"):
            detail = payload.get(key)
            if isinstance(detail, str) and detail.strip():
                return detail.strip()
    return "unexpected response"


def main() -> int:
    _load_env()

    client_id = (os.getenv("UPSTOX_API_KEY") or "").strip()
    client_secret = (os.getenv("UPSTOX_API_SECRET") or "").strip()
    redirect_uri = (os.getenv("UPSTOX_REDIRECT_URI") or "").strip()

    missing = [
        name
        for name, value in (
            ("UPSTOX_API_KEY", client_id),
            ("UPSTOX_API_SECRET", client_secret),
            ("UPSTOX_REDIRECT_URI", redirect_uri),
        )
        if not value
    ]
    if missing:
        print(f"Missing required setting(s): {', '.join(missing)}")
        print(f"Add them to {ENV_PATH} (see backend/.env.example) and rerun.")
        return 1

    state = secrets.token_urlsafe(16)
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state,
        }
    )
    print("1) Open this URL and approve access:")
    print(f"   {LOGIN_URL}?{query}")
    print()
    print("2) After redirect, copy the 'code' query parameter from the URL.")
    raw_code = input("Paste the authorization code (or the full redirect URL): ")
    code = _extract_code(raw_code)
    if not code:
        print("No authorization code provided; nothing was changed.")
        return 1

    try:
        response = requests.post(
            TOKEN_URL,
            headers={"Accept": "application/json"},
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        print(f"Token exchange failed: network error ({type(exc).__name__}).")
        return 1

    if response.status_code != 200:
        print(f"Token exchange failed with HTTP {response.status_code}: {_error_detail(response)}")
        return 1

    try:
        access_token = (response.json().get("access_token") or "").strip()
    except ValueError:
        print("Token exchange failed: response was not valid JSON.")
        return 1

    if not access_token:
        print("Token exchange succeeded but no access_token was returned.")
        return 1

    _upsert_env(ENV_PATH, "UPSTOX_ACCESS_TOKEN", access_token)
    print(f"Access token saved to {ENV_PATH} (value not printed).")
    print("Reminder: Upstox tokens expire at 3:30 AM IST; rerun this script after expiry.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
