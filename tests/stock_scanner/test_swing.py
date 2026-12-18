from datetime import date

import numpy as np

from scanner import swing


def rows(closes, volumes=None):
    c = np.asarray(closes, dtype=float)
    v = np.full(len(c), 1e6) if volumes is None else np.asarray(volumes, dtype=float)
    day = date(2026, 9, 1).toordinal() + np.arange(len(c))
    return np.column_stack([day, c, c + 0.5, c - 0.5, c, v])


RAMP = list(50 + 0.5 * np.arange(70))  # steady uptrend


def test_breakout_needs_a_new_high_on_volume():
    up = RAMP + [RAMP[-1] + 3]
    assert swing.setup(rows(up)) is None  # a new high without volume is not a breakout
    s = swing.setup(rows(up, [1e6] * 70 + [3e6]))
    assert s is not None and (s['setup'], s['direction']) == ('breakout', 'long')
    assert s['stop'] < s['close'] < s['target'] and abs((s['target'] - s['close']) - 2 * (s['close'] - s['stop'])) < 1e-9
    assert s['as_of'] == date.fromordinal(date(2026, 9, 1).toordinal() + 70).isoformat() and len(s['spark']) == 30


def test_pullback_to_the_20_day_average_that_turns_back_up():
    top = RAMP[-1]
    s = swing.setup(rows(RAMP + [top - 2, top - 4, top - 5.5, top - 3.5]))
    assert s is not None and (s['setup'], s['direction']) == ('pullback', 'long')
    still_falling = swing.setup(rows(RAMP + [top - 2, top - 4, top - 5.5, top - 6]))
    assert still_falling is None


def test_downtrend_mirrors_and_flat_or_short_history_has_none():
    down = [100 - x for x in RAMP] + [100 - RAMP[-1] - 3]
    s = swing.setup(rows(down, [1e6] * 70 + [3e6]))
    assert s is not None and (s['setup'], s['direction']) == ('breakout', 'short') and s['stop'] > s['close']
    assert swing.setup(rows(60 + np.sin(np.arange(80) / 3))) is None
    assert swing.setup(rows(RAMP[:40])) is None


def test_scan_ranks_by_score():
    strong = rows(RAMP + [RAMP[-1] + 3], [1e6] * 70 + [3e6])
    weak = rows(RAMP + [RAMP[-1] + 3], [1e6] * 70 + [1.6e6])
    out = swing.scan({'WEAK': weak, 'STRONG': strong, 'FLAT': rows(60 + np.sin(np.arange(80) / 3))}, {'STRONG': 'Strong Co'})
    assert [r['symbol'] for r in out] == ['STRONG', 'WEAK'] and out[0]['name'] == 'Strong Co'


def test_three_research_checks():
    year = list(50 + 0.2 * np.arange(270))  # a year-long uptrend
    spike = [1e6] * 268 + [2e6, 1e6]
    by = {k['key']: k for k in swing.checks(rows(year, spike))}
    assert all(k['ok'] for k in by.values())
    assert by['high']['detail'].startswith('0.5% below the 52-week high') and '2.0x normal volume' in by['volume']['detail']

    by = {k['key']: k for k in swing.checks(rows(year[:-15] + [year[-16] * 0.85] * 15))}
    assert not by['high']['ok'] and not by['volume']['ok']
    assert not swing.checks(rows(year[:100]))[0]['ok']  # under 6 months: unknown
    # the same 12-month gain made in one jump, on mostly down days, is not steady
    jumpy = [100 - 0.1 * i for i in range(130)] + [140 - 0.1 * i for i in range(140)]
    trend = swing.checks(rows(jumpy))[0]
    assert not trend['ok'] and trend['detail'].startswith('Up') and '0% up days' in trend['detail']
    assert swing.market_trend(rows([200 - x for x in year]))[0] is False
    assert swing.market_trend(None) == (False, 'S&P 500 trend unavailable (not enough history)')


def test_scan_puts_more_green_checks_first_and_skips_checks_for_sells():
    year = list(50 + 0.2 * np.arange(270))
    many = rows(year + [year[-1] + 3], [1e6] * 270 + [3e6])
    few = rows(RAMP + [RAMP[-1] + 3], [1e6] * 70 + [3e6])  # short history: trend check is red
    short = rows([100 - x for x in RAMP] + [100 - RAMP[-1] - 3], [1e6] * 70 + [3e6])
    out = swing.scan({'FEW': few, 'MANY': many, 'SELL': short}, {}, rows(year))
    assert [(r['symbol'], r['green']) for r in out] == [('MANY', 3), ('FEW', 2), ('SELL', 0)]
    assert out[2]['checks'] == []
