from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any, Callable, Literal

from bot.config import BotConfig
from bot.models import Candle


TrendDirection = Literal["UP", "DOWN", "NEUTRAL"]
FOUR_HOURS_MS = 4 * 60 * 60 * 1000


@dataclass(frozen=True)
class TrendContext:
    symbol: str
    direction: TrendDirection
    strength: int
    signed_score: int
    completed_candles: int
    as_of: int
    cache_age_seconds: float = 0.0
    source: str = "refresh"
    stale: bool = False


@dataclass(frozen=True)
class _CacheEntry:
    context: TrendContext
    fetched_at_ms: int


def analyze_completed_trend(symbol: str, candles: list[Candle]) -> TrendContext | None:
    if len(candles) < 48:
        return None
    closes = [float(candle.close) for candle in candles]
    latest = closes[-1]
    slow_sma = _mean(closes[-48:])
    fast_sma = _mean(closes[-12:])
    score = 0
    score += _signed_weight(latest, slow_sma, 30)
    score += _signed_weight(fast_sma, slow_sma, 30)
    score += _signed_weight(latest, closes[-13], 20)
    score += _signed_weight(latest, closes[-43], 20)
    score = max(-100, min(100, score))
    direction: TrendDirection = "UP" if score > 0 else "DOWN" if score < 0 else "NEUTRAL"
    return TrendContext(
        symbol=str(symbol).upper(),
        direction=direction,
        strength=abs(score),
        signed_score=score,
        completed_candles=len(candles),
        as_of=candles[-1].open_time + FOUR_HOURS_MS,
    )


def completed_candles(candles: list[Candle], interval: str, now_ms: int) -> list[Candle]:
    duration_ms = interval_duration_ms(interval)
    return [candle for candle in candles if candle.open_time + duration_ms <= now_ms]


def interval_duration_ms(interval: str) -> int:
    text = str(interval).strip().lower()
    if len(text) < 2 or not text[:-1].isdigit():
        raise ValueError(f"unsupported interval: {interval}")
    value = int(text[:-1])
    unit = text[-1]
    factors = {"m": 60_000, "h": 3_600_000, "d": 86_400_000}
    if value <= 0 or unit not in factors:
        raise ValueError(f"unsupported interval: {interval}")
    return value * factors[unit]


class TrendContextLoader:
    def __init__(
        self,
        cfg: BotConfig,
        client: Any,
        now_ms_fn: Callable[[], int] | None = None,
    ) -> None:
        self.cfg = cfg
        self.client = client
        self.now_ms_fn = now_ms_fn or (lambda: int(time.time() * 1000))
        self._cache: dict[str, _CacheEntry] = {}
        self._lock = threading.Lock()
        self._load_lock = threading.Lock()

    def load(self, symbols: list[str]) -> dict[str, TrendContext]:
        with self._load_lock:
            return self._load_unlocked(symbols)

    def _load_unlocked(self, symbols: list[str]) -> dict[str, TrendContext]:
        now_ms = int(self.now_ms_fn())
        fresh_ms = max(0, int(self.cfg.medium_term_cache_seconds)) * 1000
        max_stale_ms = max(fresh_ms, int(self.cfg.medium_term_max_stale_seconds) * 1000)
        allow_stale = str(self.cfg.direct_breakout_trend_failure_policy).lower() == "stale_then_reject"
        normalized = list(dict.fromkeys(str(symbol).strip().upper() for symbol in symbols if str(symbol).strip()))
        contexts: dict[str, TrendContext] = {}
        refresh: list[str] = []
        with self._lock:
            cached = {symbol: self._cache.get(symbol) for symbol in normalized}
        for symbol, entry in cached.items():
            age_ms = now_ms - entry.fetched_at_ms if entry is not None else max_stale_ms + 1
            if entry is not None and age_ms <= fresh_ms:
                contexts[symbol] = replace(
                    entry.context,
                    cache_age_seconds=max(0.0, age_ms / 1000.0),
                    source="cache",
                    stale=False,
                )
            else:
                refresh.append(symbol)

        refreshed = self._fetch_many(refresh, now_ms)
        for symbol in refresh:
            context = refreshed.get(symbol)
            if context is not None:
                entry = _CacheEntry(context=context, fetched_at_ms=now_ms)
                with self._lock:
                    self._cache[symbol] = entry
                contexts[symbol] = context
                continue
            entry = cached.get(symbol)
            if entry is None:
                continue
            age_ms = max(0, now_ms - entry.fetched_at_ms)
            if allow_stale and age_ms <= max_stale_ms:
                contexts[symbol] = replace(
                    entry.context,
                    cache_age_seconds=age_ms / 1000.0,
                    source="stale_cache",
                    stale=True,
                )
        return contexts

    def _fetch_many(self, symbols: list[str], now_ms: int) -> dict[str, TrendContext]:
        if not symbols:
            return {}
        workers = min(max(1, int(self.cfg.live_kline_workers)), len(symbols))
        if workers == 1:
            rows = [(symbol, self._fetch_one(symbol, now_ms)) for symbol in symbols]
        else:
            with ThreadPoolExecutor(max_workers=workers) as executor:
                rows = list(executor.map(lambda symbol: (symbol, self._fetch_one(symbol, now_ms)), symbols))
        return {symbol: context for symbol, context in rows if context is not None}

    def _fetch_one(self, symbol: str, now_ms: int) -> TrendContext | None:
        try:
            candles = self.client.klines(
                symbol,
                self.cfg.medium_term_interval,
                self.cfg.medium_term_kline_limit,
            )
            if not isinstance(candles, list):
                return None
            eligible = completed_candles(candles, self.cfg.medium_term_interval, now_ms)
            context = analyze_completed_trend(symbol, eligible)
            return replace(context, source="refresh", stale=False) if context is not None else None
        except Exception:
            return None


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _signed_weight(left: float, right: float, weight: int) -> int:
    if left > right:
        return weight
    if left < right:
        return -weight
    return 0
