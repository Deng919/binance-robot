from __future__ import annotations

from dataclasses import dataclass, field
from math import floor
from typing import Literal


Side = Literal["BUY", "SELL"]
Direction = Literal["LONG", "SHORT"]
SignalGrade = Literal["A", "B", "C", "IGNORE"]
EntryMode = Literal["DIRECT_BREAKOUT", "BREAK_RETEST", "RANGE_REVERSION", "MEDIUM_TERM_PULLBACK", "SECOND_ENTRY_TREND", "NONE"]
ExitReason = Literal["STOP", "TRAILING", "TIMEOUT", "TAKE_PROFIT", "MANUAL"]
OrderType = Literal["MARKET", "LIMIT"]
Liquidity = Literal["MAKER", "TAKER"]


@dataclass(frozen=True)
class SymbolFilter:
    symbol: str
    min_qty: float
    step_size: float
    min_notional: float

    def round_quantity(self, quantity: float) -> float:
        if self.step_size <= 0:
            return quantity
        steps = floor(quantity / self.step_size)
        return round(steps * self.step_size, 12)

    def valid_notional(self, quantity: float, price: float) -> bool:
        return quantity >= self.min_qty and quantity * price >= self.min_notional


@dataclass(frozen=True)
class Candle:
    open_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class MarketSnapshot:
    symbol: str
    last_price: float
    quote_volume_24h: float
    price_change_pct_24h: float


@dataclass(frozen=True)
class Candidate:
    symbol: str
    last_price: float
    quote_volume_24h: float
    change_5m: float
    change_15m: float
    volume_ratio_5m: float
    volatility_15m: float
    oi_change: float = 0.0
    taker_buy_sell_ratio: float = 1.0
    funding_rate: float = 0.0
    long_short_ratio: float = 1.0
    basket_name: str | None = None
    is_basket_leader: bool = False


@dataclass(frozen=True)
class ScoreBreakdown:
    total: int
    grade: SignalGrade
    factors: dict[str, float] = field(default_factory=dict)
    penalties: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class TradeSignal:
    symbol: str
    direction: Direction
    score: ScoreBreakdown
    entry_mode: EntryMode
    entry_price: float
    stop_price: float


@dataclass(frozen=True)
class Order:
    symbol: str
    side: Side
    quantity: float
    price: float
    reduce_only: bool = False


@dataclass
class Position:
    symbol: str
    direction: Direction
    quantity: float
    entry_price: float
    stop_price: float
    opened_at: int
    grade: SignalGrade
    entry_mode: EntryMode
    highest_price: float
    lowest_price: float
    reference_entry_price: float = 0.0
    entry_fee: float = 0.0
    entry_slippage_cost: float = 0.0
    entry_spread_cost: float = 0.0
    funding_rate: float = 0.0
    entry_order_type: str = "MARKET"
    entry_liquidity: str = "TAKER"
    initial_quantity: float = 0.0
    initial_stop_price: float = 0.0
    partial_take_profit_done: bool = False
    breakeven_stop_set: bool = False
    entry_reference_basis_cost: float = 0.0


@dataclass(frozen=True)
class Fill:
    symbol: str
    side: Side
    quantity: float
    price: float
    fee: float
    slippage: float
    timestamp: int


@dataclass(frozen=True)
class ClosedTrade:
    symbol: str
    direction: Direction
    entry_price: float
    exit_price: float
    quantity: float
    gross_pnl: float
    fees: float
    net_pnl: float
    exit_reason: ExitReason
    grade: SignalGrade
    entry_mode: EntryMode
    entry_fee: float = 0.0
    exit_fee: float = 0.0
    slippage_cost: float = 0.0
    spread_cost: float = 0.0
    funding_cost: float = 0.0
    total_cost: float | None = None
    reference_entry_price: float = 0.0
    reference_exit_price: float = 0.0
    strategy_name: str = "breakout"
    reference_basis_cost: float = 0.0
    opened_at: int = 0
    closed_at: int = 0
    position_closed: bool = True
