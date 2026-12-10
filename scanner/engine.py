"""The scan loop: refresh data, run the three scanners, rank, alert, and publish to connected browsers."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np

from .alerts import AlertConfig, AlertEngine, Observation
from .alpaca import AlpacaClient, AlpacaError, AuthError, SubscriptionError
from .bars import START_MIN, VW, C, H, L, V, plain, resample, slot_time
from .cache import Cache
from .config import Config, Settings
from .context import Context, Quick, build, window
from .market import INDICES, Market
from .news import NewsHub
from .ranking import Category, News, pick_candidates, priority, score
from .sessions import ET, PHASES, minute_of_day
from .store import Store
from .strategies import SCANNERS, Signal, breakout
from .stream import Stream

log = logging.getLogger(__name__)
EMPTY_SCAN: dict[str, Any] = {
    'seq': 0, 'as_of': None, 'generated_at': None, 'phase': 'unknown', 'rows': [],
    'scanners': {n: {'strategy': n, 'symbols': [], 'funnel': []} for n in SCANNERS}, 'candidates': [],
    'candidate_note': 'No scan has completed yet.',
    'overview': {'indices': [], 'advancers': 0, 'decliners': 0, 'unchanged': 0, 'median_rvol': None}}
# Trade conditions that do not set a last price (odd lots, averages, late and corrected prints).
NO_LAST = set('BCGHIMNPQRVWZ479')

HALT, RESUME = {'H', 'P', '2'}, {'T', '3'}  # trading status codes, UTP and CTA tapes


def stamp(t: datetime | None) -> str | None:
    return t.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z') if t else None


def parse_time(s: str) -> datetime:
    return datetime.fromisoformat(s[:19] + '+00:00')  # Alpaca sends nanoseconds


@dataclass
class Found:
    ctx: Context
    signals: list[tuple[Signal, float, list[Category]]]  # best first


class Engine:
    def __init__(self, cfg: Config, client: AlpacaClient | None = None):
        self.cfg, self.settings = cfg, Settings()
        self.store, self.cache = Store(cfg.database_url), Cache(cfg.redis_url)
        self.client = client or AlpacaClient(cfg)
        self.market = Market(cfg, self.store, self.client)
        self.stream = Stream(cfg, self.on_stream)
        self.news = NewsHub(cfg, lambda sym, since: self.client.news([sym], since, max_pages=1))
        self.alerts = AlertEngine()
        self.scan = EMPTY_SCAN
        self.found: dict[str, Found] = {}
        self.snaps: dict[str, dict[str, Any]] = {}
        self.watch: set[str] = set()  # every watchlisted symbol
        self.opened: OrderedDict[str, None] = OrderedDict()  # recently viewed symbols, kept warm
        self.halted: dict[str, bool] = {}
        self.feed_problem: str | None = None
        self.last_error: str | None = None
        self.scan_ms: float | None = None
        self.clients: set[asyncio.Queue[dict[str, Any]]] = set()
        self.focus: dict[int, str] = {}  # websocket id -> symbol open in that browser
        self.live: dict[str, dict[str, Any]] = {}  # streamed values not yet broadcast
        self._eligible: set[str] = set()
        self._wake = asyncio.Event()
        self._reselect = False
        self._tasks: list[asyncio.Task[None]] = []
        self._cache_key = f'{"sim" if cfg.simulated else "alpaca"}:{cfg.feed.name}'

    # --- lifecycle ---
    async def start(self) -> None:
        await self.store.open('simulated' if self.cfg.simulated else 'alpaca')
        await self.cache.open()
        if saved := await self.store.get_doc('settings'):
            self.settings = Settings(**{k: v for k, v in saved.items() if k in Settings.model_fields})
        if saved := await self.store.get_doc('alerts'):
            self.alerts.config = AlertConfig(**saved).merged()
        if saved := await self.cache.get(f'alerts:{self._cache_key}'):
            self.alerts.load(saved)
        self.scan = await self.cache.get(f'scan:{self._cache_key}') or EMPTY_SCAN  # carries its own as_of
        await self.refresh_watch()
        self._tasks = [asyncio.create_task(self._loop()), asyncio.create_task(self._broadcast_live())]
        if self.cfg.configured:
            self._tasks.append(asyncio.create_task(self.stream.run()))
        else:
            self.stream.detail = 'Alpaca credentials are not set'

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.client.close()
        await self.news.close()
        await self.cache.close()
        await self.store.close()

    async def refresh_watch(self) -> None:
        self.watch = {s for w in await self.store.watchlists() for s in w['symbols']}
        self.wake()

    def wake(self) -> None:
        self._wake.set()

    async def apply_settings(self, s: Settings) -> None:
        self.settings = s
        await self.store.set_doc('settings', s.model_dump())
        self._reselect = True
        self.wake()

    async def _loop(self) -> None:
        while True:
            self._wake.clear()  # a wake during the tick must trigger another one
            try:
                wait = await self.tick()
                self.last_error = None
            except asyncio.CancelledError:
                raise
            except AuthError as e:
                self.last_error, wait = str(e), 60.0
            except SubscriptionError as e:
                # Report it and stay stopped. Switching to another feed here would pass off different data as this one.
                self.feed_problem = (f'This Alpaca account cannot use the {self.cfg.feed.name.upper()} feed. Upgrade to '
                                     'Algo Trader Plus, or set APCA_DATA_FEED to iex or delayed_sip.')
                self.last_error, wait = str(e), 120.0
            except AlpacaError as e:
                self.last_error, wait = str(e), 30.0
            except Exception as e:
                log.exception('scan failed')
                self.last_error, wait = f'{type(e).__name__}: {e}', 30.0
            if self.last_error:
                log.error('scan error', extra={'error': self.last_error, 'retry_s': wait})
            self.publish({'type': 'status', 'data': self.status()})
            try:
                await asyncio.wait_for(self._wake.wait(), wait)
            except TimeoutError:
                pass
            self._wake.clear()

    async def tick(self) -> float:
        """One full cycle. Returns seconds to wait before the next."""
        m = self.market
        await m.ensure_calendar()
        as_of = m.now() - timedelta(seconds=self.cfg.feed.lag_seconds)
        session, phase = m.calendar.current_or_last(as_of), m.calendar.phase(as_of)
        if session is None or phase == 'unknown':
            raise AlpacaError('The exchange calendar does not cover the current date')
        if session != m.session or m.state != 'ready':
            await m.prepare(session, self.settings, [*self.watch, *self.opened])
        elif self._reselect:
            await m.select(self.settings)
        self._reselect = False
        known = set(m.tracked)
        await m.track([x for x in (*self.watch, *self.opened) if x not in known], self.settings)
        await m.update(m.now() - timedelta(seconds=self.cfg.feed.lag_seconds))
        await self.run_scan(phase)
        self.feed_problem = None
        if phase == 'closed':
            return 300.0
        # Run just after each minute so the newest finished bar is included.
        iv = self.cfg.scan_interval_seconds
        return iv - (m.now().timestamp() - 5) % iv

    # --- scanning ---
    def quick(self, sym: str, minute: int, phase: str) -> tuple[Quick, float] | None:
        """Cheap metrics for one symbol and its volume within the current window."""
        m = self.market
        d, b, g = m.daily.get(sym), m.base.get(sym), m.today.get(sym)
        if d is None or b is None or g is None or m.session is None:
            return None
        lo, hi = window(phase, m.session.close_min)
        vol = g[:minute, V]
        in_window = float(vol[lo * 5:hi * 5].sum())
        snap = self.snaps.get(sym) if phase != 'closed' else None
        price = None
        if snap and (t := snap.get('latestTrade')) and m.session.pre_open <= parse_time(t['t']):
            price = float(t['p'])
        if price is None:
            used = np.nonzero(vol[:hi * 5] > 0)[0]
            if not len(used):
                return None
            price = float(g[used[-1], C])
        spread = None
        if self.cfg.feed.consolidated and snap and (q := snap.get('latestQuote')):
            bid, ask, at = q.get('bp') or 0, q.get('ap') or 0, parse_time(q['t'])
            fresh = m.now() - timedelta(seconds=self.cfg.feed.delay_minutes * 60) - at < timedelta(minutes=5)
            if 0 < bid < ask and fresh:
                spread = (ask - bid) / ((ask + bid) / 2) * 100
        end = m.session.close_min - START_MIN
        rvol = b.ratio(in_window, min(minute, end), phase == 'premarket', self.settings.rvol_min_sample)
        return Quick(sym, phase, price, (price / d.prev_close - 1) * 100, float(vol.sum()), d, rvol, spread,
                     m.cap(sym, price)), in_window

    def context(self, q: Quick, in_window: float, minute: int) -> Context | None:
        m = self.market
        assert m.session
        g1 = m.today[q.symbol].copy()
        g1[minute:] = np.nan
        g1[minute:, V] = 0
        lo, hi = window(q.phase, m.session.close_min)
        run = g1[(0 if self.settings.vwap_include_premarket else lo * 5):hi * 5]
        v = run[:, V]
        vwap = float(np.nansum(run[:, VW] * v) / v.sum()) if v.sum() > 0 else None
        return build(q.symbol, resample(g1, 5), minute, q.phase, m.session.close_min, q.daily, m.base[q.symbol],
                     m.prior[q.symbol], self.settings, price=q.price, volume=q.volume, session_volume=in_window, vwap_now=vwap,
                     spread_pct=q.spread_pct, market_cap=q.market_cap, halted=self.halted.get(q.symbol))

    def rank(self, ctx: Context, q: Quick, articles: list[dict[str, Any]] | None, now: datetime) -> Found:
        sigs = []
        for filters, detect in SCANNERS.values():
            if q.symbol in self._eligible and all(c.ok for c in filters(q, self.settings)) and (sig := detect(ctx, self.settings)):
                cats = score(ctx, sig.sign or (1 if ctx.change_pct >= 0 else -1), News(articles), now)
                sigs.append((sig, sum(c.points for c in cats), cats))
        order = {'confirmed': 0, 'forming': 1, 'failed': 2}
        sigs.sort(key=lambda x: (x[0].state == 'failed', x[0].sign == 0, -x[1], order[x[0].state]))
        return Found(ctx, sigs)

    async def run_scan(self, phase: str) -> None:
        m, began = self.market, time.perf_counter()
        assert m.session and m.through
        minute = min(minute_of_day(m.through) - START_MIN, 960)
        if phase == 'closed':
            minute = m.session.close_min - START_MIN  # present the finished regular session, not after-hours prints
        as_of = slot_time(m.session.date, minute)
        feed = self.cfg.feed.name
        snaps = await m.client.snapshots([*INDICES, *(m.tracked if phase != 'closed' else [])], feed)
        self.snaps = snaps
        self._eligible = set(m.eligible)
        extras = self.watch | set(self.opened) | set(self.focus.values())

        def first() -> tuple[dict[str, tuple[Quick, float]], list[str], dict[str, list[dict[str, Any]]]]:
            qs = {x: r for x in m.tracked if (r := self.quick(x, minute, phase))}
            passed, funnels = set(), {}
            for name, (filters, _) in SCANNERS.items():
                left = [qs[x][0] for x in m.eligible if x in qs]
                steps = [{'label': 'Eligible with trades today', 'count': len(left)}]
                checks = [(q, filters(q, self.settings)) for q in left]
                for i in range(len(checks[0][1]) if checks else 0):
                    checks = [(q, c) for q, c in checks if c[i].ok]
                    steps.append({'label': (checks[0][1] if checks else filters(left[0], self.settings))[i].label,
                                  'count': len(checks)})
                passed |= {q.symbol for q, _ in checks}
                funnels[name] = steps
            return qs, sorted(passed | {x for x in extras if x in qs}), funnels
        qs, chosen, funnels = await asyncio.to_thread(first)
        news = await m.news(chosen) if chosen else {}
        # For a finished session, judge news by what was known then.
        news_now = as_of if phase == 'closed' else m.now() - timedelta(minutes=self.cfg.feed.delay_minutes)

        def second() -> dict[str, Found]:
            return {x: self.rank(c, qs[x][0], news[x], news_now) for x in chosen if (c := self.context(*qs[x], minute))}
        self.found = found = await asyncio.to_thread(second)

        ranked = sorted(((x, f.signals[0][1]) for x, f in found.items()
                         if f.signals and f.signals[0][0].state != 'failed' and f.signals[0][0].sign), key=lambda t: -t[1])
        cands, note = pick_candidates(ranked, self.settings.min_candidates, self.settings.max_candidates,
                                      self.settings.fill_min_score)
        scanners = {}
        for name in SCANNERS:
            hits = [(s.state == 'failed', -v, x) for x, f in found.items() for s, v, _ in f.signals if s.strategy == name]
            scanners[name] = {'strategy': name, 'symbols': [x for _, _, x in sorted(hits)],
                              'funnel': [*funnels[name], {'label': 'Active setup', 'count': len(hits)}]}
        ch = [qs[x][0].change_pct for x in m.eligible if x in qs]
        rv = [r for x in m.eligible if x in qs and (r := qs[x][0].rvol) is not None]
        rows = [self.row(f, news.get(x), as_of) for x, f in found.items() if f.signals or x in self.watch]
        self.scan = plain({
            'seq': self.scan['seq'] + 1, 'as_of': stamp(as_of), 'generated_at': stamp(m.now()), 'phase': phase,
            'rows': rows, 'scanners': scanners, 'candidates': cands, 'candidate_note': note,
            'overview': {'indices': [self._index(x, n, phase) for x, n in INDICES.items()],
                         'advancers': sum(c > 0.05 for c in ch), 'decliners': sum(c < -0.05 for c in ch),
                         'unchanged': sum(abs(c) <= 0.05 for c in ch), 'median_rvol': float(np.median(rv)) if rv else None}})
        if phase != 'closed':
            await self._alert(qs, set(cands), as_of)
        self.stream.want(list(dict.fromkeys([*self.focus.values(), *cands, *sorted(self.watch),
                                             *(x for x, _ in ranked), *m.eligible])))
        self.scan_ms = (time.perf_counter() - began) * 1000
        self.publish({'type': 'scan', 'data': self.scan})
        await self.cache.set(f'scan:{self._cache_key}', self.scan, 12 * 3600)
        log.info('scan', extra={'phase': phase, 'as_of': stamp(as_of), 'tracked': len(m.tracked), 'setups': len(ranked),
                                'candidates': len(cands), 'ms': round(self.scan_ms)})

    def _index(self, sym: str, name: str, phase: str) -> dict[str, Any]:
        s, m = self.snaps.get(sym) or {}, self.market
        day, prev, trade = s.get('dailyBar'), s.get('prevDailyBar'), s.get('latestTrade')
        price = ref = None
        if day and m.session:
            today = parse_time(day['t']).date() >= m.session.date  # before the open, dailyBar is still yesterday's
            ref = (prev or {}).get('c') if today else day['c']
            price = day['c'] if phase == 'closed' or not trade else trade['p']
        return {'symbol': sym, 'name': name, 'price': price, 'change_pct': (price / ref - 1) * 100 if price and ref else None}

    async def _alert(self, qs: dict[str, tuple[Quick, float]], cands: set[str], as_of: datetime) -> None:
        m, scope = self.market, self.alerts.config.scope
        assert m.session
        for x, (q, _) in qs.items():
            f = self.found.get(x)
            side = high = low = spike = code = None
            breaks: set[str] = set()
            total = 0.0
            if f:
                c = f.ctx
                total = f.signals[0][1] if f.signals and f.signals[0][0].state != 'failed' else 0.0
                side = None if c.vwap is None else (1 if c.price > c.vwap else -1)
                if len(c.bars):
                    spike = c.expansion(len(c.bars) - 1) if c.age(len(c.bars) - 1) == 0 else None
                    if not c.premarket:
                        high, low = float(c.bars[:, H].max()), float(c.bars[:, L].min())
                        breaks = fresh_breaks(c, self.settings)
                code = next((s.code for s, _, _ in f.signals if s.strategy == 'vwap' and s.state == 'confirmed'), None)
            obs = Observation(x, q.price, q.rvol, total, side, high, low, spike, frozenset(breaks), code)
            in_scope = {'candidates': x in cands, 'watchlist': x in self.watch, 'all': bool(f)}[scope]
            for a in self.alerts.observe(str(m.session.date), m.now(), obs, in_scope):
                if self.cfg.feed.delayed:
                    a['message'] += f' (market data delayed {self.cfg.feed.delay_minutes} minutes)'
                a['id'] = await self.store.add_alert(a)
                self.publish({'type': 'alert', 'data': {**a, 'at': stamp(a['at'])}})
        await self.cache.set(f'alerts:{self._cache_key}', self.alerts.dump(), 24 * 3600)

    # --- presentation ---
    def row(self, f: Found, articles: list[dict[str, Any]] | None, as_of: datetime) -> dict[str, Any]:
        c, m = f.ctx, self.market
        a, d, fu = m.assets[c.symbol], c.daily, m.funda.get(c.symbol, {})
        cats = f.signals[0][2] if f.signals else score(c, 1 if c.change_pct >= 0 else -1, News(articles), as_of)
        total = sum(x.points for x in cats)
        _, _, top = News(articles).best(as_of if c.phase == 'closed' else m.now())
        snap = self.snaps.get(c.symbol) or {}
        t = snap.get('latestTrade') if c.phase != 'closed' else None
        return {
            'symbol': c.symbol, 'name': a.short_name, 'exchange': a.exchange, 'security_type': a.security_type,
            'in_universe': c.symbol in self._eligible,
            'exclusion_reasons': [] if c.symbol in self._eligible else m.reasons(c.symbol, self.settings),
            'price': c.price, 'price_time': stamp(parse_time(t['t'])) if t else stamp(as_of), 'change_pct': c.change_pct,
            'rvol': c.rvol, 'rvol_daily': c.rvol_daily, 'rvol_sample': c.baseline.n, 'volume': c.volume,
            'avg_volume': d.avg_volume, 'avg_dollar_volume': d.avg_dollar_volume, 'atr_pct': d.atr_pct,
            'market_cap': c.market_cap, 'float_usd': fu.get('float_usd'), 'float_as_of': fu.get('float_as_of'),
            'spread_pct': c.spread_pct, 'vwap': c.vwap,
            'vwap_dist_pct': (c.price / c.vwap - 1) * 100 if c.vwap else None, 'halted': c.halted,
            'signals': [self._signal(c, s, v) for s, v, _ in f.signals], 'score': total, 'priority': priority(total),
            'breakdown': [asdict(x) for x in cats],
            'catalyst': {'status': 'unavailable' if articles is None else 'found' if top else 'none',
                         'headline': top and top['headline'], 'url': top and top['url'], 'source': top and top['source'],
                         'published_at': top and stamp(top['at']), 'count': len(articles or [])},
            'spark': [round(float(x), 4) for x in c.bars[:, C]]}

    def _signal(self, c: Context, s: Signal, v: float) -> dict[str, Any]:
        assert self.market.session
        return {'strategy': s.strategy, 'code': s.code, 'label': s.label, 'direction': s.direction, 'state': s.state,
                'level': {'name': s.level.name, 'price': s.level.price} if s.level else None,
                'evidence': [asdict(e) for e in s.evidence], 'age_bars': c.age(s.bar), 'score': v,
                'at': stamp(slot_time(self.market.session.date, (int(c.slots[s.bar]) + 1) * 5))}

    def status(self) -> dict[str, Any]:
        m, cl, st, feed = self.market, self.client, self.stream, self.cfg.feed
        now = m.now()
        phase = m.calendar.phase(now)
        s = m.calendar.on(now.astimezone(ET).date()) or m.session
        bad = self.feed_problem or (None if cl.state in ('ok', 'degraded') else cl.last_error or 'Alpaca is not connected')
        return {
            'server_time': stamp(now), 'phase': phase, 'phase_label': PHASES[phase],
            'session': {'date': str(s.date), 'open': stamp(s.open), 'close': stamp(s.close),
                        'early_close': s.early_close} if s else None,
            'next_open': stamp(m.calendar.next_open(now)),
            'feed': {'name': feed.name, 'label': feed.label, 'delay_minutes': feed.delay_minutes, 'consolidated': feed.consolidated,
                     'mode': 'unavailable' if bad else 'delayed' if feed.delayed else 'realtime', 'detail': bad or feed.detail},
            'source': {'kind': 'simulated' if self.cfg.simulated else 'alpaca', 'host': self.cfg.apca_data_url.split('//')[-1]},
            'rest': {'state': cl.state, 'last_ok': stamp(cl.last_ok), 'last_error': cl.last_error,
                     'rate_limit_remaining': cl.remaining},
            'stream': {'state': st.state, 'since': stamp(st.since), 'last_message_at': stamp(st.last_message),
                       'symbols': st.symbols, 'detail': st.detail},
            'universe': {'state': m.state, 'progress': m.progress, 'total_assets': len(m.assets), 'common_stocks': len(m.common),
                         'eligible': len(m.eligible), 'refreshed_at': stamp(m.refreshed), 'funnel': m.funnel},
            'fundamentals': {'state': 'ok' if m.funda else 'unavailable', 'detail': m.funda_note},
            'storage': {'database': self.store.kind, 'redis': self.cache.ok},
            'last_scan_at': self.scan['generated_at'], 'last_scan_ms': self.scan_ms, 'last_error': self.last_error}

    # --- streaming and browsers ---
    def publish(self, msg: dict[str, Any]) -> None:
        for q in list(self.clients):
            if q.full():
                q.get_nowait()  # a slow browser loses old updates, not the connection
            q.put_nowait(msg)

    def on_stream(self, msg: dict[str, Any]) -> None:
        kind, x = msg['T'], msg.get('S', '')
        d = self.market.daily.get(x)
        if kind == 't' and not NO_LAST & set(msg.get('c') or []):
            out = self.live.setdefault(x, {})
            out |= {'price': msg['p'], 'price_time': stamp(parse_time(msg['t']))}
            if d:
                out['change_pct'] = (msg['p'] / d.prev_close - 1) * 100
            self.snaps.setdefault(x, {})['latestTrade'] = msg
        elif kind == 'q' and self.cfg.feed.consolidated and 0 < msg['bp'] < msg['ap']:
            self.live.setdefault(x, {})['spread_pct'] = (msg['ap'] - msg['bp']) / ((msg['ap'] + msg['bp']) / 2) * 100
            self.snaps.setdefault(x, {})['latestQuote'] = msg
        elif kind == 's':
            if msg['sc'] in HALT | RESUME:
                self.halted[x] = msg['sc'] in HALT
        elif kind in ('b', 'u') and self.market.put_minute(x, msg) and x in self.focus.values():
            self.publish({'type': 'bar', 'symbol': x, 'data': {
                'time': int(parse_time(msg['t']).timestamp()), 'open': msg['o'], 'high': msg['h'], 'low': msg['l'],
                'close': msg['c'], 'volume': msg['v']}})

    async def _broadcast_live(self) -> None:
        n = 0
        while True:
            await asyncio.sleep(1)
            if self.live:
                data, self.live = self.live, {}
                self.publish({'type': 'quotes', 'data': data})
            n += 1
            if n % 5 == 0 or self.market.progress:
                self.publish({'type': 'status', 'data': self.status()})

    async def open_symbol(self, x: str) -> None:
        """Make sure a symbol someone is looking at has data, eligible or not."""
        self.opened[x] = None
        self.opened.move_to_end(x)
        while len(self.opened) > 30:
            self.opened.popitem(last=False)
        if x not in self.found and self.market.state == 'ready':
            await self.market.track([x], self.settings)


def fresh_breaks(c: Context, s: Settings) -> set[str]:
    """Named levels broken with confirmation in the last two bars."""
    out = set()
    for kind, d in (('pdh', 1), ('pmh', 1), ('orh', 1), ('orl', -1)):
        if lvl := c.level(kind):
            start = int((c.slots < (window('regular', 0)[0] + s.opening_range_minutes // 5)).sum()) if kind[:2] == 'or' else 0
            t = breakout.track(c, lvl.price, d, start, s).confirmed
            if t is not None and c.age(t) <= 2:
                out.add(kind)
    return out
