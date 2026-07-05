from __future__ import annotations

from statistics import median

from bot.models import Candle


def percent_change(start: float, end: float) -> float:
    if start == 0:
        return 0.0
    return (end - start) / start


def median_volume(candles: list[Candle]) -> float:
    if not candles:
        return 0.0
    return float(median(candle.volume for candle in candles))


def atr(candles: list[Candle], lookback: int) -> float:
    if not candles or lookback <= 0:
        return 0.0
    start = max(len(candles) - lookback, 0)
    selected = candles[start:]
    ranges: list[float] = []
    previous_close: float | None = candles[start - 1].close if start > 0 else None
    for candle in selected:
        high_low = candle.high - candle.low
        if previous_close is None:
            ranges.append(high_low)
        else:
            ranges.append(max(high_low, abs(candle.high - previous_close), abs(candle.low - previous_close)))
        previous_close = candle.close
    return sum(ranges) / len(ranges)


def candle_direction_consistency(candles: list[Candle]) -> float:
    if not candles:
        return 0.0
    up = sum(1 for candle in candles if candle.close > candle.open)
    down = sum(1 for candle in candles if candle.close < candle.open)
    return abs(up - down) / len(candles)


def upper_wick_ratio(candle: Candle) -> float:
    full_range = candle.high - candle.low
    if full_range <= 0:
        return 0.0
    return (candle.high - max(candle.open, candle.close)) / full_range


def lower_wick_ratio(candle: Candle) -> float:
    full_range = candle.high - candle.low
    if full_range <= 0:
        return 0.0
    return (min(candle.open, candle.close) - candle.low) / full_range
