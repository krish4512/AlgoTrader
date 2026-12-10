"""VWAP reclaim, breakdown, retest and rejection, judged on closed 5-minute candles."""
from __future__ import annotations

import numpy as np

from ..bars import C, H, L
from ..config import Settings
from ..context import Context, Quick
from .common import Check, Evidence, Signal, gate, volume_evidence


def filters(ctx: Context | Quick, s: Settings) -> list[Check]:
    return [*gate(ctx, s, s.min_rvol),
            Check(f'Move beyond {s.vwap_min_change_pct:g}%', abs(ctx.change_pct) > s.vwap_min_change_pct)]


def detect(ctx: Context, s: Settings) -> Signal | None:
    b, vw, n = ctx.bars, ctx.vwaps, len(ctx.bars)
    if n == 0 or ctx.vwap is None:
        return None
    side = np.sign(b[:, C] - vw)
    tol, k = s.vwap_touch_atr * ctx.atr, s.vwap_side_bars
    for i in range(n - 1, k - 1, -1):
        if ctx.age(i) > s.vwap_max_age_bars:
            break
        prior, now = side[i - k:i], side[i]
        if abs(prior.sum()) != k or now == 0:
            continue  # no established side before this bar
        if (side[i:] != now).any():
            continue  # already undone by a later close
        before = int(prior[0])
        where = Evidence('Close versus VWAP', True, f'5-minute close {b[i, C]:.2f} vs VWAP {vw[i]:.2f}')
        held = Evidence('Prior side', True, f'{k} closes {"above" if before > 0 else "below"} VWAP before it')
        vol = volume_evidence(ctx, i, s)
        state = 'confirmed' if vol.ok else 'forming'
        if now != before:
            code, label, way = (('vwap_reclaim', 'VWAP reclaim', 'bullish') if now > 0 else
                                ('vwap_breakdown', 'VWAP breakdown', 'bearish'))
            return Signal('vwap', code, label, way, state, i, None, [where, held, vol])
        touched = b[i, L] <= vw[i] + tol if now > 0 else b[i, H] >= vw[i] - tol
        if touched:
            code, label, way = (('vwap_retest', 'VWAP retest held', 'bullish') if now > 0 else
                                ('vwap_rejection', 'VWAP rejection', 'bearish'))
            return Signal('vwap', code, label, way, state, i, None,
                          [where, held, Evidence('Touched VWAP', True, f'Came within {tol:.2f} of VWAP'), vol])
    dist = (ctx.price - ctx.vwap) / ctx.atr
    if abs(dist) >= s.vwap_extension_atr:
        up = dist > 0
        return Signal('vwap', f'vwap_extended_{"up" if up else "down"}', f'Extended {"above" if up else "below"} VWAP',
                      'neutral', 'forming', n - 1, None,
                      [Evidence('Extension', True, f'{abs(dist):.2f} daily ATRs from VWAP: entries here are late')])
    return None
