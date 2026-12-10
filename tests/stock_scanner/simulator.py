"""A local stand-in for Alpaca, for tests and for trying the UI without credentials.

    python tests/stock_scanner/simulator.py --at 10:45          (see docs/SCANNER.md)

Prices are a seeded random walk with no drift, so no strategy can have an edge here; a backtest that finds one is broken.
It enforces the rules the real API does: credentials, the Basic plan's feed limits, paging, and the stream symbol cap.
The scanner shows a SIMULATED DATA banner whenever it is pointed at anything other than alpaca.markets.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import zlib
from datetime import date, datetime, time, timedelta, timezone
from functools import cache
from zoneinfo import ZoneInfo

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, PlainTextResponse

ET = ZoneInfo('America/New_York')
KEY, SECRET = 'SIMKEY', 'SIMSECRET'
ETFS = {'SPY': 'SPDR S&P 500 ETF', 'QQQ': 'Invesco QQQ', 'IWM': 'iShares Russell 2000', 'DIA': 'SPDR Dow Jones'}


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


class World:
    def __init__(self, now: datetime, stocks: int = 60, plan: str = 'basic', stream_limit: int = 30, days: int = 130):
        self.start, self.real = now, datetime.now(timezone.utc)
        self.frozen = False
        self.plan, self.stream_limit = plan, stream_limit
        self.requests: list[tuple[str, str]] = []
        self.timeframes: list[str] = []  # one per bars request
        self.fail: list[int] = []  # status codes to answer the next requests with
        self.news_down = False
        self.stocks = [f'S{chr(65 + i // 676 % 26)}{chr(65 + i // 26 % 26)}{chr(65 + i % 26)}' for i in range(stocks)]
        self.symbols = self.stocks + list(ETFS)
        last = now.astimezone(ET).date()
        self.days = [d for i in range(-days, 12) if (d := last + timedelta(days=i)).weekday() < 5 and d != date(2026, 11, 26)]

    def now(self) -> datetime:
        return self.start if self.frozen else self.start + (datetime.now(timezone.utc) - self.real)

    def close_minute(self, d: date) -> int:
        return 13 * 60 if d == date(2026, 11, 27) else 16 * 60

    def traits(self, sym: str) -> dict[str, float]:
        r = np.random.default_rng(zlib.crc32(sym.encode()))
        if sym in ETFS:
            return {'price': 400, 'vol': 0.008, 'shares': 60e6, 'spread': 0.0001}
        return {'price': float(np.exp(r.uniform(np.log(8), np.log(300)))), 'vol': float(r.uniform(0.015, 0.05)),
                'shares': float(np.exp(r.uniform(np.log(1.2e6), np.log(4e7)))), 'spread': float(r.uniform(0.0001, 0.0011))}

    @cache  # noqa: B019 - one World per process or test
    def opening(self, sym: str, i: int) -> float:
        """Last price before day i."""
        return self.traits(sym)['price'] if i == 0 else float(self.minutes(sym, i - 1)[-1, 4])

    @cache  # noqa: B019
    def minutes(self, sym: str, i: int) -> np.ndarray:
        """Day i as rows of (minute of day, o, h, l, c, volume, vwap)."""
        t, d = self.traits(sym), self.days[i]
        for k in range(i):  # fill in order so recursion stays shallow
            self.opening(sym, k)
        r = np.random.default_rng([zlib.crc32(sym.encode()), d.toordinal()])
        close = self.close_minute(d)
        hot = r.random() < 0.15 and sym not in ETFS
        act, wild = (r.uniform(2, 7), r.uniform(1.3, 2.2)) if hot else (r.uniform(0.6, 1.3), 1.0)
        m = np.arange(240, 1200 if close == 960 else 1020)
        reg = (m >= 570) & (m < close)
        x = (m - 570) / (close - 570)
        shape = np.where(reg, 1 + 4 * np.exp(-x * 12) + 1.5 * np.exp(-(1 - x) * 12), 0.02)
        shape = np.where((m >= 480) & (m < 570), 0.15, shape)
        shape = shape / shape[reg].sum()
        burst = np.repeat(r.lognormal(0, 0.45, len(m) // 5 + 1), 5)[:len(m)]
        vol = np.floor(t['shares'] * act * shape * burst * r.lognormal(0, 0.3, len(m)))
        sig = t['vol'] * wild * np.sqrt(shape / shape.sum())
        ret = r.normal(0, 1, len(m)) * sig
        ret[0] += r.normal(0, t['vol'] * (1.2 if hot else 0.3))
        ret -= sig ** 2 / 2
        c = self.opening(sym, i) * np.exp(np.cumsum(ret))
        o = np.concatenate([[c[0]], c[:-1]])
        w = np.abs(r.normal(0, 0.5, (2, len(m)))) * sig * c
        h, l = np.maximum(o, c) + w[0], np.maximum(np.minimum(o, c) - w[1], 0.01)
        out = np.column_stack([m, o, h, l, c, vol, (h + l + c) / 3]).round(4)
        return out[vol >= 1]

    def index(self, d: date) -> int | None:
        return self.days.index(d) if d in self.days else None

    def bars(self, sym: str, tf: str, start: datetime, end: datetime) -> list[dict]:
        out, now = [], self.now()
        for i, d in enumerate(self.days):
            midnight = datetime.combine(d, time(0), ET)
            if midnight + timedelta(days=1) <= start or midnight > end:
                continue
            x = self.minutes(sym, i)
            # Only what has already happened, on the simulated clock
            x = x[x[:, 0] < (min(now, midnight + timedelta(days=1)) - midnight).total_seconds() // 60]
            if not len(x):
                continue
            if tf == '1Day':
                x = x[(x[:, 0] >= 570) & (x[:, 0] < self.close_minute(d))]
                groups = [x] if len(x) else []
                at = [0]
            else:
                n = int(tf.removesuffix('Min'))
                keys = x[:, 0] // n
                at = sorted({int(k) * n for k in keys})
                groups = [x[keys == a // n] for a in at]
            for a, g in zip(at, groups):
                t = midnight + timedelta(minutes=a)
                if start <= t <= end:
                    v = g[:, 5].sum()
                    out.append({'t': iso(t), 'o': g[0, 1], 'h': g[:, 2].max(), 'l': g[:, 3].min(), 'c': g[-1, 4], 'v': int(v),
                                'n': 10, 'vw': round(float((g[:, 6] * g[:, 5]).sum() / v), 4)})
        return out

    def snapshot(self, sym: str, delay: timedelta) -> dict:
        t = self.now() - delay
        spread = self.traits(sym)['spread']
        local = t.astimezone(ET)
        i = max(k for k, d in enumerate(self.days) if d <= local.date())
        rows = self.minutes(sym, i)
        rows = rows[rows[:, 0] < local.hour * 60 + local.minute] if self.days[i] == local.date() else rows
        if not len(rows):
            i -= 1
            rows = self.minutes(sym, i)
        midnight = datetime.combine(self.days[i], time(0), ET)
        p, at = float(rows[-1, 4]), iso(midnight + timedelta(minutes=float(rows[-1, 0]) + 1))
        day = self.bars(sym, '1Day', t - timedelta(days=10), t)
        return {'latestTrade': {'t': at, 'p': p, 's': 100, 'c': ['@']},
                'latestQuote': {'t': iso(t), 'bp': round(p * (1 - spread / 2), 4), 'ap': round(p * (1 + spread / 2), 4)},
                'dailyBar': day[-1], 'prevDailyBar': day[-2]}


def create(world: World) -> FastAPI:
    app = FastAPI()
    w = world

    @app.middleware('http')
    async def guard(request: Request, call_next):
        w.requests.append((request.method, request.url.path))
        if not request.url.path.startswith('/symdir'):
            if (request.headers.get('apca-api-key-id'), request.headers.get('apca-api-secret-key')) != (KEY, SECRET):
                return JSONResponse({'message': 'forbidden.'}, 401)
            if w.fail:
                return JSONResponse({'message': 'simulated failure'}, w.fail.pop(0))
        return await call_next(request)

    @app.exception_handler(HTTPException)
    async def err(_, e: HTTPException):
        return JSONResponse({'message': e.detail}, e.status_code)

    @app.get('/symdir/{f}')
    async def directory(f: str):
        if f == 'nasdaqlisted.txt':
            rows = [f'{s}|{s.title()} Systems, Inc. - Common Stock|Q|N|N|100|N|N' for s in w.stocks]
            rows += ['ZTEST|NASDAQ TEST STOCK|Q|Y|N|100|N|N', 'SAAAW|Saaa Systems, Inc. - Warrant|Q|N|N|100|N|N']
            head = 'Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares'
        else:
            rows = [f'{s}|{n}|P|{s}|Y|100|N|{s}' for s, n in ETFS.items()]
            head = 'ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol'
        return PlainTextResponse('\n'.join([head, *rows, 'File Creation Time: 1208202621:31|||||||']))

    @app.get('/v2/assets')
    async def assets(status: str = 'active'):
        if status != 'active':
            return []

        def a(s, n, x='NASDAQ', **k):
            return {'symbol': s, 'name': n, 'exchange': x, 'status': 'active', 'tradable': True, 'class': 'us_equity', **k}
        return [*(a(s, f'{s.title()} Systems, Inc. Common Stock') for s in w.stocks), *(a(s, n, 'ARCA') for s, n in ETFS.items()),
                a('ZTEST', 'Test'), a('SAAAW', 'Saaa Warrant'), a('OTCCO', 'Pink Co Common Stock', 'OTC')]

    @app.get('/v2/calendar')
    async def calendar(start: date, end: date):
        return [{'date': str(d), 'open': '09:30', 'close': f'{w.close_minute(d) // 60}:00', 'session_open': '0400',
                 'session_close': '2000'} for d in w.days if start <= d <= end]

    @app.get('/v2/clock')
    async def clock():
        return {'timestamp': w.now().astimezone(ET).isoformat(), 'is_open': True}

    @app.get('/v2/stocks/bars')
    async def bars(symbols: str, timeframe: str, start: datetime, end: datetime, limit: int = 1000, feed: str = 'sip',
                   adjustment: str = 'raw', page_token: str | None = None):
        if feed == 'sip' and w.plan == 'basic' and end > w.now() - timedelta(minutes=15):
            raise HTTPException(403, 'subscription does not permit querying recent SIP data')
        if feed not in ('sip', 'iex'):
            raise HTTPException(400, f'invalid feed: {feed}')
        assert adjustment == 'split'
        w.timeframes.append(timeframe)

        def page():
            syms = sorted(s for s in symbols.split(',') if s in w.symbols)
            k, skip = (int(x) for x in page_token.split(':')) if page_token else (0, 0)
            out, n = {}, 0
            for i in range(k, len(syms)):
                rows = w.bars(syms[i], timeframe, start, end)[skip if i == k else 0:]
                take = rows[:limit - n]
                if take:
                    out[syms[i]] = take
                n += len(take)
                if n >= limit and (len(take) < len(rows) or i + 1 < len(syms)):
                    more = len(take) < len(rows)
                    nxt = f'{i}:{(skip if i == k else 0) + len(take)}' if more else f'{i + 1}:0'
                    return {'bars': out, 'next_page_token': nxt}
            return {'bars': out, 'next_page_token': None}
        return await asyncio.to_thread(page)

    @app.get('/v2/stocks/snapshots')
    async def snapshots(symbols: str, feed: str):
        if feed == 'sip' and w.plan == 'basic':
            raise HTTPException(403, 'subscription does not permit querying recent SIP data')
        delay = timedelta(minutes=15 if feed == 'delayed_sip' else 0)
        return await asyncio.to_thread(lambda: {s: w.snapshot(s, delay) for s in symbols.split(',') if s in w.symbols})

    @app.get('/v1beta1/news')
    async def news(symbols: str, start: datetime, limit: int = Query(10, le=50)):
        if w.news_down:
            raise HTTPException(403, 'forbidden')
        out = []
        for s in symbols.split(','):
            r = np.random.default_rng(zlib.crc32(s.encode()) + 1)
            if s in w.stocks and r.random() < 0.4:
                t = w.start - timedelta(hours=float(r.uniform(1, 20)))
                out.append({'id': zlib.crc32(s.encode()), 'headline': f'[Simulated] {s.title()} Systems announces quarterly update',
                            'source': 'simulator', 'url': None, 'created_at': iso(t), 'symbols': [s]})
        return {'news': [a for a in out if a['created_at'] >= iso(start)][:limit], 'next_page_token': None}

    @app.get('/v1/corporate-actions')
    async def actions():
        return {'corporate_actions': {}, 'next_page_token': None}

    @app.websocket('/v2/{feed}')
    async def stream(ws: WebSocket, feed: str):
        await ws.accept()

        async def send(*m):
            await ws.send_text(json.dumps(m))
        await send({'T': 'success', 'msg': 'connected'})
        a = json.loads(await ws.receive_text())
        if (a.get('key'), a.get('secret')) != (KEY, SECRET):
            await send({'T': 'error', 'code': 402, 'msg': 'auth failed'})
            return await ws.close()
        if feed == 'sip' and w.plan == 'basic':
            await send({'T': 'error', 'code': 409, 'msg': 'insufficient subscription'})
            return await ws.close()
        await send({'T': 'success', 'msg': 'authenticated'})
        subs: dict[str, set[str]] = {}
        delay = timedelta(minutes=15 if feed == 'delayed_sip' else 0)

        async def pump():
            sent = None
            while True:
                await asyncio.sleep(0.5)
                t = (w.now() - delay).astimezone(ET)
                minute, i = t.hour * 60 + t.minute, w.index(t.date())
                if i is None:
                    continue
                out = []
                for s in subs.get('trades', set()):
                    row = w.minutes(s, i)[w.minutes(s, i)[:, 0] == minute]
                    if len(row):
                        f = (t.second + t.microsecond / 1e6) / 60
                        p = round(float(row[0, 1] + (row[0, 4] - row[0, 1]) * f), 2)
                        out.append({'T': 't', 'S': s, 'p': p, 's': 100, 't': iso(t), 'c': ['@']})
                if sent is not None and minute != sent:
                    at = datetime.combine(t.date(), time(0), ET) + timedelta(minutes=minute - 1)
                    out += [{'T': 'b', 'S': s, **b} for s in subs.get('bars', set()) for b in w.bars(s, '1Min', at, at)]
                sent = minute
                if out:
                    await send(*out)
        task = asyncio.create_task(pump())
        try:
            while True:
                m = json.loads(await ws.receive_text())
                new = {k: set(v) for k, v in subs.items()}
                for ch in ('trades', 'quotes', 'bars', 'updatedBars', 'statuses'):
                    have = new.setdefault(ch, set())
                    new[ch] = have | set(m.get(ch, [])) if m['action'] == 'subscribe' else have - set(m.get(ch, []))
                if w.stream_limit and sum(len(v) for v in new.values()) > w.stream_limit:
                    await send({'T': 'error', 'code': 405, 'msg': 'symbol limit exceeded'})
                    continue
                subs.clear()
                subs.update(new)
                await send({'T': 'subscription', **{k: sorted(v) for k, v in subs.items()}})
        except WebSocketDisconnect:
            pass
        finally:
            task.cancel()
    return app


if __name__ == '__main__':
    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8099)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--at', default='10:45', help='simulated Eastern time to start at')
    ap.add_argument('--date', default='2026-12-08')
    ap.add_argument('--stocks', type=int, default=300)
    ap.add_argument('--plan', choices=['basic', 'plus'], default='basic')
    o = ap.parse_args()
    begin = datetime.fromisoformat(f'{o.date}T{o.at}').replace(tzinfo=ET)
    uvicorn.run(create(World(begin, o.stocks, o.plan, 30 if o.plan == 'basic' else 0)), host=o.host, port=o.port, log_level='warning')
