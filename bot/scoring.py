from __future__ import annotations

from bot.config import BotConfig
from bot.crowding import crowding_penalty
from bot.models import Candidate, Direction, ScoreBreakdown, SignalGrade


def score_candidate(cfg: BotConfig, candidate: Candidate, direction: Direction, market_regime: str) -> ScoreBreakdown:
    sign = 1 if direction == "LONG" else -1
    factors: dict[str, float] = {}
    penalties: dict[str, float] = {}

    momentum = max(0.0, sign * candidate.change_15m)
    factors["price_momentum"] = min(25.0, momentum * 250.0)
    factors["volume_strength"] = min(15.0, max(0.0, candidate.volume_ratio_5m - 1.0) * 7.5)
    factors["breakout_quality"] = 10.0 if sign * candidate.change_5m > 0 else 0.0
    factors["open_interest"] = min(15.0, max(0.0, candidate.oi_change) * 500.0) if cfg.enable_open_interest_factor else 0.0
    factors["taker_flow"] = _taker_flow_points(candidate.taker_buy_sell_ratio, direction) if cfg.enable_taker_flow_factor else 0.0
    factors["market_regime"] = _market_regime_points(direction, market_regime) if cfg.enable_market_regime_filter else 0.0
    factors["basket_leader"] = 10.0 if cfg.enable_narrative_basket_factor and candidate.is_basket_leader else 0.0

    if cfg.enable_crowding_filter:
        crowding = crowding_penalty(cfg, candidate, direction)
        if crowding < 0:
            penalties["crowding"] = crowding
    if abs(candidate.change_5m) > 0.08 and candidate.volume_ratio_5m < 2.0:
        penalties["thin_fast_move"] = -6.0

    total = int(round(sum(factors.values()) + sum(penalties.values())))
    total = max(0, min(100, total))
    return ScoreBreakdown(total=total, grade=_grade(cfg, total), factors=factors, penalties=penalties)


def _taker_flow_points(taker_buy_sell_ratio: float, direction: Direction) -> float:
    if taker_buy_sell_ratio <= 0:
        return 0.0
    taker_support = taker_buy_sell_ratio if direction == "LONG" else 1.0 / taker_buy_sell_ratio
    return min(10.0, max(0.0, taker_support - 1.0) * 10.0)


def _market_regime_points(direction: Direction, market_regime: str) -> float:
    if market_regime == "STRONG" and direction == "LONG":
        return 10.0
    if market_regime == "WEAK" and direction == "SHORT":
        return 10.0
    if market_regime == "RANGE":
        return 3.0
    if market_regime == "DOWNSIDE_RISK" and direction == "LONG":
        return -10.0
    if market_regime == "UPSIDE_SQUEEZE" and direction == "SHORT":
        return -10.0
    return 5.0


def _grade(cfg: BotConfig, total: int) -> SignalGrade:
    if total >= cfg.a_grade_score:
        return "A"
    if total >= cfg.b_grade_score:
        return "B"
    if total >= 60:
        return "C"
    return "IGNORE"
