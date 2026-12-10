"""Momentum: a large move on heavy volume, graded by how many independent facts support it."""
from __future__ import annotations

from ..config import Settings
from ..context import Context, Quick
from .common import Check, Evidence, Signal, ema_stack, gate, structure, volume_evidence, vwap_side


def filters(ctx: Context | Quick, s: Settings) -> list[Check]:
    need = s.mom_min_volume * (s.pre_volume_factor if ctx.premarket else 1)
    return [*gate(ctx, s, s.mom_min_rvol),
            Check(f'Move beyond {s.mom_min_change_pct:g}%', abs(ctx.change_pct) > s.mom_min_change_pct),
            Check(f'Current volume > {need:,.0f}', ctx.volume > need)]


def detect(ctx: Context, s: Settings) -> Signal | None:
    n = len(ctx.bars)
    if not n:
        return None
    d = 1 if ctx.change_pct > 0 else -1
    word, trend = ('bullish', 'higher highs and higher lows') if d > 0 else ('bearish', 'lower highs and lower lows')

    def agrees(v: int | None) -> bool | None:
        return None if v is None else v == d
    ema, side, shape = ema_stack(ctx), vwap_side(ctx), structure(ctx)
    best = max(range(max(0, n - 3), n), key=lambda i: ctx.expansion(i) or 0)
    rsi_ok = None if ctx.rsi is None else (55 <= ctx.rsi <= 80 if d > 0 else 20 <= ctx.rsi <= 45)
    ev = [
        Evidence('EMA alignment', agrees(ema), 'Not enough bars' if ema is None else
                 f'EMA 9/20/50 at {ctx.ema9:.2f} / {ctx.ema20:.2f} / {ctx.ema50:.2f}'),
        Evidence('VWAP alignment', agrees(side), 'No VWAP yet' if ctx.vwap is None else
                 f'Price {ctx.price:.2f} vs VWAP {ctx.vwap:.2f}'),
        Evidence('Price structure', agrees(shape), 'Too few swings yet' if shape is None else
                 (trend.capitalize() if shape == d else f'No {trend}')),
        volume_evidence(ctx, best, s),
        Evidence('RSI supportive', rsi_ok, 'Not enough bars' if ctx.rsi is None else
                 f'RSI {ctx.rsi:.0f} (wants {"55-80" if d > 0 else "20-45"}; beyond that is stretched)'),
    ]
    ok = sum(e.ok is True for e in ev)
    if ok >= 4 and ev[0].ok and ev[1].ok:
        code, label, state = f'strong_{word}', f'Strong {word} momentum', 'confirmed'
    elif ok >= 3:
        code, label, state = word, f'{word.capitalize()} momentum', 'confirmed'
    else:
        code, label, state = f'{word}_unconfirmed', f'{word.capitalize()} move, unconfirmed', 'forming'
    return Signal('momentum', code, label, word, state, n - 1, None, ev)
