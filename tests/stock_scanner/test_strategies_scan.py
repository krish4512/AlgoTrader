"""Scanner behaviour on hand-built sessions. Prev close 100, ATR 4, prev day high 102 / low 98 unless stated."""
import numpy as np
import pytest
from helpers import OPEN_SLOT, S, baseline, closes, ctx, daily, day

from scanner.planning import make_plan
from scanner.strategies import SCANNERS, breakout, momentum, scan, vwap


def failed(name, c, s=S):
    return [k.label for k in SCANNERS[name][0](c, s) if not k.ok]


UPTREND = [101, 102, 103, 104, 103.4, 102.8, 102.6, 103.6, 104.6, 105.6, 105, 104.4, 104.2, 105.2, 106.2, 106.1]


# --- momentum ---
def test_strong_bullish_momentum():
    c = ctx(day(closes(UPTREND, v=[200_000] * 15 + [600_000], first=100.5)))
    assert failed('momentum', c) == []
    sig = scan('momentum', c, S)
    assert (sig.code, sig.direction, sig.state) == ('strong_bullish', 'bullish', 'confirmed')
    assert {e.label: e.ok for e in sig.evidence}['Price structure'] is True


def test_strong_bearish_momentum_is_the_mirror_image():
    c = ctx(day(closes([200 - x for x in UPTREND], v=[200_000] * 15 + [600_000], first=99.5)))
    assert scan('momentum', c, S).code == 'strong_bearish'


@pytest.mark.parametrize('kw,label', [
    ({'base': baseline(120_000)}, 'Relative volume > 2'),
    ({'d': daily(rng=1.4)}, 'ATR > 1.5%'),
    ({'spread_pct': 0.2}, 'Spread < 0.1% (if known)'),
    ({'market_cap': 2e8}, 'Market cap > $300M (if known)'),
    ({'d': daily(volume=700_000)}, 'Average volume > 750,000'),
])
def test_each_filter_rejects_on_its_own(kw, label):
    c = ctx(day(closes(UPTREND, v=200_000)), **kw)
    assert failed('momentum', c) == [label] and scan('momentum', c, S) is None


def test_unknown_spread_and_market_cap_do_not_reject():
    c = ctx(day(closes(UPTREND, v=200_000)), spread_pct=None, market_cap=None)
    assert failed('momentum', c) == []


def test_premarket_uses_its_own_thresholds():
    g = day(closes([103, 103.5, 104], v=30_000), start=40)
    c = ctx(g, phase='premarket', base=baseline(400))
    assert failed('momentum', c) == []  # 90k shares would fail the regular 500k minimum
    assert 'Current volume > 500,000' in failed('momentum', ctx(day(closes([103, 103.5, 104], v=30_000)), base=baseline(400)))


# --- breakout ---
def orb(*after, vols=None):
    """Opening range high 101.05 from three quiet bars, then the given closes."""
    cs = [100.8, 101, 100.9, *after]
    return ctx(day(closes(cs, v=[100_000] * 3 + (vols or [100_000] * len(after)), first=100.8)), d=daily(high=110, low=90))


def sig_of(c):
    return breakout.detect(c, S)


def test_orb_needs_close_and_volume():
    s = sig_of(orb(101.6, vols=[300_000]))
    assert (s.code, s.state, s.level.kind) == ('orh_breakout', 'confirmed', 'orh')
    assert s.level.price == pytest.approx(101.05)


def test_close_without_volume_is_not_confirmed():
    s = sig_of(orb(101.6))
    assert (s.code, s.state) == ('orh_unconfirmed', 'forming')


def test_wick_through_the_level_is_only_a_test():
    g = day([*closes([100.8, 101, 100.9], first=100.8), (100.9, 102.5, 100.8, 101.0, 900_000)])
    s = sig_of(ctx(g, d=daily(high=110, low=90)))
    assert (s.code, s.state) == ('orh_testing', 'forming')


def test_volume_may_confirm_within_two_bars_but_not_later():
    assert sig_of(orb(101.6, 101.8, 102, vols=[100_000, 100_000, 300_000])).state == 'confirmed'
    assert sig_of(orb(101.6, 101.8, 102, 102.2, vols=[100_000] * 3 + [300_000])).state == 'forming'


def test_retest_held_and_failed_breakout():
    s = sig_of(orb(101.8, 102, 101.2, 101.9, vols=[300_000] + [100_000] * 3))
    assert (s.code, s.state) == ('orh_retest', 'confirmed')
    f = sig_of(orb(101.8, 100.9, 101.02, vols=[300_000, 100_000, 100_000]))
    assert (f.code, f.state, f.direction) == ('orh_failed', 'failed', 'bearish')


def test_no_opening_range_level_before_the_range_is_complete():
    c = ctx(day(closes([101, 103], v=[100_000, 900_000], first=101)), d=daily(high=110, low=90))
    assert c.level('orh') is None and sig_of(c) is None


def test_gapping_over_a_level_is_not_a_breakout_of_it():
    c = ctx(day(closes([104, 104.1, 104.0], v=100_000, first=104)), d=daily(high=102, low=98))
    assert sig_of(c) is None


def test_prev_day_high_and_bearish_breakdown():
    s = sig_of(ctx(day(closes([101.5, 101.6, 101.5, 102.6], v=[100_000] * 3 + [400_000]))))
    assert s.state == 'confirmed' and s.level.kind in ('orh', 'pdh')
    b = sig_of(ctx(day(closes([99.2, 99, 99.1, 98.4], v=[100_000] * 3 + [400_000])), d=daily(high=110, low=90)))
    assert (b.code, b.direction) == ('orl_breakdown', 'bearish')


def test_premarket_high_breakout():
    g = day(closes([100.2, 100.4], v=100_000, first=100))
    g[40] = 101, 103, 101, 102, 50_000, 102
    g[OPEN_SLOT + 2:OPEN_SLOT + 5] = day(closes([101, 102.6, 103.4], v=[100_000, 100_000, 400_000],
                                                first=100.4))[OPEN_SLOT:OPEN_SLOT + 3]
    c = ctx(g, d=daily(high=110, low=90))
    assert c.level('pmh').price == 103
    s = sig_of(c)
    assert s.state == 'confirmed'
    assert breakout.track(c, 103, 1, 0, S).confirmed == 4


def test_breakouts_go_stale():
    assert sig_of(orb(101.8, *[103 + i * 0.1 for i in range(14)], vols=[300_000] + [100_000] * 14)) is None


def test_multi_day_resistance_breakout():
    d = daily(high=101.2, low=99)
    d.rows[10, 2] = 103  # a lone swing high two weeks ago
    c = ctx(day(closes([102, 102.1, 102, 103.6], v=[100_000] * 3 + [400_000], first=102)), d=d)
    assert any(abs(p - 103) < 0.01 for p in c.daily_swings)
    assert breakout.track(c, 103, 1, 0, S).confirmed == 3


# --- vwap ---
def test_vwap_reclaim():
    c = ctx(day(closes([101, 100, 99.5, 99.4, 99.3, 101.2], v=[100_000] * 5 + [400_000], first=101.5)))
    s = vwap.detect(c, S)
    assert (s.code, s.direction, s.state) == ('vwap_reclaim', 'bullish', 'confirmed')


def test_vwap_breakdown_and_undone_cross():
    down = [99, 100, 100.5, 100.6, 100.7, 98.8]
    c = ctx(day(closes(down, v=[100_000] * 5 + [400_000], first=98.5)))
    assert (vwap.detect(c, S).code, vwap.detect(c, S).state) == ('vwap_breakdown', 'confirmed')
    c = ctx(day(closes([*down, 100.9], v=[100_000] * 5 + [400_000, 100_000], first=98.5)))
    assert vwap.detect(c, S) is None  # closed straight back above


def test_vwap_rejection_and_retest():
    base = closes([100, 99, 98.6, 98.5, 98.4], first=100.5)
    c = ctx(day(base))
    vw = c.vwap
    c = ctx(day([*base, (98.4, vw, 98.3, 98.4, 400_000)]))
    assert (vwap.detect(c, S).code, vwap.detect(c, S).direction) == ('vwap_rejection', 'bearish')
    base = closes([100, 101, 101.4, 101.5, 101.6], first=99.5)
    vw = ctx(day(base)).vwap
    c = ctx(day([*base, (101.6, 101.7, vw, 101.6, 400_000)]))
    assert (vwap.detect(c, S).code, vwap.detect(c, S).state) == ('vwap_retest', 'confirmed')


def test_vwap_extension_is_neutral():
    c = ctx(day(closes([101, 102, 104, 106, 108, 110], first=100)))
    s = vwap.detect(c, S)
    assert (s.code, s.direction, s.state) == ('vwap_extended_up', 'neutral', 'forming')


def test_vwap_resets_at_the_open_unless_premarket_is_included():
    g = day(closes([100, 100], w=0, first=100))
    g[10] = 50, 50, 50, 50, 200_000, 50
    assert ctx(g).vwap == pytest.approx(100)
    assert ctx(g, s=S.model_copy(update={'vwap_include_premarket': True})).vwap == pytest.approx(75)


# --- no look-ahead ---
@pytest.mark.parametrize('name', list(SCANNERS))
def test_future_bars_cannot_change_a_past_signal(name):
    rng = np.random.default_rng(5)
    for _ in range(40):
        cs = list(103 + np.cumsum(rng.normal(0, 0.5, 60)))
        g = day(closes(cs, v=list(rng.uniform(1e5, 6e5, 60))))
        for k in (5, 17, 33):
            cut = g.copy()
            cut[OPEN_SLOT + k:] = np.nan
            cut[OPEN_SLOT + k:, 4] = 0
            a, b = ctx(g, bars=k), ctx(cut, bars=k)
            sa, sb = SCANNERS[name][1](a, S), SCANNERS[name][1](b, S)
            assert repr(sa) == repr(sb) and (a.price, a.vwap, a.rvol, a.levels) == (b.price, b.vwap, b.rvol, b.levels)


# --- plans ---
def test_plan_geometry():
    c = orb(101.6, vols=[300_000])
    p = make_plan(c, sig_of(c), S)
    assert p.invalidation < p.entry_low <= p.entry_high and p.risk_per_share == pytest.approx(p.entry_high - p.invalidation)
    assert all(t.price > p.entry_high for t in p.targets)
    assert [t.r_multiple for t in p.targets if 'projection' in t.label] == [2, 3]
    down = ctx(day(closes([99.2, 99, 99.1, 98.4], v=[100_000] * 3 + [400_000])), d=daily(high=110, low=90))
    q = make_plan(down, sig_of(down), S)
    assert q.invalidation > q.entry_high and all(t.price < q.entry_low for t in q.targets)


def test_plan_flags_a_nearby_obstacle():
    c = ctx(day(closes([100.8, 101, 100.9, 101.6], v=[100_000] * 3 + [300_000], first=100.8)), d=daily(high=102.4, low=90))
    p = make_plan(c, sig_of(c), S)
    assert p.rr < 2 and not p.meets_min_rr


def test_failed_and_neutral_signals_have_no_plan():
    c = ctx(day(closes([101, 102, 104, 106, 108, 110], first=100)))
    assert make_plan(c, vwap.detect(c, S), S) is None


def test_momentum_plan_has_bounded_risk():
    c = ctx(day(closes(UPTREND, v=[200_000] * 15 + [600_000], first=100.5)))
    p = make_plan(c, momentum.detect(c, S), S)
    assert 0.25 * c.atr <= c.price - p.invalidation <= 0.75 * c.atr
