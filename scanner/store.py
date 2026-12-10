"""Persistence. PostgreSQL in deployment; SQLite works for a single-machine setup with nothing to install."""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from .bars import Grid, pack, unpack

meta = sa.MetaData()
TS = sa.DateTime(timezone=True)
PK = sa.BigInteger().with_variant(sa.Integer, 'sqlite')  # SQLite only autoincrements INTEGER keys

kv = sa.Table('kv', meta, sa.Column('key', sa.String(64), primary_key=True), sa.Column('value', sa.JSON, nullable=False),
              sa.Column('updated_at', TS, nullable=False))
daily_history = sa.Table('daily_history', meta, sa.Column('symbol', sa.String(16), primary_key=True),
                         sa.Column('through', sa.Date, nullable=False), sa.Column('bars', sa.LargeBinary, nullable=False))
# One compressed 5-minute grid per symbol, session and feed. An empty grid records "checked, no trades".
session_bars = sa.Table('session_bars', meta, sa.Column('feed', sa.String(12), primary_key=True),
                        sa.Column('day', sa.Date, primary_key=True), sa.Column('symbol', sa.String(16), primary_key=True),
                        sa.Column('bars', sa.LargeBinary, nullable=False))
watchlists = sa.Table('watchlists', meta, sa.Column('id', PK, primary_key=True, autoincrement=True),
                      sa.Column('name', sa.String(60), nullable=False, unique=True),
                      sa.Column('is_favorites', sa.Boolean, nullable=False, default=False))
watchlist_symbols = sa.Table('watchlist_symbols', meta,
                             sa.Column('watchlist_id', PK, sa.ForeignKey('watchlists.id', ondelete='CASCADE'), primary_key=True),
                             sa.Column('symbol', sa.String(16), primary_key=True), sa.Column('added_at', TS, nullable=False))
alerts = sa.Table('alerts', meta, sa.Column('id', PK, primary_key=True, autoincrement=True),
                  sa.Column('at', TS, nullable=False, index=True), sa.Column('symbol', sa.String(16), nullable=False),
                  sa.Column('rule', sa.String(32), nullable=False), sa.Column('title', sa.String(120), nullable=False),
                  sa.Column('message', sa.Text, nullable=False), sa.Column('direction', sa.String(8), nullable=False),
                  sa.Column('price', sa.Float))
backtests = sa.Table('backtests', meta, sa.Column('id', PK, primary_key=True, autoincrement=True),
                     sa.Column('created_at', TS, nullable=False), sa.Column('status', sa.String(8), nullable=False),
                     sa.Column('progress', sa.Text), sa.Column('params', sa.JSON, nullable=False), sa.Column('error', sa.Text),
                     sa.Column('simulated', sa.Boolean, nullable=False), sa.Column('result', sa.JSON))


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    pass


def utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)  # SQLite drops the zone


class Store:
    def __init__(self, url: str):
        if url.startswith('postgresql://'):
            url = url.replace('postgresql://', 'postgresql+asyncpg://', 1)
        self.url = sa.make_url(url)
        self.lite = self.url.get_backend_name() == 'sqlite'
        if self.lite and self.url.database and self.url.database != ':memory:':
            Path(self.url.database).parent.mkdir(parents=True, exist_ok=True)
        self.engine: AsyncEngine = create_async_engine(self.url, pool_pre_ping=not self.lite)
        if self.lite:
            @sa.event.listens_for(self.engine.sync_engine, 'connect')
            def _pragmas(conn: Any, _: Any) -> None:
                for p in ('foreign_keys=ON', 'journal_mode=WAL', 'synchronous=NORMAL', 'busy_timeout=10000'):
                    conn.execute(f'PRAGMA {p}')

    @property
    def kind(self) -> str:
        return 'sqlite' if self.lite else 'postgresql'

    async def open(self, source: str = 'alpaca') -> None:
        async with self.engine.begin() as c:
            await c.run_sync(meta.create_all)
        # Never mix simulated and real prices in one database.
        if (was := await self.get_doc('data_source')) not in (None, source):
            raise RuntimeError(f'This database holds data from "{was}", not "{source}". Point DATABASE_URL at another database.')
        await self.set_doc('data_source', source)
        async with self.engine.begin() as c:
            if not (await c.execute(sa.select(watchlists.c.id).where(watchlists.c.is_favorites))).first():
                await c.execute(watchlists.insert().values(name='Favorites', is_favorites=True))
            # A run cannot outlive the process that was computing it.
            await c.execute(backtests.update().where(backtests.c.status.in_(['queued', 'running']))
                            .values(status='error', error='Interrupted by a restart'))

    async def close(self) -> None:
        await self.engine.dispose()

    async def ping(self) -> None:
        async with self.engine.connect() as c:
            await c.execute(sa.text('SELECT 1'))

    async def _upsert(self, table: sa.Table, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        ins: Any = (sqlite if self.lite else postgresql).insert(table)
        keys = [c.name for c in table.primary_key]
        stmt = ins.on_conflict_do_update(index_elements=keys, set_={c.name: ins.excluded[c.name] for c in table.columns
                                                                    if c.name not in keys})
        async with self.engine.begin() as c:
            for i in range(0, len(rows), 1000):
                await c.execute(stmt, rows[i:i + 1000])

    # --- key/value documents (settings, alert config, reference data) ---
    async def get_doc(self, key: str, max_age_hours: float | None = None) -> Any:
        async with self.engine.connect() as c:
            r = (await c.execute(sa.select(kv).where(kv.c.key == key))).mappings().first()
        if not r:
            return None
        age = (datetime.now(timezone.utc) - utc(r['updated_at'])).total_seconds() / 3600
        return None if max_age_hours is not None and age > max_age_hours else r['value']

    async def set_doc(self, key: str, value: Any) -> None:
        await self._upsert(kv, [{'key': key, 'value': value, 'updated_at': datetime.now(timezone.utc)}])

    # --- bars ---
    async def daily(self, symbols: list[str]) -> dict[str, tuple[date, np.ndarray]]:
        out = {}
        async with self.engine.connect() as c:
            for i in range(0, len(symbols), 1000):
                for r in await c.execute(sa.select(daily_history).where(daily_history.c.symbol.in_(symbols[i:i + 1000]))):
                    out[r.symbol] = (r.through, np.frombuffer(r.bars).reshape(-1, 6))
        return out

    async def save_daily(self, data: dict[str, np.ndarray], through: date) -> None:
        await self._upsert(daily_history, [{'symbol': s, 'through': through, 'bars': a.tobytes()} for s, a in data.items()])

    async def have_sessions(self, feed: str, days: list[date]) -> set[tuple[str, date]]:
        t = session_bars.c
        async with self.engine.connect() as c:
            return {(r.symbol, r.day) for r in await c.execute(sa.select(t.symbol, t.day).where(t.feed == feed, t.day.in_(days)))}

    async def sessions(self, feed: str, days: list[date], symbols: Iterable[str]) -> dict[str, dict[date, Grid]]:
        t, out = session_bars.c, {}  # type: ignore[var-annotated]
        syms = list(symbols)
        async with self.engine.connect() as c:
            for i in range(0, len(syms), 500):
                q = sa.select(t.symbol, t.day, t.bars).where(t.feed == feed, t.day.in_(days), t.symbol.in_(syms[i:i + 500]))
                for r in await c.execute(q):
                    out.setdefault(r.symbol, {})[r.day] = unpack(r.bars)
        return out

    async def save_sessions(self, feed: str, grids: dict[tuple[str, date], Grid]) -> None:
        await self._upsert(session_bars, [{'feed': feed, 'day': d, 'symbol': s, 'bars': pack(g)} for (s, d), g in grids.items()])

    async def forget(self, symbols: Iterable[str]) -> None:
        """Drop cached history whose split adjustment is out of date."""
        syms = list(symbols)
        async with self.engine.begin() as c:
            for t in (session_bars, daily_history):
                await c.execute(t.delete().where(t.c.symbol.in_(syms)))

    async def prune(self, before: date, alerts_before: datetime) -> None:
        async with self.engine.begin() as c:
            await c.execute(session_bars.delete().where(session_bars.c.day < before))
            await c.execute(alerts.delete().where(alerts.c.at < alerts_before))

    # --- watchlists ---
    async def watchlists(self) -> list[dict[str, Any]]:
        w, x = watchlists.c, watchlist_symbols.c
        async with self.engine.connect() as c:
            lists = (await c.execute(sa.select(watchlists).order_by(w.is_favorites.desc(), w.name))).mappings().all()
            syms = (await c.execute(sa.select(x.watchlist_id, x.symbol).order_by(x.added_at))).all()
        return [{**r, 'symbols': [s.symbol for s in syms if s.watchlist_id == r['id']]} for r in lists]

    async def watchlist(self, id: int) -> dict[str, Any]:
        for w in await self.watchlists():
            if w['id'] == id:
                return w
        raise NotFound('No such watchlist')

    async def create_watchlist(self, name: str) -> dict[str, Any]:
        try:
            async with self.engine.begin() as c:
                r = await c.execute(watchlists.insert().values(name=name, is_favorites=False).returning(watchlists.c.id))
                new = r.scalar_one()
        except sa.exc.IntegrityError as e:
            raise Conflict('A watchlist with that name already exists') from e
        return await self.watchlist(new)

    async def _editable(self, id: int) -> None:
        if (await self.watchlist(id))['is_favorites']:
            raise Conflict('Favorites cannot be renamed or deleted')

    async def rename_watchlist(self, id: int, name: str) -> dict[str, Any]:
        await self._editable(id)
        try:
            async with self.engine.begin() as c:
                await c.execute(watchlists.update().where(watchlists.c.id == id).values(name=name))
        except sa.exc.IntegrityError as e:
            raise Conflict('A watchlist with that name already exists') from e
        return await self.watchlist(id)

    async def delete_watchlist(self, id: int) -> None:
        await self._editable(id)
        async with self.engine.begin() as c:
            await c.execute(watchlists.delete().where(watchlists.c.id == id))

    async def add_symbol(self, id: int, symbol: str) -> dict[str, Any]:
        if symbol not in (await self.watchlist(id))['symbols']:
            await self._upsert(watchlist_symbols, [{'watchlist_id': id, 'symbol': symbol, 'added_at': datetime.now(timezone.utc)}])
        return await self.watchlist(id)

    async def remove_symbol(self, id: int, symbol: str) -> dict[str, Any]:
        t = watchlist_symbols
        async with self.engine.begin() as c:
            await c.execute(t.delete().where(t.c.watchlist_id == id, t.c.symbol == symbol))
        return await self.watchlist(id)

    # --- alerts ---
    async def add_alert(self, a: dict[str, Any]) -> int:
        async with self.engine.begin() as c:
            return (await c.execute(alerts.insert().values(**a).returning(alerts.c.id))).scalar_one()

    async def recent_alerts(self, limit: int) -> list[dict[str, Any]]:
        async with self.engine.connect() as c:
            rows = (await c.execute(sa.select(alerts).order_by(alerts.c.id.desc()).limit(limit))).mappings().all()
        return [{**r, 'at': utc(r['at'])} for r in rows]

    # --- backtests ---
    async def create_backtest(self, params: dict[str, Any], simulated: bool) -> int:
        async with self.engine.begin() as c:
            return (await c.execute(backtests.insert().values(
                created_at=datetime.now(timezone.utc), status='queued', params=params, simulated=simulated,
            ).returning(backtests.c.id))).scalar_one()

    async def update_backtest(self, id: int, **kw: Any) -> None:
        async with self.engine.begin() as c:
            await c.execute(backtests.update().where(backtests.c.id == id).values(**kw))

    async def backtests(self, id: int | None = None) -> list[dict[str, Any]]:
        cols = [c for c in backtests.c if id is not None or c.name != 'result']
        q = sa.select(*cols).order_by(backtests.c.id.desc()).limit(50)
        async with self.engine.connect() as c:
            rows = (await c.execute(q if id is None else q.where(backtests.c.id == id))).mappings().all()
        return [{'result': None, **r, 'created_at': utc(r['created_at'])} for r in rows]
