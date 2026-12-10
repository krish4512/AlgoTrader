"""Historical validation of the live scanner code.

Every 5-minute close of every sampled stock-day is evaluated with the same filters and detectors the live scanner
uses, on data available at that moment. A confirmed signal enters at the NEXT bar's open plus slippage, with the
planned invalidation as stop and a fixed R multiple as target, and is flat by the close.

Conservative choices: if one bar touches both stop and target, the stop is assumed first; a gap through the stop
fills at the open, not the stop; one trade per stock, strategy and direction per day.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from .alpaca import BACKGROUND, chunks
from .bars import START_MIN, C, Grid, H, L, O, V, daily_before, plain, slot_time, traded
from .config import Settings
from .context import Context, Quick, build, window
from .market import EMA_SESSIONS, HISTORY_DAYS, Market
from .planning import anchors
from .rvol import OPEN_SLOT, Baseline
from .sessions import Session
from .strategies import SCANNERS, Signal
from .universe import Daily, build_assets, classify, daily_reasons

log = logging.getLogger(__name__)
LAST_ENTRY = 30  # minutes before the close after which no trade is opened
MIN_OOS_TRADES, MIN_OOS_SESSIONS = 100, 10


class BacktestParams(BaseModel):
    sessions: int = Field(40, ge=5, le=250)
    max_symbols: int = Field(200, ge=10, le=2000)
    strategies: list[Literal['momentum', 'breakout', 'vwap']] = Field(default=['momentum', 'breakout', 'vwap'], min_length=1)
    slippage_bps: float = Field(5, ge=0, le=200)
    commission_per_share: float = Field(0, ge=0, le=1)
    target_r: float = Field(2, ge=0.5, le=10)
    oos_fraction: float = Field(0.4, ge=0.2, le=0.6)
    include_delisted: bool = True
    seed: int = 7


@dataclass
class Trade:
    symbol: str
    day: date
    strategy: str
    code: str
    signal: str
    direction: str
    minute: int  # signal time, minutes after 04:00
    signal_at: str
    entry_at: str
    exit_at: str
    entry: float
    stop: float
    target: float
    exit: float
    exit_reason: str
    r: float
    mfe_r: float
    mae_r: float


def simulate(g: Grid, slot: int, end: int, d: int, stop: float, atr: float, p: BacktestParams) -> dict[str, Any] | None:
    """Trade a signal known at the close of `slot`, entering at the next traded bar's open. `end` is the closing slot."""
    bars, slots = traded(g, slot + 1, end)
    if not len(bars):
        return None
    slip = p.slippage_bps / 1e4
    entry = bars[0, O] * (1 + d * slip)
    risk = (entry - stop) * d
    if not 0.05 * atr <= risk <= atr:
        return None  # already through the stop, or so far away that the plan no longer applies
    target = entry + d * p.target_r * risk
    fav = adv = 0.0
    px, why, at = bars[-1, C], 'time', int(slots[-1])
    for i, b in enumerate(bars):
        good, bad = (b[H], b[L]) if d > 0 else (b[L], b[H])
        if (bad - stop) * d <= 0:
            # Assume the stop came before any further gain in this bar.
            px, why, at = (b[O] if i and (b[O] - stop) * d < 0 else stop), 'stop', int(slots[i])
            adv = max(adv, (entry - px) * d)
            break
        adv = max(adv, (entry - bad) * d)
        if (good - target) * d >= 0:
            px, why, at = target, 'target', int(slots[i])  # a resting limit: no price improvement assumed
            fav = max(fav, (target - entry) * d)
            break
        fav = max(fav, (good - entry) * d)
    out = px if why == 'target' else px * (1 - d * slip)
    r = ((out - entry) * d - 2 * p.commission_per_share) / risk
    return {'entry': entry, 'stop': stop, 'target': target, 'exit': out, 'exit_reason': why, 'r': r, 'mfe_r': fav / risk,
            'mae_r': adv / risk, 'entry_slot': int(slots[0]), 'exit_slot': at}


def day_trades(sym: str, session: Session, g: Grid, daily: Daily, base: Baseline, prior: np.ndarray, s: Settings,
               p: BacktestParams) -> Iterable[Trade]:
    """All trades for one stock-day, walking forward through closed 5-minute bars."""
    lo, hi = window('regular', session.close_min)
    cum_all, cum = np.cumsum(g[:, V]), np.cumsum(np.where(np.arange(len(g)) >= lo, g[:, V], 0))
    taken: set[tuple[str, int]] = set()
    for slot in range(lo, hi - LAST_ENTRY // 5):
        if g[slot, V] <= 0:
            continue
        minute, price = (slot + 1) * 5, float(g[slot, C])
        rvol = base.ratio(float(cum[slot]), minute, False, s.rvol_min_sample)
        # Historical quotes and point-in-time market caps are not used: both filters are treated as "unknown".
        q = Quick(sym, 'regular', price, (price / daily.prev_close - 1) * 100, float(cum_all[slot]), daily, rvol, None, None)
        ctx: Context | None = None
        for name in p.strategies:
            filters, detect = SCANNERS[name]
            if not all(c.ok for c in filters(q, s)):
                continue
            ctx = ctx or build(sym, g, minute, 'regular', session.close_min, daily, base, prior, s)
            sig: Signal | None = detect(ctx, s) if ctx else None
            if ctx is None or sig is None or sig.state != 'confirmed' or (name, sig.sign) in taken or ctx.age(sig.bar) > 1:
                continue
            plan = anchors(ctx, sig)
            if plan is None:
                continue
            taken.add((name, sig.sign))
            t = simulate(g, slot, hi, sig.sign, plan[1], ctx.atr, p)
            if t:
                a, b = t.pop('entry_slot'), t.pop('exit_slot')
                yield Trade(sym, session.date, name, sig.code, sig.label, sig.direction, minute,
                            slot_time(session.date, minute).isoformat(), slot_time(session.date, a * 5).isoformat(),
                            slot_time(session.date, (b + 1) * 5).isoformat(), **t)


# --- statistics ---
def wilson(wins: int, n: int) -> tuple[float, float]:
    z, f = 1.96, wins / n
    mid, half = f + z * z / (2 * n), z * np.sqrt(f * (1 - f) / n + z * z / (4 * n * n))
    return float((mid - half) / (1 + z * z / n) * 100), float((mid + half) / (1 + z * z / n) * 100)


def mean_ci(trades: list[Trade], seed: int = 1, n: int = 2000) -> tuple[float, float] | None:
    """95% interval for mean R, resampling whole sessions: trades on the same day share the same market."""
    days = defaultdict(list)
    for t in trades:
        days[t.day].append(t.r)
    if len(days) < 5:
        return None
    sums = np.array([sum(v) for v in days.values()])
    counts = np.array([len(v) for v in days.values()])
    pick = np.random.default_rng(seed).integers(0, len(days), (n, len(days)))
    lo, hi = np.percentile(sums[pick].sum(1) / counts[pick].sum(1), [2.5, 97.5])
    return float(lo), float(hi)


def metrics(trades: list[Trade], sessions: int) -> dict[str, Any]:
    ts = sorted(trades, key=lambda t: (t.exit_at, t.symbol))
    r = np.array([t.r for t in ts])
    if not len(r):
        return {'trades': 0, 'signals_per_session': 0, 'win_rate': None, 'win_rate_ci': None, 'avg_r': None, 'avg_r_ci': None,
                'total_r': 0, 'profit_factor': None, 'payoff_ratio': None, 'max_drawdown_r': 0, 'avg_mfe_r': None,
                'avg_mae_r': None}
    win, loss = r[r > 0], r[r <= 0]
    curve = np.concatenate([[0], np.cumsum(r)])
    lost = -float(loss.sum())
    return {
        'trades': len(r), 'signals_per_session': len(r) / max(sessions, 1), 'win_rate': len(win) / len(r) * 100,
        'win_rate_ci': wilson(len(win), len(r)), 'avg_r': float(r.mean()), 'avg_r_ci': mean_ci(ts), 'total_r': float(r.sum()),
        'profit_factor': float(win.sum()) / lost if lost > 0 else None,
        'payoff_ratio': float(win.mean() / -loss.mean()) if len(win) and lost > 0 else None,
        'max_drawdown_r': float((np.maximum.accumulate(curve) - curve).max()),
        'avg_mfe_r': float(np.mean([t.mfe_r for t in ts])), 'avg_mae_r': float(np.mean([t.mae_r for t in ts]))}


def verdict(oos: dict[str, Any], oos_sessions: int) -> dict[str, str]:
    n, ci = oos['trades'], oos['avg_r_ci']
    if n < MIN_OOS_TRADES or oos_sessions < MIN_OOS_SESSIONS or ci is None:
        return {'level': 'insufficient', 'text':
                f'Not enough out-of-sample evidence: {n} trades over {oos_sessions} sessions (needs at least {MIN_OOS_TRADES} '
                f'trades and {MIN_OOS_SESSIONS} sessions). No conclusion about profitability is possible.'}
    span = f'{oos["avg_r"]:+.3f}R per trade out of sample (95% interval {ci[0]:+.3f} to {ci[1]:+.3f})'
    if ci[1] < 0:
        return {'level': 'negative', 'text': f'These signals lost money after costs: {span}.'}
    if ci[0] <= 0:
        return {'level': 'inconclusive', 'text': f'No statistically meaningful edge: {span}. The interval includes zero.'}
    return {'level': 'positive', 'text': f'Positive after costs in this sample: {span}. This is one historical period, not a '
                                         'forecast; confirm on other periods before relying on it.'}


def report(trades: list[Trade], days: list[date], symbols: int, p: BacktestParams) -> dict[str, Any]:
    cut = days[min(len(days) - 1, round(len(days) * (1 - p.oos_fraction)))]
    n_in, n_out = sum(d < cut for d in days), sum(d >= cut for d in days)

    def split(ts: list[Trade]) -> dict[str, Any]:
        return {'all': metrics(ts, len(days)), 'in_sample': metrics([t for t in ts if t.day < cut], n_in),
                'out_of_sample': metrics([t for t in ts if t.day >= cut], n_out)}

    def group(key: Callable[[Trade], Any]) -> dict[Any, list[Trade]]:
        out = defaultdict(list)
        for t in trades:
            out[key(t)].append(t)
        return dict(sorted(out.items()))

    def label(half_hour: int) -> str:
        a = half_hour * 30
        return f'{a // 60:02d}:{a % 60:02d}-{(a + 30) // 60:02d}:{(a + 30) % 60:02d}'
    overall = split(trades)
    by_day = {d: sum(t.r for t in ts) for d, ts in group(lambda t: t.day).items()}
    total, equity = 0.0, []
    for d in days:
        total += by_day.get(d, 0)
        equity.append({'date': str(d), 'cum_r': total, 'out_of_sample': d >= cut})
    newest = sorted(trades, key=lambda t: t.signal_at, reverse=True)[:200]
    return {
        'first_session': str(days[0]), 'last_session': str(days[-1]), 'oos_start': str(cut), 'sessions': len(days),
        'symbols': symbols, 'overall': overall, 'by_strategy': {k: split(v) for k, v in group(lambda t: t.strategy).items()},
        # A signal at 10:00 comes from the 9:55 candle, so bucket by the candle.
        'by_time': [{'bucket': label(k), 'metrics': metrics(v, len(days))}
                    for k, v in group(lambda t: (t.minute + START_MIN - 5) // 30).items()],
        'by_signal': [{'signal': v[0].signal, 'strategy': k[0], 'metrics': metrics(v, len(days))}
                      for k, v in group(lambda t: (t.strategy, t.code)).items()],
        'equity': equity,
        'trades': [{k: v for k, v in asdict(t).items() if k not in ('day', 'code', 'minute')} for t in newest],
        'verdict': verdict(overall['out_of_sample'], n_out),
        'caveats': [
            'Bid-ask spread and market-cap filters are not applied historically; slippage stands in for the spread.',
            'R totals assume equal risk on every trade and unlimited simultaneous positions.',
            'Out-of-sample means later in time with the same fixed settings. If you change settings after looking at these '
            'results, that period is no longer out of sample.',
            'Delisted stocks are included when Alpaca still has their history; some are missing, so a little survivorship bias '
            'remains.' if p.include_delisted else 'Only stocks still listed today were tested, which flatters the results '
                                                  '(survivorship bias).',
            'Historical prices are adjusted for later splits, so the price filter sees adjusted prices.',
            'Short sales assume shares could be borrowed at no cost.']}


# Module level so a process pool can run them.
def eligibility(daily: dict[str, np.ndarray], days: list[Session], s: Settings) -> dict[str, dict[date, Daily]]:
    stats: dict[str, dict[date, Daily]] = {}
    for x, rows in daily.items():
        for d in days:
            past = daily_before(rows, d.date)
            if len(past) < 15 or past[-1, 0] < d.date.toordinal() - 7:
                continue
            st = Daily.build(past)
            if st and not daily_reasons(st, 'common', None, s):
                stats.setdefault(x, {})[d.date] = st
    return stats


def work(part: list[str], got: dict[str, dict[date, Grid]], stats: dict[str, dict[date, Daily]], days: list[Session],
         warm: list[Session], s: Settings, p: BacktestParams) -> list[Trade]:
    need, out = [*warm, *days], list[Trade]()
    for x in part:
        grids = got.get(x, {})
        for i, d in enumerate(days):
            st, g = stats[x].get(d.date), grids.get(d.date)
            if st is None or g is None or g[OPEN_SLOT:, V].sum() == 0:
                continue
            past = need[:len(warm) + i]
            full = [y for y in past if not y.early_close][-s.rvol_sessions:]
            base = Baseline.build([grids[y.date] for y in full if y.date in grids])
            prior = np.concatenate([np.array([])] + [traded(grids[y.date], *window('regular', y.close_min))[0][:, C]
                                                     for y in past[-EMA_SESSIONS:] if y.date in grids])
            out += day_trades(x, d, g, st, base, prior, s, p)
    return out


async def run(m: Market, p: BacktestParams, s: Settings, progress: Callable[[str], Any],
              call: Callable[..., Any]) -> dict[str, Any]:
    """`call(fn, *args)` runs CPU-heavy work off the event loop: a process pool in the app, a thread in tests.
    Downloads run at background priority so the live scanner keeps most of the rate limit."""
    BACKGROUND.set(True)
    await m.ensure_calendar()
    lag = m.cfg.feed.lag_seconds
    done = [d for d in m.calendar.sessions if d.post_close.timestamp() < m.now().timestamp() - lag]
    days = done[-p.sessions:]
    first = m.calendar.sessions.index(days[0])
    warm = m.calendar.sessions[max(0, first - s.rvol_sessions - 10):first]

    await progress('Choosing symbols')
    directory = await m._directory()
    raw = await m.client.assets()
    assets, _ = build_assets(raw, directory)
    pool = {x for x, a in assets.items() if not a.reasons}
    if p.include_delisted:
        # Inactive assets are no longer in the exchange directory, so their type comes from the name alone.
        pool |= {a['symbol'] for a in await m.client.assets('inactive') if a['exchange'] in ('NASDAQ', 'NYSE', 'ARCA')
                 and a['symbol'].isalpha() and a['symbol'] not in assets and classify(a['name'] or '') != 'other'}
    start = days[0].pre_open.timestamp() - HISTORY_DAYS * 86400
    daily = await m._fetch_daily(sorted(pool), days[0].pre_open.fromtimestamp(start, days[0].pre_open.tzinfo), days[-1].post_close)

    # Eligibility is decided separately for every day from the days before it.
    stats = await call(eligibility, daily, days, s)
    names = sorted(stats)
    if len(names) > p.max_symbols:
        # A random sample of everything that was ever eligible. Picking today's active names would be hindsight.
        names = sorted(np.random.default_rng(p.seed).choice(names, p.max_symbols, replace=False).tolist())
    if not names:
        raise ValueError('No stock met the universe filters in this period')

    need = [*warm, *days]
    trades: list[Trade] = []

    for n, part in enumerate(groups := chunks(names, 25)):
        await progress(f'Testing stocks {n * 25 + 1}-{n * 25 + len(part)} of {len(names)} ({len(trades)} trades so far)')
        await m.load_sessions(part, need, 'Backtest history')
        got = await m.store.sessions(m.cfg.feed.history, [d.date for d in need], part)
        trades += await call(work, part, got, {x: stats[x] for x in part}, days, warm, s, p)
    log.info('backtest done', extra={'symbols': len(names), 'sessions': len(days), 'trades': len(trades), 'groups': len(groups)})
    return plain(report(trades, [d.date for d in days], len(names), p))
