"""Read models for the analysis page: full detail and chart series for one symbol."""
from __future__ import annotations

import time
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

from . import indicators as ta
from .bars import DAY_MINUTES, START_MIN, VW, C, Grid, H, L, O, V, empty, fold, plain, resample, slot_time
from .context import window
from .engine import Engine, Found, stamp
from .planning import make_plan
from .sessions import minute_of_day


async def find(e: Engine, sym: str) -> tuple[Found, dict[str, Any], list[dict[str, Any]] | None, datetime]:
    """The symbol's latest analysis, computing it now if the last scan did not cover it."""
    m = e.market
    await e.open_symbol(sym)
    if m.session is None or m.through is None:
        raise LookupError('Market data is still loading')
    phase = e.scan['phase']
    minute = min(minute_of_day(m.through) - START_MIN, DAY_MINUTES)
    if phase == 'closed':
        minute = m.session.close_min - START_MIN
    as_of = slot_time(m.session.date, minute)
    news = (await m.news([sym]))[sym]
    f = e.found.get(sym)
    if f is None:
        if phase != 'closed' and sym not in e.snaps:
            e.snaps |= await m.client.snapshots([sym], e.cfg.feed.name)
        q = e.quick(sym, minute, phase)
        ctx = e.context(*q, minute) if q else None
        if q is None or ctx is None:
            why = '; '.join(m.reasons(sym, e.settings)) or 'no trades yet in this session'
            raise LookupError(f'No analysis for {sym}: {why}')
        f = e.rank(ctx, q[0], news, as_of)
    return f, e.row(f, news, as_of), news, as_of


async def detail(e: Engine, sym: str) -> dict[str, Any]:
    f, row, news, as_of = await find(e, sym)
    c, s = f.ctx, e.settings
    notes = []
    if not row['in_universe']:
        notes.append('Not in the eligible universe: ' + '; '.join(row['exclusion_reasons']))
    if c.rvol is None:
        notes.append(f'Relative volume unavailable: {c.baseline.n} prior sessions with data (needs {s.rvol_min_sample}), '
                     'or too little normal volume at this time of day')
    if not e.cfg.feed.consolidated:
        notes.append('IEX feed: volume, VWAP and highs/lows cover one exchange only, and no national best bid/offer is available')
    if row['market_cap'] is None:
        a = e.market.assets[sym]
        notes.append('Market cap unavailable: ' + (e.market.funda_note or (
            'SEC filings count ordinary shares, not ADRs' if a.security_type == 'adr' else
            'no unambiguous share count in SEC filings for this ticker')))
    if news is None:
        notes.append('Alpaca news could not be loaded for the score, so no catalyst is assumed')
    if row['rvol_sample'] and row['rvol_sample'] < s.rvol_sessions:
        notes.append(f'Volume baseline uses {row["rvol_sample"]} of {s.rvol_sessions} sessions; the rest had no data')
    feed = await e.news.for_symbol(sym, e.market.now(), e.market.assets[sym].short_name)
    window_name = 'premarket (from 4:00 ET)' if c.premarket else 'the regular session (from 9:30 ET)'
    exchange = 'all US exchanges' if e.cfg.feed.consolidated else 'IEX only'
    plans = [p for sig, _, _ in f.signals if (p := make_plan(c, sig, s))]
    return plain({
        'row': row, 'as_of': stamp(as_of),
        'indicators': {'ema9': c.ema9, 'ema20': c.ema20, 'ema50': c.ema50, 'rsi': c.rsi, 'macd': c.macd,
                       'macd_signal': c.macd_signal,
                       'macd_hist': c.macd - c.macd_signal if c.macd is not None and c.macd_signal is not None else None},
        'levels': [asdict(x) for x in c.levels], 'plans': [asdict(p) for p in plans],
        'rvol_method': f'Volume so far in {window_name} divided by the average volume by this same minute over the last '
                       f'{c.baseline.n} full sessions ({exchange}, split-adjusted, early closes excluded). Daily RVOL divides '
                       'today\'s volume by a full average day, so it is naturally low early in the session.',
        'news': [{**a, 'published_at': stamp(a['published_at'])} for a in feed['articles']],
        'news_sources': feed['sources'],
        'notes': notes})


_minute_cache: dict[tuple[str, date], tuple[float, Grid]] = {}


async def _previous_minutes(e: Engine, sym: str) -> tuple[date, Grid] | None:
    m = e.market
    assert m.session
    prev = m.calendar.before(m.session.date, 1)
    if not prev:
        return None
    key = (sym, prev[0].date)
    if key not in _minute_cache:
        got: dict[tuple[str, date], Grid] = {}
        async for page in m.client.bars([sym], '1Min', prev[0].open, prev[0].close - timedelta(seconds=1), e.cfg.feed.history):
            fold(page, got, 1)
        if len(_minute_cache) > 100:
            _minute_cache.pop(min(_minute_cache, key=lambda k: _minute_cache[k][0]))
        _minute_cache[key] = time.time(), got.get(key, empty(1))
    return prev[0].date, _minute_cache[key][1]


async def chart(e: Engine, sym: str, tf: int) -> dict[str, Any]:
    """Regular-session candles for prior days plus today including extended hours."""
    m = e.market
    await e.open_symbol(sym)
    if m.session is None or m.through is None or sym not in m.today:
        raise LookupError('Market data is still loading')
    days: list[tuple[date, Grid, int]] = []  # date, grid at `tf`, regular close minute
    if tf == 1:
        if prev := await _previous_minutes(e, sym):
            s0 = m.calendar.on(prev[0])
            days.append((*prev, s0.close_min if s0 else 960))
    else:
        past = m.calendar.before(m.session.date, 5 if tf == 5 else 15)
        got = (await m.store.sessions(e.cfg.feed.history, [d.date for d in past], [sym])).get(sym, {})
        days += [(d.date, resample(got[d.date], tf // 5) if tf > 5 else got[d.date], d.close_min) for d in past if d.date in got]
    g = m.today[sym].copy()
    n = min(minute_of_day(m.through) - START_MIN, DAY_MINUTES)
    g[n:] = np.nan
    g[n:, V] = 0
    days.append((m.session.date, resample(g, tf) if tf > 1 else g, m.session.close_min))

    phase, bars, vwap = e.scan['phase'], [], []
    core: list[tuple[int, float]] = []  # closes that feed the moving averages
    for d, grid, close_min in days:
        today = d == m.session.date
        lo, hi = (w * 5 // tf for w in window('regular', close_min))
        idx = np.nonzero(grid[:, V] > 0)[0]
        idx = idx if today else idx[(idx >= lo) & (idx < hi)]
        base = int(slot_time(d, 0).timestamp())
        pv = vol = 0.0
        pre = phase == 'premarket' and today
        for i in idx:
            b, t = grid[i], base + int(i) * tf * 60
            bars.append({'time': t, 'open': b[O], 'high': b[H], 'low': b[L], 'close': b[C], 'volume': b[V]})
            if (lo <= i < hi) or pre or (today and i < lo and e.settings.vwap_include_premarket):
                pv, vol = pv + b[VW] * b[V], vol + b[V]
                vwap.append({'time': t, 'value': pv / vol})
            if lo <= i < hi or pre:
                core.append((t, b[C]))
    closes = np.array([c for _, c in core])
    lines = {f'ema{k}': [{'time': t, 'value': float(v)} for (t, _), v in zip(core, ta.ema(closes, k)) if np.isfinite(v)]
             for k in (9, 20, 50)}
    return plain({'symbol': sym, 'tf': tf, 'bars': bars, 'vwap': vwap, **lines, 'as_of': stamp(m.through)})
