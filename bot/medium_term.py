from __future__ import annotations

from dataclasses import dataclass, field
from statistics import pstdev
from typing import Literal

from bot.config import BotConfig
from bot.indicators import percent_change
from bot.market_data import tradable_symbols
from bot.models import Candle, MarketSnapshot, SymbolFilter


MediumTermAction = Literal["FAVORABLE", "WATCH", "AVOID"]


@dataclass(frozen=True)
class MediumTermAnalysis:
    symbol: str
    last_price: float
    quote_volume_24h: float
    trend_score: int
    risk_score: int
    total_score: int
    action: MediumTermAction
    metrics: dict[str, float] = field(default_factory=dict)


def rank_medium_term_candidates(
    cfg: BotConfig,
    filters: dict[str, SymbolFilter],
    tickers: list[MarketSnapshot],
    candles_by_symbol: dict[str, list[Candle]],
) -> list[MediumTermAnalysis]:
    snapshots = {ticker.symbol: ticker for ticker in tickers}
    symbols = tradable_symbols(cfg, filters, tickers, limit=cfg.medium_term_candidate_limit)
    rows = [
        analyze_medium_term_candidate(snapshots[symbol], candles_by_symbol.get(symbol, []))
        for symbol in symbols
        if symbol in snapshots and len(candles_by_symbol.get(symbol, [])) >= 30
    ]
    rows.sort(key=lambda row: (row.total_score, row.trend_score, row.quote_volume_24h), reverse=True)
    return rows


def analyze_medium_term_candidate(snapshot: MarketSnapshot, candles: list[Candle]) -> MediumTermAnalysis:
    latest = candles[-1]
    closes = [candle.close for candle in candles]
    long_change = percent_change(closes[0], latest.close)
    medium_base = closes[-43] if len(closes) >= 43 else closes[0]
    recent_base = closes[-19] if len(closes) >= 19 else closes[0]
    medium_change = percent_change(medium_base, latest.close)
    recent_change = percent_change(recent_base, latest.close)
    fast_sma = _mean(closes[-12:])
    slow_sma = _mean(closes[-48:]) if len(closes) >= 48 else _mean(closes)
    highest = max(candle.high for candle in candles)
    drawdown = (highest - latest.close) / highest if highest > 0 else 0.0
    volatility = _return_volatility(closes[-31:])

    trend_score = 30.0
    trend_score += long_change * 60.0
    trend_score += medium_change * 50.0
    trend_score += recent_change * 30.0
    if latest.close > slow_sma:
        trend_score += 20.0
    if fast_sma > slow_sma:
        trend_score += 15.0
    if snapshot.price_change_pct_24h > 0:
        trend_score += 10.0
    trend_score = _clamp_int(trend_score, 0, 100)

    risk_score = 100.0
    risk_score -= drawdown * 120.0
    risk_score -= volatility * 500.0
    risk_score = _clamp_int(risk_score, 0, 100)

    total_score = _clamp_int(trend_score * 0.7 + risk_score * 0.3, 0, 100)
    action = _action(total_score, trend_score, risk_score)
    return MediumTermAnalysis(
        symbol=snapshot.symbol,
        last_price=snapshot.last_price,
        quote_volume_24h=snapshot.quote_volume_24h,
        trend_score=trend_score,
        risk_score=risk_score,
        total_score=total_score,
        action=action,
        metrics={
            "long_change": round(long_change, 8),
            "medium_change": round(medium_change, 8),
            "recent_change": round(recent_change, 8),
            "fast_sma": round(fast_sma, 8),
            "slow_sma": round(slow_sma, 8),
            "drawdown_from_high": round(drawdown, 8),
            "return_volatility": round(volatility, 8),
        },
    )


def _action(total_score: int, trend_score: int, risk_score: int) -> MediumTermAction:
    if total_score >= 70 and trend_score >= 60 and risk_score >= 55:
        return "FAVORABLE"
    if total_score >= 40 or trend_score >= 45:
        return "WATCH"
    return "AVOID"


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _return_volatility(closes: list[float]) -> float:
    returns = [
        percent_change(previous, current)
        for previous, current in zip(closes, closes[1:])
        if previous != 0
    ]
    return pstdev(returns) if len(returns) >= 2 else 0.0


def _clamp_int(value: float, low: int, high: int) -> int:
    return int(round(max(low, min(high, value))))
