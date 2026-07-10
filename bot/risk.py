from __future__ import annotations

from bot.config import BotConfig
from bot.models import Position, SymbolFilter, TradeSignal


class RiskManager:
    def __init__(self, cfg: BotConfig):
        self.cfg = cfg
        self.start_of_day_equity: float | None = None
        self.realized_pnl_today = 0.0
        self.consecutive_losses = 0
        self.entries_today = 0
        self.day_bucket: int | None = None

    def ensure_day(self, day_bucket: int | None, equity: float) -> None:
        if day_bucket is None:
            if self.start_of_day_equity is None:
                self.start_of_day_equity = equity
            return
        if self.day_bucket != day_bucket:
            self.day_bucket = day_bucket
            self.start_of_day_equity = equity
            self.realized_pnl_today = 0.0
            self.consecutive_losses = 0
            self.entries_today = 0
        elif self.start_of_day_equity is None:
            self.start_of_day_equity = equity

    def can_open_new_position(
        self,
        equity: float,
        open_positions: list[Position],
        day_bucket: int | None = None,
        direction: str | None = None,
    ) -> bool:
        self.ensure_day(day_bucket, equity)
        if len(open_positions) >= self.cfg.max_concurrent_positions:
            return False
        max_daily_entries = max(0, int(getattr(self.cfg, "max_daily_entries", 0)))
        if max_daily_entries > 0 and self.entries_today >= max_daily_entries:
            return False
        max_same_direction = max(0, int(getattr(self.cfg, "max_same_direction_positions", 0)))
        if direction in {"LONG", "SHORT"} and max_same_direction > 0:
            same_direction = sum(1 for position in open_positions if position.direction == direction)
            if same_direction >= max_same_direction:
                return False
        if self.realized_pnl_today <= -self.start_of_day_equity * self.cfg.daily_max_loss_pct:
            return False
        if self.consecutive_losses >= 3:
            return False
        return True

    def size_position(
        self,
        equity: float,
        signal: TradeSignal,
        symbol_filter: SymbolFilter,
        open_positions: list[Position] | None = None,
    ) -> float:
        risk_pct = self.cfg.a_grade_risk_pct if signal.score.grade == "A" else self.cfg.b_grade_risk_pct
        if equity <= 0 or signal.entry_price <= 0 or self.cfg.max_leverage <= 0 or risk_pct <= 0:
            return 0.0
        risk_budget = equity * risk_pct
        stop_distance = abs(signal.entry_price - signal.stop_price)
        if stop_distance <= 0:
            return 0.0
        raw_quantity = risk_budget / stop_distance
        positions = list(open_positions or [])
        open_notional = sum(max(0.0, position.entry_price * position.quantity) for position in positions)
        remaining_notional = max(0.0, equity * self.cfg.max_leverage - open_notional)
        max_notional_quantity = remaining_notional / signal.entry_price
        quantity = min(raw_quantity, max_notional_quantity)
        portfolio_risk_pct = max(0.0, float(getattr(self.cfg, "max_portfolio_risk_pct", 0.0)))
        current_portfolio_risk = sum(_position_stop_risk(position) for position in positions)
        max_portfolio_risk = equity * portfolio_risk_pct
        if portfolio_risk_pct > 0:
            remaining_portfolio_risk = max(0.0, max_portfolio_risk - current_portfolio_risk)
            quantity = min(quantity, remaining_portfolio_risk / stop_distance)
        rounded = symbol_filter.round_quantity(quantity + 1e-9)
        if not symbol_filter.valid_notional(rounded, signal.entry_price):
            return 0.0
        if rounded * signal.entry_price > equity * self.cfg.max_leverage * 1.000001:
            return 0.0
        if rounded * stop_distance > risk_budget * 1.000001:
            return 0.0
        if portfolio_risk_pct > 0 and current_portfolio_risk + rounded * stop_distance > max_portfolio_risk * 1.000001:
            return 0.0
        return rounded

    def mark_position_opened(self) -> None:
        self.entries_today += 1

    def mark_realized_pnl(self, pnl: float) -> None:
        self.realized_pnl_today += pnl
        if pnl < 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0


def _position_stop_risk(position: Position) -> float:
    entry_basis = float(position.reference_entry_price or position.entry_price)
    if position.direction == "LONG":
        distance = max(0.0, entry_basis - position.stop_price)
    else:
        distance = max(0.0, position.stop_price - entry_basis)
    return distance * position.quantity
