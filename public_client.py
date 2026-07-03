"""Minimal Public.com Trading API client — just enough for the briefing.

Mirrors how the official `publicdotcom-py` SDK authenticates (mint a short-lived
personal access token from the API secret, then call the trading endpoints with a
bearer header), but as a tiny dependency-light wrapper that runs on Python 3.9.

Config (env vars / .env):
    PUBLIC_COM_SECRET       API secret (https://public.com/settings/v2/api)
    PUBLIC_COM_ACCOUNT_ID   brokerage account id (non-IRA)

`get_portfolio()` returns the raw portfolio JSON (positions, equity, buying power,
open orders) or None if not configured. We hand the raw JSON to Claude rather than
parsing every field, so it stays robust to API shape changes.
"""
from __future__ import annotations

import os
from datetime import date as _date
from typing import Optional

BASE_URL = "https://api.public.com"
TOKEN_PATH = "/userapiauthservice/personal/access-tokens"
PORTFOLIO_PATH = "/userapigateway/trading/{account_id}/portfolio/v2"
BARS_PATH = "/userapigateway/historicdata/{instrument_type}/{symbol}/{period}/{aggregation}"

_TIMEOUT = 20


def is_configured() -> bool:
    return bool(os.environ.get("PUBLIC_COM_SECRET") and os.environ.get("PUBLIC_COM_ACCOUNT_ID"))


def _access_token(secret: str) -> str:
    import requests

    resp = requests.post(
        BASE_URL + TOKEN_PATH,
        json={"secret": secret, "validityInMinutes": 15},
        timeout=_TIMEOUT,
    )
    resp.raise_for_status()
    token = resp.json().get("accessToken")
    if not token:
        raise RuntimeError("Public.com auth returned no accessToken.")
    return token


def get_portfolio() -> Optional[dict]:
    """Return the account portfolio JSON, or None if Public.com isn't configured."""
    secret = os.environ.get("PUBLIC_COM_SECRET")
    account_id = os.environ.get("PUBLIC_COM_ACCOUNT_ID")
    if not (secret and account_id):
        return None

    import requests

    token = _access_token(secret)
    resp = requests.get(
        BASE_URL + PORTFOLIO_PATH.format(account_id=account_id),
        headers={"Authorization": f"Bearer {token}"},
        timeout=_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()


def _get_bars(symbol: str, instrument_type: str, token: str) -> dict:
    import requests

    path = BARS_PATH.format(
        instrument_type=instrument_type or "EQUITY",
        symbol=symbol,
        period="YEAR",
        aggregation="ONE_DAY",
    )
    resp = requests.get(
        BASE_URL + path, headers={"Authorization": f"Bearer {token}"}, timeout=_TIMEOUT
    )
    resp.raise_for_status()
    return resp.json()


def _daily_closes(bars_json: dict):
    out = []
    for b in ((bars_json.get("regularMarket") or {}).get("bars") or []):
        ts = b.get("timestamp", "")
        try:
            out.append((_date.fromisoformat(ts[:10]), float(b["close"])))
        except Exception:
            continue
    out.sort()
    return out


def _period_returns(closes) -> dict:
    """MTD / YTD / 1-Year % from a sorted (date, close) series."""
    if not closes:
        return {}
    today, current = closes[-1][0], closes[-1][1]

    def pct(base):
        return round((current / base - 1) * 100, 2) if base else None

    first = closes[0][1]
    month_start = today.replace(day=1)
    # Most recent close strictly before the period boundary = the base price.
    mtd_base = next((c for d, c in reversed(closes) if d < month_start), first)
    ytd_base = next((c for d, c in reversed(closes) if d.year < today.year), first)
    return {"mtdPct": pct(mtd_base), "ytdPct": pct(ytd_base), "yearPct": pct(first)}


def summarize_portfolio(portfolio: dict) -> dict:
    """Compact portfolio for the email, with each position enriched with day/MTD/
    YTD/1Y % returns computed from price history — the SAME last-completed-session
    basis as the sector/crypto/international tables, so the 1-Day column is
    consistent. (Public.com's intraday `positionDailyGain` is only a pre-market
    fallback: pre-market it's ~0 and would understate the real 1-day move.)
    Per-position fetch failures are tolerated (those fields are just omitted)."""
    secret = os.environ.get("PUBLIC_COM_SECRET")
    token = _access_token(secret) if secret else None

    positions = []
    for pos in portfolio.get("positions", []) or []:
        inst = pos.get("instrument", {}) or {}
        sym, itype = inst.get("symbol"), inst.get("type", "EQUITY")
        rec = {
            "symbol": sym,
            "name": inst.get("name"),
            "value": pos.get("currentValue"),
            "pctOfPortfolio": pos.get("percentOfPortfolio"),
            # Fallback only — overwritten by the bars-based dayPct below when available.
            "dayPct": (pos.get("positionDailyGain") or {}).get("gainPercentage"),
        }
        if sym and token:
            try:
                rec.update(_returns_with_day(_daily_closes(_get_bars(sym, itype, token))))
            except Exception:
                pass
        positions.append(rec)

    return {
        "equity": portfolio.get("equity"),
        "buyingPower": portfolio.get("buyingPower"),
        "positions": positions,
        "orders": portfolio.get("orders"),
    }


def portfolio_context() -> Optional[dict]:
    """get_portfolio() + per-position returns, or None if not configured."""
    pf = get_portfolio()
    return None if pf is None else summarize_portfolio(pf)


# The 11 S&P 500 SPDR sector ETFs and the headline cryptos — computed from
# Public.com price history so the briefing has exact 1D/MTD/YTD/1Y numbers
# instead of relying on the model to web-search them.
_SECTOR_ETFS = [
    ("XLK", "Technology"), ("XLC", "Communication Svcs"), ("XLF", "Financials"),
    ("XLV", "Health Care"), ("XLI", "Industrials"), ("XLE", "Energy"),
    ("XLP", "Consumer Staples"), ("XLU", "Utilities"), ("XLB", "Materials"),
    ("XLRE", "Real Estate"), ("XLY", "Consumer Disc."),
]
_CRYPTOS = ["BTC", "ETH", "SOL", "XRP"]


def _returns_with_day(closes) -> dict:
    r = _period_returns(closes)
    if closes:
        r["last"] = closes[-1][1]
    if len(closes) >= 2 and closes[-2][1]:
        r["dayPct"] = round((closes[-1][1] / closes[-2][1] - 1) * 100, 2)
    return r


def market_data_context() -> Optional[dict]:
    """1D/MTD/YTD/1Y for the 11 sector ETFs and headline cryptos, or None if not
    configured. Per-symbol failures are skipped."""
    secret = os.environ.get("PUBLIC_COM_SECRET")
    if not secret:
        return None
    token = _access_token(secret)

    sectors = []
    for sym, name in _SECTOR_ETFS:
        try:
            sectors.append({"symbol": sym, "sector": name,
                            **_returns_with_day(_daily_closes(_get_bars(sym, "EQUITY", token)))})
        except Exception:
            continue
    crypto = []
    for sym in _CRYPTOS:
        try:
            crypto.append({"symbol": sym,
                           **_returns_with_day(_daily_closes(_get_bars(sym, "CRYPTO", token)))})
        except Exception:
            continue
    return {"sectors": sectors, "crypto": crypto}


if __name__ == "__main__":
    import json

    ctx = portfolio_context()
    print("not configured" if ctx is None else json.dumps(ctx, indent=2, default=str)[:3000])
