"""Technical indicators in NumPy, using the same definitions as TA-Lib / TradingView.

EMA is seeded with the first value's simple average over `n`; RSI and ATR use Wilder smoothing.
Leading values that cannot be computed yet are NaN.
"""
from __future__ import annotations

import numpy as np

Arr = np.ndarray


def _smooth(x: Arr, n: int, alpha: float) -> Arr:
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    prev = float(np.mean(x[:n]))
    out[n - 1] = prev
    for i in range(n, len(x)):
        prev += alpha * (x[i] - prev)
        out[i] = prev
    return out


def ema(x: Arr, n: int) -> Arr:
    return _smooth(x, n, 2 / (n + 1))


def rsi(close: Arr, n: int = 14) -> Arr:
    out = np.full(len(close), np.nan)
    if len(close) <= n:
        return out
    d = np.diff(close)
    up, dn = _smooth(np.maximum(d, 0), n, 1 / n), _smooth(np.maximum(-d, 0), n, 1 / n)
    with np.errstate(divide='ignore', invalid='ignore'):
        r = 100 - 100 / (1 + up / dn)
    r[(dn == 0) & (up > 0)] = 100
    r[(dn == 0) & (up == 0)] = 50
    out[1:] = r
    return out


def macd(close: Arr, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Arr, Arr, Arr]:
    line = ema(close, fast) - ema(close, slow)
    sig = np.full(len(close), np.nan)
    if len(close) >= slow:
        sig[slow - 1:] = ema(line[slow - 1:], signal)
    return line, sig, line - sig


def atr(high: Arr, low: Arr, close: Arr, n: int = 14) -> Arr:
    """Wilder ATR. The first bar has no previous close, so true range starts at the second bar."""
    out = np.full(len(close), np.nan)
    if len(close) <= n:
        return out
    pc = close[:-1]
    tr = np.maximum(high[1:], pc) - np.minimum(low[1:], pc)
    out[1:] = _smooth(tr, n, 1 / n)
    return out


def vwap(typical: Arr, volume: Arr) -> Arr:
    """Cumulative VWAP from the first element. `typical` should be each bar's own trade VWAP."""
    return np.cumsum(typical * volume) / np.cumsum(volume)


def swings(high: Arr, low: Arr, k: int = 2) -> tuple[list[int], list[int]]:
    """Indexes of swing highs and lows: bars beyond their k neighbours each side, so a swing is
    only known k bars later and never uses data past the end of the arrays."""
    hi, lo = [], []
    for i in range(k, len(high) - k):
        if high[i] > high[i - k:i].max() and high[i] >= high[i + 1:i + k + 1].max():
            hi.append(i)
        if low[i] < low[i - k:i].min() and low[i] <= low[i + 1:i + k + 1].min():
            lo.append(i)
    return hi, lo


def last(x: Arr) -> float | None:
    return float(x[-1]) if len(x) and np.isfinite(x[-1]) else None
