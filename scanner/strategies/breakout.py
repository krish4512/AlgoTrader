"""Breakouts of named levels, confirmed only by a 5-minute close beyond the level on expanding volume."""
from __future__ import annotations

from dataclasses import dataclass, replace

from ..bars import C, H, L, O
from ..config import Settings
from ..context import Context, Level, Quick
from ..rvol import OPEN_SLOT
from .common import Check, Evidence, Signal, gate, volume_evidence

UP = ('orh', 'pmh', 'pdh')
DOWN = ('orl', 'pml', 'pdl')
SHORT = {'orh': 'Opening range', 'orl': 'Opening range', 'pmh': 'Premarket high', 'pml': 'Premarket low',
         'pdh': 'Prev day high', 'pdl': 'Prev day low', 'resistance': 'Resistance', 'support': 'Support'}
CONFIRM_WITHIN = 2  # bars after the break in which volume may still confirm it


def filters(ctx: Context | Quick, s: Settings) -> list[Check]:
    return [*gate(ctx, s, s.min_rvol),
            Check(f'Move beyond {s.brk_min_change_pct:g}%', abs(ctx.change_pct) > s.brk_min_change_pct)]


@dataclass
class Track:
    broke: int | None = None  # bar that closed beyond the level
    confirmed: int | None = None  # bar whose volume confirmed it
    retest: int | None = None  # latest bar that came back to the level and held
    failed: int | None = None  # bar that closed back through the level
    poke: int | None = None  # latest bar that traded through without closing beyond


def track(ctx: Context, price: float, d: int, start: int, s: Settings) -> Track:
    """Walk closed candles from `start`. `d` is +1 for a break upward, -1 downward (prices are mirrored)."""
    b = ctx.bars
    o, c = b[:, O] * d, b[:, C] * d
    far, near = (b[:, H], b[:, L]) if d > 0 else (-b[:, L], -b[:, H])
    lvl, buf = price * d, price * s.brk_buffer_pct / 100
    t = Track()
    for i in range(start, len(b)):
        if t.broke is None:
            # A stock that gaps past the level and stays there never crossed it: not a breakout.
            before = c[i - 1] if i > start else o[i]
            if before <= lvl and c[i] > lvl + buf:
                t = Track(broke=i)
            elif far[i] > lvl >= c[i]:
                t.poke = i
        elif c[i] < lvl - buf:
            t = Track(failed=i)
            continue
        elif near[i] <= lvl + s.vwap_touch_atr * ctx.atr and c[i] > lvl:
            t.retest = i
        if t.broke is not None and t.confirmed is None and i - t.broke <= CONFIRM_WITHIN and c[i] > lvl + buf \
                and (ctx.expansion(i) or 0) >= s.volume_confirm_mult:
            t.confirmed = i
    return t


def detect(ctx: Context, s: Settings) -> Signal | None:
    if not len(ctx.bars):
        return None
    d = 1 if ctx.change_pct > 0 else -1
    word, noun = ('bullish', 'breakout') if d > 0 else ('bearish', 'breakdown')
    found: list[tuple[int, int, int, Signal]] = []
    swing = Level('Multi-day resistance', 'resistance', 0) if d > 0 else Level('Multi-day support', 'support', 0)
    watched = [[x for x in ctx.levels if x.kind == k] for k in (UP if d > 0 else DOWN)]
    tol = 0.15 * ctx.atr
    named = [x.price for group in watched for x in group]
    watched.append([replace(swing, price=p) for p in ctx.daily_swings if all(abs(p - q) > tol for q in named)])
    for rank, group in enumerate(watched):
        for lvl in group:
            kind = lvl.kind
            if ctx.premarket and kind in ('pmh', 'pml'):
                continue  # still being formed
            first = OPEN_SLOT + s.opening_range_minutes // 5 if kind in ('orh', 'orl') else 0
            start = int((ctx.slots < first).sum())
            t = track(ctx, lvl.price, d, start, s)
            name = SHORT[kind]
            close_ev = Evidence('Candle close beyond level', t.broke is not None,
                                f'{lvl.name} {lvl.price:.2f}, last 5-minute close {ctx.bars[-1, C]:.2f}')

            def add(order: int, bar: int, code: str, label: str, way: str, state: str, *ev: Evidence,
                    lvl=lvl, rank=rank, kind=kind) -> None:  # type: ignore[no-untyped-def]
                found.append((order, ctx.age(bar), rank,
                              Signal('breakout', f'{kind}_{code}', label, way, state, bar, lvl, list(ev))))
            if t.broke is not None:
                vol = volume_evidence(ctx, t.confirmed if t.confirmed is not None else t.broke, s)
                if t.confirmed is None:
                    if ctx.age(t.broke) <= s.brk_max_age_bars:
                        add(2, t.broke, 'unconfirmed', f'{name} {noun}, volume not confirmed', word, 'forming', close_ev, vol)
                elif t.retest is not None and t.retest > t.confirmed and ctx.age(t.retest) <= s.brk_max_age_bars:
                    add(0, t.retest, 'retest', f'{name} {noun}, retest held', word, 'confirmed', close_ev, vol,
                        Evidence('Retest held', True, f'Returned to {lvl.price:.2f} and closed beyond it'))
                elif ctx.age(t.confirmed) <= s.brk_max_age_bars:
                    add(0, t.confirmed, noun, f'{name} {noun}', word, 'confirmed', close_ev, vol)
            elif t.failed is not None and ctx.age(t.failed) <= s.brk_max_age_bars:
                add(3, t.failed, 'failed', f'Failed {name.lower()} {noun}', 'bearish' if d > 0 else 'bullish', 'failed',
                    Evidence('Candle close beyond level', False, f'Closed back through {lvl.name} {lvl.price:.2f}'))
            elif t.poke is not None and ctx.age(t.poke) <= 1:
                add(2, t.poke, 'testing', f'Testing {name.lower()}', word, 'forming', close_ev)
    # Confirmed first, then forming, then failed; newest first; then by how closely traders watch the level.
    return min(found, key=lambda f: f[:3])[3] if found else None
