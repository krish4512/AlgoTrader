import ast
import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
from helpers import baseline, closes, ctx, daily, day

from scanner import fundamentals
from scanner.alerts import AlertConfig, AlertEngine, AlertRule, Observation
from scanner.backtest import BacktestParams, Trade, metrics, simulate, verdict
from scanner.config import Config, Settings
from scanner.logs import JsonFormatter
from scanner.ranking import News, pick_candidates, priority, score
from scanner.risk import PositionRequest, position_size
from scanner.rvol import OPEN_SLOT
from scanner.universe import Asset, build_assets, classify, daily_reasons, parse_directory

NOW = datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc)


# --- universe ---
@pytest.mark.parametrize('name,kind', [
    ('Apple Inc. - Common Stock', 'common'), ('AT&T Inc.', 'common'), ('Preferred Bank - Common Stock', 'common'),
    ('Enterprise Products Partners L.P. Common Units representing limited partner interests', 'common'),
    ('Alibaba Group Holding Limited American Depositary Shares each representing eight Ordinary share', 'adr'),
    ('Saaa Corp - Warrant', 'other'), ('Acquisition Corp - Units', 'other'), ('Bank Corp Depositary Shares, each 1/1000th', 'other'),
    ('JPM 5.75% Series DD', 'other'), ('Vornado Realty Trust Pfd Ser L %', 'other'), ('Gabelli Equity Fund Common Stock', 'other'),
    ('Company 7.5% Notes due 2031', 'other'), ('Foo Inc. Rights', 'other')])
def test_classify(name, kind):
    assert classify(name) == kind


def test_assets_outside_the_directory_are_not_trusted():
    d = parse_directory('Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n'
                        'AAA|Aaa Inc. - Common Stock|Q|N|N|100|N|N\nEEE|Eee Trust|Q|N|N|100|Y|N\nFile Creation Time: 1|||||||',
                        'ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\n')
    raw = [{'symbol': s, 'name': 'X Common Stock', 'exchange': x, 'status': 'active', 'tradable': t}
           for s, x, t in (('AAA', 'NASDAQ', True), ('EEE', 'NASDAQ', True), ('NEW', 'NYSE', True), ('OTC1', 'OTC', True))]
    a, funnel = build_assets(raw, d)
    assert [s for s, x in a.items() if not x.reasons] == ['AAA'] and funnel[-1]['count'] == 1
    assert a['AAA'].short_name == 'Aaa Inc.'


def test_daily_reasons():
    s = Settings()
    assert daily_reasons(daily(), 'common', None, s) == {}
    assert set(daily_reasons(daily(close=4, rng=0.02, volume=100), 'common', 1e6, s)) == {'price', 'volume', 'dollars', 'atr', 'cap'}
    assert set(daily_reasons(None, 'common', None, s)) == {'history'}


def test_fundamentals_only_when_unambiguous():
    assets = {'ONE': Asset('ONE', '', '', 'common'), 'A.A': Asset('A.A', '', '', 'common'), 'A.B': Asset('A.B', '', '', 'common'),
              'ADR': Asset('ADR', '', '', 'adr')}
    tickers = {'fields': ['cik', 'name', 'ticker', 'exchange'], 'data': [[1, '', 'ONE', ''], [2, '', 'A-A', ''], [2, '', 'A-B', ''],
                                                                        [3, '', 'ADR', '']]}
    shares = fundamentals.latest([{'data': [{'cik': 1, 'val': 10, 'end': '2026-09-30'}, {'cik': 3, 'val': 9, 'end': '2026-09-30'}]},
                                  {'data': [{'cik': 1, 'val': 8, 'end': '2026-06-30'}, {'cik': 2, 'val': 5, 'end': '2026-06-30'}]}])
    out = fundamentals.combine(tickers, shares, {}, assets)
    assert list(out) == ['ONE'] and out['ONE']['shares'] == 10 and out['ONE']['float_usd'] is None
    assert fundamentals.quarters(date(2026, 2, 1), 3) == [(2026, 1), (2025, 4), (2025, 3)]


# --- ranking ---
def article(hours=1.0, n=1):
    return {'at': NOW - timedelta(hours=hours), 'symbols': ['TEST'] + ['X'] * (n - 1), 'headline': 'h'}


@pytest.mark.parametrize('articles,points', [(None, 3), ([], 0), ([article()], 10), ([article(12)], 7), ([article(30)], 0),
                                             ([article(1, 9)], 3), ([article(-1)], 0)])
def test_catalyst_points_come_only_from_real_articles(articles, points):
    assert News(articles).best(NOW)[0] == points


def test_score_is_bounded_explained_and_direction_aware():
    c = ctx(day(closes([103, 105, 107, 109, 111, 113, 115, 117], v=900_000, first=101)), spread_pct=0.005)
    up, down = (score(c, d, News([article()]), NOW) for d in (1, -1))
    assert [x.max for x in up] == [25, 20, 20, 15, 10, 10]
    assert all(0 <= x.points <= x.max and x.explanation for x in up + down)
    total = sum(x.points for x in up)
    assert priority(total) == 'high' and total > sum(x.points for x in down) + 20
    assert next(x for x in down if x.key == 'momentum').points == 0


def test_missing_inputs_lower_the_score():
    c = ctx(day(closes([103, 104])), spread_pct=None, base=baseline(n=3))
    by = {x.key: x for x in score(c, 1, News(None), NOW)}
    assert by['rvol'].points == 0 and '3 prior sessions' in by['rvol'].explanation and 'unavailable' in by['liquidity'].explanation


def test_candidate_list_adapts_to_the_market():
    assert len(pick_candidates([(str(i), 90) for i in range(40)], 5, 15, 55)[0]) == 15
    assert pick_candidates([('a', 75), ('b', 60), ('c', 40)], 5, 15, 55)[0] == ['a', 'b']
    assert pick_candidates([('c', 40)], 5, 15, 55)[0] == []


# --- risk ---
def test_position_size():
    r = position_size(PositionRequest(account_balance=50_000, risk_pct=0.5, entry=100, stop=98, target=None))
    assert (r.dollar_risk, r.shares, r.position_value, r.target, r.potential_reward, r.rr) == (250, 125, 12_500, 104, 500, 2)
    assert r.direction == 'long' and r.warnings == [] and r.daily_loss_limit == (500, 750)
    s = position_size(PositionRequest(account_balance=10_000, risk_pct=2, entry=10, stop=10.1, target=9.95))
    assert s.direction == 'short' and s.shares == 2000 and len(s.warnings) == 4


@pytest.mark.parametrize('kw', [{'stop': 100}, {'target': 97}])
def test_position_size_rejects_nonsense(kw):
    with pytest.raises(ValueError):
        position_size(PositionRequest(**{'account_balance': 1000, 'risk_pct': 1, 'entry': 100, 'stop': 98, **kw}))


# --- alerts ---
def obs(**kw):
    return Observation(**{'symbol': 'A', 'price': 10, 'rvol': 1.0, 'score': 0.0, 'vwap_side': 1, 'high': 11, 'low': 9, 'spike': 1.0,
                          'breaks': frozenset(), 'vwap_code': None, **kw})


class Feed:
    def __init__(self):
        self.e, self.t = AlertEngine(), NOW

    def __call__(self, minutes=1, scope=True, day='d', **kw):
        self.t += timedelta(minutes=minutes)
        return [a['title'] for a in self.e.observe(day, self.t, obs(**kw), scope)]


def test_alerts_fire_on_the_crossing_only():
    f = Feed()
    assert f(rvol=2.5) == []  # already above when first seen
    f = Feed()
    assert f() == [] and f(rvol=3.2) == ['RVOL above 3']  # one alert for the highest level, not one per level
    assert f(rvol=3.3) == []


def test_alert_rearms_after_a_real_pullback_and_cooldown():
    f = Feed()
    f()
    assert f(score=71) == ['Score above 70']
    assert f(69, score=69) == [] and f(69, score=71) == []  # hovering at the line: never re-armed
    assert f(score=50) == [] and f(score=72) == ['Score above 70']
    f(score=50)
    assert f(score=72) == []  # re-armed, but inside the 60-minute cooldown


def test_level_breaks_and_extremes_do_not_repeat():
    f = Feed()
    f()
    assert f(breaks=frozenset({'orh', 'pdh'})) == ['Previous day high breakout', 'Opening-range breakout']
    f()
    assert f(90, breaks=frozenset({'orh'})) == []
    assert f(high=12) == ['New intraday high'] and f(high=12.5) == [] and f(40, high=13) == ['New intraday high']


def test_out_of_scope_updates_state_silently_and_new_day_resets():
    f = Feed()
    f()
    assert f(rvol=5.5, scope=False) == [] and f(rvol=5.6) == []
    assert f(day='e', rvol=5.6) == [] and f.e.day == 'e'


def test_alert_state_survives_a_restart():
    f = Feed()
    f()
    f(vwap_code='vwap_reclaim')
    g = Feed()
    g.e.load(json.loads(json.dumps(f.e.dump())))
    assert g(vwap_code='vwap_reclaim') == [] and g(rvol=2.2) == ['RVOL above 2']


def test_disabled_rule_and_config_merge():
    f = Feed()
    f()
    assert f(vwap_side=-1) == []  # off by default
    c = AlertConfig(scope='all', rules=[AlertRule(key='vwap_cross', label='x'), AlertRule(key='gone', label='y'),
                                        AlertRule(key='rvol', label='z', thresholds=[4, 4, -1])]).merged()
    f.e.config = c
    assert f(vwap_side=1) == ['Crossed above VWAP']
    assert [r.key for r in c.rules] == [r.key for r in AlertConfig().rules]
    assert c.rules[0].thresholds == [4] and c.rules[0].label == 'Relative volume crosses'


# --- backtest fills ---
P = BacktestParams(slippage_bps=0)


def fill(bars, d=1, stop=98.0, p=P):
    return simulate(day(bars), OPEN_SLOT - 1, 144, d, stop, 4.0, p)


def test_entry_is_the_next_open_and_target_pays_two_r():
    t = fill([(100, 101, 99, 100.5, 1), (100.5, 104.5, 100, 104, 1)])
    assert (t['entry'], t['target'], t['exit'], t['exit_reason'], t['r']) == (100, 104, 104, 'target', 2)
    assert t['mae_r'] == 0.5


def test_stop_first_when_one_bar_touches_both():
    t = fill([(100, 105, 97, 104, 1)])
    assert (t['exit_reason'], t['r'], t['mfe_r']) == ('stop', -1, 0)


def test_gap_through_the_stop_fills_at_the_open():
    assert fill([(100, 101, 99, 100, 1), (95, 96, 94, 95, 1)])['r'] == -2.5


def test_short_time_exit_and_costs():
    t = fill([(100, 100.5, 99, 99, 1)], d=-1, stop=102.0)
    assert (t['exit_reason'], t['r']) == ('time', 0.5)
    costly = fill([(100, 100.5, 99, 99, 1)], d=-1, stop=102.0, p=BacktestParams(slippage_bps=10, commission_per_share=0.01))
    assert costly['r'] < 0.5 - 0.1


def test_unusable_entries_are_skipped():
    assert fill([(97, 98, 96, 97, 1)]) is None  # opened through the stop
    assert fill([(110, 111, 109, 110, 1)]) is None  # more than one ATR from the stop
    assert fill([]) is None


def trade(r, d=1, **kw):
    t = f'2026-12-{d:02d}T15:00:00'
    return Trade(**{'symbol': 'A', 'day': date(2026, 12, d), 'strategy': 'vwap', 'code': 'c', 'signal': 's', 'direction': 'bullish',
                    'minute': 400, 'signal_at': t, 'entry_at': t, 'exit_at': t, 'entry': 1, 'stop': 1, 'target': 1, 'exit': 1,
                    'exit_reason': 'stop', 'r': r, 'mfe_r': 1, 'mae_r': 1, **kw})


def test_metrics():
    m = metrics([trade(2, 1), trade(-1, 2), trade(-1, 3), trade(2, 4)], 4)
    assert (m['win_rate'], m['avg_r'], m['total_r'], m['profit_factor'], m['payoff_ratio'], m['max_drawdown_r']) == (50, .5, 2, 2, 2, 2)
    assert metrics([], 4)['win_rate'] is None


def test_verdict_needs_evidence():
    rng = np.random.default_rng(0)

    def level(mean, n=20):
        ts = [trade(float(r), 1 + i % n) for i, r in enumerate(rng.normal(mean, 1, 400))]
        return verdict(metrics(ts, n), n)['level']
    assert (level(0.5), level(-0.5), level(0.0)) == ('positive', 'negative', 'inconclusive')
    assert verdict(metrics([trade(2, i + 1) for i in range(20)], 20), 20)['level'] == 'insufficient'


# --- safety ---
def test_the_package_has_no_way_to_place_an_order():
    for f in Path('scanner').rglob('*.py'):
        src = f.read_text()
        assert '/v2/orders' not in src and 'submit_order' not in src
        if f.name in ('alpaca.py', 'market.py', 'engine.py', 'views.py', 'backtest.py', 'fundamentals.py'):
            calls = {n.func.attr for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
            assert not calls & {'post', 'patch', 'put_order', 'request', 'delete'}, f.name


def test_logs_scrub_credentials():
    r = logging.LogRecord('x', 20, '', 0, 'key is %s', ('TOPSECRET',), None)
    r.extra_field = 'TOPSECRET again'
    assert 'TOPSECRET' not in JsonFormatter(['TOPSECRET', '']).format(r)


def test_config_never_reveals_secrets_and_normalises_urls(monkeypatch):
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'TOPSECRET')
    monkeypatch.setenv('APCA_API_KEY_ID', 'K')
    monkeypatch.setenv('APCA_API_BASE_URL', 'https://paper-api.alpaca.markets/v2/')
    c = Config(_env_file=None)
    assert 'TOPSECRET' not in repr(c) and c.apca_api_base_url == 'https://paper-api.alpaca.markets' and not c.simulated
    assert Config(_env_file=None, apca_data_url='http://alpaca.markets.evil.com').simulated
    with pytest.raises(ValueError):
        Config(_env_file=None, apca_data_feed='otc')


async def test_background_requests_leave_room_for_the_scanner(monkeypatch):
    import asyncio

    import scanner.alpaca as A
    c = A.AlpacaClient(Config(_env_file=None, apca_rate_limit_per_min=10))
    slept = []

    async def sleep(s):
        slept.append(s)
        c._sent.clear()
    monkeypatch.setattr(A.asyncio, 'sleep', sleep)

    async def fill(background, n):
        A.BACKGROUND.set(background)
        for _ in range(n):
            await c._slot()
    await asyncio.create_task(fill(True, 5))
    assert slept == []
    await asyncio.create_task(fill(True, 1))
    assert len(slept) == 1  # background stops at half the limit
    c._sent.clear()
    slept.clear()
    await asyncio.create_task(fill(False, 10))
    assert slept == []
    await c.close()
