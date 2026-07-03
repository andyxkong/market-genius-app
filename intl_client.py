"""International index data via the Yahoo Finance chart API (free, no key).

Public.com doesn't carry foreign indices, so this fetches ~1y of daily closes for
each tracked index and computes 1-Day/MTD/YTD/1-Year returns the same way as the
Public.com data — giving the briefing an exact, fully-populated international
table instead of relying on the model to web-search the numbers.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from public_client import _returns_with_day  # reuse the same return math

_INDICES = [
    ("Nikkei 225", "^N225"),
    ("Hang Seng", "^HSI"),
    ("Shanghai Composite", "000001.SS"),
    ("DAX", "^GDAXI"),
    ("FTSE 100", "^FTSE"),
    ("KOSPI", "^KS11"),
]
_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=1y&interval=1d"
_HEADERS = {"User-Agent": "Mozilla/5.0"}
_TIMEOUT = 15


def _closes(symbol: str):
    import requests

    resp = requests.get(_URL.format(symbol=symbol), headers=_HEADERS, timeout=_TIMEOUT)
    resp.raise_for_status()
    res = resp.json()["chart"]["result"][0]
    closes_raw = res["indicators"]["quote"][0]["close"]
    out = []
    for ts, close in zip(res["timestamp"], closes_raw):
        if close is None:
            continue
        d = datetime.fromtimestamp(ts, tz=timezone.utc).date()
        out.append((d, float(close)))
    out.sort()
    return out


def international_context() -> Optional[list]:
    """List of {index, level, dayPct, mtdPct, ytdPct, yearPct}, or None if all fail.
    Per-index failures are skipped so one bad symbol doesn't sink the table."""
    rows = []
    for name, sym in _INDICES:
        try:
            closes = _closes(sym)
            if not closes:
                continue
            rows.append({"index": name, "level": round(closes[-1][1], 1),
                         **_returns_with_day(closes)})
        except Exception:
            continue
    return rows or None


_FUTURES = [
    ("S&P 500 (/ES)", "ES=F"),
    ("Nasdaq-100 (/NQ)", "NQ=F"),
    ("Dow (/YM)", "YM=F"),
    ("Russell 2000 (/RTY)", "RTY=F"),
]


def futures_context() -> Optional[list]:
    """Latest US index futures price + % change vs prior settle (Yahoo), or None if
    all fail. Computed here (not model/web-searched) so the section is always exact
    and fully populated. Returns [{name, price, pct}]."""
    import requests

    out = []
    for name, sym in _FUTURES:
        try:
            url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
                   "?range=1d&interval=5m")
            meta = requests.get(url, headers=_HEADERS, timeout=_TIMEOUT).json()[
                "chart"]["result"][0]["meta"]
            px = meta.get("regularMarketPrice")
            prev = meta.get("chartPreviousClose") or meta.get("previousClose")
            if px is None or not prev:
                continue
            out.append({"name": name, "price": round(float(px), 2),
                        "pct": round((float(px) / float(prev) - 1) * 100, 2)})
        except Exception:
            continue
    return out or None


if __name__ == "__main__":
    import json

    print(json.dumps({"international": international_context(),
                      "futures": futures_context()}, indent=2, default=str))
