"""Deterministic HTML renderer for the daily briefing.

ALL layout/styling lives here so the email looks identical every run. The model
only supplies researched *content* as JSON (futures, earnings, macro, movers,
picks); the numeric tables (portfolio, sectors, international, crypto) come from
the structured Public.com / Yahoo data. Nothing about the format is model-generated.
"""
from __future__ import annotations

import html as _html
from datetime import date
from typing import Optional

GREEN = "#1D9E75"
RED = "#E24B4A"
MUTED = "#888"
LINE = "#eee"
HEAD_LINE = "#e2e2e2"
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def _num(v) -> Optional[float]:
    try:
        return float(str(v).replace(",", "").replace("$", "").replace("%", ""))
    except (TypeError, ValueError):
        return None


def _scalar(v) -> Optional[float]:
    if isinstance(v, dict):
        for k in ("value", "amount", "total", "equityValue", "buyingPower", "cash"):
            if k in v:
                return _num(v[k])
        for x in v.values():
            n = _num(x)
            if n is not None:
                return n
        return None
    return _num(v)


def _esc(s) -> str:
    return _html.escape(str(s)) if s is not None else ""


def _pct(v) -> str:
    f = _num(v)
    if f is None:
        return f'<span style="color:{MUTED}">—</span>'
    return f'<span style="color:{GREEN if f >= 0 else RED}">{f:+.2f}%</span>'


def _money(v) -> str:
    f = _scalar(v)
    return "—" if f is None else f"${f:,.0f}"


def _price(v) -> str:
    f = _num(v)
    if f is None:
        return _esc(v) if v not in (None, "") else "—"
    return f"{f:,.2f}" if f < 1000 else f"{f:,.0f}"


def _h3(title: str) -> str:
    return (f'<h3 style="font-size:16px;margin:20px 0 6px;font-family:{FONT};'
            f'color:#1a1a1a">{title}</h3>')


def _table(headers, rows, right_from: int = 1) -> str:
    """Consistent table. Columns at index >= right_from are right-aligned."""
    def align(i):
        return "right" if i >= right_from else "left"

    th = "".join(
        f'<th style="text-align:{align(i)};padding:6px 8px;border-bottom:2px solid '
        f'{HEAD_LINE};font-size:11px;color:{MUTED};text-transform:uppercase;'
        f'letter-spacing:.4px;font-weight:600">{h}</th>'
        for i, h in enumerate(headers)
    )
    body = []
    for r in rows:
        tds = "".join(
            f'<td style="text-align:{align(i)};padding:6px 8px;border-bottom:1px '
            f'solid {LINE};font-size:13px">{c}</td>'
            for i, c in enumerate(r)
        )
        body.append(f"<tr>{tds}</tr>")
    return (f'<table style="width:100%;border-collapse:collapse;margin:4px 0 8px">'
            f'<thead><tr>{th}</tr></thead><tbody>{"".join(body)}</tbody></table>')


def _bullets(items) -> str:
    if not items:
        return f'<p style="color:{MUTED};font-size:13px;margin:2px 0 8px">None noted.</p>'
    lis = "".join(f'<li style="margin:2px 0">{_esc(x)}</li>' for x in items)
    return f'<ul style="margin:4px 0 8px;padding-left:20px;font-size:13px">{lis}</ul>'


# ── Section renderers ───────────────────────────────────────────────────────

def _portfolio(portfolio: dict) -> str:
    positions = portfolio.get("positions") or []
    if not positions:
        return ""
    total = _scalar(portfolio.get("equity"))
    if total is None:
        total = sum((_num(p.get("value")) or 0) for p in positions)
    rows = []
    for p in sorted(positions, key=lambda p: (_num(p.get("value")) or 0), reverse=True):
        rows.append([
            f'<strong>{_esc(p.get("symbol"))}</strong>',
            _money(p.get("value")),
            (f'{_num(p.get("pctOfPortfolio")):.1f}%' if _num(p.get("pctOfPortfolio")) is not None else "—"),
            _pct(p.get("dayPct")), _pct(p.get("mtdPct")),
            _pct(p.get("ytdPct")), _pct(p.get("yearPct")),
        ])
    head = (f'<p style="font-size:13px;margin:2px 0 6px"><strong>Net value:</strong> '
            f'{_money(total)} &nbsp;·&nbsp; <strong>Buying power:</strong> '
            f'{_money(portfolio.get("buyingPower"))}</p>')
    table = _table(["Symbol", "Value", "% Port", "1-Day", "MTD", "YTD", "1-Year"], rows)
    orders = portfolio.get("orders") or []
    order_note = (f'<p style="font-size:12px;color:{RED};margin:2px 0 8px">'
                  f'⚠️ {len(orders)} open order(s) — review in Public.com.</p>'
                  if orders else "")
    return _h3("💼 Portfolio") + head + table + order_note


def _futures(content: dict) -> str:
    fut = content.get("futures") or []
    overnight = content.get("overnight")
    rows = [[f'<strong>{_esc(f.get("name"))}</strong>', _price(f.get("price")), _pct(f.get("pct"))]
            for f in fut]
    table = _table(["Future", "Latest", "Change"], rows) if rows else ""
    note = (f'<p style="font-size:13px;margin:4px 0 8px">{_esc(overnight)}</p>'
            if overnight else "")
    if not (table or note):
        return ""
    return _h3("🌎 US Index Futures") + table + note


def _earnings(content: dict) -> str:
    items = content.get("earnings_week") or []
    if not items:
        return ""
    lis = []
    for e in items:
        day = _esc(e.get("day")) if isinstance(e, dict) else ""
        note = _esc(e.get("note")) if isinstance(e, dict) else _esc(e)
        prefix = f"<strong>{day}:</strong> " if day else ""
        lis.append(f'<li style="margin:2px 0">{prefix}{note}</li>')
    return (_h3("🔔 Earnings This Week")
            + f'<ul style="margin:4px 0 8px;padding-left:20px;font-size:13px">{"".join(lis)}</ul>')


def _macro(content: dict) -> str:
    items = content.get("macro") or []
    if not items:
        return ""
    return _h3("📅 Macro &amp; Fed") + _bullets(items)


def _movers(content: dict) -> str:
    g = content.get("gainers") or []
    losers = content.get("losers") or []
    if not (g or losers):
        return ""

    def line(m):
        return (f'<strong>{_esc(m.get("ticker"))}</strong> {_pct(m.get("pct"))} '
                f'&nbsp;{_esc(m.get("why"))}') if isinstance(m, dict) else _esc(m)

    def col(title, arr):
        lis = "".join(f'<li style="margin:2px 0">{line(m)}</li>' for m in arr)
        return (f'<p style="font-size:12px;color:{MUTED};margin:6px 0 2px;font-weight:600">{title}</p>'
                f'<ul style="margin:0 0 8px;padding-left:20px;font-size:13px">{lis}</ul>')

    return _h3("🚀 Pre-Market Movers") + col("Gainers", g) + col("Losers", losers)


def _returns_table(title: str, rows_data, name_key: str, with_price: bool, sort=True) -> str:
    if not rows_data:
        return ""
    data = list(rows_data)
    if sort:
        data.sort(key=lambda r: (_num(r.get("dayPct")) if _num(r.get("dayPct")) is not None else -999),
                  reverse=True)
    rows = []
    for r in data:
        cells = [f'<strong>{_esc(r.get(name_key))}</strong>']
        if with_price:
            cells.append(_price(r.get("level") if "level" in r else r.get("last")))
        cells += [_pct(r.get("dayPct")), _pct(r.get("mtdPct")), _pct(r.get("ytdPct")), _pct(r.get("yearPct"))]
        rows.append(cells)
    cols = ([title, "Level"] if with_price and name_key == "index"
            else ([title, "Price"] if with_price else [title]))
    cols += ["1-Day", "MTD", "YTD", "1-Year"]
    return _table(cols, rows)


def render(today: date, portfolio: Optional[dict], market: Optional[dict],
           international: Optional[list], content: dict) -> str:
    d = today.strftime("%A %B %-d %Y")
    content = content or {}
    parts = [
        f'<div style="font-family:{FONT};color:#222;max-width:680px;'
        f'-webkit-text-size-adjust:100%">',
        f'<h2 style="font-size:21px;margin:0 0 2px">📊 Market Briefing — {d}</h2>',
        f'<p style="color:{MUTED};font-size:13px;margin:0 0 6px">Generated pre-market '
        f'· US market opens 9:30 AM ET</p>',
    ]

    if portfolio:
        parts.append(_portfolio(portfolio))
    parts.append(_futures(content))
    parts.append(_earnings(content))
    parts.append(_macro(content))
    parts.append(_movers(content))

    if market and market.get("sectors"):
        parts.append(_h3("📊 US Sectors")
                     + _returns_table("Sector", market["sectors"], "sector", with_price=False))
    if international:
        parts.append(_h3("🌍 International")
                     + _returns_table("Index", international, "index", with_price=True, sort=False))
    if market and market.get("crypto"):
        parts.append(_h3("₿ Crypto")
                     + _returns_table("Asset", market["crypto"], "symbol", with_price=True, sort=False))

    picks = content.get("picks") or []
    if picks:
        lis = []
        for p in picks:
            if not isinstance(p, dict):
                lis.append(f'<li style="margin:4px 0">{_esc(p)}</li>')
                continue
            src = f' <span style="color:{MUTED}">· {_esc(p.get("source"))}</span>' if p.get("source") else ""
            lis.append(
                f'<li style="margin:4px 0"><strong>{_esc(p.get("ticker"))}</strong> '
                f'{_esc(p.get("company"))}{src}<br>'
                f'<span style="font-size:13px">{_esc(p.get("reason"))}</span></li>'
            )
        parts.append(_h3("💡 Most-Recommended Today")
                     + f'<ul style="margin:4px 0 8px;padding-left:20px;font-size:13px">{"".join(lis)}</ul>')

    parts.append(
        f'<p style="color:{MUTED};font-size:12px;margin:18px 0 0;border-top:1px solid '
        f'{LINE};padding-top:8px">Research only — not financial advice. Verify before '
        f'trading; all trades are your decision.</p>'
    )
    parts.append("</div>")
    return "".join(p for p in parts if p)
