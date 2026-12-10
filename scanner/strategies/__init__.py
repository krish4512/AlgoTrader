"""The three scanners. Each takes a Context and returns at most one Signal; none depends on another."""
from __future__ import annotations

from collections.abc import Callable

from ..config import Settings
from ..context import Context, Quick
from . import breakout, momentum, vwap
from .common import Check, Evidence, Signal, gate

SCANNERS: dict[str, tuple[Callable[[Context | Quick, Settings], list[Check]], Callable[[Context, Settings], Signal | None]]] = {
    'momentum': (momentum.filters, momentum.detect),
    'breakout': (breakout.filters, breakout.detect),
    'vwap': (vwap.filters, vwap.detect),
}


def scan(name: str, ctx: Context, s: Settings) -> Signal | None:
    filters, detect = SCANNERS[name]
    return detect(ctx, s) if all(c.ok for c in filters(ctx, s)) else None


__all__ = ['SCANNERS', 'Check', 'Evidence', 'Signal', 'gate', 'scan']
