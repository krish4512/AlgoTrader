"""Builders for hand-made sessions. Prices are chosen so expected values can be worked out on paper."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from scanner.bars import SLOTS5, START_MIN, empty
from scanner.config import Settings
from scanner.context import Context, build
from scanner.rvol import OPEN_SLOT, Baseline
from scanner.universe import Daily

S = Settings()
CLOSE = 16 * 60


def daily(close: float = 100, rng: float = 4, volume: float = 2_000_000, n: int = 30, **last: float) -> Daily:
    """Flat history: every day opens and closes at `close` with range `rng`, so ATR == rng."""
    d0 = date(2026, 10, 1).toordinal()
    rows = np.array([[d0 + i, close, close + rng / 2, close - rng / 2, close, volume] for i in range(n)], dtype=float)
    for k, col in (('high', 2), ('low', 3)):
        if k in last:
            rows[-1, col] = last[k]
    d = Daily.build(rows)
    assert d
    return d


def day(candles: list[tuple[float, float, float, float, float]], start: int = OPEN_SLOT) -> np.ndarray:
    """5-minute grid from (o, h, l, c, v) candles beginning at slot `start`."""
    g = empty(5)
    for i, (o, h, l, c, v) in enumerate(candles):
        g[start + i] = o, h, l, c, v, (h + l + c) / 3
    return g


def closes(cs: list[float], v: float | list[float] = 100_000, w: float = 0.05, first: float | None = None):
    """Candles that open at the previous close with wicks of `w`."""
    out, prev = [], cs[0] if first is None else first
    for i, c in enumerate(cs):
        vol = v[i] if isinstance(v, list) else v
        out.append((prev, max(prev, c) + w, min(prev, c) - w, c, vol))
        prev = c
    return out


def baseline(per_slot: float = 20_000, n: int = 20) -> Baseline:
    g = empty(5)
    g[:, 4] = per_slot
    return Baseline.build([g] * n)


def ctx(grid: np.ndarray, bars: int | None = None, d: Daily | None = None, base: Baseline | None = None,
        phase: str = 'regular', s: Settings = S, prior: np.ndarray | None = None, **kw) -> Context:
    """Context after `bars` regular-session candles have closed (default: all of them)."""
    if bars is None:
        used = np.nonzero(grid[:, 4] > 0)[0]
        minute = (int(used[-1]) + 1) * 5
    else:
        minute = (OPEN_SLOT + bars) * 5
    d = d or daily()
    p = np.full(234, d.prev_close) if prior is None else prior
    c = build('TEST', grid, minute, phase, CLOSE, d, base or baseline(), p, s, **kw)
    assert c
    return c


__all__ = ['CLOSE', 'OPEN_SLOT', 'S', 'SLOTS5', 'START_MIN', 'baseline', 'closes', 'ctx', 'daily', 'day', 'timedelta']
