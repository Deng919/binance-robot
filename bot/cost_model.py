from __future__ import annotations

from dataclasses import dataclass
from math import floor
from typing import Callable, Literal

from bot.models import Direction, Side


OrderType = Literal["MARKET", "LIMIT"]
Liquidity = Literal["MAKER", "TAKER"]


@dataclass(frozen=True)
class FeeRates:
    maker: float
    taker: float
    source: str = "config"


@dataclass(frozen=True)
class OrderBook:
    symbol: str
    bids: list[tuple[float, float]]
    asks: list[tuple[float, float]]

    @property
    def best_bid(self) -> float:
        return self.bids[0][0] if self.bids else 0.0

    @property
    def best_ask(self) -> float:
        return self.asks[0][0] if self.asks else 0.0

    @property
    def mid_price(self) -> float:
        if self.best_bid > 0 and self.best_ask > 0:
            return (self.best_bid + self.best_ask) / 2.0
        return 0.0


@dataclass(frozen=True)
class FillCost:
    symbol: str
    side: Side
    order_type: OrderType
    liquidity: Liquidity
    quantity: float
    reference_price: float
    price: float
    notional: float
    fee_rate: float
    fee: float
    spread_cost: float = 0.0
    slippage_cost: float = 0.0
    depth_sufficient: bool = True
    reference_basis_cost: float = 0.0

    @property
    def execution_cost(self) -> float:
        return self.reference_basis_cost + self.spread_cost + self.slippage_cost


class CostModel:
    def __init__(
        self,
        fee_rates: FeeRates,
        fallback_spread_cost_pct: float = 0.0,
        fallback_slippage_pct: float = 0.0,
        funding_interval_hours: int = 8,
        fee_rates_provider: Callable[[str], FeeRates] | None = None,
    ):
        self.fee_rates = fee_rates
        self.fallback_spread_cost_pct = max(0.0, float(fallback_spread_cost_pct))
        self.fallback_slippage_pct = max(0.0, float(fallback_slippage_pct))
        self.funding_interval_hours = max(1, int(funding_interval_hours))
        self.fee_rates_provider = fee_rates_provider
        self._fee_rates_cache: dict[str, FeeRates] = {}

    def estimate_fill(
        self,
        symbol: str,
        side: Side,
        quantity: float,
        reference_price: float,
        order_type: OrderType = "MARKET",
        order_book: OrderBook | None = None,
        fee_rates: FeeRates | None = None,
    ) -> FillCost:
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        if reference_price <= 0:
            raise ValueError("reference_price must be positive")
        if side not in {"BUY", "SELL"}:
            raise ValueError(f"invalid side: {side}")
        if order_type not in {"MARKET", "LIMIT"}:
            raise ValueError(f"invalid order_type: {order_type}")

        selected_rates = fee_rates or self._fee_rates_for(symbol)
        if order_type == "LIMIT":
            return self._limit_fill(symbol, side, quantity, reference_price, selected_rates)
        if order_book and order_book.mid_price > 0:
            return self._market_book_fill(symbol, side, quantity, reference_price, order_book, selected_rates)
        return self._market_fallback_fill(symbol, side, quantity, reference_price, selected_rates)

    def estimate_funding_cost(
        self,
        direction: Direction,
        quantity: float,
        mark_price: float,
        funding_rate: float,
        opened_at: int,
        closed_at: int,
    ) -> float:
        if direction not in {"LONG", "SHORT"}:
            raise ValueError(f"invalid direction: {direction}")
        if quantity <= 0 or mark_price <= 0 or funding_rate == 0:
            return 0.0
        elapsed_ms = max(0, int(closed_at) - int(opened_at))
        interval_ms = self.funding_interval_hours * 60 * 60 * 1000
        intervals = floor(elapsed_ms / interval_ms)
        if intervals <= 0:
            return 0.0
        signed_rate = funding_rate if direction == "LONG" else -funding_rate
        return quantity * mark_price * signed_rate * intervals

    def _limit_fill(
        self,
        symbol: str,
        side: Side,
        quantity: float,
        reference_price: float,
        fee_rates: FeeRates,
    ) -> FillCost:
        notional = reference_price * quantity
        return FillCost(
            symbol=symbol,
            side=side,
            order_type="LIMIT",
            liquidity="MAKER",
            quantity=quantity,
            reference_price=reference_price,
            price=reference_price,
            notional=notional,
            fee_rate=fee_rates.maker,
            fee=notional * fee_rates.maker,
            depth_sufficient=True,
        )

    def _fee_rates_for(self, symbol: str) -> FeeRates:
        if self.fee_rates_provider is None:
            return self.fee_rates
        if symbol not in self._fee_rates_cache:
            try:
                rates = self.fee_rates_provider(symbol)
            except Exception:
                rates = self.fee_rates
            self._fee_rates_cache[symbol] = rates
        return self._fee_rates_cache[symbol]

    def _market_book_fill(
        self,
        symbol: str,
        side: Side,
        quantity: float,
        reference_price: float,
        order_book: OrderBook,
        fee_rates: FeeRates,
    ) -> FillCost:
        levels = order_book.asks if side == "BUY" else order_book.bids
        if not levels:
            return self._market_fallback_fill(symbol, side, quantity, reference_price, fee_rates)
        remaining = quantity
        notional = 0.0
        top_price = levels[0][0]
        for price, available in levels:
            if remaining <= 0:
                break
            take = min(remaining, max(0.0, available))
            notional += take * price
            remaining -= take
        depth_sufficient = remaining <= 1e-12
        if remaining > 1e-12:
            notional += remaining * levels[-1][0]
        price = notional / quantity
        mid = order_book.mid_price
        reference_basis_cost = (
            (mid - reference_price) * quantity
            if side == "BUY"
            else (reference_price - mid) * quantity
        )
        spread_cost = abs(top_price - mid) * quantity
        slippage_cost = abs(price - top_price) * quantity
        return FillCost(
            symbol=symbol,
            side=side,
            order_type="MARKET",
            liquidity="TAKER",
            quantity=quantity,
            reference_price=reference_price,
            price=price,
            notional=notional,
            fee_rate=fee_rates.taker,
            fee=notional * fee_rates.taker,
            reference_basis_cost=reference_basis_cost,
            spread_cost=spread_cost,
            slippage_cost=slippage_cost,
            depth_sufficient=depth_sufficient,
        )

    def _market_fallback_fill(
        self,
        symbol: str,
        side: Side,
        quantity: float,
        reference_price: float,
        fee_rates: FeeRates,
    ) -> FillCost:
        total_cost_pct = self.fallback_spread_cost_pct + self.fallback_slippage_pct
        price = reference_price * (1 + total_cost_pct if side == "BUY" else 1 - total_cost_pct)
        notional = price * quantity
        return FillCost(
            symbol=symbol,
            side=side,
            order_type="MARKET",
            liquidity="TAKER",
            quantity=quantity,
            reference_price=reference_price,
            price=price,
            notional=notional,
            fee_rate=fee_rates.taker,
            fee=notional * fee_rates.taker,
            spread_cost=reference_price * quantity * self.fallback_spread_cost_pct,
            slippage_cost=reference_price * quantity * self.fallback_slippage_pct,
            depth_sufficient=True,
        )


def build_cost_model_from_config(
    cfg: object,
    fee_rates_provider: Callable[[str], FeeRates] | None = None,
) -> CostModel:
    return CostModel(
        FeeRates(
            maker=float(getattr(cfg, "maker_fee_pct", getattr(cfg, "taker_fee_pct", 0.0005))),
            taker=float(getattr(cfg, "taker_fee_pct", 0.0005)),
        ),
        fallback_spread_cost_pct=float(getattr(cfg, "fallback_spread_cost_pct", 0.0)),
        fallback_slippage_pct=float(getattr(cfg, "fallback_slippage_pct", getattr(cfg, "max_slippage_pct", 0.0))),
        funding_interval_hours=int(getattr(cfg, "funding_interval_hours", 8)),
        fee_rates_provider=fee_rates_provider,
    )
