from __future__ import annotations

from bot.models import Candle


def direct_breakout_long(
    candles: list[Candle],
    lookback: int = 20,
    buffer_pct: float = 0.0,
    min_close_position: float = 0.0,
    max_wick_pct: float = 1.0,
    min_volume_ratio: float = 0.0,
) -> bool:
    if lookback <= 0:
        return False
    if len(candles) < lookback + 1:
        return False
    previous_high = max(candle.high for candle in candles[-lookback - 1 : -1])
    latest = candles[-1]
    if latest.close <= previous_high * (1 + max(0.0, buffer_pct)):
        return False
    return _strong_long_breakout_candle(candles, lookback, min_close_position, max_wick_pct, min_volume_ratio)


def direct_breakout_short(
    candles: list[Candle],
    lookback: int = 20,
    buffer_pct: float = 0.0,
    min_close_position: float = 0.0,
    max_wick_pct: float = 1.0,
    min_volume_ratio: float = 0.0,
) -> bool:
    if lookback <= 0:
        return False
    if len(candles) < lookback + 1:
        return False
    previous_low = min(candle.low for candle in candles[-lookback - 1 : -1])
    latest = candles[-1]
    if latest.close >= previous_low * (1 - max(0.0, buffer_pct)):
        return False
    return _strong_short_breakout_candle(candles, lookback, min_close_position, max_wick_pct, min_volume_ratio)


def break_retest_long(candles: list[Candle], lookback: int = 20) -> bool:
    if lookback <= 0:
        return False
    if len(candles) < lookback + 3:
        return False
    breakout_level = max(candle.high for candle in candles[-lookback - 3 : -3])
    broke = candles[-3].close > breakout_level
    retested = candles[-2].low <= breakout_level <= candles[-2].high
    reclaimed = candles[-1].close > breakout_level and candles[-1].close > candles[-1].open
    return broke and retested and reclaimed


def break_retest_short(candles: list[Candle], lookback: int = 20) -> bool:
    if lookback <= 0:
        return False
    if len(candles) < lookback + 3:
        return False
    breakout_level = min(candle.low for candle in candles[-lookback - 3 : -3])
    broke = candles[-3].close < breakout_level
    retested = candles[-2].low <= breakout_level <= candles[-2].high
    rejected = candles[-1].close < breakout_level and candles[-1].close < candles[-1].open
    return broke and retested and rejected


def range_reversion_long(
    candles: list[Candle],
    lookback: int = 20,
    edge_pct: float = 0.25,
    min_volume_ratio: float = 1.0,
    min_boundary_touches: int = 1,
    min_width_pct: float = 0.0,
) -> bool:
    bounds = _range_bounds(candles, lookback)
    if bounds is None or not _has_required_volume(candles, lookback, min_volume_ratio):
        return False
    range_low, range_high = bounds
    width = range_high - range_low
    latest = candles[-1]
    candle_range = latest.high - latest.low
    if width <= 0 or candle_range <= 0:
        return False
    if not _has_minimum_range_width(range_low, range_high, min_width_pct):
        return False
    support_zone = range_low + width * max(0.0, min(0.5, edge_pct))
    previous = candles[-lookback - 1 : -1]
    if _boundary_touch_count(previous, support_zone, side="support") < max(1, min_boundary_touches):
        return False
    midpoint = range_low + width * 0.5
    close_position = (latest.close - latest.low) / candle_range
    return (
        latest.low <= support_zone
        and latest.close <= midpoint
        and latest.close > latest.open
        and close_position >= 0.55
    )


def range_reversion_short(
    candles: list[Candle],
    lookback: int = 20,
    edge_pct: float = 0.25,
    min_volume_ratio: float = 1.0,
    min_boundary_touches: int = 1,
    min_width_pct: float = 0.0,
) -> bool:
    bounds = _range_bounds(candles, lookback)
    if bounds is None or not _has_required_volume(candles, lookback, min_volume_ratio):
        return False
    range_low, range_high = bounds
    width = range_high - range_low
    latest = candles[-1]
    candle_range = latest.high - latest.low
    if width <= 0 or candle_range <= 0:
        return False
    if not _has_minimum_range_width(range_low, range_high, min_width_pct):
        return False
    resistance_zone = range_high - width * max(0.0, min(0.5, edge_pct))
    previous = candles[-lookback - 1 : -1]
    if _boundary_touch_count(previous, resistance_zone, side="resistance") < max(1, min_boundary_touches):
        return False
    midpoint = range_low + width * 0.5
    close_position = (latest.close - latest.low) / candle_range
    return (
        latest.high >= resistance_zone
        and latest.close >= midpoint
        and latest.close < latest.open
        and close_position <= 0.45
    )


def _strong_long_breakout_candle(
    candles: list[Candle],
    lookback: int,
    min_close_position: float,
    max_wick_pct: float,
    min_volume_ratio: float,
) -> bool:
    if not _has_required_volume(candles, lookback, min_volume_ratio):
        return False
    if min_close_position <= 0 and max_wick_pct >= 1:
        return True
    latest = candles[-1]
    candle_range = latest.high - latest.low
    if candle_range <= 0 or latest.close <= latest.open:
        return False
    close_position = (latest.close - latest.low) / candle_range
    upper_wick_pct = (latest.high - latest.close) / candle_range
    return close_position >= min_close_position and upper_wick_pct <= max_wick_pct


def _strong_short_breakout_candle(
    candles: list[Candle],
    lookback: int,
    min_close_position: float,
    max_wick_pct: float,
    min_volume_ratio: float,
) -> bool:
    if not _has_required_volume(candles, lookback, min_volume_ratio):
        return False
    if min_close_position <= 0 and max_wick_pct >= 1:
        return True
    latest = candles[-1]
    candle_range = latest.high - latest.low
    if candle_range <= 0 or latest.close >= latest.open:
        return False
    close_position = (latest.close - latest.low) / candle_range
    lower_wick_pct = (latest.close - latest.low) / candle_range
    return close_position <= 1 - min_close_position and lower_wick_pct <= max_wick_pct


def _has_required_volume(candles: list[Candle], lookback: int, min_volume_ratio: float) -> bool:
    if min_volume_ratio <= 0:
        return True
    previous = candles[-lookback - 1 : -1]
    if not previous:
        return False
    average_volume = sum(candle.volume for candle in previous) / len(previous)
    if average_volume <= 0:
        return False
    return candles[-1].volume / average_volume >= min_volume_ratio


def _range_bounds(candles: list[Candle], lookback: int) -> tuple[float, float] | None:
    if lookback <= 0 or len(candles) < lookback + 1:
        return None
    previous = candles[-lookback - 1 : -1]
    if not previous:
        return None
    return min(candle.low for candle in previous), max(candle.high for candle in previous)


def _has_minimum_range_width(range_low: float, range_high: float, min_width_pct: float) -> bool:
    if min_width_pct <= 0:
        return True
    midpoint = (range_low + range_high) / 2.0
    if midpoint <= 0:
        return False
    return (range_high - range_low) / midpoint >= min_width_pct


def _boundary_touch_count(candles: list[Candle], boundary: float, side: str) -> int:
    if side == "support":
        return sum(1 for candle in candles if candle.low <= boundary)
    return sum(1 for candle in candles if candle.high >= boundary)
