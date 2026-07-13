from __future__ import annotations

from bot.indicators import atr
from bot.models import Candle, Direction


def is_barbwire(candles: list[Candle], overlap_pct: float = 0.6, lookback: int = 5) -> bool:
    if lookback < 2 or len(candles) < lookback:
        return False
    recent = candles[-lookback:]
    overlap_threshold = max(0.0, min(1.0, overlap_pct))
    overlapping_pairs = 0
    for previous, current in zip(recent, recent[1:]):
        previous_range = previous.high - previous.low
        current_range = current.high - current.low
        smaller_range = min(previous_range, current_range)
        if smaller_range <= 0:
            continue
        overlap = max(0.0, min(previous.high, current.high) - max(previous.low, current.low))
        if overlap / smaller_range >= overlap_threshold:
            overlapping_pairs += 1
    small_bodies = sum(
        1
        for candle in recent
        if candle.high > candle.low and abs(candle.close - candle.open) / (candle.high - candle.low) <= 0.35
    )
    return overlapping_pairs >= 3 and small_bodies >= 3


def second_entry_structure_stop(candles: list[Candle], direction: Direction, lookback: int = 4) -> float:
    if lookback <= 0 or not candles:
        return 0.0
    recent = candles[-lookback:]
    if direction == "LONG":
        return min(candle.low for candle in recent)
    return max(candle.high for candle in recent)


def second_entry_trend_long(
    candles: list[Candle],
    *,
    ema_period: int = 20,
    trend_lookback: int = 8,
    min_aligned_closes: int = 6,
    pullback_window: int = 12,
    max_pullback_atr: float = 1.5,
    min_signal_body_pct: float = 0.5,
    min_signal_close_position: float = 0.65,
    barbwire_overlap_pct: float = 0.6,
    max_stop_atr: float = 2.0,
) -> bool:
    return _second_entry_trend(
        candles,
        "LONG",
        ema_period=ema_period,
        trend_lookback=trend_lookback,
        min_aligned_closes=min_aligned_closes,
        pullback_window=pullback_window,
        min_signal_body_pct=min_signal_body_pct,
        min_signal_close_position=min_signal_close_position,
        barbwire_overlap_pct=barbwire_overlap_pct,
        max_pullback_atr=max_pullback_atr,
        max_stop_atr=max_stop_atr,
    )


def second_entry_trend_short(
    candles: list[Candle],
    *,
    ema_period: int = 20,
    trend_lookback: int = 8,
    min_aligned_closes: int = 6,
    pullback_window: int = 12,
    max_pullback_atr: float = 1.5,
    min_signal_body_pct: float = 0.5,
    min_signal_close_position: float = 0.65,
    barbwire_overlap_pct: float = 0.6,
    max_stop_atr: float = 2.0,
) -> bool:
    return _second_entry_trend(
        candles,
        "SHORT",
        ema_period=ema_period,
        trend_lookback=trend_lookback,
        min_aligned_closes=min_aligned_closes,
        pullback_window=pullback_window,
        min_signal_body_pct=min_signal_body_pct,
        min_signal_close_position=min_signal_close_position,
        barbwire_overlap_pct=barbwire_overlap_pct,
        max_pullback_atr=max_pullback_atr,
        max_stop_atr=max_stop_atr,
    )


def _second_entry_trend(
    candles: list[Candle],
    direction: Direction,
    *,
    ema_period: int,
    trend_lookback: int,
    min_aligned_closes: int,
    pullback_window: int,
    min_signal_body_pct: float,
    min_signal_close_position: float,
    barbwire_overlap_pct: float,
    max_pullback_atr: float,
    max_stop_atr: float,
) -> bool:
    if ema_period <= 0 or trend_lookback < 4 or pullback_window <= 0:
        return False
    required = max(ema_period + 3, trend_lookback + 1, pullback_window + 1)
    if len(candles) < required:
        return False
    if is_barbwire(candles[:-1], overlap_pct=barbwire_overlap_pct):
        return False

    ema_values = _ema_values(candles, ema_period)
    if len(ema_values) != len(candles) or ema_values[-4] is None:
        return False
    current_ema = ema_values[-1]
    previous_ema = ema_values[-4]
    if current_ema is None or previous_ema is None:
        return False
    if direction == "LONG" and current_ema <= previous_ema:
        return False
    if direction == "SHORT" and current_ema >= previous_ema:
        return False

    aligned = 0
    for candle, ema_value in zip(candles[-trend_lookback:], ema_values[-trend_lookback:]):
        if ema_value is None:
            continue
        if direction == "LONG" and candle.close > ema_value:
            aligned += 1
        elif direction == "SHORT" and candle.close < ema_value:
            aligned += 1
    if aligned < max(1, min(min_aligned_closes, trend_lookback)):
        return False

    structure = candles[-trend_lookback - 1 : -1]
    midpoint = len(structure) // 2
    older = structure[:midpoint]
    newer = structure[midpoint:]
    if not older or not newer:
        return False
    if direction == "LONG":
        if max(candle.high for candle in newer) <= max(candle.high for candle in older):
            return False
        if min(candle.low for candle in newer) <= min(candle.low for candle in older):
            return False
    else:
        if max(candle.high for candle in newer) >= max(candle.high for candle in older):
            return False
        if min(candle.low for candle in newer) >= min(candle.low for candle in older):
            return False

    pullback_context = candles[-pullback_window - 1 : -1]
    pullback_states = [_directional_state(candle, direction) for candle in pullback_context]
    if not pullback_states or pullback_states[-1] != -1:
        return False
    directional_states = [state for state in pullback_states if state != 0]
    pullback_runs = sum(
        state == -1 and (index == 0 or directional_states[index - 1] == 1)
        for index, state in enumerate(directional_states)
    )
    if pullback_runs < 2:
        return False
    second_leg_start = len(pullback_states) - 1
    while second_leg_start > 0 and pullback_states[second_leg_start - 1] != 1:
        second_leg_start -= 1
    second_leg = pullback_context[second_leg_start:]
    current_atr = atr(candles, 14)
    latest = candles[-1]
    if direction == "LONG":
        pullback_depth = latest.close - min(candle.low for candle in second_leg)
    else:
        pullback_depth = max(candle.high for candle in second_leg) - latest.close
    if current_atr <= 0 or max_pullback_atr <= 0 or pullback_depth > current_atr * max_pullback_atr:
        return False

    previous = candles[-2]
    structure_stop = second_entry_structure_stop(candles, direction)
    stop_distance = latest.close - structure_stop if direction == "LONG" else structure_stop - latest.close
    if stop_distance <= 0 or max_stop_atr <= 0 or stop_distance > current_atr * max_stop_atr:
        return False
    if not _strong_confirmation(latest, direction, min_signal_body_pct, min_signal_close_position):
        return False
    if direction == "LONG":
        return latest.close > previous.high
    return latest.close < previous.low


def _directional_state(candle: Candle, direction: Direction) -> int:
    if candle.close == candle.open:
        return 0
    if direction == "LONG":
        return -1 if candle.close < candle.open else 1
    return -1 if candle.close > candle.open else 1


def _strong_confirmation(candle: Candle, direction: Direction, min_body_pct: float, min_close_position: float) -> bool:
    candle_range = candle.high - candle.low
    if candle_range <= 0:
        return False
    body_pct = abs(candle.close - candle.open) / candle_range
    close_position = (candle.close - candle.low) / candle_range
    if body_pct < max(0.0, min_body_pct):
        return False
    threshold = max(0.0, min(1.0, min_close_position))
    if direction == "LONG":
        return candle.close > candle.open and close_position >= threshold
    return candle.close < candle.open and close_position <= 1.0 - threshold


def _ema_values(candles: list[Candle], period: int) -> list[float | None]:
    if period <= 0 or len(candles) < period:
        return []
    values: list[float | None] = [None] * (period - 1)
    current = sum(candle.close for candle in candles[:period]) / period
    values.append(current)
    multiplier = 2.0 / (period + 1.0)
    for candle in candles[period:]:
        current = (candle.close - current) * multiplier + current
        values.append(current)
    return values
