# Market Genius

A self-hosted **daily pre-market briefing**, emailed to you every weekday morning:
your portfolio, US index futures, sectors, international indices, crypto, this
week's earnings, macro events, pre-market movers, and the day's most-recommended
stocks — in one clean, consistent email.

It runs headless as a scheduled cron job, costs about **$0.13 per run** in API
spend, and needs no server to babysit.

## What's in the email

- 💼 **Portfolio** — every holding with 1-Day / MTD / YTD / 1-Year returns
- 🌎 **US Index Futures** — /ES /NQ /YM /RTY, latest price + change
- 🔔 **Earnings This Week** · 📅 **Macro & Fed** · 🚀 **Pre-Market Movers**
- 📊 **US Sectors** · 🌍 **International** · ₿ **Crypto** — each with 1-Day / MTD / YTD / 1-Year
- 💡 **Most-Recommended Today** — stocks getting attention across the web, with sources

## How it works — and why

The design goals were **accurate, consistent, and cheap**. The decisions that follow
from that:

**Compute the numbers; don't ask the LLM for them.** Every numeric table (portfolio,
sectors, crypto, international, futures) is computed in Python from real data —
[Public.com](https://public.com) for the brokerage portfolio and sector/crypto price
history, Yahoo Finance for international indices and futures. The model never emits a
number, which eliminates a whole class of "the model made up a price" bugs and keeps
the figures exact. _(For example, the "1-Day %" is the last completed session's change
computed from price bars — not the pre-market intraday number, which is ~0 before the
open.)_

**The model only does the qualitative research.** Claude (with web search) supplies the
narrative sections — overnight story, this-week earnings, the macro calendar, pre-market
movers, and the most-recommended stocks — and returns them as **JSON**. It writes no HTML.

**A fixed Python template renders the email.** Because the model returns data, not markup,
`email_template.py` produces a **byte-identical layout every run**. The format can't drift.

**Claude Haiku, not Opus/Sonnet — for cost.** Switching the model from Opus to
**Claude Haiku 4.5** cut the per-run cost roughly **8×** (~$1.00 → ~$0.13). The bigger
lever than per-token price: Haiku uses the *basic* web-search tool, which pulls ~4× less
web content into context than the newer dynamic-filtering variant — and web-search
**input tokens dominate the bill**. Since the model is only doing web research + JSON
extraction (the analysis/formatting moved to Python), Haiku handles it well with little
quality cost. The model is env-tunable (`BRIEFING_MODEL`) if you want more depth.

**Graceful degradation.** If the model returns malformed content, the email still goes
out with the computed data tables — the news sections are simply skipped rather than
failing the whole send.

**A dedicated cron, not GitHub Actions.** GitHub's *scheduled* workflows are best-effort
and were delayed by hours under load, causing missed and duplicate emails. Scheduling
runs on a dedicated cron (Render) instead, which fires on time.

## Components

| File | Role |
|------|------|
| `run_briefing.py` | Entrypoint: time-gate → generate → send → optional push notification. |
| `generate_briefing.py` | Fetches the computed data, asks Claude for the JSON content, assembles the briefing. |
| `email_template.py` | Deterministic HTML renderer — all layout & styling. |
| `public_client.py` | Public.com Trading API — portfolio + sector/crypto returns from price history. |
| `intl_client.py` | Yahoo Finance — international indices + US index futures. |
| `gmail_client.py` | Sends the email via Gmail (`gmail.send`) with a refresh token. |
| `setup_gmail.py` | One-time OAuth consent to mint the send-scoped token. |

## Setup

### 1. Install
```bash
python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt
cp .env.example .env      # then fill in the values (see Config below)
```

### 2. Authorize Gmail sending
You provide a Google OAuth client (client id + secret) — create one in the
[Google Cloud Console](https://console.cloud.google.com/apis/credentials) as an OAuth
"Web application" with `http://localhost:8077/api/gmail/callback` as an authorized
redirect URI (or reuse an OAuth client you already have). Put the id/secret in `.env`,
then mint a send-scoped token:
```bash
./.venv/bin/python setup_gmail.py    # opens a Google consent screen — approve "Send email"
```
This writes `gmail_token.json` (gitignored). For a cloud deploy, copy its `refresh_token`
value into the `GMAIL_REFRESH_TOKEN` env var.

### 3. Config (`.env` locally, or env vars in the cloud)

| Var | Purpose |
|-----|---------|
| `ANTHROPIC_API_KEY` | Claude API key |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | your Google OAuth client |
| `GMAIL_REFRESH_TOKEN` | send-scoped token (cloud; locally `gmail_token.json` is used) |
| `BRIEFING_TO` | recipient (optional; defaults to the authorized Gmail address) |
| `PUBLIC_COM_SECRET` / `PUBLIC_COM_ACCOUNT_ID` | Public.com portfolio (optional — omit to skip the Portfolio section) |
| `BRIEFING_NOTIFY_URL` | optional push on success/failure (ntfy.sh topic URL, or a Slack/Discord webhook) |

Cost/behavior knobs (optional): `BRIEFING_MODEL` (default `claude-haiku-4-5`),
`BRIEFING_EFFORT`, `BRIEFING_MAX_SEARCHES` (default `4`), `BRIEFING_MAX_TOKENS`.

### 4. Run
```bash
./.venv/bin/python run_briefing.py
```
Each run logs real token usage + an estimated cost to stderr.

## Deploy (scheduled)

The entrypoint is just `python run_briefing.py`, so any cron platform works. `render.yaml`
is a ready [Render](https://render.com) Blueprint: it fires at 11:00 and 12:00 UTC Mon–Sat,
and `run_briefing.py` gates to whichever trigger is **7:00 AM ET** (`BRIEFING_GATE_ET_HOUR=7`)
— so it sends exactly once a day, correct across daylight saving. Set the env vars above as
secrets in the dashboard. Set `BRIEFING_FORCE=1` temporarily to bypass the gate for a manual
test run.

## Notifications

Set `BRIEFING_NOTIFY_URL` to get a push on each run's success/failure: an
[ntfy.sh](https://ntfy.sh) topic URL (free phone push — install the app and subscribe to
your topic) or a Slack/Discord incoming-webhook URL.

## Design decisions

`DECISIONS.md` is a running, dated log of the design decisions and the reasoning behind
them.

## Disclaimer

Research only — **not financial advice**. Verify before trading.
