"""Everything the scanners know about one symbol at one moment.

The live engine and the backtest both build a Context through `build`, so a signal means the same
thing in both. Only bars that finished at or before `minute` count as closed candles, which is what
keeps look-ahead out of the backtest.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import indicators as ta
from .bars import START_MIN, VW, C, Grid, H, L, V, traded
from .config import Settings
from .rvol import OPEN_SLOT, Baseline
from .universe import Daily


@dataclass(frozen=True)
class Level:
    name: str
    kind: str
    price: float


@dataclass
class Quick:
    """The few numbers the filters need, cheap enough to compute for every eligible symbol."""
    symbol: str
    phase: str
    price: float
    change_pct: float
    volume: float
    daily: Daily
    rvol: float | None
    spread_pct: float | None
    market_cap: float | None

    @property
    def premarket(self) -> bool:
        return self.phase == 'premarket'


@dataclass
class Context:
    symbol: str
    phase: str  # phase the data belongs to: premarket, regular, afterhours or closed
    minute: int  # minutes after 04:00 ET that the data runs to
    price: float
    change_pct: float
    volume: float
    daily: Daily
    baseline: Baseline
    rvol: float | None
    rvol_daily: float | None
    spread_pct: float | None
    market_cap: float | None
    halted: bool | None
    # closed 5-minute candles of the current window (premarket, or the regular session)
    bars: Grid
    slots: np.ndarray
    vwaps: np.ndarray  # session VWAP at each of those closes
    vwap: float | None
    ema9: float | None
    ema20: float | None
    ema50: float | None
    rsi: float | None
    macd: float | None
    macd_signal: float | None
    levels: list[Level] = field(default_factory=list)
    daily_swings: list[float] = field(default_factory=list)  # multi-day swing prices, fixed for the whole session
    end: int = 16 * 60 - START_MIN  # regular close, minutes after 04:00

    @property
    def atr(self) -> float:
        return self.daily.atr

    @property
    def premarket(self) -> bool:
        return self.phase == 'premarket'

    def level(self, kind: str) -> Level | None:
        return next((x for x in self.levels if x.kind == kind), None)

    def expansion(self, i: int) -> float | None:
        """Volume of closed bar i versus the median of the 10 before it, or, for the first bars of the
        session, versus the average volume of that same 5-minute slot."""
        if i >= 3:
            ref = float(np.median(self.bars[max(0, i - 10):i, V]))
        elif self.baseline.n:
            ref = float(self.baseline.slot_mean[self.slots[i]])
        else:
            return None
        return float(self.bars[i, V]) / ref if ref > 0 else None

    def age(self, i: int) -> int:
        """Completed 5-minute bars between bar i and now (a gap in trading still counts as time)."""
        return int(min(self.minute, self.end) // 5 - 1 - self.slots[i])


def window(phase: str, close_min: int) -> tuple[int, int]:
    """Slots that form the current window: premarket alone, otherwise the regular session."""
    return (0, OPEN_SLOT) if phase == 'premarket' else (OPEN_SLOT, (close_min - START_MIN) // 5)


def cluster(prices: list[float], tol: float) -> list[float]:
    """Average prices that sit within `tol` of their neighbour."""
    groups: list[list[float]] = []
    for p in sorted(prices):
        if groups and p - groups[-1][-1] <= tol:
            groups[-1].append(p)
        else:
            groups.append([p])
    return [float(np.mean(g)) for g in groups]


def daily_swings(daily: Daily) -> list[float]:
    d = daily.rows[-60:]
    hi, lo = ta.swings(d[:, 2], d[:, 3])
    return cluster([*d[hi, 2], *d[lo, 3]], 0.15 * daily.atr)


def find_levels(grid: Grid, bars: Grid, phase: str, closed: int, price: float, daily: Daily, swings: list[float],
                s: Settings) -> list[Level]:
    out = [Level('Prev day high', 'pdh', daily.prev_high), Level('Prev day low', 'pdl', daily.prev_low)]
    pre, _ = traded(grid, 0, min(OPEN_SLOT, closed))
    if len(pre):
        out += [Level('Premarket high', 'pmh', float(pre[:, H].max())),
                Level('Premarket low', 'pml', float(pre[:, L].min()))]
    or_end = OPEN_SLOT + s.opening_range_minutes // 5
    if phase != 'premarket' and closed >= or_end:
        rng, _ = traded(grid, OPEN_SLOT, or_end)
        if len(rng):
            tag = f'({s.opening_range_minutes}m)'
            out += [Level(f'Opening range high {tag}', 'orh', float(rng[:, H].max())),
                    Level(f'Opening range low {tag}', 'orl', float(rng[:, L].min()))]
    # Support and resistance: daily and intraday swing points, merged when closer than 0.15 ATR,
    # nearest three each side, dropping any that repeat a named level.
    ih, il = ta.swings(bars[:, H], bars[:, L]) if len(bars) else ([], [])
    tol = 0.15 * daily.atr
    pts = cluster([*swings, *bars[ih, H], *bars[il, L]], tol)
    pts = [p for p in pts if all(abs(p - x.price) > tol for x in out)]
    out += [Level('Resistance', 'resistance', p) for p in pts if p > price][:3]
    out += [Level('Support', 'support', p) for p in reversed(pts) if p < price][:3]
    return out


def build(symbol: str, grid: Grid, minute: int, phase: str, close_min: int, daily: Daily, baseline: Baseline,
          prior_closes: np.ndarray, s: Settings, *, price: float | None = None, volume: float | None = None,
          session_volume: float | None = None, vwap_now: float | None = None, spread_pct: float | None = None,
          market_cap: float | None = None, halted: bool | None = None) -> Context | None:
    """`grid` is today's 5-minute grid. Slots ending after `minute` are ignored for candles.

    `price`, `volume`, `session_volume` and `vwap_now` let the live engine add the minutes inside the unfinished
    5-minute bar; the backtest leaves them out and uses closed bars only.
    `prior_closes` are regular-session 5-minute closes of recent sessions, to warm up the moving averages.
    """
    end = close_min - START_MIN
    closed = min(minute, 16 * 60) // 5
    lo, hi = window(phase, close_min)
    bars, slots = traded(grid, lo, min(closed, hi))
    everything, _ = traded(grid, 0, closed)
    if price is None:
        if not len(everything):
            return None
        price = float((everything if phase in ('premarket', 'afterhours') else bars if len(bars) else everything)[-1, C])

    anchor = 0 if s.vwap_include_premarket else lo
    run, run_slots = traded(grid, anchor, min(closed, hi))
    vw = ta.vwap(run[:, VW], run[:, V]) if len(run) else np.array([])
    vwaps = vw[run_slots >= lo]

    closes = np.concatenate([prior_closes, bars[:, C]])
    ema9, ema20, ema50 = (ta.last(ta.ema(closes, n)) for n in (9, 20, 50))
    line, sig, _ = ta.macd(closes)

    swings = daily_swings(daily)
    total = float(grid[:closed, V].sum()) if volume is None else volume
    in_window = float(grid[lo:min(closed, hi), V].sum()) if session_volume is None else session_volume
    return Context(
        symbol=symbol, phase=phase, minute=minute, price=price, change_pct=(price / daily.prev_close - 1) * 100,
        volume=total, daily=daily, baseline=baseline,
        rvol=baseline.ratio(in_window, min(minute, end), phase == 'premarket', s.rvol_min_sample),
        rvol_daily=baseline.daily(total, s.rvol_min_sample), spread_pct=spread_pct, market_cap=market_cap,
        halted=halted, bars=bars, slots=slots, vwaps=vwaps, vwap=vwap_now if vwap_now is not None else ta.last(vw),
        ema9=ema9, ema20=ema20, ema50=ema50, rsi=ta.last(ta.rsi(closes[-300:])), macd=ta.last(line),
        macd_signal=ta.last(sig), levels=find_levels(grid, bars, phase, closed, price, daily, swings, s),
        daily_swings=swings, end=end)
