"""Shares outstanding and public float from SEC filings (official, free). Alpaca supplies neither.

The SEC requires a User-Agent with contact details, so this stays off until SEC_USER_AGENT is set.
Values are only used where they are unambiguous; anything else is reported as unavailable:
 - ADRs: filings count ordinary shares and the ADR ratio is not in the data.
 - Companies with several listed share classes: the filing total cannot be split between tickers.
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from datetime import date
from typing import Any

import httpx

from .universe import Asset

log = logging.getLogger(__name__)
TICKERS = 'https://www.sec.gov/files/company_tickers_exchange.json'
FRAME = 'https://data.sec.gov/api/xbrl/frames/dei/{tag}/{unit}/CY{year}Q{q}I.json'


def quarters(today: date, n: int) -> list[tuple[int, int]]:
    y, q = today.year, (today.month - 1) // 3 + 1
    out = []
    for _ in range(n):
        out.append((y, q))
        y, q = (y - 1, 4) if q == 1 else (y, q - 1)
    return out


def latest(frames: list[dict[str, Any]]) -> dict[int, tuple[float, str]]:
    """{cik: (value, as-of date)} keeping each company's most recent fact."""
    out: dict[int, tuple[float, str]] = {}
    for f in frames:
        for r in f.get('data', []):
            if r['val'] > 0 and (r['cik'] not in out or r['end'] > out[r['cik']][1]):
                out[r['cik']] = (float(r['val']), r['end'])
    return out


def combine(tickers: dict[str, Any], shares: dict[int, tuple[float, str]], floats: dict[int, tuple[float, str]],
            assets: dict[str, Asset]) -> dict[str, dict[str, Any]]:
    col = {f: i for i, f in enumerate(tickers['fields'])}
    # SEC writes BRK-B where Alpaca writes BRK.B.
    cik = {r[col['ticker']].replace('-', '.'): int(r[col['cik']]) for r in tickers['data']}
    common = {s: cik[s] for s, a in assets.items() if a.security_type == 'common' and s in cik}
    classes = Counter(common.values())
    out = {}
    for s, c in common.items():
        if classes[c] == 1:
            sh, fl = shares.get(c), floats.get(c)
            out[s] = {'shares': sh and sh[0], 'shares_as_of': sh and sh[1], 'float_usd': fl and fl[0],
                      'float_as_of': fl and fl[1]}
    return out


async def fetch(user_agent: str, assets: dict[str, Asset], today: date,
                transport: httpx.AsyncBaseTransport | None = None) -> dict[str, dict[str, Any]]:
    async with httpx.AsyncClient(headers={'User-Agent': user_agent}, timeout=60, transport=transport) as http:
        async def frames(tag: str, unit: str, n: int) -> list[dict[str, Any]]:
            out = []
            for y, q in quarters(today, n):
                r = await http.get(FRAME.format(tag=tag, unit=unit, year=y, q=q))
                if r.status_code == 200:  # 404 = quarter not published yet
                    out.append(r.json())
                await asyncio.sleep(0.15)  # SEC allows 10 requests a second
            return out
        t = await http.get(TICKERS)
        t.raise_for_status()
        shares = latest(await frames('EntityCommonStockSharesOutstanding', 'shares', 5))
        floats = latest(await frames('EntityPublicFloat', 'USD', 6))  # reported once a year
        out = combine(t.json(), shares, floats, assets)
        log.info('fundamentals loaded', extra={'symbols': len(out)})
        return out
