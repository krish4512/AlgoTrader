"""The real client, engine, stream and API against the simulator over real sockets."""
import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta

import numpy as np
import pytest
from simulator import ET, SECRET
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import scanner.alpaca
import scanner.stream
from scanner import backtest, views
from scanner.alpaca import AlpacaError, AuthError, SubscriptionError
from scanner.api import create_app
from scanner.config import Settings
from scanner.engine import Engine, parse_time


@asynccontextmanager
async def engine(cfg, tick=True):
    """An engine with storage open but no background loop, so tests decide when it runs."""
    e = Engine(cfg)
    await e.store.open('simulated')
    try:
        if tick:
            await e.tick()
        yield e
    finally:
        await e.stop()


def advance(s, e, minutes):
    s.world.start += timedelta(minutes=minutes)
    e.market.offset += timedelta(minutes=minutes)


async def until(cond, seconds=15.0):
    for _ in range(int(seconds / 0.05)):
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError('timed out')


# --- scanning ---
async def test_full_scan_on_the_free_plan(sim, tmp_path):
    s = sim()
    async with engine(s.config(tmp_path, apca_data_feed='delayed_sip')) as e:
        scan, m = e.scan, e.market
        # Only real common stock survives; the ETFs, warrant, test issue and OTC stock do not
        assert set(m.common) == set(s.world.stocks) and 0 < len(m.eligible) <= 30
        assert scan['as_of'] == '2026-12-08T15:29:00Z'  # 16 minutes behind 10:45 ET
        assert scan['rows'] and all(r['rvol'] > 1.5 and r['in_universe'] for r in scan['rows'])
        assert len(scan['candidates']) <= 15
        st = e.status()
        assert (st['feed']['mode'], st['source']['kind'], st['phase']) == ('delayed', 'simulated', 'regular')
        assert {x for x, _ in s.world.requests} == {'GET'}
        assert not [p for _, p in s.world.requests if 'order' in p or 'position' in p]
        json.dumps(scan, allow_nan=False)
        assert SECRET not in json.dumps([scan, st])


async def test_rvol_vwap_and_volume_match_an_independent_calculation(sim, tmp_path):
    s = sim()
    async with engine(s.config(tmp_path)) as e:
        w, today = s.world, s.world.index(date(2026, 12, 8))
        full = [i for i in range(today) if w.close_minute(w.days[i]) == 960][-20:]
        for r in e.scan['rows']:
            def vol(i, a, b, sym=r['symbol']):
                x = w.minutes(sym, i)
                return x[(x[:, 0] >= a) & (x[:, 0] < b)]
            now = 10 * 60 + 29
            mine = vol(today, 570, now)
            # 10:29 is 4/5 of the way through the 10:25 bar; the baseline interpolates within it
            base = np.mean([vol(i, 570, 625)[:, 5].sum() + 0.8 * vol(i, 625, 630)[:, 5].sum() for i in full])
            assert r['rvol'] == pytest.approx(mine[:, 5].sum() / base, rel=1e-3)
            assert r['vwap'] == pytest.approx((mine[:, 5] * mine[:, 6]).sum() / mine[:, 5].sum(), rel=1e-4)
            assert r['volume'] == pytest.approx(vol(today, 0, now)[:, 5].sum())
            assert r['rvol_sample'] == 20
            prev = w.minutes(r['symbol'], today - 1)
            assert r['change_pct'] == pytest.approx((r['price'] / prev[prev[:, 0] < 960][-1, 4] - 1) * 100, abs=1e-6)


async def test_updates_are_incremental_and_history_is_not_downloaded_twice(sim, tmp_path):
    s = sim()
    cfg = s.config(tmp_path)

    async with engine(cfg) as e:
        assert set(s.world.timeframes) == {'1Day', '5Min', '1Min'}
        s.world.timeframes.clear()
        s.world.requests.clear()
        advance(s, e, 1)
        await e.tick()
        assert s.world.timeframes == ['1Min'] and len(s.world.requests) <= 4 and e.scan['as_of'] == '2026-12-08T15:30:00Z'
    s.world.timeframes.clear()
    async with engine(cfg) as e:
        assert set(s.world.timeframes) == {'1Min'} and e.scan['rows']  # a restart needs only today's bars


@pytest.mark.parametrize('at,phase,as_of', [
    ('2026-12-08T09:20', 'premarket', '2026-12-08T14:20:00Z'),
    ('2026-12-08T17:00', 'afterhours', '2026-12-08T22:00:00Z'),
    ('2026-12-08T23:00', 'closed', '2026-12-08T21:00:00Z'),
    ('2026-12-06T12:00', 'closed', '2026-12-04T21:00:00Z'),  # Sunday shows Friday
    ('2026-11-27T12:30', 'regular', '2026-11-27T17:30:00Z'),
    ('2026-11-27T18:00', 'closed', '2026-11-27T18:00:00Z'),  # early close at 13:00
])
async def test_sessions(sim, tmp_path, at, phase, as_of):
    s = sim(at, plan='plus', stream_limit=0)
    async with engine(s.config(tmp_path, apca_data_feed='sip')) as e:
        assert (e.scan['phase'], e.scan['as_of'], e.status()['phase']) == (phase, as_of, phase)
        assert e.scan['scanners']['momentum']['funnel'][0]['count'] > 0


async def test_every_signal_candle_had_closed(sim, tmp_path):
    s = sim('2026-12-08T11:02', plan='plus')
    async with engine(s.config(tmp_path, apca_data_feed='sip')) as e:
        sigs = [x for r in e.scan['rows'] for x in r['signals']]
        assert sigs and all(parse_time(x['at']) <= datetime(2026, 12, 8, 11, 0, tzinfo=ET) for x in sigs)


# --- feeds and failures ---
async def test_sip_without_the_subscription_is_reported_not_replaced(sim, tmp_path):
    s = sim(plan='basic')
    async with engine(s.config(tmp_path, apca_data_feed='sip'), tick=False) as e:
        with pytest.raises(SubscriptionError):
            await e.tick()
        loop = asyncio.create_task(e._loop())
        await until(lambda: e.feed_problem)
        loop.cancel()
        st = e.status()
        assert st['feed']['mode'] == 'unavailable' and 'Algo Trader Plus' in st['feed']['detail']
        assert e.scan['rows'] == [] and e.scan['as_of'] is None


async def test_iex_reports_spread_as_unavailable(sim, tmp_path):
    s = sim()
    async with engine(s.config(tmp_path, apca_data_feed='iex')) as e:
        assert e.status()['feed']['mode'] == 'realtime' and not e.status()['feed']['consolidated']
        assert e.scan['rows'] and all(r['spread_pct'] is None for r in e.scan['rows'])
        d = await views.detail(e, e.scan['rows'][0]['symbol'])
        assert any('IEX' in n for n in d['notes'])


async def test_retries_then_recovers(sim, tmp_path, monkeypatch):
    waits = []

    async def sleep(s):
        waits.append(s)
    s = sim()
    async with engine(s.config(tmp_path), tick=False) as e:
        monkeypatch.setattr(scanner.alpaca.asyncio, 'sleep', sleep)
        s.world.fail = [500, 429, 503]
        assert (await e.client.clock())['timestamp'] and e.client.state == 'ok'
        assert len(waits) == 3 and waits[2] > waits[0]  # exponential
        s.world.fail = [500] * 6
        with pytest.raises(AlpacaError):
            await e.client.clock()
        assert e.client.state == 'error'
        s.world.fail = [422]
        waits.clear()
        with pytest.raises(AlpacaError):
            await e.client.clock()
        assert waits == []  # our mistake, so retrying cannot help


async def test_bad_or_missing_credentials(sim, tmp_path):
    s = sim()
    async with engine(s.config(tmp_path, apca_api_secret_key='wrong'), tick=False) as e:
        with pytest.raises(AuthError):
            await e.tick()
        assert e.status()['rest']['state'] == 'error' and e.status()['phase'] == 'unknown'


async def test_news_outage_means_no_assumed_catalyst(sim, tmp_path):
    s = sim()
    s.world.news_down = True
    async with engine(s.config(tmp_path)) as e:
        assert e.scan['rows'] and all(r['catalyst']['status'] == 'unavailable' for r in e.scan['rows'])
        assert all(next(b for b in r['breakdown'] if b['key'] == 'catalyst')['points'] == 3 for r in e.scan['rows'])


async def test_split_restatement_replaces_cached_history(sim, tmp_path):
    s = sim()
    cfg = s.config(tmp_path)
    async with engine(cfg) as e:
        sym = e.market.eligible[0]
        through, rows = (await e.store.daily([sym]))[sym]
        old = rows.copy()
        old[:, 1:5] *= 2  # as cached before a 2:1 split
        old[:, 5] /= 2
        await e.store.save_daily({sym: old[:-1]}, through - timedelta(days=1))
    async with engine(cfg) as e:
        assert (await e.store.daily([sym]))[sym][1][:, 4] == pytest.approx(rows[:, 4])
        assert e.market.daily[sym].prev_close == pytest.approx(rows[-1, 4]) and e.market.base[sym].n == 20


async def test_simulated_and_real_data_cannot_share_a_database(sim, tmp_path):
    async with engine(sim().config(tmp_path), tick=False) as e:
        with pytest.raises(RuntimeError, match='simulated'):
            await e.store.open('alpaca')


# --- streaming ---
async def test_stream_subscribes_within_the_plan_and_reconnects(sim, tmp_path, monkeypatch):
    monkeypatch.setattr(scanner.stream.random, 'uniform', lambda a, b: 0.05)
    s = sim(stream_limit=10)
    s.world.frozen = False
    async with engine(s.config(tmp_path, apca_data_feed='iex')) as e:
        task = asyncio.create_task(e.stream.run())
        await until(lambda: e.stream.symbols and e.live, 25)  # the default allowance of 30 is refused, then reduced
        assert e.stream.state == 'connected' and sum(len(v) for v in e.stream.active.values()) <= 10
        assert 'limit' in e.stream.detail
        sym, q = next(iter(e.live.items()))
        assert q['price'] > 0 and 'change_pct' in q and sym in e.market.assets
        port = s.port
        s.stop()
        await until(lambda: e.stream.state == 'reconnecting')
        s2 = sim(stream_limit=10)  # a fresh server; point the stream at it
        e.stream.url = e.stream.url.replace(str(port), str(s2.port))
        await until(lambda: e.stream.state == 'connected')
        task.cancel()


async def test_stream_reports_a_missing_subscription(sim, tmp_path):
    s = sim(plan='basic')
    async with engine(s.config(tmp_path, apca_data_feed='sip'), tick=False) as e:
        task = asyncio.create_task(e.stream.run())
        await until(lambda: e.stream.state == 'error')
        assert 'data plan' in e.stream.detail
        task.cancel()


# --- alerts through the engine ---
async def test_alerts_are_stored_once(sim, tmp_path):
    s = sim('2026-12-08T09:50', plan='plus')
    async with engine(s.config(tmp_path, apca_data_feed='sip')) as e:
        e.alerts.config.scope = 'all'
        assert await e.store.recent_alerts(100) == []  # starting up is silent
        for _ in range(25):
            advance(s, e, 2)
            await e.tick()
        got = await e.store.recent_alerts(500)
        assert got
        last: dict = {}
        cool = {r.key: r.cooldown_minutes for r in e.alerts.config.rules}
        for a in reversed(got):
            k = (a['symbol'], a['rule'])
            assert k not in last or (a['at'] - last[k]).total_seconds() >= cool[a['rule']] * 60 - 1
            last[k] = a['at']


# --- backtest ---
async def test_backtest_finds_no_edge_in_a_random_walk(sim, tmp_path):
    s = sim(stocks=40, days=110)
    async with engine(s.config(tmp_path), tick=False) as e:
        async def progress(_):
            pass
        r = await backtest.run(e.market, backtest.BacktestParams(sessions=15, max_symbols=40, slippage_bps=0), Settings(), progress,
                               asyncio.to_thread)
        a = r['overall']['all']
        assert a['trades'] > 100 and a['avg_r_ci'][0] < 0 < a['avg_r_ci'][1]
        assert r['verdict']['level'] in ('insufficient', 'inconclusive') and r['last_session'] == '2026-12-07'
        assert a['trades'] == sum(x['metrics']['trades'] for x in r['by_time']) == sum(x['metrics']['trades'] for x in r['by_signal'])
        assert a['trades'] == r['overall']['in_sample']['trades'] + r['overall']['out_of_sample']['trades']
        json.dumps(r, allow_nan=False)


# --- HTTP API ---
def wait_ready(c):
    for _ in range(300):
        r = c.get('/api/scan').json()
        if r['seq'] and c.get('/api/health/ready').status_code == 200:
            return r
        time.sleep(0.1)
    raise AssertionError(c.get('/api/health/ready').text)


def test_api(sim, tmp_path):
    s = sim()
    with TestClient(create_app(s.config(tmp_path))) as c:
        assert c.get('/api/health').json() == {'status': 'ok'}
        scan = wait_ready(c)
        sym = scan['rows'][0]['symbol']
        # detail and charts
        d = c.get(f'/api/stocks/{sym.lower()}').json()
        assert d['row']['symbol'] == sym and d['levels'] and len(d['row']['breakdown']) == 6
        assert [x['state'] for x in d['news_sources']] == ['ok', 'off', 'off', 'off']  # no real news for fake tickers
        assert all(a['provider'] == 'alpaca' and a['published_at'].endswith('Z') for a in d['news'])
        for tf in (1, 5, 15):
            ch = c.get(f'/api/stocks/{sym}/chart?tf={tf}').json()
            t = [b['time'] for b in ch['bars']]
            assert t == sorted(set(t)) and all(x % (tf * 60) == 0 for x in t) and ch['ema50'] and ch['vwap']
        assert c.get(f'/api/stocks/{sym}/chart?tf=7').status_code == 422
        assert c.get('/api/stocks/NOPE').status_code == 404 and c.get('/api/stocks/%2e%2e').status_code in (400, 404)
        # something outside the universe still opens, with the reason
        spy = c.get('/api/stocks/SPY').json()
        assert not spy['row']['in_universe'] and 'ETF' in spy['row']['exclusion_reasons']
        assert c.get('/api/search?q=spy').json()[0]['symbol'] == 'SPY'
        # watchlists
        fav = c.get('/api/watchlists').json()[0]
        assert fav['is_favorites'] and c.delete(f'/api/watchlists/{fav["id"]}').status_code == 409
        w = c.post('/api/watchlists', json={'name': ' Gaps '}).json()
        assert w['name'] == 'Gaps' and c.post('/api/watchlists', json={'name': 'Gaps'}).status_code == 409
        assert c.post('/api/watchlists', json={'name': '  '}).status_code == 422
        assert c.put(f'/api/watchlists/{w["id"]}/symbols/SPY').json()['symbols'] == ['SPY']
        assert c.put(f'/api/watchlists/{w["id"]}/symbols/NOPE').status_code == 404
        for _ in range(100):
            if any(r['symbol'] == 'SPY' for r in c.get('/api/scan').json()['rows']):
                break
            time.sleep(0.1)
        else:
            raise AssertionError('watchlisted symbol never appeared in the scan')
        assert c.patch(f'/api/watchlists/{w["id"]}', json={'name': 'New'}).json()['name'] == 'New'
        assert c.delete(f'/api/watchlists/{w["id"]}/symbols/SPY').json()['symbols'] == []
        assert c.delete(f'/api/watchlists/{w["id"]}').status_code == 204
        # settings
        assert {'key', 'group', 'label', 'help', 'type', 'value', 'default', 'min', 'max'} == set(c.get('/api/settings').json()[0])
        for bad in ({'min_price': -1}, {'nope': 1}, {'min_price': 600}, {'opening_range_minutes': 7}):
            assert c.put('/api/settings', json=bad).status_code == 422, bad
        new = c.put('/api/settings', json={'min_rvol': 1.7, 'opening_range_minutes': 30}).json()
        assert {f['key']: f['value'] for f in new}['opening_range_minutes'] == 30
        # alert config round-trips
        cfg = c.get('/api/alerts/config').json()
        cfg['scope'] = 'watchlist'
        assert c.put('/api/alerts/config', json=cfg).json() == cfg and isinstance(c.get('/api/alerts').json(), list)
        # risk
        r = c.post('/api/risk/position-size', json={'account_balance': 50_000, 'risk_pct': 0.25, 'entry': 50, 'stop': 49})
        assert r.json()['shares'] == 125
        assert c.post('/api/risk/position-size', json={'account_balance': 1, 'risk_pct': 1, 'entry': 5, 'stop': 5}).status_code == 422
        # another website cannot write
        assert c.post('/api/watchlists', json={'name': 'x'}, headers={'origin': 'https://evil.example'}).status_code == 403
        assert c.post('/api/watchlists', json={'name': 'x'}, headers={'origin': 'http://localhost:3000'}).status_code == 201
        # live socket
        with c.websocket_connect('/ws', headers={'origin': 'http://localhost:3000'}) as ws:
            assert [ws.receive_json()['type'], ws.receive_json()['type']] == ['status', 'scan']
            ws.send_text('not json')
            ws.send_json({'action': 'focus', 'symbol': sym})
            assert ws.receive_json()['type'] in ('status', 'scan', 'quotes')
        with pytest.raises(WebSocketDisconnect), c.websocket_connect('/ws', headers={'origin': 'https://evil.example'}):
            pass


def test_settings_survive_a_restart(sim, tmp_path):
    s = sim()
    for expect in (1.5, 1.9):
        with TestClient(create_app(s.config(tmp_path))) as c:
            assert {f['key']: f['value'] for f in c.get('/api/settings').json()}['min_rvol'] == expect
            c.put('/api/settings', json={'min_rvol': 1.9})


def test_unconfigured_app_starts_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr('scanner.config.ROOT', tmp_path)  # ignore any real keys on this machine
    from scanner.config import Config
    cfg = Config(_env_file=None, apca_api_key_id='', apca_api_secret_key='', database_url=f'sqlite+aiosqlite:///{tmp_path}/t.db')
    with TestClient(create_app(cfg)) as c:
        st = c.get('/api/status').json()
        assert (st['rest']['state'], st['feed']['mode']) == ('unconfigured', 'unavailable')
        assert c.get('/api/health/ready').status_code == 503 and c.get('/api/stocks/AAPL').status_code == 503
        assert c.post('/api/backtests', json={}).status_code == 503


