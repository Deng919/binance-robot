from __future__ import annotations

from bot.config import BotConfig
from bot.indicators import median_volume, percent_change
from bot.models import Candidate, Candle, MarketSnapshot, SymbolFilter


def build_candidates(
    cfg: BotConfig,
    filters: dict[str, SymbolFilter],
    tickers: list[MarketSnapshot],
    candles_by_symbol: dict[str, list[Candle]],
) -> list[Candidate]:
    if cfg.candidate_limit <= 0:
        return []
    candidates: list[Candidate] = []
    excluded = set(cfg.symbols_exclude)
    for ticker in tickers:
        if ticker.symbol in excluded:
            continue
        if ticker.symbol not in filters:
            continue
        if ticker.quote_volume_24h < cfg.min_24h_quote_volume_usdt:
            continue
        candles = candles_by_symbol.get(ticker.symbol, [])
        if len(candles) < 61:
            continue
        latest = candles[-1]
        change_5m = percent_change(candles[-2].close, latest.close)
        change_15m = percent_change(candles[-4].close, latest.close) if len(candles) >= 4 else 0.0
        volumes = candles[-61:-1]
        base_volume = median_volume(volumes)
        volume_ratio = latest.volume / base_volume if base_volume > 0 else 0.0
        closes = [candle.close for candle in candles[-4:]]
        volatility = (max(closes) - min(closes)) / closes[0] if closes and closes[0] else 0.0
        candidates.append(
            Candidate(
                symbol=ticker.symbol,
                last_price=ticker.last_price,
                quote_volume_24h=ticker.quote_volume_24h,
                change_5m=change_5m,
                change_15m=change_15m,
                volume_ratio_5m=volume_ratio,
                volatility_15m=volatility,
            )
        )
    candidates.sort(key=lambda item: (abs(item.change_15m), item.volume_ratio_5m, item.quote_volume_24h), reverse=True)
    return candidates[: cfg.candidate_limit]
