"""Relative volume.

Time-adjusted RVOL = volume so far / average volume by the same minute over prior sessions.
Daily RVOL         = volume so far / average full-day volume (low early in the day by construction).

Premarket is compared with premarket only, and the regular session with the regular session only.
Baselines use split-adjusted volume from the same feed as today's, skip early-close sessions and
sessions with no data, and report how many sessions remain.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .bars import SLOTS5, START_MIN, Grid, V

OPEN_SLOT = (9 * 60 + 30 - START_MIN) // 5
CLOSE_SLOT = (16 * 60 - START_MIN) // 5
MIN_EXPECTED = 1000  # shares; a thinner baseline turns one trade into a huge ratio


def _cum(vol: np.ndarray, lo: int, hi: int) -> np.ndarray:
    v = np.zeros(SLOTS5)
    v[lo:hi] = vol[lo:hi]
    return np.concatenate([[0.0], np.cumsum(v)])


@dataclass(frozen=True)
class Baseline:
    n: int
    slot_mean: np.ndarray  # mean volume per 5-minute slot
    pre: np.ndarray  # cumulative premarket volume at each slot edge
    regular: np.ndarray  # cumulative regular-session volume at each slot edge
    total: float  # mean full-day volume, all sessions

    @classmethod
    def build(cls, days: list[Grid]) -> Baseline:
        """`days` are full (not early-close) prior sessions as 5-minute grids."""
        vols = [g[:, V] for g in days if g[:, V].sum() > 0]
        mean = np.mean(vols, axis=0) if vols else np.zeros(SLOTS5)
        return cls(len(vols), mean, _cum(mean, 0, OPEN_SLOT), _cum(mean, OPEN_SLOT, CLOSE_SLOT), float(mean.sum()))

    def expected(self, minute: int, premarket: bool) -> float:
        """Average cumulative volume `minute` minutes after 04:00, linear within a 5-minute slot."""
        return float(np.interp(minute / 5, np.arange(SLOTS5 + 1), self.pre if premarket else self.regular))

    def ratio(self, volume: float, minute: int, premarket: bool, min_sample: int) -> float | None:
        if self.n < min_sample:
            return None
        e = self.expected(minute, premarket)
        return volume / e if e >= MIN_EXPECTED else None

    def daily(self, volume: float, min_sample: int) -> float | None:
        return volume / self.total if self.n >= min_sample and self.total >= MIN_EXPECTED else None
