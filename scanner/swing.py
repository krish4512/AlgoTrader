"""Swing setups on daily bars: trades held for days, where a 15-minute data delay hardly matters.

Uses only completed sessions (the daily history the universe is built from), so a setup is fixed for the day.
  Trend      close and 20-day average above a rising 50-day average (mirror for a downtrend)
  Breakout   close beyond the prior 20-session high (low) on at least 1.5x average volume, in the trend's direction
  Pullback   in a trend, the last 3 sessions touched the 20-day average and the last close turned back with the trend
Plans: entry at the last close, stop 2 ATR away, target 2R. Indicative only, like the intraday plans.

Buy setups also get three research checks, each green or red. The S&P 500 against its 200-day average is reported
once for the page, since momentum crashes in falling markets (Daniel & Moskowitz 2016).
  Steady     up over 12 months skipping the last one (Jegadeesh & Titman 1993), with the gain built from more up
             days than down days: momentum from many small moves lasts, momentum from a few jumps fades
             ("Frog in the Pan", Da, Gurun & Warachka 2014)
  Near high  within 10% of the 52-week high (George & Hwang 2004); nearness to the low predicts nothing
  Volume     a session in the last 5 at 1.5x or more the prior 50-session average (Gervais, Kaniel & Mingelgrin 2001)
"""
from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np

from .indicators import atr, last

MIN_SESSIONS = 60  # 50-day average plus 10 sessions to measure its slope
STOP_ATR, TARGET_R, BREAKOUT_VOLUME = 2.0, 2.0, 1.5
LABELS = {('breakout', 1): 'New 20-day high on heavy volume', ('breakout', -1): 'New 20-day low on heavy volume',
          ('pullback', 1): 'Pullback to the 20-day average in an uptrend',
          ('pullback', -1): 'Bounce to the 20-day average in a downtrend'}


YEAR, MONTH, NEAR_HIGH_PCT, VOLUME_SHOCK = 252, 21, 10.0, 1.5


def market_trend(rows: np.ndarray | None) -> tuple[bool, str]:
    """Whether the S&P 500 (SPY) closed above its 200-day average, from its daily rows."""
    if rows is None or len(rows) < 200:
        return False, 'S&P 500 trend unavailable (not enough history)'
    c = rows[:, 4]
    above = c[-1] > c[-200:].mean()
    return bool(above), f'S&P 500 is {"above" if above else "below"} its 200-day average'


def checks(rows: np.ndarray) -> list[dict[str, Any]]:
    """The three research checks for a buy setup, as [{key, label, ok, detail}]."""
    h, c, v = rows[:, 2], rows[:, 4], rows[:, 5]
    out = []
    n = min(len(c) - 1, YEAR)
    if n >= 6 * MONTH:
        window = c[-1 - n:-MONTH]
        ret = (window[-1] / window[0] - 1) * 100
        moves = np.diff(window)
        up, down = (moves > 0).mean() * 100, (moves < 0).mean() * 100
        span = '12 months' if n == YEAR else f'{n // MONTH} months (all the history there is)'
        ok = bool(ret > 0 and up > down)
        detail = (f'{"Up" if ret > 0 else "Down"} {abs(ret):.0f}% over the past {span}, not counting the last month, '
                  f'with {up:.0f}% up days and {down:.0f}% down days. Green when up, with more up days than down days.')
    else:
        ok, detail = False, 'Less than 6 months of history, so the long-term trend is unknown.'
    out.append({'key': 'trend', 'label': 'Steady 12-month uptrend', 'ok': ok, 'detail': detail})

    high = h[-YEAR:].max()
    below = (1 - c[-1] / high) * 100
    out.append({'key': 'high', 'label': 'Near the 52-week high', 'ok': bool(below <= NEAR_HIGH_PCT),
                'detail': 'Closed at a new 52-week high.' if below <= 0 else
                f'{below:.1f}% below the 52-week high of {high:,.2f} (green within {NEAR_HIGH_PCT:g}%).'})

    base = v[-55:-5].mean() if len(v) >= 55 else v[:-5].mean()
    recent = v[-5:]
    i = int(recent.argmax())
    ratio = recent[i] / base if base > 0 else 0.0
    day = date.fromordinal(int(rows[len(rows) - 5 + i, 0]))
    out.append({'key': 'volume', 'label': 'Volume shock', 'ok': bool(ratio >= VOLUME_SHOCK),
                'detail': f'Busiest of the last 5 sessions traded {ratio:.1f}x normal volume ({day:%b %-d}); '
                          f'green at {VOLUME_SHOCK:g}x or more.'})
    return out


def setup(rows: np.ndarray) -> dict[str, Any] | None:
    """The swing setup in one symbol's daily rows (ordinal, open, high, low, close, volume), or None."""
    if len(rows) < MIN_SESSIONS:
        return None
    h, lo, c, v = rows[:, 2], rows[:, 3], rows[:, 4], rows[:, 5]
    a = last(atr(h, lo, c))
    base_volume = v[-21:-1].mean()
    if not a or c[-1] <= 0 or base_volume <= 0:
        return None
    close, sma20, sma50, sma50_before = c[-1], c[-20:].mean(), c[-50:].mean(), c[-60:-10].mean()
    trend = 1 if close > sma50 and sma20 > sma50 > sma50_before else -1 if close < sma50 and sma20 < sma50 < sma50_before else 0
    if not trend:
        return None
    volume_ratio = v[-1] / base_volume
    if trend == 1:
        broke = close > h[-21:-1].max()
        touched = lo[-3:].min() <= sma20 + 0.25 * a and close >= sma20 - 0.5 * a and close > c[-2]
    else:
        broke = close < lo[-21:-1].min()
        touched = h[-3:].max() >= sma20 - 0.25 * a and close <= sma20 + 0.5 * a and close < c[-2]
    kind = 'breakout' if broke and volume_ratio >= BREAKOUT_VOLUME else 'pullback' if touched else None
    if kind is None:
        return None
    ret20 = (close / c[-21] - 1) * 100
    # 20 for a valid setup, plus trend strength (30), volume (25) and 20-session move (25), each in the trend's direction
    score = 20 + 30 * min(max((sma20 - sma50) * trend / a, 0), 3) / 3 + 25 * min(max((volume_ratio - 1) / 2, 0), 1) \
        + 25 * min(max(ret20 * trend / 20, 0), 1)
    stop = close - trend * STOP_ATR * a
    return {'setup': kind, 'direction': 'long' if trend == 1 else 'short', 'label': LABELS[kind, trend],
            'close': close, 'change_pct': (close / c[-2] - 1) * 100, 'atr_pct': a / close * 100, 'sma20': sma20,
            'sma50': sma50, 'volume_ratio': volume_ratio, 'return_20d_pct': ret20, 'stop': stop,
            'target': close + trend * TARGET_R * abs(close - stop), 'score': round(score),
            'as_of': date.fromordinal(int(rows[-1, 0])).isoformat(), 'spark': c[-30:].tolist()}


def scan(daily: dict[str, np.ndarray], names: dict[str, str], market: np.ndarray | None = None) -> list[dict[str, Any]]:
    """Every symbol with a setup: buy setups with the most green checks first, then by score."""
    out = []
    for x, rows in daily.items():
        if s := setup(rows):
            found = checks(rows) if s['direction'] == 'long' else []
            out.append({'symbol': x, 'name': names.get(x, x), **s, 'checks': found, 'green': sum(k['ok'] for k in found)})
    return sorted(out, key=lambda r: (-r['green'], -r['score'], r['symbol']))
