from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from bot.config import BotConfig
from bot.models import Candle, MarketSnapshot, SymbolFilter


def tradable_symbols(
    cfg: BotConfig,
    filters: dict[str, SymbolFilter],
    tickers: list[MarketSnapshot],
    limit: int | None = None,
) -> list[str]:
    selected_limit = cfg.candidate_limit if limit is None else limit
    if selected_limit <= 0:
        return []
    excluded = set(cfg.symbols_exclude)
    eligible = [
        ticker.symbol
        for ticker in tickers
        if ticker.symbol not in excluded
        and ticker.symbol in filters
        and ticker.quote_volume_24h >= cfg.min_24h_quote_volume_usdt
    ]
    ticker_by_symbol = {ticker.symbol: ticker for ticker in tickers}
    eligible.sort(
        key=lambda symbol: _tradable_priority(ticker_by_symbol[symbol]),
        reverse=True,
    )
    return _with_pinned_symbols(eligible, getattr(cfg, "pinned_symbols", []), selected_limit)


def _tradable_priority(ticker: MarketSnapshot) -> float:
    activity_boost = 1.0 + min(abs(ticker.price_change_pct_24h), 0.5) * 10.0
    return ticker.quote_volume_24h * activity_boost


def _with_pinned_symbols(symbols: list[str], pinned_symbols: list[str], limit: int) -> list[str]:
    if limit <= 0:
        return []
    available = set(symbols)
    selected: list[str] = []
    for symbol in _normalized_symbols(pinned_symbols):
        if symbol in available and symbol not in selected:
            selected.append(symbol)
    for symbol in symbols:
        if symbol not in selected:
            selected.append(symbol)
        if len(selected) >= limit:
            break
    return selected[:limit]


def _normalized_symbols(symbols: list[str]) -> list[str]:
    return [str(symbol).strip().upper() for symbol in symbols if str(symbol).strip()]


def load_live_market(
    cfg: BotConfig,
    client: Any,
    interval: str | None = None,
    limit: int | None = None,
) -> tuple[dict[str, SymbolFilter], list[MarketSnapshot], dict[str, list[Candle]]]:
    filters = client.exchange_filters()
    tickers = client.tickers_24h()
    candle_interval = interval or cfg.market_data_interval
    candle_limit = limit or cfg.market_data_limit
    prefetch_limit = max(cfg.candidate_limit, int(getattr(cfg, "market_data_prefetch_limit", cfg.candidate_limit)))
    symbols = tradable_symbols(cfg, filters, tickers, limit=prefetch_limit)
    candles_by_symbol = _load_klines_for_symbols(cfg, client, symbols, candle_interval, candle_limit)
    return filters, tickers, candles_by_symbol


def _load_klines_for_symbols(
    cfg: BotConfig,
    client: Any,
    symbols: list[str],
    interval: str,
    limit: int,
) -> dict[str, list[Candle]]:
    if not symbols:
        return {}
    max_workers = min(max(1, int(getattr(cfg, "live_kline_workers", 1))), len(symbols))
    if max_workers <= 1:
        return {symbol: client.klines(symbol, interval, limit) for symbol in symbols}
    candles_by_symbol: dict[str, list[Candle]] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        results = executor.map(lambda symbol: (symbol, _safe_klines(client, symbol, interval, limit)), symbols)
        for symbol, candles in results:
            candles_by_symbol[symbol] = candles
    return candles_by_symbol


def _safe_klines(client: Any, symbol: str, interval: str, limit: int) -> list[Candle]:
    try:
        candles = client.klines(symbol, interval, limit)
    except Exception:
        return []
    return candles if isinstance(candles, list) else []
