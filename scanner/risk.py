"""Educational position-size calculator. It computes numbers; it cannot place trades."""
from __future__ import annotations

import math

from pydantic import BaseModel, Field

RISK_RANGE = (0.25, 0.5)
DAILY_LOSS_RANGE = (1.0, 1.5)


class PositionRequest(BaseModel):
    account_balance: float = Field(gt=0, le=1e12)
    risk_pct: float = Field(gt=0, le=100)
    entry: float = Field(gt=0, le=1e7)
    stop: float = Field(gt=0, le=1e7)
    target: float | None = Field(None, gt=0, le=1e7)


class PositionResult(BaseModel):
    direction: str
    dollar_risk: float
    risk_per_share: float
    shares: int
    position_value: float
    actual_risk: float
    target: float
    potential_reward: float
    rr: float
    daily_loss_limit: tuple[float, float]
    warnings: list[str]


def position_size(q: PositionRequest, min_rr: float = 2.0) -> PositionResult:
    if q.entry == q.stop:
        raise ValueError('Entry and stop must differ')
    d = 1 if q.entry > q.stop else -1
    per = abs(q.entry - q.stop)
    target = q.target if q.target is not None else q.entry + d * min_rr * per
    if (target - q.entry) * d <= 0:
        raise ValueError(f'For a {"long" if d > 0 else "short"}, the target must be on the other side of entry from the stop')
    if target <= 0:
        raise ValueError('The projected target is below zero; enter a target')
    budget = q.account_balance * q.risk_pct / 100
    shares = math.floor(budget / per + 1e-9)
    value, rr = shares * q.entry, abs(target - q.entry) / per
    warn = []
    if q.risk_pct > RISK_RANGE[1]:
        warn.append(f'Risk of {q.risk_pct:g}% is above the {RISK_RANGE[0]}-{RISK_RANGE[1]}% guideline')
    if q.risk_pct >= DAILY_LOSS_RANGE[0]:
        warn.append('One losing trade would reach the suggested daily loss limit')
    if rr < min_rr - 1e-9:
        warn.append(f'Reward/risk of {rr:.2f} is below the {min_rr:g}:1 minimum')
    if shares == 0:
        warn.append('The risk budget is smaller than the risk on one share')
    if value > q.account_balance:
        warn.append(f'Position is {value / q.account_balance:.1f}x the account, so it would need margin')
    return PositionResult(
        direction='long' if d > 0 else 'short', dollar_risk=budget, risk_per_share=per, shares=shares, position_value=value,
        actual_risk=shares * per, target=target, potential_reward=shares * abs(target - q.entry), rr=rr,
        daily_loss_limit=(q.account_balance * DAILY_LOSS_RANGE[0] / 100, q.account_balance * DAILY_LOSS_RANGE[1] / 100),
        warnings=warn)
