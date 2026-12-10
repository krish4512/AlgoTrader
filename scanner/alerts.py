"""Edge-triggered alerts.

An alert fires when a condition changes from false to true, never because it is merely true, so starting the app
or adding a stock mid-day is silent. Thresholds re-arm only after falling 5% back, and every symbol/rule
pair also has a cooldown.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

REARM = 0.95


class AlertRule(BaseModel):
    key: str
    label: str
    enabled: bool = True
    cooldown_minutes: float = Field(30, ge=0, le=1440)
    thresholds: list[float] | None = None


DEFAULTS = [
    AlertRule(key='rvol', label='Relative volume crosses', cooldown_minutes=60, thresholds=[2, 3, 5]),
    AlertRule(key='score', label='Ranking score crosses', cooldown_minutes=60, thresholds=[70, 80]),
    AlertRule(key='vwap_cross', label='Price crosses VWAP', cooldown_minutes=30, enabled=False),
    AlertRule(key='vwap_signal', label='VWAP reclaim or rejection', cooldown_minutes=30),
    AlertRule(key='new_high', label='New intraday high', cooldown_minutes=30),
    AlertRule(key='new_low', label='New intraday low', cooldown_minutes=30),
    AlertRule(key='pmh_break', label='Premarket high breakout', cooldown_minutes=60),
    AlertRule(key='pdh_break', label='Previous day high breakout', cooldown_minutes=60),
    AlertRule(key='orb', label='Opening-range breakout', cooldown_minutes=60),
    AlertRule(key='volume_spike', label='Volume spike (5-minute bar, times normal)', cooldown_minutes=30, thresholds=[3]),
]


class AlertConfig(BaseModel):
    scope: Literal['candidates', 'watchlist', 'all'] = 'candidates'
    rules: list[AlertRule] = Field(default_factory=lambda: [r.model_copy() for r in DEFAULTS])

    def merged(self) -> AlertConfig:
        """Known rules only, in order, with labels from code. Saved configs survive rules being added."""
        mine = {r.key: r for r in self.rules}
        out = []
        for d in DEFAULTS:
            r = mine.get(d.key, d)
            t = sorted({x for x in r.thresholds or [] if x > 0}) or d.thresholds if d.thresholds else None
            out.append(d.model_copy(update={'enabled': r.enabled, 'cooldown_minutes': r.cooldown_minutes, 'thresholds': t}))
        return AlertConfig(scope=self.scope, rules=out)


@dataclass(frozen=True)
class Observation:
    """What the alert rules look at for one symbol on one scan. None = not known, so nothing can fire on it."""
    symbol: str
    price: float
    rvol: float | None
    score: float | None
    vwap_side: int | None  # side of VWAP of the latest price
    high: float | None  # regular-session extremes so far
    low: float | None
    spike: float | None  # last closed 5-minute bar vs its reference
    breaks: frozenset[str]  # level kinds with a confirmed upward break: orh, orl, pmh, pdh
    vwap_code: str | None  # confirmed VWAP signal code


class AlertEngine:
    def __init__(self) -> None:
        self.config = AlertConfig()
        self.day = ''
        self.seen: dict[str, dict[str, Any]] = {}  # symbol -> last observed values
        self.armed: dict[str, bool] = {}  # "SYM|rule|threshold" -> may fire
        self.fired: dict[str, float] = {}  # "SYM|rule" -> last fire time (epoch)

    def dump(self) -> dict[str, Any]:
        return {'day': self.day, 'seen': self.seen, 'armed': self.armed, 'fired': self.fired}

    def load(self, d: dict[str, Any]) -> None:
        self.day, self.seen, self.armed, self.fired = d['day'], d['seen'], d['armed'], d['fired']

    def observe(self, day: str, now: datetime, obs: Observation, in_scope: bool) -> list[dict[str, Any]]:
        """Update state for one symbol and return alerts to send. State updates even when out of scope, so a
        stock entering scope does not replay everything that already happened."""
        if day != self.day:
            self.day, self.seen, self.armed, self.fired = day, {}, {}, {}
        s, prev = obs.symbol, self.seen.get(obs.symbol)
        hits: list[tuple[str, str, str, str]] = []  # rule, title, message, direction

        def crossed(rule: str, value: float | None, levels: list[float] | None) -> float | None:
            top = None
            for t in levels or []:
                k = f'{s}|{rule}|{t:g}'
                if value is None:
                    continue
                if value >= t:
                    if self.armed.get(k):
                        top = t
                    self.armed[k] = False
                elif value < t * REARM or k not in self.armed:
                    self.armed[k] = True
            return top

        rules = {r.key: r for r in self.config.rules}
        if (t := crossed('rvol', obs.rvol, rules['rvol'].thresholds)) is not None:
            hits.append(('rvol', f'RVOL above {t:g}', f'Relative volume {obs.rvol:.2f}x for this time of day', 'neutral'))
        if (t := crossed('score', obs.score, rules['score'].thresholds)) is not None:
            hits.append(('score', f'Score above {t:g}', f'Ranking score {obs.score:.0f}/100', 'neutral'))
        if (t := crossed('volume_spike', obs.spike, rules['volume_spike'].thresholds)) is not None:
            hits.append(('volume_spike', f'Volume spike above {t:g}x',
                         f'Last 5-minute bar traded {obs.spike:.1f}x its recent median', 'neutral'))
        if prev is not None:
            if prev['side'] and obs.vwap_side and prev['side'] != obs.vwap_side:
                up = obs.vwap_side > 0
                hits.append(('vwap_cross', f'Crossed {"above" if up else "below"} VWAP', f'Price {obs.price:.2f}',
                             'bullish' if up else 'bearish'))
            if obs.high and prev['high'] and obs.high > prev['high']:
                hits.append(('new_high', 'New intraday high', f'High of day {obs.high:.2f}', 'bullish'))
            if obs.low and prev['low'] and obs.low < prev['low']:
                hits.append(('new_low', 'New intraday low', f'Low of day {obs.low:.2f}', 'bearish'))
            if obs.vwap_code and obs.vwap_code != prev['vwap_code'] and obs.vwap_code in ('vwap_reclaim', 'vwap_rejection'):
                up = obs.vwap_code == 'vwap_reclaim'
                hits.append(('vwap_signal', 'VWAP reclaim' if up else 'VWAP rejection',
                             f'Confirmed on a 5-minute close, price {obs.price:.2f}', 'bullish' if up else 'bearish'))
            for kind, rule, title, way in (('pmh', 'pmh_break', 'Premarket high breakout', 'bullish'),
                                           ('pdh', 'pdh_break', 'Previous day high breakout', 'bullish'),
                                           ('orh', 'orb', 'Opening-range breakout', 'bullish'),
                                           ('orl', 'orb', 'Opening-range breakdown', 'bearish')):
                if kind in obs.breaks and kind not in prev['breaks']:
                    hits.append((rule, title, f'Confirmed by a 5-minute close and volume, price {obs.price:.2f}', way))
        self.seen[s] = {'side': obs.vwap_side or (prev or {}).get('side'), 'high': obs.high, 'low': obs.low,
                        'breaks': sorted(obs.breaks | set((prev or {}).get('breaks', []))), 'vwap_code': obs.vwap_code}
        out, ts = [], now.timestamp()
        for rule, title, message, way in hits:
            r, k = rules[rule], f'{s}|{rule}'
            if not in_scope or not r.enabled or ts - self.fired.get(k, -1e18) < r.cooldown_minutes * 60:
                continue
            self.fired[k] = ts
            out.append({'at': now, 'symbol': s, 'rule': rule, 'title': title, 'message': message, 'direction': way,
                        'price': obs.price})
        return out
