"""Transparent 0-100 score. Each category reads different inputs so nothing is counted twice:

  Relative volume 25  time-adjusted RVOL
  Liquidity       20  average dollar volume (10) and bid-ask spread (10)
  Momentum        20  today's move in ATRs (12) and the last 30 minutes in ATRs (8), so a volatile stock earns
                      nothing here just for being volatile
  Volatility      15  daily ATR %, tapering when extreme
  Catalyst        10  actual news articles only
  Structure       10  EMA stack (4), VWAP side (3), swing structure (3)

RSI and MACD are shown but not scored: they are transforms of the same closes as momentum and the EMAs.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import numpy as np

from .bars import C
from .context import Context
from .strategies.common import ema_stack, structure, vwap_side

RVOL = ([1, 1.5, 2, 3, 5], [0, 8, 13, 19, 25])
DOLLARS = ([20, 50, 100, 250, 1000], [2, 4, 6, 8, 10])  # $M a day
SPREAD = ([0.01, 0.03, 0.05, 0.10], [10, 8, 5, 0])
MOVE = ([0, 0.5, 1, 1.5], [0, 5, 9, 12])  # ATRs in the signal's direction
RECENT = ([0, 0.25, 0.5], [0, 5, 8])
ATR = ([1, 1.5, 3, 5, 10, 20], [0, 4, 11, 15, 15, 7])
SPREAD_UNKNOWN, NEWS_UNKNOWN = 3.0, 3.0


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    points: float
    max: int
    explanation: str


@dataclass(frozen=True)
class News:
    """`articles` is None when the news service could not be read, [] when it was read and had nothing."""
    articles: list[dict[str, Any]] | None

    def best(self, now: datetime) -> tuple[float, str, dict[str, Any] | None]:
        if self.articles is None:
            return NEWS_UNKNOWN, 'News unavailable: reduced neutral score, no catalyst assumed', None
        recent = [a for a in self.articles if now - timedelta(hours=24) <= a['at'] <= now]
        if not recent:
            return 0, 'No news in the last 24 hours', None

        def points(a: dict[str, Any]) -> float:
            if len(a['symbols']) > 5:
                return 3  # a market roundup that merely mentions the stock
            return 10 if now - a['at'] <= timedelta(hours=6) else 7
        top = max(recent, key=lambda a: (points(a), a['at']))
        p, hours = points(top), (now - top['at']).total_seconds() / 3600
        kind = 'roundup mentioning many tickers' if p == 3 else 'company-specific article'
        return p, f'{kind.capitalize()} {hours:.1f}h ago ({len(recent)} in 24h)', top


def _i(x: float, curve: tuple[Sequence[float], Sequence[float]]) -> float:
    return float(np.interp(x, *curve))


def score(ctx: Context, sign: int, news: News, now: datetime) -> list[Category]:
    """Points for a trade in the direction `sign` (+1 or -1)."""
    if ctx.rvol is None:
        rv = Category('rvol', 'Relative volume', 0, 25, f'No valid baseline ({ctx.baseline.n} prior sessions)')
    else:
        rv = Category('rvol', 'Relative volume', _i(ctx.rvol, RVOL), 25,
                      f'{ctx.rvol:.2f}x normal volume for this time of day, over {ctx.baseline.n} sessions')

    dollars = ctx.daily.avg_dollar_volume / 1e6
    a = _i(dollars, DOLLARS)
    b = SPREAD_UNKNOWN if ctx.spread_pct is None else _i(ctx.spread_pct, SPREAD)
    liq = Category('liquidity', 'Liquidity and spread', a + b, 20,
                   f'${dollars:,.0f}M average daily value: {a:.1f}/10. Spread '
                   + (f'unavailable: reduced to {b:.0f}/10' if ctx.spread_pct is None else f'{ctx.spread_pct:.3f}%: {b:.1f}/10'))

    move = sign * (ctx.price - ctx.daily.prev_close) / ctx.atr
    m1 = _i(move, MOVE)
    closes = ctx.bars[-7:, C]
    recent = sign * (ctx.price - closes[0]) / ctx.atr if len(closes) == 7 else None
    m2 = 0.0 if recent is None else _i(recent, RECENT)
    mom = Category('momentum', 'Price momentum', m1 + m2, 20,
                   f'{move:+.2f} ATR today in the signal direction: {m1:.1f}/12. Last 30 minutes '
                   + ('not available yet: 0/8' if recent is None else f'{recent:+.2f} ATR: {m2:.1f}/8'))

    vol = Category('volatility', 'Volatility', _i(ctx.daily.atr_pct, ATR), 15,
                   f'Daily ATR {ctx.daily.atr_pct:.2f}% of price (full marks 5-10%, fewer when extreme)')
    n, why, _ = news.best(now)
    cat = Category('catalyst', 'News and catalysts', n, 10, why)

    parts = [('EMA 9/20/50 stacked', ema_stack(ctx), 4), ('price on the right side of VWAP', vwap_side(ctx), 3),
             ('swing highs and lows trending', structure(ctx), 3)]
    tech = Category('structure', 'Technical structure', sum(p for _, v, p in parts if v == sign), 10,
                    '; '.join(f'{t}: {p if v == sign else 0}/{p}' + (' (too early)' if v is None else '') for t, v, p in parts))
    return [rv, liq, mom, vol, cat, tech]


def priority(total: float) -> str:
    return 'high' if total >= 80 else 'watch' if total >= 70 else 'low'


def pick_candidates(ranked: list[tuple[str, float]], lo: int, hi: int, floor: float) -> tuple[list[str], str]:
    """Size the master list to the market: everything scoring 70+, capped at `hi`; on quiet days fill up to
    `lo` from scores above `floor`, and never pad with anything weaker."""
    strong = [s for s, v in ranked if v >= 70]
    if len(strong) >= hi:
        return strong[:hi], f'Busy market: {len(strong)} stocks score 70 or more; showing the top {hi}.'
    if len(strong) >= lo:
        return strong, f'{len(strong)} stocks score 70 or more.'
    out = [s for s, v in ranked if v >= floor][:max(lo, len(strong))]
    if not out:
        return [], f'Nothing with an active setup scores {floor:g} or more right now.'
    return out, (f'Quiet market: {len(strong)} stocks score 70 or more'
                 + (f', filled with the next best above {floor:g}.' if len(out) > len(strong) else '.'))
