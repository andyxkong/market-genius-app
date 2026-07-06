# Market Genius — Decisions Log

The durable record of decisions for this project. **Keep this updated: whenever we
make or change a notable decision, add/edit an entry here (with the date) in the
same change.** Read this first when resuming work.

---

## Scheduling & delivery

- **Render cron is the ONLY scheduler and the only way to run/test. Do not suggest
  or reintroduce GitHub Actions.** _(2026-07-01)_
  GitHub's scheduler delayed runs by hours → missed and duplicate emails. The
  GitHub workflow was deleted.
- **One email/day at 7:00 AM ET.** Render cron `market-genius-briefing` fires
  `0 11,12 * * 1-6` UTC (both DST offsets); `run_briefing.py` gates on
  `BRIEFING_GATE_ET_HOUR=7` so only the 7-o'clock-ET trigger sends. _(2026-06-30)_
- **The 7 AM gate computes Eastern time itself** (`run_briefing._eastern_hour`, a
  manual US-DST rule) instead of `zoneinfo` — the old version failed *open* (sent)
  when the container couldn't resolve the timezone, so the 8 AM (12:00 UTC summer)
  trigger ran and double-sent. Now the gate fails *safe* (skips) if the hour can't
  be determined, and needs no `tzdata`. Also: if a paid 8 AM run appears, check that
  `BRIEFING_FORCE` is NOT set and `BRIEFING_GATE_ET_HOUR=7` IS set on the service.
  _(2026-07-06)_
- **Manual test on Render** = dashboard → `market-genius-briefing` → Trigger Run,
  after temporarily setting `BRIEFING_FORCE=1` (then remove it). No standalone
  "test" service — a Render cron always has a schedule and fired on every deploy,
  costing money; that test service was deleted. _(2026-07-01)_
- **Local Cowork routine deleted** (was a third duplicate sender). _(2026-06-30)_
- I (the assistant) have **no Render API access** — I can't trigger or read Render
  runs; the user does that and pastes logs.

## Model & cost

- **Default model: Claude Haiku 4.5** (`BRIEFING_MODEL`), for cost (~$0.13/run,
  ~$3/mo). Sonnet 4.6 / Opus available via the env var for more depth at higher
  cost. _(2026-06-29)_
- **Web searches capped at 4** (`BRIEFING_MAX_SEARCHES`). Cost is dominated by
  web-search *input* tokens; Haiku's basic `web_search_20250305` pulls ~4× less
  context than the dynamic variant, which is most of the savings. _(2026-06-29)_
- Every run logs real token usage + estimated cost to stderr.

## Content & data

- **All numeric tables computed in Python (exact, not web-searched):** portfolio
  (Public.com), 11 S&P sector ETFs + crypto BTC/ETH/SOL/XRP (Public.com bars),
  international Nikkei 225 / Hang Seng / Shanghai / DAX / FTSE 100 / KOSPI (Yahoo
  chart API). Each shows **1-Day / MTD / YTD / 1-Year**. _(2026-06-30)_
- **1-Day % = last completed session** (from price bars), NOT Public.com's
  pre-market `positionDailyGain` (which is ~0 pre-open). _(2026-06-30)_
- **US index futures (/ES /NQ /YM /RTY) are computed from Yahoo** (`ES=F` etc.,
  `intl_client.futures_context`, latest price + % vs prior settle), NOT
  web-searched — the model kept returning missing values. Now always populated.
  _(2026-07-01)_
- **Trade ideas = "Most-Recommended Today"** surfaced from the web, not the model's
  own scored picks. _(2026-06-29)_
- Web-sourced sections (model): overnight/futures, this-week earnings, macro/Fed,
  pre-market movers, most-recommended picks.

## Format

- **HTML is rendered by a fixed Python template (`email_template.py`).** The model
  returns only content as JSON; Python renders every table/style → byte-identical
  layout every run. _(2026-07-01)_
- **Graceful degradation:** if the model returns prose instead of JSON, still send
  the data tables (portfolio/sectors/international/crypto) and skip the news
  sections — never fail the whole email over it. _(2026-07-01)_

## Notifications

- **No Claude App push** — a headless Render cron isn't a Claude session, and there's
  no external API to push to the Claude app, so the job can't do it. _(2026-07-01)_
- **Push on success/failure via `BRIEFING_NOTIFY_URL`** (optional): `run_briefing._notify`
  POSTs to an ntfy.sh topic URL (free phone push) or a Slack/Discord webhook. No-op
  if the env var is unset; never raises. Render's own failure alerts can also cover
  the failure case for free. _(2026-07-01)_

## Send / auth

- Sends via Gmail with the `gmail.send` scope, using a Google OAuth *client*
  (client id/secret) you provide, plus a **send-scoped** `GMAIL_REFRESH_TOKEN`
  minted by `setup_gmail.py`. Send-only — never reads or modifies mail. _(2026-06-28)_
- Config comes from **environment variables** (Render secrets) or the local `.env`
  fallback. Required: `ANTHROPIC_API_KEY`, `GMAIL_REFRESH_TOKEN`, `BRIEFING_TO`,
  `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `PUBLIC_COM_SECRET`,
  `PUBLIC_COM_ACCOUNT_ID`.
