"""Market sessions from Alpaca's exchange calendar. Never inferred from the server's clock alone."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')
PHASES = {'premarket': 'Premarket', 'regular': 'Market open', 'afterhours': 'After hours', 'closed': 'Market closed',
          'unknown': 'Market status unknown'}


def _hm(s: str) -> time:
    s = s.replace(':', '')
    return time(int(s[:2]), int(s[2:4]))


def minute_of_day(t: datetime) -> int:
    t = t.astimezone(ET)
    return t.hour * 60 + t.minute


@dataclass(frozen=True)
class Session:
    date: date
    open: datetime
    close: datetime
    pre_open: datetime
    post_close: datetime

    @property
    def open_min(self) -> int:
        return minute_of_day(self.open)

    @property
    def close_min(self) -> int:
        return minute_of_day(self.close)

    @property
    def early_close(self) -> bool:
        return self.close_min < 16 * 60


class Calendar:
    """Trading sessions, oldest first. Holidays are simply absent; early closes carry their real close."""

    def __init__(self, sessions: list[Session]):
        self.sessions = sorted(sessions, key=lambda s: s.date)
        self._dates = [s.date for s in self.sessions]

    @classmethod
    def from_alpaca(cls, rows: list[dict[str, Any]]) -> Calendar:
        out = []
        for r in rows:
            d = date.fromisoformat(r['date'])

            def at(t: time, d: date = d) -> datetime:
                return datetime.combine(d, t, ET).astimezone(timezone.utc)
            close = _hm(r['close'])
            # Extended hours end at 17:00 on early closes, 20:00 otherwise.
            default_end = time(17) if close < time(16) else time(20)
            end = _hm(r['session_close']) if r.get('session_close') else default_end
            out.append(Session(d, at(_hm(r['open'])), at(close), at(time(4)), at(min(end, default_end))))
        return cls(out)

    def covers(self, t: datetime) -> bool:
        d = t.astimezone(ET).date()
        return bool(self._dates) and self._dates[0] <= d <= self._dates[-1]

    def on(self, d: date) -> Session | None:
        i = bisect_right(self._dates, d) - 1
        return self.sessions[i] if i >= 0 and self._dates[i] == d else None

    def phase(self, t: datetime) -> str:
        if not self.covers(t):
            return 'unknown'
        s = self.on(t.astimezone(ET).date())
        if s is None or not s.pre_open <= t < s.post_close:
            return 'closed'
        return 'premarket' if t < s.open else 'regular' if t < s.close else 'afterhours'

    def current_or_last(self, t: datetime) -> Session | None:
        """The session in progress, or the latest one that has begun its premarket."""
        started = [s for s in self.sessions if s.pre_open <= t]
        return started[-1] if started else None

    def before(self, d: date, n: int) -> list[Session]:
        return [s for s in self.sessions if s.date < d][-n:]

    def next_open(self, t: datetime) -> datetime | None:
        return next((s.open for s in self.sessions if s.open > t), None)

    def expires_soon(self, t: datetime) -> bool:
        return not self.sessions or self._dates[-1] < t.astimezone(ET).date() + timedelta(days=7)
