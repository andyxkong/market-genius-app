#!/usr/bin/env python
"""Market Genius daily briefing — headless entrypoint for Render Cron.

Generates the briefing with Claude + web search, then sends it to your inbox via
Gmail. Everything it needs comes from environment variables, so it runs unattended:

    ANTHROPIC_API_KEY      Claude API key
    GOOGLE_CLIENT_ID       your Google OAuth client id
    GOOGLE_CLIENT_SECRET   your Google OAuth client secret
    GMAIL_REFRESH_TOKEN    Market Genius's send-scoped refresh token
    BRIEFING_TO            recipient (optional; defaults to the connected Gmail address)
    BRIEFING_NOTIFY_URL    optional — push on success/failure (ntfy.sh topic URL, or
                           a Slack/Discord webhook). See _notify().

Exit codes: 0 sent · 1 generation failed · 4 not authorized to send · 5 send failed.
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime

import gmail_client as gc
import generate_briefing


def _et_gate_ok() -> bool:
    """Optional DST-aware hour gate. If BRIEFING_GATE_ET_HOUR is set (e.g. "7"),
    only proceed when it's that hour in America/New_York — used by the Render cron,
    which fires at two UTC times (to cover EDT/EST) so exactly one is 7 AM ET.
    Unset (local / GitHub / manual) means always run. Never blocks on a tz error."""
    if os.environ.get("BRIEFING_FORCE"):
        return True  # manual test override (set BRIEFING_FORCE=1 to bypass the gate)
    target = os.environ.get("BRIEFING_GATE_ET_HOUR")
    if not target:
        return True
    try:
        from zoneinfo import ZoneInfo

        hour = datetime.now(ZoneInfo("America/New_York")).hour
    except Exception:
        return True  # don't let a tz lookup failure suppress the briefing
    if hour == int(target):
        return True
    print(f"ET hour {hour} != gate {target} — skipping this trigger.")
    return False


def _notify(ok: bool, detail: str) -> None:
    """Optional push on success/failure. Set BRIEFING_NOTIFY_URL to an ntfy.sh
    topic URL (free phone push) or a Slack/Discord incoming-webhook URL. No-op if
    unset; never raises (a notify failure must not affect the run)."""
    url = os.environ.get("BRIEFING_NOTIFY_URL")
    if not url:
        return
    # HTTP headers must be latin-1, so the ntfy Title stays ASCII; the emoji goes in
    # the (UTF-8) body and via the ntfy Tags header (named shortcodes).
    header_title = "Market briefing sent" if ok else "Market briefing FAILED"
    body = f"{'✅' if ok else '❌'} {header_title} — {detail}"
    try:
        import requests

        if "ntfy" in url:
            requests.post(
                url, data=body.encode("utf-8"),
                headers={"Title": header_title,
                         "Priority": "default" if ok else "high",
                         "Tags": "white_check_mark" if ok else "rotating_light"},
                timeout=10,
            )
        else:  # Slack uses "text", Discord uses "content" — send both keys.
            requests.post(url, json={"text": body, "content": body}, timeout=10)
    except Exception as exc:  # noqa: BLE001
        print(f"warning: notify failed: {exc}", file=sys.stderr)


def main() -> int:
    if not _et_gate_ok():
        return 0  # a normal gated skip is not a failure — don't notify

    today = date.today()
    subject = f"📊 Market Briefing — {today.strftime('%A %B %-d %Y')}"

    try:
        html = generate_briefing.generate(today)
    except Exception as exc:  # generation is the most failure-prone step
        print(f"error: briefing generation failed: {exc}", file=sys.stderr)
        _notify(False, f"generation failed: {exc}")
        return 1

    creds = gc.load_credentials()
    if creds is None or not gc.can_send(creds):
        print(
            "error: Gmail is not authorized to send. Set GMAIL_REFRESH_TOKEN "
            "(with the gmail.send scope) in the environment.",
            file=sys.stderr,
        )
        _notify(False, "Gmail not authorized to send")
        return 4

    recipient = os.environ.get("BRIEFING_TO") or gc.connected_email(creds)
    if not recipient:
        print("error: no recipient; set BRIEFING_TO.", file=sys.stderr)
        _notify(False, "no recipient configured")
        return 5

    try:
        msg_id = gc.send_html_email(to=recipient, subject=subject, html=html)
    except Exception as exc:
        print(f"error: send failed: {exc}", file=sys.stderr)
        _notify(False, f"send failed: {exc}")
        return 5

    print(f"sent briefing {msg_id} to {recipient}")
    _notify(True, f"delivered to {recipient}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
