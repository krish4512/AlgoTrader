"""Fixed intraday grids. A session is 04:00-20:00 ET; slot i starts i*step minutes after 04:00.

Columns: open, high, low, close, volume, vwap. A slot with no trades has volume 0 and NaN prices.
"""
from __future__ import annotations

import math
import zlib
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

import numpy as np

from .sessions import ET

O, H, L, C, V, VW = range(6)
START_MIN, DAY_MINUTES = 4 * 60, 16 * 60
SLOTS5 = DAY_MINUTES // 5
Grid = np.ndarray


def empty(step: int) -> Grid:
    g = np.full((DAY_MINUTES // step, 6), np.nan)
    g[:, V] = 0
    return g


@lru_cache(maxsize=50_000)
def _hour(prefix: str) -> tuple[date, int]:
    """'2026-12-08T14' (UTC) -> (ET date, ET minute of day at that hour)."""
    t = datetime.fromisoformat(prefix + ':00:00+00:00').astimezone(ET)
    return t.date(), t.hour * 60 + t.minute


def locate(t: str) -> tuple[date, int]:
    """RFC-3339 UTC timestamp -> (ET session date, minutes after 04:00 ET)."""
    d, base = _hour(t[:13])
    return d, base + int(t[14:16]) - START_MIN


def slot_time(d: date, minute: int) -> datetime:
    """UTC time `minute` minutes after 04:00 ET on `d`."""
    return (datetime(d.year, d.month, d.day, 4, tzinfo=ET) + timedelta(minutes=minute)).astimezone(timezone.utc)


def put(g: Grid, minute: int, step: int, b: dict[str, Any]) -> None:
    if 0 <= minute < DAY_MINUTES and b['v'] > 0:
        g[minute // step] = b['o'], b['h'], b['l'], b['c'], b['v'], b.get('vw') or (b['h'] + b['l'] + b['c']) / 3


def fold(page: dict[str, list[dict[str, Any]]], into: dict[tuple[str, date], Grid], step: int) -> None:
    """Add a page of Alpaca bars to a {(symbol, date): grid} map."""
    for sym, rows in page.items():
        for b in rows:
            d, minute = locate(b['t'])
            if (g := into.get((sym, d))) is None:
                g = into[(sym, d)] = empty(step)
            put(g, minute, step, b)


def resample(g: Grid, k: int) -> Grid:
    """Merge every k slots. VWAP is volume-weighted, so no information is lost for VWAP maths."""
    x = g.reshape(-1, k, 6)
    out = np.full((len(x), 6), np.nan)
    v = x[:, :, V]
    has = v > 0
    rows = has.any(axis=1)
    n = np.arange(len(x))
    out[:, O] = x[n, has.argmax(axis=1), O]
    out[:, C] = x[n, k - 1 - has[:, ::-1].argmax(axis=1), C]
    out[rows, H] = np.nanmax(x[rows, :, H], axis=1)
    out[rows, L] = np.nanmin(x[rows, :, L], axis=1)
    out[:, V] = v.sum(axis=1)
    out[rows, VW] = np.nansum(x[rows, :, VW] * v[rows], axis=1) / out[rows, V]
    return out


def traded(g: Grid, lo: int = 0, hi: int | None = None) -> tuple[Grid, np.ndarray]:
    """Rows with trades in slots [lo, hi), plus their slot numbers."""
    idx = np.nonzero(g[lo:hi, V] > 0)[0] + lo
    return g[idx], idx


def pack(g: Grid) -> bytes:
    return zlib.compress(g.astype(np.float32).tobytes(), 1)


def unpack(b: bytes) -> Grid:
    g = np.frombuffer(zlib.decompress(b), dtype=np.float32).reshape(-1, 6).astype(np.float64)
    prices = [O, H, L, C, VW]
    g[:, prices] = g[:, prices].round(4)
    return g


# --- daily history: rows of (ordinal date, o, h, l, c, v) ---
def daily_rows(rows: Iterable[dict[str, Any]]) -> np.ndarray:
    out = [(date.fromisoformat(b['t'][:10]).toordinal(), b['o'], b['h'], b['l'], b['c'], b['v']) for b in rows]
    return np.array(out, dtype=np.float64).reshape(-1, 6)


def daily_before(d: np.ndarray, day: date) -> np.ndarray:
    return d[d[:, 0] < day.toordinal()]


def plain(x: Any) -> Any:
    """NumPy scalars to Python ones, and NaN to None, so a payload is valid JSON."""
    if isinstance(x, dict):
        return {k: plain(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [plain(v) for v in x]
    if isinstance(x, np.generic):
        x = x.item()
    return None if isinstance(x, float) and not math.isfinite(x) else x
