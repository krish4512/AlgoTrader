"""HTTP and WebSocket API. Run with: uvicorn scanner.api:app --port 8010 (one worker: the engine lives in-process)."""
from __future__ import annotations

import asyncio
import json
import logging
import multiprocessing
import re
from collections.abc import AsyncIterator
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from . import backtest, logs, swing, views
from .alerts import AlertConfig
from .alpaca import AlpacaClient, AlpacaError
from .bars import plain
from .config import Config, Settings
from .engine import Engine, stamp
from .market import MARKET
from .risk import DAILY_LOSS_RANGE, RISK_RANGE, PositionRequest, PositionResult, position_size
from .store import Conflict, NotFound

log = logging.getLogger(__name__)
SYMBOL = re.compile(r'[A-Z][A-Z0-9.]{0,9}')


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r'\S')


def engine(request: Request) -> Engine:
    return request.app.state.engine


def symbol(symbol: str, request: Request) -> str:
    """A known ticker. Until the asset list has loaded nothing can be verified, so nothing is accepted."""
    s, assets = symbol.upper(), engine(request).market.assets
    if not SYMBOL.fullmatch(s):
        raise HTTPException(400, 'Not a valid ticker symbol')
    if not assets:
        raise HTTPException(503, 'The symbol list has not loaded yet')
    if s not in assets:
        raise HTTPException(404, f'Unknown symbol {s}')
    return s


E = Annotated[Engine, Depends(engine)]
Sym = Annotated[str, Depends(symbol)]


def create_app(cfg: Config | None = None, client: AlpacaClient | None = None) -> FastAPI:
    cfg = cfg or Config()
    logs.setup(cfg.log_level, [cfg.apca_api_key_id.get_secret_value(), cfg.apca_api_secret_key.get_secret_value(),
                               cfg.finnhub_api_key.get_secret_value()])

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = e = Engine(cfg, client)
        app.state.backtest = None
        log.info('starting', extra={'feed': cfg.feed.name, 'configured': cfg.configured, 'simulated': cfg.simulated,
                                    'database': e.store.kind})
        await e.start()
        yield
        if app.state.backtest:
            app.state.backtest.cancel()
        await e.stop()

    app = FastAPI(title='AlgoTrader stock scanner', description='Discovery and analysis only. This API cannot place orders.',
                  lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=cfg.origins, allow_methods=['*'], allow_headers=['content-type'])

    @app.middleware('http')
    async def same_site(request: Request, call_next: Any) -> Response:
        # Browsers send Origin on every cross-site write, so another website cannot change settings through this one.
        origin = request.headers.get('origin')
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and origin and origin not in cfg.origins:
            return JSONResponse({'detail': 'Origin not allowed. Add it to WEB_ORIGINS.'}, 403)
        return await call_next(request)

    def problem(status: int) -> Any:
        async def handler(_: Request, e: Exception) -> JSONResponse:
            return JSONResponse({'detail': str(e)}, status)
        return handler
    app.add_exception_handler(NotFound, problem(404))
    app.add_exception_handler(LookupError, problem(404))
    app.add_exception_handler(Conflict, problem(409))
    app.add_exception_handler(AlpacaError, problem(502))

    # --- health and status ---
    @app.get('/api/health')
    async def health() -> dict[str, str]:
        return {'status': 'ok'}

    @app.get('/api/health/ready')
    async def ready(e: E, response: Response) -> dict[str, Any]:
        try:
            await e.store.ping()
            db = 'ok'
        except (SQLAlchemyError, OSError) as x:
            db = type(x).__name__
        parts = {'database': db, 'redis': 'off' if not e.cache.redis else 'ok' if await e.cache.ping() else 'down',
                 'alpaca': e.client.state, 'universe': e.market.state, 'stream': e.stream.state}
        ok = db == 'ok' and e.client.state in ('ok', 'degraded') and e.market.state == 'ready'
        response.status_code = 200 if ok else 503
        return {'status': 'ok' if ok else 'not ready', **parts, 'last_error': e.last_error}

    @app.get('/api/status')
    async def status(e: E) -> dict[str, Any]:
        return e.status()

    @app.get('/api/scan')
    async def scan(e: E) -> dict[str, Any]:
        return e.scan

    # --- symbols ---
    @app.get('/api/search')
    async def search(e: E, q: Annotated[str, Query(min_length=1, max_length=40)]) -> list[dict[str, Any]]:
        up, low, ok = q.strip().upper(), q.strip().lower(), set(e.market.eligible)
        hits = [(a.symbol != up, not a.symbol.startswith(up), a.symbol not in ok, len(a.symbol), a.symbol, a)
                for a in e.market.assets.values() if a.symbol.startswith(up) or (len(low) > 2 and low in a.name.lower())]
        return [{'symbol': a.symbol, 'name': a.short_name, 'exchange': a.exchange, 'eligible': a.symbol in ok}
                for *_, a in sorted(hits, key=lambda h: h[:5])[:20]]

    @app.get('/api/stocks/{symbol}')
    async def stock(e: E, sym: Sym) -> dict[str, Any]:
        return await views.detail(e, sym)

    @app.get('/api/calendar')
    async def calendar(e: E) -> dict[str, Any]:
        doc = await e.news.calendar(e.market.now(), lambda: e.store.get_doc('econ_calendar'),
                                    lambda d: e.store.set_doc('econ_calendar', d))
        return {**doc, 'fetched_at': stamp(doc['fetched_at']), 'events': [{**x, 'at': stamp(x['at'])} for x in doc['events']]}

    @app.get('/api/swing')
    async def swing_scan(e: E) -> dict[str, Any]:
        m = e.market
        daily = {x: d.rows for x in m.eligible if (d := m.daily.get(x))}
        # ponytail: recomputed per request (~1.5k symbols of numpy, tens of ms); cache by session date if it grows
        spy = m.daily.get(MARKET)
        market = spy.rows if spy else None
        found = await asyncio.to_thread(swing.scan, daily, {x: m.assets[x].short_name for x in daily}, market)
        trend = swing.market_trend(market)
        return plain({'candidates': found, 'scanned': len(daily), 'market': {'ok': trend[0], 'detail': trend[1]},
                      'as_of': max((r['as_of'] for r in found), default=None)})

    @app.get('/api/news')
    async def market_news(e: E) -> dict[str, Any]:
        doc = await e.news.market(e.market.now())
        return {**doc, 'articles': [{**a, 'published_at': stamp(a['published_at'])} for a in doc['articles']]}

    @app.get('/api/stocks/{symbol}/chart')
    async def chart(e: E, sym: Sym, tf: Literal['1', '5', '15'] = '5') -> dict[str, Any]:
        return await views.chart(e, sym, int(tf))

    # --- watchlists ---
    @app.get('/api/watchlists')
    async def lists(e: E) -> list[dict[str, Any]]:
        return await e.store.watchlists()

    @app.post('/api/watchlists', status_code=201)
    async def add_list(e: E, body: Name) -> dict[str, Any]:
        return await e.store.create_watchlist(body.name.strip())

    @app.patch('/api/watchlists/{id}')
    async def rename_list(e: E, id: int, body: Name) -> dict[str, Any]:
        return await e.store.rename_watchlist(id, body.name.strip())

    @app.delete('/api/watchlists/{id}', status_code=204)
    async def delete_list(e: E, id: int) -> None:
        await e.store.delete_watchlist(id)
        await e.refresh_watch()

    @app.put('/api/watchlists/{id}/symbols/{symbol}')
    async def add_symbol(e: E, id: int, sym: Sym) -> dict[str, Any]:
        out = await e.store.add_symbol(id, sym)
        await e.refresh_watch()
        return out

    @app.delete('/api/watchlists/{id}/symbols/{symbol}')
    async def remove_symbol(e: E, id: int, symbol: str) -> dict[str, Any]:
        out = await e.store.remove_symbol(id, symbol.upper())  # must work even for a ticker that no longer exists
        await e.refresh_watch()
        return out

    # --- alerts ---
    @app.get('/api/alerts')
    async def alerts(e: E, limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[dict[str, Any]]:
        return [{**a, 'at': stamp(a['at'])} for a in await e.store.recent_alerts(limit)]

    @app.get('/api/alerts/config')
    async def alert_config(e: E) -> AlertConfig:
        return e.alerts.config

    @app.put('/api/alerts/config')
    async def set_alert_config(e: E, body: AlertConfig) -> AlertConfig:
        e.alerts.config = body.merged()
        await e.store.set_doc('alerts', e.alerts.config.model_dump())
        return e.alerts.config

    # --- settings and risk ---
    @app.get('/api/settings')
    async def get_settings(e: E) -> list[dict[str, Any]]:
        return e.settings.fields()

    @app.put('/api/settings')
    async def put_settings(e: E, body: Annotated[dict[str, float | bool], Body()]) -> list[dict[str, Any]]:
        try:
            new = Settings(**{**e.settings.model_dump(), **body})
            if new.min_price >= new.max_price:
                raise ValueError('Minimum price must be below maximum price')
            if new.rvol_min_sample > new.rvol_sessions:
                raise ValueError('The minimum RVOL sample cannot exceed the baseline length')
        except ValidationError as x:
            err = x.errors()[0]
            raise HTTPException(422, f'{err["loc"][0] if err["loc"] else "settings"}: {err["msg"]}') from x
        except ValueError as x:
            raise HTTPException(422, str(x)) from x
        await e.apply_settings(new)
        return new.fields()

    @app.get('/api/risk/defaults')
    async def risk_defaults(e: E) -> dict[str, Any]:
        return {'risk_pct': RISK_RANGE[0], 'risk_pct_range': RISK_RANGE, 'daily_loss_pct_range': DAILY_LOSS_RANGE,
                'min_rr': e.settings.min_rr}

    @app.post('/api/risk/position-size')
    async def size(e: E, body: PositionRequest) -> PositionResult:
        try:
            return position_size(body, e.settings.min_rr)
        except ValueError as x:
            raise HTTPException(422, str(x)) from x

    # --- backtests ---
    def run_view(r: dict[str, Any]) -> dict[str, Any]:
        return {**r, 'created_at': stamp(r['created_at'])}

    @app.get('/api/backtests')
    async def runs(e: E) -> list[dict[str, Any]]:
        return [run_view(r) for r in await e.store.backtests()]

    @app.get('/api/backtests/{id}')
    async def one_run(e: E, id: int) -> dict[str, Any]:
        rows = await e.store.backtests(id)
        if not rows:
            raise NotFound('No such backtest')
        return run_view(rows[0])

    @app.post('/api/backtests', status_code=202)
    async def start_run(e: E, body: backtest.BacktestParams) -> dict[str, Any]:
        if app.state.backtest and not app.state.backtest.done():
            raise Conflict('A backtest is already running')
        if not cfg.configured:
            raise HTTPException(503, 'Alpaca credentials are not set')
        id = await e.store.create_backtest(body.model_dump(), cfg.simulated)

        async def job() -> None:
            async def progress(text: str) -> None:
                await e.store.update_backtest(id, status='running', progress=text)
            loop = asyncio.get_running_loop()
            try:
                # A separate process, so the analysis does not slow the live scanner or the API.
                with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context('spawn')) as pool:
                    result = await backtest.run(e.market, body, e.settings, progress,
                                                lambda fn, *a: loop.run_in_executor(pool, fn, *a))
                await e.store.update_backtest(id, status='done', progress=None, result=result)
            except Exception as x:
                log.exception('backtest failed')
                await e.store.update_backtest(id, status='error', error=f'{type(x).__name__}: {x}')
            finally:
                e.market.progress = None
        app.state.backtest = asyncio.create_task(job())
        return run_view((await e.store.backtests(id))[0])

    # --- live updates ---
    @app.websocket('/ws')
    async def ws(sock: WebSocket) -> None:
        # CORS does not cover WebSockets, so check the origin here.
        origin = sock.headers.get('origin')
        if origin and origin not in cfg.origins:
            await sock.close(1008)
            return
        e: Engine = sock.app.state.engine
        await sock.accept()
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(200)
        q.put_nowait({'type': 'status', 'data': e.status()})
        q.put_nowait({'type': 'scan', 'data': e.scan})
        e.clients.add(q)

        async def send() -> None:
            while True:
                await sock.send_text(json.dumps(await q.get(), allow_nan=False))

        async def receive() -> None:
            while True:
                try:
                    msg = json.loads(await sock.receive_text())
                    action, sym = msg.get('action'), msg.get('symbol')
                except (ValueError, AttributeError):
                    continue
                if action == 'focus':
                    if isinstance(sym, str) and sym.upper() in e.market.assets:
                        e.focus[id(sock)] = sym.upper()
                    else:
                        e.focus.pop(id(sock), None)
                    # Put the open symbol first in line for streaming without waiting for the next scan.
                    e.stream.want(list(dict.fromkeys([*e.focus.values(), *e.stream.wanted])))
        tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if (x := t.exception()) and not isinstance(x, WebSocketDisconnect | RuntimeError):
                    log.error('websocket failed', exc_info=x)
        finally:
            for t in tasks:
                t.cancel()
            e.clients.discard(q)
            e.focus.pop(id(sock), None)
    return app


def __getattr__(name: str) -> Any:
    """Build the app only when a server asks for `scanner.api:app`, so importing this module has no side effects."""
    if name == 'app':
        globals()['app'] = create_app()
        return globals()['app']
    raise AttributeError(name)
