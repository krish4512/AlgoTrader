"""Which securities are eligible: security type from the Nasdaq Trader directory, liquidity from daily bars."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .config import Settings
from .indicators import atr, last

EXCHANGES = {'NASDAQ': 'NASDAQ', 'NYSE': 'NYSE', 'ARCA': 'NYSE Arca', 'NYSEARCA': 'NYSE Arca'}

# The directory has no "common stock" flag, but every other instrument type names itself.
_NOT_COMMON = re.compile(
    r'\b(warrants?|rights?|units?|preferred|preference|notes?|debentures?|bonds?|subordinated|'
    r'closed[- ]end|etf|etn|etp|exchange[- ]traded|index fund|fund|'
    r'pfd|dep shs|ctf|contingent value|trust preferred|capital securities|certificates?|when[- ]issued)\b|\d(\.\d+)?%', re.I)
_ADR = re.compile(r'american deposit[ao]ry|\bADS\b|\bADRs?\b', re.I)
_DEPOSITARY = re.compile(r'deposit[ao]ry sh', re.I)  # fractional preferreds: "Depositary Shares, each representing 1/1000th"
# "Units"/"rights" also occur inside genuine equity descriptions.
_PARTNERSHIP = re.compile(r'(common|limited partner\w*|partnership)\s+(units?|interests?)|units? representing limited', re.I)


def classify(name: str) -> str:
    """'common', 'adr' or 'other' from a listing's full name."""
    if _ADR.search(name):
        return 'other' if re.search(r'\b(warrants?|preferred|preference|rights?)\b', name, re.I) else 'adr'
    if _DEPOSITARY.search(name):
        return 'other'
    if _PARTNERSHIP.search(name):
        return 'common'
    if re.search(r'\bPreferred Bank\b.*common stock', name, re.I):  # a bank whose name is the word
        return 'common'
    return 'other' if _NOT_COMMON.search(name) else 'common'


def parse_directory(nasdaq: str, other: str) -> dict[str, dict[str, Any]]:
    """nasdaqlisted.txt and otherlisted.txt -> {symbol: {name, etf, test}}."""
    out: dict[str, dict[str, Any]] = {}
    for text, sym_col in ((nasdaq, 'Symbol'), (other, 'ACT Symbol')):
        lines = text.splitlines()
        head = lines[0].split('|')
        for line in lines[1:]:
            if line.startswith('File Creation Time') or line.count('|') != len(head) - 1:
                continue
            r = dict(zip(head, line.split('|')))
            out[r[sym_col]] = {'name': r['Security Name'].strip(), 'etf': r['ETF'] == 'Y', 'test': r['Test Issue'] == 'Y'}
    return out


@dataclass
class Asset:
    symbol: str
    name: str
    exchange: str
    security_type: str = 'other'
    reasons: list[str] = field(default_factory=list)  # why it is not eligible

    @property
    def short_name(self) -> str:
        n = re.split(r' - | (?:Class [A-Z] )?(?:Common|Ordinary|American Deposit\w+) (?:Stock|Shares?|Units?)',
                     self.name, maxsplit=1, flags=re.I)[0]
        return n.strip(' ,') or self.name


def build_assets(raw: list[dict[str, Any]], directory: dict[str, dict[str, Any]]) -> tuple[dict[str, Asset], list[dict[str, Any]]]:
    """Classify Alpaca's asset list. Returns every asset and the funnel down to common stocks."""
    out: dict[str, Asset] = {}
    steps = {'exchange': 0, 'live': 0, 'etf': 0, 'common': 0}
    for a in raw:
        sym, d = a['symbol'], directory.get(a['symbol'])
        # Prefer the exchange's own description; Alpaca's is sometimes shortened.
        x = Asset(sym, (d or a)['name'] or sym, EXCHANGES.get(a['exchange'], a['exchange']))
        x.security_type = classify(x.name)
        out[sym] = x
        if a['exchange'] not in EXCHANGES:
            x.reasons.append(f'Listed on {a["exchange"] or "an unsupported venue"}')
            continue
        steps['exchange'] += 1
        if a.get('status', 'active') != 'active' or not a.get('tradable') or (d and d['test']):
            x.reasons.append('Test, inactive or untradable security')
            continue
        steps['live'] += 1
        if (d and d['etf']) or (d is None and directory):
            x.security_type = 'other'
            x.reasons.append('ETF' if d else 'Not in the exchange symbol directory, so its type cannot be verified')
            continue
        steps['etf'] += 1
        if x.security_type == 'other':
            x.reasons.append('Not common stock (warrant, preferred, unit, right, note or fund)')
            continue
        steps['common'] += 1
    return out, [{'label': 'All US equities at Alpaca', 'count': len(raw)},
                 {'label': 'NASDAQ, NYSE, NYSE Arca', 'count': steps['exchange']},
                 {'label': 'Active, not a test issue', 'count': steps['live']},
                 {'label': 'ETFs removed', 'count': steps['etf']},
                 {'label': 'Common stock and ADRs', 'count': steps['common']}]


@dataclass(frozen=True)
class Daily:
    """Point-in-time daily statistics from sessions strictly before the one being scanned."""
    prev_close: float
    prev_high: float
    prev_low: float
    avg_volume: float
    avg_dollar_volume: float
    atr: float
    sessions: int
    rows: np.ndarray

    @property
    def atr_pct(self) -> float:
        return self.atr / self.prev_close * 100

    @classmethod
    def build(cls, rows: np.ndarray, n: int = 20) -> Daily | None:
        a = last(atr(rows[:, 2], rows[:, 3], rows[:, 4])) if len(rows) else None
        if a is None or rows[-1, 4] <= 0:
            return None
        w = rows[-n:]
        return cls(rows[-1, 4], rows[-1, 2], rows[-1, 3], float(w[:, 5].mean()), float((w[:, 5] * w[:, 4]).mean()), a,
                   len(w), rows)


def daily_reasons(d: Daily | None, kind: str, cap: float | None, s: Settings) -> dict[str, str]:
    """Liquidity and volatility filters that only change once a day, as {filter: reason}. Empty = eligible."""
    if d is None:
        return {'history': 'Fewer than 15 sessions of price history'}
    out = {}
    if kind == 'adr' and not s.include_adr:
        out['adr'] = 'ADRs are excluded in settings'
    if not s.min_price <= d.prev_close <= s.max_price:
        out['price'] = f'Price ${d.prev_close:.2f} is outside ${s.min_price:g}-${s.max_price:g}'
    if d.avg_volume <= s.min_avg_volume:
        out['volume'] = f'Average volume {d.avg_volume:,.0f} is below {s.min_avg_volume:,.0f}'
    if d.avg_dollar_volume <= s.min_avg_dollar_volume_m * 1e6:
        out['dollars'] = f'Average dollar volume ${d.avg_dollar_volume / 1e6:.1f}M is below ${s.min_avg_dollar_volume_m:g}M'
    if d.atr_pct <= s.min_atr_pct:
        out['atr'] = f'ATR {d.atr_pct:.2f}% is below {s.min_atr_pct:g}%'
    if cap is not None and cap <= s.min_market_cap_m * 1e6:
        out['cap'] = f'Market cap ${cap / 1e6:,.0f}M is below ${s.min_market_cap_m:g}M'
    return out


def daily_funnel(reasons: list[dict[str, str]], s: Settings) -> list[dict[str, Any]]:
    """Survivors after each daily filter, applied in order."""
    steps = [('history', 'Enough price history')] + ([] if s.include_adr else [('adr', 'ADRs removed')]) + [
        ('price', f'Price ${s.min_price:g}-${s.max_price:g}'), ('volume', f'Average volume > {s.min_avg_volume:,.0f}'),
        ('dollars', f'Average value > ${s.min_avg_dollar_volume_m:g}M a day'), ('atr', f'ATR > {s.min_atr_pct:g}%'),
        ('cap', f'Market cap > ${s.min_market_cap_m:g}M (if known)')]
    out, left = [], reasons
    for key, label in steps:
        left = [r for r in left if key not in r]
        out.append({'label': label, 'count': len(left)})
    return out
