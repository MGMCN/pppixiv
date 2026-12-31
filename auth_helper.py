"""Pure-Python Pixiv OAuth 2.0 PKCE authentication helper.

Replaces headless Chrome / chromedriver login (gppt) with the standard
OAuth PKCE flow used by Pixiv's mobile application API.

CLI usage:
    python3 auth_helper.py
"""

import argparse
import base64
import hashlib
import os
import secrets
import sys
from typing import Dict, Optional
from urllib.parse import parse_qs, urlencode, urlparse

CLIENT_ID = "MOBrBDS8blbauoSck0ZfDbtuzpyT"
CLIENT_SECRET = "lsACyCD94FhDUtGTXi3QzcFE2uU1hqtDaKeqrdwj"
REDIRECT_URI = "https://app-api.pixiv.net/web/v1/users/auth/pixiv/callback"
LOGIN_URL = "https://app-api.pixiv.net/web/v1/login"
AUTH_TOKEN_URL = "https://oauth.secure.pixiv.net/auth/token"
USER_AGENT = "PixivAndroidApp/5.0.234 (Android 11; Pixel 5)"


def _b64url_nopad(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def create_pkce_session() -> Dict[str, str]:
    """Generate a PKCE code_verifier, code_challenge, and Pixiv login URL."""
    code_verifier = _b64url_nopad(secrets.token_bytes(32))
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = _b64url_nopad(digest)
    params = {
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "client": "pixiv-android",
    }
    return {
        "code_verifier": code_verifier,
        "code_challenge": code_challenge,
        "login_url": f"{LOGIN_URL}?{urlencode(params)}",
    }


def extract_code(code_or_url: str) -> str:
    """Extract the OAuth authorization code from a raw code or callback URL."""
    raw = (code_or_url or "").strip()
    if not raw:
        raise ValueError("Authorization code or callback URL is empty.")
    if raw.startswith(("http://", "https://")):
        parsed = urlparse(raw)
        qs = parse_qs(parsed.query)
        code_list = qs.get("code")
        if code_list and code_list[0].strip():
            return code_list[0].strip()
        raise ValueError("No 'code' query parameter found in the provided callback URL.")
    return raw


def exchange_pkce_code(
    code_or_url: str,
    code_verifier: str,
    proxies: Optional[Dict[str, str]] = None,
    timeout: int = 20,
) -> Dict[str, object]:
    """Exchange a PKCE authorization code for Pixiv OAuth tokens."""
    import requests

    code = extract_code(code_or_url)
    verifier = (code_verifier or "").strip()
    if not verifier:
        raise ValueError("PKCE code_verifier is required.")

    headers = {
        "User-Agent": USER_AGENT,
        "Content-Type": "application/x-www-form-urlencoded",
    }
    payload = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "code": code,
        "code_verifier": verifier,
        "grant_type": "authorization_code",
        "include_policy": "true",
        "redirect_uri": REDIRECT_URI,
    }
    resp = requests.post(
        AUTH_TOKEN_URL,
        headers=headers,
        data=payload,
        proxies=proxies or None,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Pixiv token exchange failed (HTTP {resp.status_code}): {resp.text[:300]}")
    body = resp.json()
    refresh_token = body.get("refresh_token")
    if not refresh_token:
        raise RuntimeError("Pixiv response did not include a refresh_token.")
    return body


def main() -> None:
    parser = argparse.ArgumentParser(description="Obtain a Pixiv OAuth refresh_token via PKCE.")
    parser.add_argument("--proxy", type=str, default=None, help="Optional HTTP/HTTPS proxy URL.")
    args = parser.parse_args()

    proxy = args.proxy or os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY")
    proxies = {"http": proxy, "https": proxy} if proxy else None

    session = create_pkce_session()
    print("1. Open your browser DevTools (Network tab) and filter for 'callback'.")
    print("2. Visit this login URL and sign in to Pixiv:")
    print(f"\n   {session['login_url']}\n")
    print("3. After signing in, copy the 'code' parameter (or full callback URL) from the redirected request.")
    code_or_url = input("Paste callback URL or code: ").strip()

    try:
        tokens = exchange_pkce_code(code_or_url, session["code_verifier"], proxies=proxies)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    user = tokens.get("user") or {}
    print("\nSuccess!")
    if isinstance(user, dict) and user.get("name"):
        print(f"Account: {user.get('name')} (id={user.get('id')})")
    print(f"PIXIV_REFRESH_TOKEN={tokens['refresh_token']}")
    print("\nSave this token in your .env file or docker-compose environment.")


if __name__ == "__main__":
    main()
