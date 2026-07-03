"""Gmail send client for Market Genius.

Standalone — no dependency on any other project at runtime. Config comes from
environment variables (Render secrets in the cloud) or a local `.env` file in
this repo, which is loaded automatically on import:

    GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET   the OAuth client (see .env.example)
    GMAIL_REFRESH_TOKEN                        send-scoped token (cloud); locally
                                               the token lives in gmail_token.json

The Google OAuth *client* (id/secret) is one you provide in this repo's .env
(create it in Google Cloud, or reuse an existing OAuth client) — just a credential
value, no external dependency. The send-scoped token is minted once via setup_gmail.py.
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
from typing import Optional

APP_DIR = Path(__file__).resolve().parent
TOKEN_PATH = APP_DIR / "gmail_token.json"
LOCAL_ENV_PATH = Path(os.environ.get("MARKET_GENIUS_ENV", str(APP_DIR / ".env")))

# Market Genius needs the gmail.send scope so it can deliver its own outbound
# briefing. It never reads or modifies existing mail.
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
SCOPES = [
    GMAIL_SEND_SCOPE,
    "https://www.googleapis.com/auth/userinfo.email",
    "openid",
]

# Must exactly match a redirect URI already registered on the OAuth client, so no
# Google Cloud Console changes are needed for the one-time local consent.
REDIRECT_URI = "http://localhost:8077/api/gmail/callback"


def _load_local_env() -> None:
    """Populate os.environ from the repo's .env (without overriding real env vars).

    Real environment variables always win, so Render secrets take precedence over
    a stray local .env. Called once on import.
    """
    if not LOCAL_ENV_PATH.exists():
        return
    for line in LOCAL_ENV_PATH.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


_load_local_env()


def client_credentials() -> tuple[str, str]:
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "")
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        raise RuntimeError(
            "Google client id/secret not found. Set GOOGLE_CLIENT_ID / "
            f"GOOGLE_CLIENT_SECRET as env vars or in {LOCAL_ENV_PATH} "
            "(see .env.example)."
        )
    return client_id, client_secret


def client_config() -> dict:
    client_id, client_secret = client_credentials()
    return {
        "web": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [REDIRECT_URI],
        }
    }


def save_token(creds) -> None:
    data = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "scopes": list(creds.scopes or SCOPES),
        "expiry": creds.expiry.isoformat() if creds.expiry else None,
    }
    TOKEN_PATH.write_text(json.dumps(data, indent=2))
    os.chmod(TOKEN_PATH, 0o600)


def load_credentials():
    """Return refreshed Credentials, or None if not authorized.

    Two sources, in order: a GMAIL_REFRESH_TOKEN env var (cloud / Render), or the
    local gmail_token.json written by setup_gmail.py (laptop).
    """
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request

    env_refresh = os.environ.get("GMAIL_REFRESH_TOKEN", "")
    if env_refresh:
        data = {
            "refresh_token": env_refresh,
            "scopes": (os.environ.get("GMAIL_SCOPES") or " ".join(SCOPES)).split(),
        }
    elif TOKEN_PATH.exists():
        data = json.loads(TOKEN_PATH.read_text())
    else:
        return None

    client_id, client_secret = client_credentials()
    creds = Credentials(
        token=data.get("token"),
        refresh_token=data.get("refresh_token"),
        token_uri=data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=client_id,
        client_secret=client_secret,
        scopes=data.get("scopes", SCOPES),
    )
    if data.get("expiry"):
        creds.expiry = datetime.datetime.fromisoformat(data["expiry"])
    if not creds.valid:
        creds.refresh(Request())
        if not env_refresh:  # only persist when using the local token file
            save_token(creds)
    return creds


def can_send(creds) -> bool:
    return GMAIL_SEND_SCOPE in (creds.scopes or [])


def connected_email(creds) -> Optional[str]:
    try:
        from googleapiclient.discovery import build

        info = build("oauth2", "v2", credentials=creds).userinfo().get().execute()
        return info.get("email")
    except Exception:  # best effort
        return None


def send_html_email(*, to, subject: str, html: str, sender: Optional[str] = None) -> str:
    """Send an HTML email as the authorized user. Returns the Gmail message id."""
    import base64
    from email.message import EmailMessage

    creds = load_credentials()
    if creds is None:
        raise RuntimeError("Not authorized yet. Run: python setup_gmail.py")
    if not can_send(creds):
        raise RuntimeError("Stored token lacks the gmail.send scope. Re-run setup_gmail.py")

    recipients = [to] if isinstance(to, str) else list(to)
    msg = EmailMessage()
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject
    if sender:
        msg["From"] = sender
    msg.set_content("This briefing is best viewed in an HTML-capable mail client.")
    msg.add_alternative(html, subtype="html")

    from googleapiclient.discovery import build

    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    sent = service.users().messages().send(userId="me", body={"raw": raw}).execute()
    return sent.get("id", "")
