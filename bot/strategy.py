from __future__ import annotations

from bot.config import BotConfig
from bot.models import TradeSignal


def should_enter_signal(cfg: BotConfig, signal: TradeSignal) -> bool:
    return should_enter_signal_for_regime(cfg, signal, market_regime=None)


def should_enter_signal_for_regime(cfg: BotConfig, signal: TradeSignal, market_regime: str | None) -> bool:
    return signal_reject_reason(cfg, signal, market_regime) is None


def signal_reject_reason(cfg: BotConfig, signal: TradeSignal, market_regime: str | None) -> str | None:
    min_score = (
        int(getattr(cfg, "min_range_reversion_score", cfg.min_entry_score))
        if signal.entry_mode == "RANGE_REVERSION"
        else cfg.min_entry_score
    )
    if signal.entry_mode == "NONE":
        return "entry_mode_none"
    if cfg.require_strong_regime_alignment and market_regime is not None and not _regime_aligned(signal, market_regime):
        return "market_regime_not_aligned"
    if signal.score.total < min_score:
        return "score_below_min"
    if signal.score.grade not in {"A", "B"}:
        return "grade_not_tradeable"
    if signal.entry_mode == "BREAK_RETEST" and not _grade_meets(signal.score.grade, cfg.min_break_retest_grade):
        return "break_retest_grade_too_low"
    return None


def _regime_aligned(signal: TradeSignal, market_regime: str) -> bool:
    if signal.entry_mode == "RANGE_REVERSION":
        return market_regime == "RANGE"
    if signal.direction == "LONG":
        if market_regime == "UPSIDE_SQUEEZE":
            return signal.entry_mode == "BREAK_RETEST" and _grade_meets(signal.score.grade, "A")
        return market_regime == "STRONG"
    return market_regime in {"WEAK", "DOWNSIDE_RISK"}


def _grade_meets(actual: str, minimum: str) -> bool:
    ranks = {"IGNORE": 0, "C": 1, "B": 2, "A": 3}
    return ranks.get(actual, 0) >= ranks.get(str(minimum).upper(), ranks["A"])
