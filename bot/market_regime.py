from __future__ import annotations

from typing import Literal

from bot.indicators import percent_change
from bot.models import Candle


MarketRegime = Literal["STRONG", "WEAK", "RANGE", "DOWNSIDE_RISK", "UPSIDE_SQUEEZE"]
VOLATILITY_RISK_RANGE_PCT = 0.08


def classify_market_regime(
    btc_candles: list[Candle],
    eth_candles: list[Candle],
    alt_up_count: int,
    alt_down_count: int,
) -> MarketRegime:
    btc_change = _recent_change(btc_candles)
    eth_change = _recent_change(eth_candles)
    btc_range = _recent_range_pct(btc_candles)
    eth_range = _recent_range_pct(eth_candles)
    total_alt_count = alt_up_count + alt_down_count
    has_enough_alt_samples = total_alt_count >= 5
    high_volatility = max(btc_range, eth_range) >= VOLATILITY_RISK_RANGE_PCT
    downside_breadth = has_enough_alt_samples and alt_down_count > alt_up_count
    if btc_change <= -0.05 or eth_change <= -0.05 or (
        has_enough_alt_samples and alt_down_count >= alt_up_count * 3
    ) or (
        high_volatility and (btc_change < 0 or eth_change < 0 or downside_breadth)
    ):
        return "DOWNSIDE_RISK"
    if btc_change > 0.05 or eth_change > 0.05 or (
        has_enough_alt_samples and alt_up_count > alt_down_count * 4
    ):
        return "UPSIDE_SQUEEZE"
    if btc_change > 0 and eth_change > 0 and alt_up_count > alt_down_count:
        return "STRONG"
    if btc_change < 0 and eth_change < 0 and alt_down_count > alt_up_count:
        return "WEAK"
    return "RANGE"


def _recent_change(candles: list[Candle]) -> float:
    if len(candles) < 2:
        return 0.0
    return percent_change(candles[0].close, candles[-1].close)


def _recent_range_pct(candles: list[Candle]) -> float:
    if len(candles) < 2 or candles[0].close <= 0:
        return 0.0
    high = max(candle.high for candle in candles)
    low = min(candle.low for candle in candles)
    return max(0.0, (high - low) / candles[0].close)
