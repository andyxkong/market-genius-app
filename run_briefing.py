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
from datetime import date, datetime, timezone

import gmail_client as gc
import generate_briefing


def _eastern_hour(now_utc: "datetime | None" = None) -> int:
    """Current hour (0-23) in US Eastern time, computed from UTC with the standard
    US DST rule (EDT from the 2nd Sunday of March to the 1st Sunday of November,
    else EST). Self-contained — no zoneinfo/tzdata dependency, so it can't fail on
    a minimal container (which previously made the gate fail 'open' and double-send)."""
    now = now_utc or datetime.now(timezone.utc)
    y = now.year

    def nth_sunday(month: int, n: int) -> datetime:
        first = datetime(y, month, 1)
        first_sun = 1 + (6 - first.weekday()) % 7          # day-of-month of 1st Sunday
        return datetime(y, month, first_sun + 7 * (n - 1))

    dst_start = nth_sunday(3, 2).replace(hour=7)           # 2 AM EST -> 07:00 UTC
    dst_end = nth_sunday(11, 1).replace(hour=6)            # 2 AM EDT -> 06:00 UTC
    offset = -4 if dst_start <= now.replace(tzinfo=None) < dst_end else -5
    return (now.hour + offset) % 24


def _et_gate_ok() -> bool:
    """Gate the scheduled cron to a single ET hour. The cron fires at two UTC times
    to cover EDT/EST; only the trigger matching BRIEFING_GATE_ET_HOUR sends, the
    other skips. BRIEFING_FORCE=1 bypasses (manual test). Unset gate (local) = run.
    Fails SAFE (skips) if the hour can't be determined, to never double-send."""
    if os.environ.get("BRIEFING_FORCE"):
        return True
    target = os.environ.get("BRIEFING_GATE_ET_HOUR")
    if not target:
        return True
    try:
        hour = _eastern_hour()
    except Exception as exc:  # stdlib-only, so near-impossible — but fail safe
        print(f"gate: could not determine ET hour ({exc}); skipping to avoid a "
              "duplicate send.", file=sys.stderr)
        return False
    if hour == int(target):
        return True
    print(f"ET hour {hour} != gate {target} — skipping this trigger.", file=sys.stderr)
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
