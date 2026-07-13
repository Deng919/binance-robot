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
        self.position_realized_pnl: dict[str, float] = {}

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
        if equity <= self.start_of_day_equity * (1.0 - self.cfg.daily_max_loss_pct):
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
        mark_prices: dict[str, float] | None = None,
    ) -> float:
        risk_pct = self.cfg.a_grade_risk_pct if signal.score.grade == "A" else self.cfg.b_grade_risk_pct
        if equity <= 0 or signal.entry_price <= 0 or self.cfg.max_leverage <= 0 or risk_pct <= 0:
            return 0.0
        risk_budget = equity * risk_pct
        entry_order_type = str(self.cfg.entry_order_type).upper()
        exit_order_type = str(self.cfg.exit_order_type).upper()
        fallback_pct = max(0.0, self.cfg.fallback_spread_cost_pct) + max(0.0, self.cfg.fallback_slippage_pct)
        entry_fill_price = signal.entry_price
        if entry_order_type == "MARKET":
            entry_fill_price *= 1 + fallback_pct if signal.direction == "LONG" else 1 - fallback_pct
        stop_exit_price = signal.stop_price
        if exit_order_type == "MARKET":
            stop_exit_price *= 1 - fallback_pct if signal.direction == "LONG" else 1 + fallback_pct
        stop_distance = (
            max(0.0, entry_fill_price - signal.stop_price)
            if signal.direction == "LONG"
            else max(0.0, signal.stop_price - entry_fill_price)
        )
        if stop_distance <= 0:
            return 0.0
        entry_fee_rate = self.cfg.maker_fee_pct if entry_order_type == "LIMIT" else self.cfg.taker_fee_pct
        exit_fee_rate = self.cfg.maker_fee_pct if exit_order_type == "LIMIT" else self.cfg.taker_fee_pct
        risk_per_unit = (
            stop_distance
            + entry_fill_price * max(0.0, entry_fee_rate)
            + stop_exit_price * max(0.0, exit_fee_rate)
        )
        if risk_per_unit <= 0:
            return 0.0
        raw_quantity = risk_budget / risk_per_unit
        positions = list(open_positions or [])
        marks = mark_prices or {}
        open_notional = sum(
            max(0.0, float(marks.get(position.symbol, position.entry_price)) * position.quantity)
            for position in positions
        )
        remaining_notional = max(0.0, equity * self.cfg.max_leverage - open_notional)
        max_notional_quantity = remaining_notional / signal.entry_price
        quantity = min(raw_quantity, max_notional_quantity)
        portfolio_risk_pct = max(0.0, float(getattr(self.cfg, "max_portfolio_risk_pct", 0.0)))
        current_portfolio_risk = sum(_position_stop_risk(position) for position in positions)
        max_portfolio_risk = equity * portfolio_risk_pct
        if portfolio_risk_pct > 0:
            remaining_portfolio_risk = max(0.0, max_portfolio_risk - current_portfolio_risk)
            quantity = min(quantity, remaining_portfolio_risk / risk_per_unit)
        rounded = symbol_filter.round_quantity(quantity + 1e-9)
        if not symbol_filter.valid_notional(rounded, signal.entry_price):
            return 0.0
        if rounded * signal.entry_price > equity * self.cfg.max_leverage * 1.000001:
            return 0.0
        if rounded * risk_per_unit > risk_budget * 1.000001:
            return 0.0
        if portfolio_risk_pct > 0 and current_portfolio_risk + rounded * risk_per_unit > max_portfolio_risk * 1.000001:
            return 0.0
        return rounded

    def available_risk_budget(
        self,
        equity: float,
        signal: TradeSignal,
        open_positions: list[Position] | None = None,
    ) -> float:
        if equity <= 0:
            return 0.0
        risk_pct = self.cfg.a_grade_risk_pct if signal.score.grade == "A" else self.cfg.b_grade_risk_pct
        per_trade_budget = max(0.0, equity * risk_pct)
        portfolio_risk_pct = max(0.0, float(getattr(self.cfg, "max_portfolio_risk_pct", 0.0)))
        if portfolio_risk_pct <= 0:
            return per_trade_budget
        current_risk = sum(_position_stop_risk(position) for position in open_positions or [])
        remaining_portfolio_budget = max(0.0, equity * portfolio_risk_pct - current_risk)
        return min(per_trade_budget, remaining_portfolio_budget)

    def mark_position_opened(self) -> None:
        self.entries_today += 1

    def mark_realized_pnl(
        self,
        pnl: float,
        position_key: str | None = None,
        position_closed: bool = True,
    ) -> None:
        self.realized_pnl_today += pnl
        outcome = pnl
        if position_key is not None:
            accumulated = self.position_realized_pnl.get(position_key, 0.0) + pnl
            if not position_closed:
                self.position_realized_pnl[position_key] = accumulated
                return
            outcome = accumulated
            self.position_realized_pnl.pop(position_key, None)
        if outcome < 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0


def _position_stop_risk(position: Position) -> float:
    entry_basis = float(position.entry_price)
    if position.direction == "LONG":
        distance = max(0.0, entry_basis - position.stop_price)
    else:
        distance = max(0.0, position.stop_price - entry_basis)
    return distance * position.quantity
