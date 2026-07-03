#!/usr/bin/env python
"""Send the daily market briefing as an HTML email (Market Genius).

Called by the daily-market-briefing routine after it composes the report. It
delivers the email to the inbox using Market Genius's send-scoped Gmail token —
the briefing is sent, never left as a draft.

Usage:
    python send_briefing.py --subject "..." --html-file body.html
    cat body.html | python send_briefing.py --subject "..."

Recipient defaults to the connected Gmail address (send to yourself); override
with --to. Exit codes: 0 sent, 2 empty body, 3 not authorized, 4 no send scope,
5 no recipient.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import gmail_client as gc


def main() -> int:
    parser = argparse.ArgumentParser(description="Send the market briefing email.")
    parser.add_argument("--subject", required=True, help="Email subject line.")
    parser.add_argument("--html-file", help="Path to the HTML body. If omitted, read stdin.")
    parser.add_argument("--to", default=None, help="Recipient. Defaults to the connected Gmail address.")
    args = parser.parse_args()

    html = (
        Path(args.html_file).read_text(encoding="utf-8")
        if args.html_file
        else sys.stdin.read()
    )
    if not html.strip():
        print("error: empty HTML body", file=sys.stderr)
        return 2

    creds = gc.load_credentials()
    if creds is None:
        print("error: not authorized. Run: python setup_gmail.py", file=sys.stderr)
        return 3
    if not gc.can_send(creds):
        print("error: token lacks gmail.send scope. Re-run setup_gmail.py", file=sys.stderr)
        return 4

    recipient = args.to or gc.connected_email(creds)
    if not recipient:
        print("error: no recipient and could not resolve connected email; pass --to", file=sys.stderr)
        return 5

    msg_id = gc.send_html_email(to=recipient, subject=args.subject, html=html)
    print(f"sent message {msg_id} to {recipient}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
