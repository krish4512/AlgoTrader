"""Market state: the universe, cached history and today's bars, each updated incrementally.

Request budget per scan on a ~1,500-symbol universe: about 8 for new minute bars, 4 for snapshots and 1-2 for news.
History is downloaded once, stored, and topped up by one session a day.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
import numpy as np

from . import fundamentals
from .alpaca import AlpacaClient, AlpacaError, chunks
from .bars import C, Grid, daily_before, daily_rows, empty, fold, locate, put, traded
from .config import Config, Settings
from .context import window
from .rvol import Baseline
from .sessions import Calendar, Session
from .store import Store
from .universe import Asset, Daily, build_assets, daily_funnel, daily_reasons, parse_directory

log = logging.getLogger(__name__)
HISTORY_DAYS, EMA_SESSIONS = 100, 3
DAILY_DAYS = 380  # a year of sessions for the swing checks (12-month trend, 52-week high, S&P 500 200-day)
MARKET = 'SPY'
INDICES = {'SPY': 'S&P 500', 'QQQ': 'Nasdaq 100', 'IWM': 'Russell 2000', 'DIA': 'Dow 30'}


class Market:
    def __init__(self, cfg: Config, store: Store, client: AlpacaClient):
        self.cfg, self.store, self.client = cfg, store, client
        self.offset = timedelta(0)  # Alpaca's clock minus ours
        self.calendar = Calendar([])
        self.session: Session | None = None
        self.assets: dict[str, Asset] = {}
        self.asset_funnel: list[dict[str, Any]] = []
        self.funnel: list[dict[str, Any]] = []
        self.common: list[str] = []
        self.eligible: list[str] = []
        self.extras: list[str] = []  # watchlisted or opened symbols outside the eligible list
        self.funda: dict[str, dict[str, Any]] = {}
        self.funda_note = ''
        self.daily: dict[str, Daily | None] = {}
        self.base: dict[str, Baseline] = {}
        self.prior: dict[str, np.ndarray] = {}
        self.today: dict[str, Grid] = {}  # 1-minute grids
        self.through: datetime | None = None  # minute bars are complete up to here
        self.splits: set[str] = set()
        self.state, self.progress = 'empty', None  # type: tuple[str, str | None]
        self.refreshed: datetime | None = None
        self._news: dict[str, tuple[datetime, list[dict[str, Any]]]] = {}
        self._lock = asyncio.Lock()

    # --- time ---
    def now(self) -> datetime:
        return datetime.now(timezone.utc) + self.offset

    async def ensure_calendar(self) -> None:
        if not self.calendar.sessions:
            await self.sync_clock()
        if self.calendar.expires_soon(self.now()):
            today = self.now().date()
            rows = await self.client.calendar(str(today - timedelta(days=500)), str(today + timedelta(days=60)))
            self.calendar = Calendar.from_alpaca(rows)

    async def sync_clock(self) -> None:
        clock = datetime.fromisoformat((await self.client.clock())['timestamp'])
        self.offset = clock - datetime.now(timezone.utc)
        if abs(self.offset) > timedelta(seconds=5):
            log.warning('server clock differs from Alpaca', extra={'seconds': self.offset.total_seconds()})

    # --- universe ---
    def cap(self, sym: str, price: float) -> float | None:
        shares = self.funda.get(sym, {}).get('shares')
        return shares * price if shares else None

    def reasons(self, sym: str, s: Settings) -> list[str]:
        a, d = self.assets[sym], self.daily.get(sym)
        split = ['Split takes effect today, so history is not comparable until tomorrow'] if sym in self.splits else []
        return a.reasons + split + (list(daily_reasons(d, a.security_type, self.cap(sym, d.prev_close) if d else None, s).values())
                                    if not a.reasons else [])

    async def prepare(self, session: Session, s: Settings, extras: Iterable[str]) -> None:
        """Rebuild everything that is fixed for the session."""
        self.state, self.progress = 'loading', 'Loading asset list'
        try:
            await self.sync_clock()  # once a session, in case this machine's clock has drifted
            raw = await self.client.assets()
            directory = await self._directory()
            self.assets, self.asset_funnel = await asyncio.to_thread(build_assets, raw, directory)
            self.common = sorted(x for x, a in self.assets.items() if not a.reasons)
            log.info('assets loaded', extra={'total': len(raw), 'common': len(self.common)})
            new = session != self.session
            self.session = session
            if new:
                self.today, self.through = {}, None
            self.extras = [x for x in dict.fromkeys(extras) if x in self.assets]
            await self._daily([*self.common, *self.extras, MARKET], session, everything=True)
            await self._fundamentals()
            try:
                self.splits = await self.client.split_symbols(str(session.date))
            except AlpacaError as e:
                self.splits = set()
                log.warning('corporate actions unavailable', extra={'error': str(e)})
            await self.select(s)
            self.refreshed, self.state, self.progress = self.now(), 'ready', None
            await self.store.prune(session.date - timedelta(days=400), self.now() - timedelta(days=90))
        except Exception:
            self.state = 'error'
            raise

    async def select(self, s: Settings) -> None:
        """Apply the daily filters and load intraday baselines. Cheap to repeat when settings change."""
        rs = {}
        for x in self.common:
            d = self.daily.get(x)
            rs[x] = daily_reasons(d, self.assets[x].security_type, self.cap(x, d.prev_close) if d else None, s)
        self.eligible = [x for x, r in rs.items() if not r and x not in self.splits]
        self.funnel = self.asset_funnel + daily_funnel(list(rs.values()), s)
        self.extras = [x for x in self.extras if x not in set(self.eligible)]
        await self._baselines(self.tracked, s)

    @property
    def tracked(self) -> list[str]:
        return self.eligible + self.extras

    async def track(self, symbols: Iterable[str], s: Settings) -> None:
        """Start following symbols outside the eligible list (watchlists, the analysis page)."""
        async with self._lock:
            known = set(self.tracked)
            new = [x for x in symbols if x in self.assets and x not in known]
            if new and self.session:
                await self._daily(new, self.session)
                await self._baselines(new, s)
                await self._minutes(new, self.session.pre_open, self.through or self.session.pre_open)
                self.extras += new

    async def _directory(self) -> dict[str, dict[str, Any]]:
        if cached := await self.store.get_doc('symbol_directory', 20):
            return cached
        try:
            async with httpx.AsyncClient(timeout=60, follow_redirects=True) as http:
                texts = []
                for f in ('nasdaqlisted.txt', 'otherlisted.txt'):
                    r = await http.get(f'{self.cfg.symbol_directory_url}/{f}')
                    r.raise_for_status()
                    texts.append(r.text)
            d = parse_directory(*texts)
            if len(d) < 10:
                raise ValueError('symbol directory is nearly empty')
            await self.store.set_doc('symbol_directory', d)
            return d
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
            if old := await self.store.get_doc('symbol_directory'):
                log.warning('symbol directory refresh failed, using the saved copy', extra={'error': str(e)})
                return old
            raise AlpacaError(f'Nasdaq Trader symbol directory unavailable, cannot tell stocks from ETFs: {e}') from e

    async def _fundamentals(self) -> None:
        if not self.cfg.sec_user_agent:
            self.funda, self.funda_note = {}, 'Set SEC_USER_AGENT to load shares outstanding and public float from SEC filings'
            return
        try:
            data = await self.store.get_doc('fundamentals', 24)
            if not data:
                self.progress = 'Loading SEC fundamentals'
                data = await fundamentals.fetch(self.cfg.sec_user_agent, self.assets, self.now().date())
                await self.store.set_doc('fundamentals', data)
            self.funda, self.funda_note = data, ''
        except (httpx.HTTPError, ValueError, KeyError) as e:
            self.funda = await self.store.get_doc('fundamentals') or {}
            self.funda_note = f'SEC data could not be refreshed ({type(e).__name__})'
            log.warning('fundamentals unavailable', extra={'error': str(e)})

    # --- history ---
    async def _daily(self, symbols: list[str], session: Session, everything: bool = False) -> None:
        self.progress = 'Loading daily history'
        target = self.calendar.before(session.date, 1)[0].date
        start, end = session.pre_open - timedelta(days=DAILY_DAYS), session.pre_open - timedelta(hours=5)
        # History saved under a shorter window is downloaded again, once, in full.
        deep = await self.store.get_doc('daily_window') == DAILY_DAYS
        cached = await self.store.daily(symbols) if deep else {}
        groups: dict[date | None, list[str]] = {}
        for x in symbols:
            if x not in cached or cached[x][0] != target:
                # A saved copy from a later session (clock or calendar change) is simply fetched again.
                known = cached[x][0] if x in cached and cached[x][0] < target and len(cached[x][1]) else None
                groups.setdefault(known, []).append(x)
        fresh: dict[str, np.ndarray] = {}
        for through, syms in groups.items():
            if through is None:
                fresh |= await self._fetch_daily(syms, start, end)
                continue
            overlap = datetime(through.year, through.month, through.day, tzinfo=timezone.utc) - timedelta(days=7)
            got = await self._fetch_daily(syms, overlap, end)
            stale = []
            for x in syms:
                old, new = cached[x][1], got[x]
                both = np.intersect1d(old[:, 0], new[:, 0])
                a, b = old[np.isin(old[:, 0], both), 4], new[np.isin(new[:, 0], both), 4]
                if len(new) and (not len(both) or np.abs(a / b - 1).max() > 0.005):
                    stale.append(x)  # prices were restated, i.e. a split: cached history is on the old basis
                else:
                    keep = old[old[:, 0] < new[0, 0]] if len(new) else old
                    fresh[x] = np.vstack([keep, new])
            if stale:
                log.info('restated history, downloading again', extra={'symbols': stale[:20], 'count': len(stale)})
                await self.store.forget(stale)
                fresh |= await self._fetch_daily(stale, start, end)
        cutoff = start.date().toordinal()
        fresh = {x: a[a[:, 0] >= cutoff] for x, a in fresh.items()}
        await self.store.save_daily(fresh, target)
        if everything and not deep:
            await self.store.set_doc('daily_window', DAILY_DAYS)


        def build() -> dict[str, Daily | None]:
            return {x: Daily.build(daily_before(fresh[x] if x in fresh else cached[x][1], session.date)) for x in symbols}
        self.daily |= await asyncio.to_thread(build)

    async def _fetch_daily(self, symbols: list[str], start: datetime, end: datetime) -> dict[str, np.ndarray]:
        raw: dict[str, list[dict[str, Any]]] = {x: [] for x in symbols}
        done = 0

        async def one(group: list[str]) -> None:
            nonlocal done
            async for page in self.client.bars(group, '1Day', start, end, 'sip'):
                for x, rows in page.items():
                    raw[x] += rows
            done += len(group)
            self.progress = f'Daily history {done:,}/{len(symbols):,}'
        await gather(one(g) for g in chunks(symbols, 200))
        return await asyncio.to_thread(lambda: {x: daily_rows(r) for x, r in raw.items()})

    async def load_sessions(self, symbols: list[str], days: list[Session], progress: str) -> None:
        """Make sure 5-minute grids for every symbol and day are in the store. Only gaps are downloaded."""
        feed, dates = self.cfg.feed.history, [d.date for d in days]
        have = await self.store.have_sessions(feed, dates)
        groups: dict[tuple[date, ...], list[str]] = {}
        for x in symbols:
            if gap := tuple(d for d in dates if (x, d) not in have):
                groups.setdefault(gap, []).append(x)
        total, done = sum(len(v) for v in groups.values()), 0
        by_date = {d.date: d for d in days}

        async def one(gap: tuple[date, ...], syms: list[str]) -> None:
            nonlocal done
            got: dict[tuple[str, date], Grid] = {}
            async for page in self.client.bars(syms, '5Min', by_date[gap[0]].pre_open, by_date[gap[-1]].post_close, feed):
                fold(page, got, 5)
            await self.store.save_sessions(feed, {(x, d): got.get((x, d), empty(5)) for x in syms for d in gap})
            done += len(syms)
            self.progress = f'{progress} {done:,}/{total:,}'
        await gather(one(gap, part) for gap, syms in groups.items() for part in chunks(syms, 50))

    async def _baselines(self, symbols: list[str], s: Settings) -> None:
        assert self.session
        recent = self.calendar.before(self.session.date, s.rvol_sessions + 10)
        full = [d for d in recent if not d.early_close][-s.rvol_sessions:]
        days = sorted({*full, *recent[-EMA_SESSIONS:]}, key=lambda d: d.date)
        await self.load_sessions(symbols, days, 'Intraday history')

        def summarise(group: list[str], got: dict[str, dict[date, Grid]]) -> None:
            for x in group:
                g = got.get(x, {})
                self.base[x] = Baseline.build([g[d.date] for d in full if d.date in g])
                self.prior[x] = np.concatenate([np.array([])] + [traded(g[d.date], *window('regular', d.close_min))[0][:, C]
                                                                 for d in recent[-EMA_SESSIONS:] if d.date in g])
        for group in chunks(symbols, 100):
            got = await self.store.sessions(self.cfg.feed.history, [d.date for d in days], group)
            await asyncio.to_thread(summarise, group, got)

    # --- today ---
    async def _minutes(self, symbols: list[str], start: datetime, end: datetime) -> None:
        """Fetch finished minute bars with start <= t < end."""
        assert self.session
        for x in symbols:
            self.today.setdefault(x, empty(1))
        if end <= start:
            return

        async def one(group: list[str]) -> None:
            async for page in self.client.bars(group, '1Min', start, end - timedelta(seconds=1), self.cfg.feed.history):
                for x, rows in page.items():
                    for b in rows:
                        self.put_minute(x, b)
        await gather(one(g) for g in chunks(symbols, 200))

    def put_minute(self, sym: str, b: dict[str, Any]) -> bool:
        d, minute = locate(b['t'])
        if self.session and d == self.session.date and (g := self.today.get(sym)) is not None:
            put(g, minute, 1, b)
            return True
        return False

    async def update(self, as_of: datetime) -> None:
        """Bring minute bars up to `as_of`, re-reading three minutes to pick up late corrections."""
        assert self.session
        async with self._lock:
            end = min(as_of, self.session.post_close).replace(second=0, microsecond=0)
            new = [x for x in self.tracked if x not in self.today]
            old = [x for x in self.tracked if x in self.today]
            if new:
                self.progress = f'Today\'s bars for {len(new):,} stocks'
                await self._minutes(new, self.session.pre_open, end)
            if old and self.through and end > self.through:
                await self._minutes(old, max(self.session.pre_open, self.through - timedelta(minutes=3)), end)
            self.through, self.progress = end, None

    async def news(self, symbols: list[str], max_age: timedelta = timedelta(minutes=5)) -> dict[str, list[dict[str, Any]] | None]:
        """Articles from the last 24 hours per symbol, or None per symbol when the service failed."""
        now = self.now()
        need = [x for x in symbols if x not in self._news or now - self._news[x][0] > max_age]
        if need:
            try:
                rows = await self.client.news(need, now - timedelta(hours=24))
                found: dict[str, dict[str, Any]] = {str(a['id']): {
                    'id': str(a['id']), 'headline': a['headline'], 'source': a.get('source') or '', 'url': a.get('url') or None,
                    'at': datetime.fromisoformat(a['created_at']), 'symbols': a.get('symbols') or []} for a in rows}
                newest = sorted(found.values(), key=lambda a: a['at'], reverse=True)
                for x in need:
                    self._news[x] = now, [a for a in newest if x in a['symbols']]
            except AlpacaError as e:
                log.warning('news unavailable', extra={'error': str(e)})
        usable = {x: v[1] for x, v in self._news.items() if now - v[0] < timedelta(minutes=30)}
        return {x: usable.get(x) for x in symbols}


async def gather(jobs: Iterable[Any], limit: int = 4) -> None:
    """Run coroutines a few at a time; the first failure cancels the rest."""
    sem = asyncio.Semaphore(limit)

    async def run(j: Any) -> None:
        async with sem:
            await j
    try:
        async with asyncio.TaskGroup() as tg:
            for j in jobs:
                tg.create_task(run(j))
    except BaseExceptionGroup as e:
        raise e.exceptions[0] from None  # callers handle AlpacaError, not groups of them
