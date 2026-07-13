from __future__ import annotations

from bot.config import BotConfig
from bot.cost_model import CostModel, FeeRates, OrderBook
from bot.models import ClosedTrade, EntryMode, ExitReason, Position, SignalGrade


_STRATEGY_NAMES: dict[str, str] = {
    "DIRECT_BREAKOUT": "breakout",
    "BREAK_RETEST": "break_retest",
    "RANGE_REVERSION": "range_reversion",
    "MEDIUM_TERM_PULLBACK": "medium_term",
    "SECOND_ENTRY_TREND": "second_entry_trend",
}


def _strategy_name_for_entry_mode(entry_mode: EntryMode) -> str:
    return _STRATEGY_NAMES.get(entry_mode, "breakout")


class PaperBroker:
    def __init__(self, cfg: BotConfig, cost_model: CostModel | None = None):
        self.cfg = cfg
        self.cost_model = cost_model or CostModel(
            FeeRates(
                maker=float(getattr(cfg, "maker_fee_pct", cfg.taker_fee_pct)),
                taker=cfg.taker_fee_pct,
            ),
            fallback_spread_cost_pct=float(getattr(cfg, "fallback_spread_cost_pct", 0.0)),
            fallback_slippage_pct=float(getattr(cfg, "fallback_slippage_pct", cfg.max_slippage_pct)),
            funding_interval_hours=int(getattr(cfg, "funding_interval_hours", 8)),
        )
        self.cash = cfg.initial_equity_usdt
        self.positions: dict[str, Position] = {}
        self.closed_trades: list[ClosedTrade] = []

    @property
    def equity(self) -> float:
        return self.cash

    def mark_to_market_equity(self, mark_prices: dict[str, float] | None = None) -> float:
        marks = mark_prices or {}
        unrealized = 0.0
        for symbol, position in self.positions.items():
            mark = marks.get(symbol, position.entry_price)
            if mark <= 0:
                mark = position.entry_price
            if position.direction == "LONG":
                unrealized += (mark - position.entry_price) * position.quantity
            else:
                unrealized += (position.entry_price - mark) * position.quantity
        return self.cash + unrealized

    def open_position(
        self,
        symbol: str,
        direction: str,
        quantity: float,
        price: float,
        stop_price: float,
        grade: SignalGrade,
        entry_mode: EntryMode,
        timestamp: int,
        funding_rate: float = 0.0,
        order_book: OrderBook | None = None,
        order_type: str | None = None,
    ) -> Position:
        if symbol in self.positions:
            raise ValueError(f"position already open for symbol: {symbol}")
        if direction not in {"LONG", "SHORT"}:
            raise ValueError(f"invalid direction: {direction}")
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        if price <= 0:
            raise ValueError("price must be positive")
        if stop_price <= 0:
            raise ValueError("stop_price must be positive")
        side = "BUY" if direction == "LONG" else "SELL"
        fill = self.cost_model.estimate_fill(
            symbol=symbol,
            side=side,
            quantity=quantity,
            reference_price=price,
            order_type=(order_type or str(getattr(self.cfg, "entry_order_type", "MARKET"))).upper(),  # type: ignore[arg-type]
            order_book=order_book,
        )
        self.cash -= fill.fee
        position = Position(
            symbol=symbol,
            direction=direction,  # type: ignore[arg-type]
            quantity=quantity,
            entry_price=fill.price,
            stop_price=stop_price,
            opened_at=timestamp,
            grade=grade,
            entry_mode=entry_mode,
            highest_price=fill.price,
            lowest_price=fill.price,
            reference_entry_price=price,
            entry_fee=fill.fee,
            entry_reference_basis_cost=fill.reference_basis_cost,
            entry_slippage_cost=fill.slippage_cost,
            entry_spread_cost=fill.spread_cost,
            funding_rate=funding_rate,
            entry_order_type=fill.order_type,
            entry_liquidity=fill.liquidity,
            initial_quantity=quantity,
            initial_stop_price=stop_price,
        )
        self.positions[symbol] = position
        return position

    def close_position(
        self,
        symbol: str,
        price: float,
        reason: ExitReason,
        timestamp: int,
        order_book: OrderBook | None = None,
        order_type: str | None = None,
        quantity: float | None = None,
    ) -> ClosedTrade:
        if price <= 0:
            raise ValueError("price must be positive")
        if symbol not in self.positions:
            raise ValueError(f"no open position for symbol: {symbol}")
        position = self.positions[symbol]
        close_quantity = position.quantity if quantity is None else float(quantity)
        if close_quantity <= 0:
            raise ValueError("quantity must be positive")
        if close_quantity > position.quantity * 1.000001:
            raise ValueError("quantity exceeds open position")
        close_quantity = min(close_quantity, position.quantity)
        ratio = close_quantity / position.quantity if position.quantity > 0 else 1.0
        side = "SELL" if position.direction == "LONG" else "BUY"
        fill = self.cost_model.estimate_fill(
            symbol=symbol,
            side=side,
            quantity=close_quantity,
            reference_price=price,
            order_type=(order_type or str(getattr(self.cfg, "exit_order_type", "MARKET"))).upper(),  # type: ignore[arg-type]
            order_book=order_book,
        )
        reference_entry = position.reference_entry_price or position.entry_price
        if position.direction == "LONG":
            gross = (price - reference_entry) * close_quantity
        else:
            gross = (reference_entry - price) * close_quantity
        exit_fee = fill.fee
        entry_fee = position.entry_fee * ratio
        entry_reference_basis_cost = position.entry_reference_basis_cost * ratio
        entry_slippage_cost = position.entry_slippage_cost * ratio
        entry_spread_cost = position.entry_spread_cost * ratio
        reference_basis_cost = entry_reference_basis_cost + fill.reference_basis_cost
        slippage_cost = entry_slippage_cost + fill.slippage_cost
        spread_cost = entry_spread_cost + fill.spread_cost
        funding_cost = self.cost_model.estimate_funding_cost(
            direction=position.direction,
            quantity=close_quantity,
            mark_price=price,
            funding_rate=position.funding_rate,
            opened_at=position.opened_at,
            closed_at=timestamp,
        )
        fees = entry_fee + exit_fee
        total_cost = fees + reference_basis_cost + slippage_cost + spread_cost + funding_cost
        net = gross - total_cost
        self.cash += net + entry_fee
        remaining = position.quantity - close_quantity
        trade = ClosedTrade(
            symbol=position.symbol,
            direction=position.direction,
            entry_price=position.entry_price,
            exit_price=fill.price,
            quantity=close_quantity,
            gross_pnl=gross,
            fees=fees,
            net_pnl=net,
            exit_reason=reason,
            grade=position.grade,
            entry_mode=position.entry_mode,
            entry_fee=entry_fee,
            exit_fee=exit_fee,
            reference_basis_cost=reference_basis_cost,
            slippage_cost=slippage_cost,
            spread_cost=spread_cost,
            funding_cost=funding_cost,
            total_cost=total_cost,
            reference_entry_price=reference_entry,
            reference_exit_price=price,
            strategy_name=_strategy_name_for_entry_mode(position.entry_mode),
            opened_at=position.opened_at,
            closed_at=timestamp,
            position_closed=remaining <= 1e-12,
        )
        if remaining > 1e-12:
            position.quantity = remaining
            position.entry_fee -= entry_fee
            position.entry_reference_basis_cost -= entry_reference_basis_cost
            position.entry_slippage_cost -= entry_slippage_cost
            position.entry_spread_cost -= entry_spread_cost
        else:
            self.positions.pop(symbol, None)
        self.closed_trades.append(trade)
        return trade
