from datetime import date, datetime, timezone

import numpy as np
import pytest

from scanner import indicators as ta
from scanner.bars import VW, C, H, L, O, V, daily_rows, empty, fold, locate, pack, put, resample, slot_time, unpack
from scanner.rvol import OPEN_SLOT, Baseline
from scanner.sessions import ET, Calendar

# StockCharts' published RSI worked example
RSI_IN = [44.3389, 44.0902, 44.1497, 43.6124, 44.3278, 44.8264, 45.0955, 45.4245, 45.8433, 46.0826, 45.8931, 46.0328, 45.6140,
          46.2820, 46.2820, 46.0028, 46.0328, 46.4116, 46.2222, 45.6439]


def test_rsi_matches_published_example():
    out = ta.rsi(np.array(RSI_IN))
    assert np.isnan(out[:14]).all()
    assert out[14:] == pytest.approx([70.53, 66.32, 66.55, 69.41, 66.36, 57.97], abs=0.05)


def test_rsi_edges():
    assert ta.rsi(np.arange(20.0))[-1] == 100
    assert ta.rsi(np.arange(20.0)[::-1])[-1] == 0
    assert ta.rsi(np.full(20, 5.0))[-1] == 50


def test_ema_and_macd_by_hand():
    assert ta.ema(np.array([1.0, 2, 3, 4]), 3)[2:] == pytest.approx([2, 3])  # SMA seed 2, then 2 + 0.5*(4-2)
    line, sig, hist = ta.macd(np.linspace(1, 100, 100))
    assert line[-1] == pytest.approx(7, abs=0.01)  # a ramp lags by (26-12)/2 steps
    assert hist[-1] == pytest.approx(0, abs=0.01) and np.isnan(sig[32]) and np.isfinite(sig[33])


def test_atr_uses_previous_close():
    # A gap: range is 1 but true range is 10
    h, l, c = np.full(16, 11.0), np.full(16, 10.0), np.full(16, 10.5)
    assert ta.atr(h, l, c)[-1] == 1
    h[-1], l[-1], c[-1] = 21, 20, 20.5
    assert ta.atr(h, l, c)[-1] == pytest.approx((13 * 1 + 10.5) / 14)


def test_swings_do_not_use_bars_after_the_end():
    h = np.array([1, 2, 5, 2, 1, 9.0])
    assert ta.swings(h, -h)[0] == [2]  # the 9 is not a swing until two later bars exist


def test_bars_land_in_eastern_time_across_dst():
    assert locate('2026-12-08T14:30:00Z') == (date(2026, 12, 8), 330)  # EST: 9:30
    assert locate('2026-07-08T13:30:00Z') == (date(2026, 7, 8), 330)  # EDT: 9:30
    assert locate('2026-12-09T00:59:00Z') == (date(2026, 12, 8), 959)  # 19:59 belongs to the 8th
    assert slot_time(date(2026, 7, 8), 330) == datetime(2026, 7, 8, 13, 30, tzinfo=timezone.utc)


def test_resample_keeps_ohlcv_and_exact_vwap():
    g = empty(1)
    g[0] = 10, 12, 9, 11, 100, 10
    g[3] = 11, 15, 11, 14, 300, 14
    x = resample(g, 5)
    assert list(x[0]) == [10, 15, 9, 14, 400, 13]
    assert x[1, V] == 0 and np.isnan(x[1, C])


def test_fold_ignores_out_of_session_and_empty_bars():
    out = {}
    bar = {'o': 1, 'h': 2, 'l': 1, 'c': 2, 'v': 10, 'vw': 1.5}
    fold({'A': [{**bar, 't': '2026-12-08T14:30:00Z'}, {**bar, 't': '2026-12-08T08:30:00Z'},
                {**bar, 'v': 0, 't': '2026-12-08T14:35:00Z'}]}, out, 5)
    g = out[('A', date(2026, 12, 8))]
    assert g[:, V].sum() == 10 and g[OPEN_SLOT, VW] == 1.5


def test_pack_roundtrip():
    g = empty(5)
    put(g, 330, 5, {'o': 499.99, 'h': 500.01, 'l': 499.95, 'c': 500, 'v': 123_456_789, 'vw': 499.9812})
    r = unpack(pack(g))
    assert r[OPEN_SLOT, [O, H, L, C, VW]] == pytest.approx([499.99, 500.01, 499.95, 500, 499.9812], abs=1e-4)
    assert r[OPEN_SLOT, V] == pytest.approx(123_456_789, rel=1e-6) and np.isnan(r[0, C])


def test_daily_rows_empty():
    assert daily_rows([]).shape == (0, 6)


# --- relative volume ---
def vol_day(pre: float, regular: float, post: float = 0):
    g = empty(5)
    g[:OPEN_SLOT, V], g[OPEN_SLOT:144, V], g[144:, V] = pre, regular, post
    return g


def test_rvol_compares_with_the_same_time_of_day():
    b = Baseline.build([vol_day(10_000, 100_000)] * 20)
    half_hour = OPEN_SLOT * 5 + 30
    assert b.expected(half_hour, False) == 600_000  # six slots; premarket volume excluded
    assert b.ratio(1_200_000, half_hour, False, 10) == 2
    # The naive ratio would call the same stock dead: it has traded only 14% of a normal day
    assert b.daily(1_200_000, 10) == pytest.approx(1_200_000 / (66 * 10_000 + 78 * 100_000))
    assert b.ratio(250_000, half_hour - 28, False, 10) == pytest.approx(250_000 / 40_000)  # 2 minutes in: interpolated


def test_rvol_premarket_uses_premarket_only():
    b = Baseline.build([vol_day(10_000, 100_000)] * 20)
    assert b.ratio(1_320_000, OPEN_SLOT * 5, True, 10) == 2


def test_rvol_missing_sessions_reduce_the_sample_and_can_invalidate_it():
    days = [vol_day(0, 100_000)] * 9 + [empty(5)] * 11
    b = Baseline.build(days)
    assert b.n == 9 and b.expected(OPEN_SLOT * 5 + 5, False) == 100_000  # empty days are not averaged in as zero
    assert b.ratio(1e6, 400, False, 10) is None and b.ratio(1e6, 400, False, 5) is not None
    assert Baseline.build([]).ratio(1e6, 400, False, 1) is None


def test_rvol_refuses_a_trivial_baseline():
    assert Baseline.build([vol_day(1, 100_000)] * 20).ratio(5_000, 60, True, 10) is None


# --- sessions ---
CAL = Calendar.from_alpaca([
    {'date': '2026-11-25', 'open': '09:30', 'close': '16:00', 'session_open': '0400', 'session_close': '2000'},
    {'date': '2026-11-27', 'open': '09:30', 'close': '13:00', 'session_open': '0400', 'session_close': '1700'},
    {'date': '2026-11-30', 'open': '09:30', 'close': '16:00'},
])


@pytest.mark.parametrize('when,phase', [
    ('2026-11-25 03:59', 'closed'), ('2026-11-25 04:00', 'premarket'), ('2026-11-25 09:29', 'premarket'),
    ('2026-11-25 09:30', 'regular'), ('2026-11-25 15:59', 'regular'), ('2026-11-25 16:00', 'afterhours'),
    ('2026-11-25 20:00', 'closed'), ('2026-11-26 11:00', 'closed'),  # Thanksgiving, a Thursday
    ('2026-11-27 12:59', 'regular'), ('2026-11-27 13:00', 'afterhours'), ('2026-11-27 17:00', 'closed'),
    ('2026-11-28 11:00', 'closed'), ('2027-03-01 11:00', 'unknown'),
])
def test_phase(when, phase):
    assert CAL.phase(datetime.fromisoformat(when).replace(tzinfo=ET)) == phase


def test_calendar_lookups():
    t = datetime(2026, 11, 26, 12, tzinfo=ET)
    assert CAL.current_or_last(t).date == date(2026, 11, 25)
    assert CAL.next_open(t) == datetime(2026, 11, 27, 9, 30, tzinfo=ET)
    assert CAL.on(date(2026, 11, 27)).early_close and not CAL.on(date(2026, 11, 30)).early_close
    assert [s.date.day for s in CAL.before(date(2026, 11, 30), 5)] == [25, 27]
