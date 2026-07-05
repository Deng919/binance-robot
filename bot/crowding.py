from __future__ import annotations

from bot.config import BotConfig
from bot.models import Candidate, Direction


def crowding_penalty(cfg: BotConfig, candidate: Candidate, direction: Direction) -> float:
    penalty = 0.0
    valid_long_short_threshold = cfg.extreme_long_short_ratio > 0
    if direction == "LONG":
        if candidate.funding_rate >= cfg.extreme_funding_rate_abs:
            penalty -= 8
        if valid_long_short_threshold and candidate.long_short_ratio >= cfg.extreme_long_short_ratio:
            penalty -= 8
        if candidate.taker_buy_sell_ratio < 1.0:
            penalty -= 4
    else:
        if candidate.funding_rate <= -cfg.extreme_funding_rate_abs:
            penalty -= 8
        if valid_long_short_threshold and candidate.long_short_ratio <= 1.0 / cfg.extreme_long_short_ratio:
            penalty -= 8
        if candidate.taker_buy_sell_ratio > 1.0:
            penalty -= 4
    return penalty
