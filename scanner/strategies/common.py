from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .. import indicators as ta
from ..bars import H, L
from ..config import Settings
from ..context import Context, Level, Quick


@dataclass(frozen=True)
class Check:
    label: str
    ok: bool


@dataclass(frozen=True)
class Evidence:
    label: str
    ok: bool | None
    detail: str


@dataclass
class Signal:
    strategy: str
    code: str
    label: str
    direction: str  # bullish, bearish or neutral
    state: str  # confirmed, forming or failed
    bar: int  # index into ctx.bars of the candle that produced it
    level: Level | None = None
    evidence: list[Evidence] = field(default_factory=list)

    @property
    def sign(self) -> int:
        return {'bullish': 1, 'bearish': -1}.get(self.direction, 0)


def gate(ctx: Context | Quick, s: Settings, min_rvol: float) -> list[Check]:
    """Filters every scanner shares. The daily ones are re-checked because price moves during the day."""
    pre = ctx.premarket
    rvol = max(min_rvol, s.min_rvol, s.pre_min_rvol if pre else 0)
    spread = {'premarket': s.pre_max_spread_pct, 'afterhours': s.ah_max_spread_pct}.get(ctx.phase, s.max_spread_pct)
    return [
        Check(f'Price ${s.min_price:g}-${s.max_price:g}', s.min_price <= ctx.price <= s.max_price),
        Check(f'ATR > {s.min_atr_pct:g}%', ctx.daily.atr_pct > s.min_atr_pct),
        Check(f'Average volume > {s.min_avg_volume:,.0f}', ctx.daily.avg_volume > s.min_avg_volume),
        Check(f'Market cap > ${s.min_market_cap_m:g}M (if known)',
              ctx.market_cap is None or ctx.market_cap > s.min_market_cap_m * 1e6),
        Check(f'Relative volume > {rvol:g}', ctx.rvol is not None and ctx.rvol > rvol),
        Check(f'Spread < {spread:g}% (if known)', ctx.spread_pct is None or ctx.spread_pct < spread),
    ]


def volume_evidence(ctx: Context, i: int, s: Settings) -> Evidence:
    x = ctx.expansion(i)
    return Evidence('Volume confirmation', None if x is None else x >= s.volume_confirm_mult,
                    'No volume reference yet' if x is None else
                    f'5-minute volume {x:.1f}x its reference (needs {s.volume_confirm_mult:g}x)')


def structure(ctx: Context) -> int | None:
    """+1 for higher highs and higher lows, -1 for lower highs and lower lows, 0 for neither, None if too early."""
    hi, lo = ta.swings(ctx.bars[:, H], ctx.bars[:, L]) if len(ctx.bars) else ([], [])
    if len(hi) < 2 or len(lo) < 2:
        return None
    h, low = ctx.bars[hi, H], ctx.bars[lo, L]
    if h[-1] > h[-2] and low[-1] > low[-2]:
        return 1
    return -1 if h[-1] < h[-2] and low[-1] < low[-2] else 0


def ema_stack(ctx: Context) -> int | None:
    """+1 when EMA 9 > 20 > 50, -1 when reversed, 0 when tangled, None without enough bars."""
    if ctx.ema9 is None or ctx.ema20 is None or ctx.ema50 is None:
        return None
    if ctx.ema9 > ctx.ema20 > ctx.ema50:
        return 1
    return -1 if ctx.ema9 < ctx.ema20 < ctx.ema50 else 0


def vwap_side(ctx: Context) -> int | None:
    return None if ctx.vwap is None else int(np.sign(ctx.price - ctx.vwap))
