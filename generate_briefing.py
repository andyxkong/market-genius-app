"""Generate the daily market briefing HTML.

The model ONLY researches and returns content as JSON (futures, earnings, macro,
movers, picks). The numeric tables (portfolio, sectors, international, crypto)
come from structured Public.com/Yahoo data, and ALL HTML is rendered by the fixed
template in email_template.py — so the email's format is identical every run.

Returns the HTML string. Requires ANTHROPIC_API_KEY in the environment.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date

import email_template
import gmail_client  # noqa: F401 — imported for its side effect of loading .env
import intl_client
import public_client

# Cost knobs — all env-tunable so you can adjust without code changes.
#   BRIEFING_MODEL    default Haiku 4.5 — the model only does web research + JSON
#                     extraction (not analysis), and Haiku's basic web-search tool
#                     pulls ~4x less context, so it's ~8x cheaper than Opus/Sonnet
#                     here (~$0.13/run). Set to a bigger model for more depth.
#   BRIEFING_EFFORT   "low" keeps thinking/tool spend down (only used by 4.6+ models).
#   BRIEFING_MAX_SEARCHES / BRIEFING_MAX_TOKENS  bound the two biggest cost drivers.
MODEL = os.environ.get("BRIEFING_MODEL", "claude-haiku-4-5")
EFFORT = os.environ.get("BRIEFING_EFFORT", "low")
MAX_SEARCHES = int(os.environ.get("BRIEFING_MAX_SEARCHES", "4"))
# Room for the model's (hidden) thinking plus the final HTML in one turn.
MAX_TOKENS = int(os.environ.get("BRIEFING_MAX_TOKENS", "16000"))

# 4.6+ models support adaptive thinking, the `effort` param, and the dynamic-
# filtering web_search_20260209 (which uses programmatic tool calling under the
# hood). Older 4.5-gen models (Haiku 4.5, Sonnet 4.5) reject all three — they need
# the basic web_search_20250305 and enabled-style thinking with a token budget.
_MODERN = any(MODEL.startswith(p) for p in (
    "claude-opus-4-5", "claude-opus-4-6", "claude-opus-4-7",
    "claude-opus-4-8", "claude-sonnet-4-6", "claude-fable"))

WEB_SEARCH_TOOL = {
    "type": "web_search_20260209" if _MODERN else "web_search_20250305",
    "name": "web_search",
    "max_uses": MAX_SEARCHES,
}

SYSTEM = (
    "You are a sharp pre-market analyst researching the daily US market briefing. "
    "Use web search to gather today's facts, then return ONLY a single JSON object "
    "with the requested fields. CRITICAL: your entire response must be that JSON "
    "object and nothing else — never prose, markdown fences, explanation, or apology. "
    "If you cannot find data for a field, use an empty array [] or empty string for "
    "it; do NOT describe what's missing or refuse — partial data is expected and fine. "
    "Percentages are JSON numbers (e.g. -1.3), not strings."
)


def _prompt(today: date) -> str:
    d = today.strftime("%A %B %-d %Y")
    return f"""Today is {d}. Research today's US pre-market conditions with web search and
return ONLY this JSON object (no markdown, no text before or after it):

{{
  "overnight": "1-2 sentence narrative on overnight moves / index futures and the dominant market story",
  "earnings_week": [{{"day": "Mon", "note": "<notable companies reporting; mark before/after the bell>"}}, ... one entry per weekday (Mon-Fri) that has notable earnings],
  "macro": ["<scheduled data release or Fed event this week, with day/time>", ...],
  "gainers": [{{"ticker": "<T>", "pct": <number>, "why": "<catalyst>"}}, ... top 5 pre-market gainers],
  "losers": [{{"ticker": "<T>", "pct": <number>, "why": "<catalyst>"}}, ... top 5 pre-market losers],
  "picks": [{{"ticker": "<T>", "company": "<name>", "source": "<who/where it's recommended>", "reason": "<one line on why it's getting attention today>"}}, ... the 4-6 stocks most recommended / most talked about today from credible sources (analyst upgrades, notable institutional/earnings moves, widely-cited coverage) — report what's circulating, do not invent or score your own]
}}

Rules: at most {MAX_SEARCHES} web searches, batching related topics into broad queries
(e.g. one for pre-market movers, one for the week's earnings calendar, one for macro/Fed,
one for most-recommended stocks). Do NOT research portfolio, sector, crypto, international,
or futures numbers — those are all added separately. Report what the search returns;
leave any field empty ([] or "") if you can't find it — never refuse or explain.
Output ONLY the JSON object."""


def _parse_content(text: str) -> dict:
    """Pull the JSON content object out of the model's response."""
    text = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        text = text[start:end + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("content JSON was not an object")
    return data


# Price per million tokens (input, output). Web search ≈ $0.01/request.
_PRICES = {
    "claude-opus-4-8": (5.0, 25.0),
    "claude-opus-4-7": (5.0, 25.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-4-5": (1.0, 5.0),
    "claude-fable-5": (10.0, 50.0),
}
_WEB_SEARCH_PRICE = 0.01


def _log_usage(in_tok: int, out_tok: int, searches: int) -> None:
    import sys

    pin, pout = _PRICES.get(MODEL, (5.0, 25.0))
    cost = in_tok / 1e6 * pin + out_tok / 1e6 * pout + searches * _WEB_SEARCH_PRICE
    print(
        f"usage: model={MODEL} input={in_tok:,} output={out_tok:,} "
        f"searches={searches} est_cost=${cost:.3f}",
        file=sys.stderr,
    )


def generate(today: date | None = None) -> str:
    import anthropic

    today = today or date.today()
    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY

    # Pull live Public.com portfolio (best-effort — a fetch failure must not sink
    # the whole briefing; we just omit the section and log it).
    portfolio = market = None
    if public_client.is_configured():
        try:
            portfolio = public_client.portfolio_context()  # per-asset MTD/YTD/1Y
        except Exception as exc:  # noqa: BLE001
            print(f"warning: Public.com portfolio fetch failed: {exc}", file=__import__("sys").stderr)
        try:
            market = public_client.market_data_context()  # sector + crypto MTD/YTD/1Y
        except Exception as exc:  # noqa: BLE001
            print(f"warning: Public.com market-data fetch failed: {exc}", file=__import__("sys").stderr)

    # International indices + US index futures (Yahoo) — best-effort, computed here
    # so both are exact and always populated (not model/web-searched).
    try:
        international = intl_client.international_context()
    except Exception as exc:  # noqa: BLE001
        international = None
        print(f"warning: international fetch failed: {exc}", file=__import__("sys").stderr)
    try:
        futures = intl_client.futures_context()
    except Exception as exc:  # noqa: BLE001
        futures = None
        print(f"warning: futures fetch failed: {exc}", file=__import__("sys").stderr)

    messages = [{"role": "user", "content": _prompt(today)}]

    # Server-tool loop: web search may pause the turn (pause_turn) when it hits
    # the per-turn iteration cap; re-send the assistant content to resume.
    final = None
    in_tok = out_tok = searches = 0
    for _ in range(6):
        kwargs = dict(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=SYSTEM,
            tools=[WEB_SEARCH_TOOL],
            messages=messages,
        )
        # Thinking keeps the model's planning OUT of the visible answer (without
        # it the model narrates "now let me compile…" and ends the turn before
        # writing the HTML). 4.6+ uses adaptive thinking + `effort`; 4.5-gen uses
        # enabled thinking with a budget and no `effort`.
        if _MODERN:
            kwargs["thinking"] = {"type": "adaptive"}
            kwargs["output_config"] = {"effort": EFFORT}
        else:
            kwargs["thinking"] = {"type": "enabled", "budget_tokens": min(4000, MAX_TOKENS - 1024)}
        with client.messages.stream(**kwargs) as stream:
            final = stream.get_final_message()

        u = final.usage
        in_tok += (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
        out_tok += u.output_tokens or 0
        stu = getattr(u, "server_tool_use", None)
        if stu is not None:
            searches += getattr(stu, "web_search_requests", 0) or 0

        if final.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": final.content})

    if final is None:
        raise RuntimeError("No response from the model.")

    _log_usage(in_tok, out_tok, searches)

    raw = "".join(b.text for b in final.content if b.type == "text")
    # If the model returns prose instead of JSON (it occasionally bails when web data
    # is thin), don't kill the whole briefing — degrade to the structured-data tables
    # (portfolio/sectors/international/crypto) and skip the news sections.
    content: dict = {}
    try:
        content = _parse_content(raw)
    except Exception as exc:  # noqa: BLE001
        print(f"warning: content JSON parse failed ({exc}); sending with data tables "
              f"only. raw={raw[:160]!r}", file=__import__("sys").stderr)

    # Inject the computed futures (exact, always populated) over anything the model
    # might have returned for that section.
    if futures:
        content["futures"] = futures

    # Only bail if there is genuinely nothing to send (all data sources empty too).
    if not (content or portfolio or market or international or futures):
        raise RuntimeError("No content and no market data — nothing to send.")

    # All HTML/formatting is produced here from a fixed template — identical layout
    # every run; only the data/content varies.
    return email_template.render(today, portfolio, market, international, content)


if __name__ == "__main__":
    print(generate())
