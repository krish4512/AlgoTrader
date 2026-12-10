"""Indicative entry zone, invalidation and targets for a signal. Descriptions of the chart, not predictions."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import indicators as ta
from .bars import H, L
from .config import Settings
from .context import Context
from .strategies.common import Signal


@dataclass(frozen=True)
class Target:
    label: str
    price: float
    r_multiple: float


@dataclass(frozen=True)
class Plan:
    strategy: str
    signal: str
    direction: str
    entry_low: float
    entry_high: float
    invalidation: float
    risk_per_share: float
    targets: list[Target]
    rr: float | None
    meets_min_rr: bool
    basis: str


def anchors(ctx: Context, sig: Signal) -> tuple[float, float, str] | None:
    """(best entry, invalidation, basis) for the signal, in price terms."""
    d, a = sig.sign, ctx.atr
    bar = ctx.bars[sig.bar]
    if d == 0 or sig.state == 'failed':
        return None
    near = bar[L] if d > 0 else bar[H]
    if sig.strategy == 'breakout' and sig.level:
        base, what = sig.level.price, sig.level.name
    elif sig.strategy == 'vwap' and ctx.vwap is not None:
        base, what = ctx.vwap, 'VWAP'
    else:
        # Momentum: behind the last swing or the 20 EMA, whichever is closer, but 0.25-0.75 ATR away.
        hi, lo = ta.swings(ctx.bars[:, H], ctx.bars[:, L])
        pts = [ctx.ema20] if ctx.ema20 is not None else []
        pts += [float(ctx.bars[(lo if d > 0 else hi)[-1], L if d > 0 else H])] if (lo if d > 0 else hi) else []
        gaps = [g for p in pts if (g := (ctx.price - p) * d) > 0]
        gap = float(np.clip(min(gaps) + 0.05 * a if gaps else 0.5 * a, 0.25 * a, 0.75 * a))
        return ctx.price, ctx.price - d * gap, 'Entry near the current price; invalid behind the nearest swing or the 20 EMA'
    # Level setups: invalid 0.1 ATR behind the signal candle or 0.2 ATR behind the level, whichever is further,
    # but never more than 0.6 ATR behind the level.
    behind = float(np.clip((base - near) * d + 0.1 * a, 0.2 * a, 0.6 * a))
    return base, base - d * behind, f'Entry near {what}; invalid on a clear move back through it'


def make_plan(ctx: Context, sig: Signal, s: Settings) -> Plan | None:
    got = anchors(ctx, sig)
    if got is None:
        return None
    base, stop, basis = got
    d = sig.sign
    e1, e2 = sorted((base, base + d * 0.15 * ctx.atr))
    entry = e2 if d > 0 else e1  # worst fill inside the zone, so reward/risk is not flattered
    risk = (entry - stop) * d
    beyond = sorted({x.price for x in ctx.levels if (x.price - entry) * d > 0.1 * ctx.atr}, key=lambda p: p * d)
    names = {x.price: x.name for x in ctx.levels}
    levels = [Target(names[p], p, (p - entry) * d / risk) for p in beyond[:2]]
    multiples = [Target(f'{k:g}R projection', entry + d * k * risk, k) for k in (s.min_rr, s.min_rr + 1)]
    rr = levels[0].r_multiple if levels else None
    if (ctx.price - (base + d * 0.15 * ctx.atr)) * d > 0:
        basis += '. Price has already left the entry zone'
    return Plan(sig.strategy, sig.label, sig.direction, e1, e2, stop, risk,
                sorted(levels + multiples, key=lambda t: t.r_multiple), rr, rr is None or rr >= s.min_rr, basis)
