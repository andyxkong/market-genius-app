#!/usr/bin/env python
"""One-time Gmail authorization for Market Genius.

Runs the OAuth consent flow using your Google OAuth client, requests the
gmail.send scope, and stores the resulting send-scoped token in gmail_token.json.

Flow: prints/opens a Google consent URL, then captures the redirect on
http://localhost:8077/api/gmail/callback (register this as an authorized redirect
URI on your OAuth client), exchanges the code, and saves the token.

Run once:  python setup_gmail.py
(If anything is already using port 8077, stop it first.)
"""
from __future__ import annotations

import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

import gmail_client as gc

# Google normalizes scopes (e.g. "openid") which oauthlib otherwise rejects;
# and the localhost callback is plain http during this local consent.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")

CALLBACK_PORT = 8077
CALLBACK_PATH = "/api/gmail/callback"

_result: dict = {}


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != CALLBACK_PATH:
            self.send_response(404)
            self.end_headers()
            return
        params = urllib.parse.parse_qs(parsed.query)
        _result["code"] = params.get("code", [""])[0]
        _result["error"] = params.get("error", [""])[0]
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        body = (
            b"<h2>Market Genius: Gmail authorized. You can close this tab.</h2>"
            if not _result["error"]
            else b"<h2>Authorization failed. Check the terminal.</h2>"
        )
        self.wfile.write(body)

    def log_message(self, *args):  # silence default request logging
        pass


def main() -> int:
    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_config(
        gc.client_config(), scopes=gc.SCOPES, autogenerate_code_verifier=False
    )
    flow.redirect_uri = gc.REDIRECT_URI
    auth_url, _state = flow.authorization_url(
        access_type="offline", include_granted_scopes="true", prompt="consent"
    )

    print("\n1. Open this URL and approve the 'Send email' permission:\n")
    print(auth_url + "\n")
    try:
        import webbrowser

        webbrowser.open(auth_url)
    except Exception:
        pass

    try:
        server = HTTPServer(("localhost", CALLBACK_PORT), _CallbackHandler)
    except OSError as exc:
        print(
            f"Could not bind localhost:{CALLBACK_PORT} ({exc}). "
            "If another process is using port 8077, stop it and retry.",
            file=sys.stderr,
        )
        return 2

    print(f"2. Waiting for the Google redirect on {gc.REDIRECT_URI} ...")
    while "code" not in _result:
        server.handle_request()
    server.server_close()

    if _result.get("error") or not _result.get("code"):
        print(f"Authorization failed: {_result.get('error') or 'no code returned'}", file=sys.stderr)
        return 1

    flow.fetch_token(code=_result["code"])
    creds = flow.credentials
    if not creds.refresh_token:
        print(
            "Warning: Google returned no refresh token (already consented before?). "
            "Remove this app's access at https://myaccount.google.com/permissions and re-run.",
            file=sys.stderr,
        )
    gc.save_token(creds)
    email = gc.connected_email(creds) or "unknown"
    print(f"\n[OK] Authorized as {email}. gmail.send granted: {gc.can_send(creds)}")
    print(f"Token saved to {gc.TOKEN_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
