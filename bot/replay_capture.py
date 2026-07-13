from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from bot.config import BotConfig
from bot.market_data import tradable_symbols
from bot.models import Candle, MarketSnapshot, SymbolFilter


def build_replay_payload(
    cfg: BotConfig,
    client: Any,
    symbols: list[str] | None = None,
    interval: str | None = None,
    limit: int | None = None,
    include_metrics: bool = True,
) -> dict[str, Any]:
    filters = client.exchange_filters()
    tickers = client.tickers_24h()
    selected_symbols = _select_symbols(cfg, filters, tickers, symbols)
    selected_interval = interval or cfg.market_data_interval
    selected_limit = max(1, int(limit if limit is not None else cfg.market_data_limit))

    candles_by_symbol: dict[str, list[Candle]] = {}
    trend_candles_by_symbol: dict[str, list[Candle]] = {}
    metrics_history: dict[str, list[dict[str, Any]]] = {}
    latest_metrics: dict[str, dict[str, Any]] = {}
    for symbol in selected_symbols:
        candles = client.klines(symbol, selected_interval, selected_limit)
        if not isinstance(candles, list) or not candles:
            continue
        candles_by_symbol[symbol] = candles
        if str(getattr(cfg, "direct_breakout_trend_filter_mode", "off")).lower() == "hard":
            if selected_interval == cfg.medium_term_interval:
                trend_candles = candles
            else:
                try:
                    trend_candles = client.klines(
                        symbol,
                        cfg.medium_term_interval,
                        cfg.medium_term_kline_limit,
                    )
                except Exception:
                    trend_candles = []
            if isinstance(trend_candles, list) and trend_candles:
                trend_candles_by_symbol[symbol] = trend_candles
        if include_metrics:
            rows = _safe_historical_metrics(client, symbol, selected_interval, candles, selected_limit)
            if rows:
                metrics_history[symbol] = rows
                latest_metrics[symbol] = {key: value for key, value in rows[-1].items() if key != "timestamp"}

    symbols_with_candles = [symbol for symbol in selected_symbols if symbol in candles_by_symbol]
    payload = {
        "generated_at": int(time.time() * 1000),
        "interval": selected_interval,
        "symbols": symbols_with_candles,
        "tickers": [_ticker_payload(ticker) for ticker in tickers if ticker.symbol in symbols_with_candles],
        "filters": {
            symbol: _filter_payload(filters[symbol])
            for symbol in symbols_with_candles
            if symbol in filters
        },
        "candles": {
            symbol: [_candle_payload(candle) for candle in candles_by_symbol[symbol]]
            for symbol in symbols_with_candles
        },
        "ticker_history": {
            symbol: _derived_ticker_history(candles_by_symbol[symbol])
            for symbol in symbols_with_candles
        },
    }
    if latest_metrics:
        payload["metrics"] = latest_metrics
    if metrics_history:
        payload["metrics_history"] = metrics_history
    if trend_candles_by_symbol:
        payload["trend_candles"] = {
            symbol: [_candle_payload(candle) for candle in candles]
            for symbol, candles in trend_candles_by_symbol.items()
        }
    return payload


def write_replay_payload(path: str | Path, payload: dict[str, Any]) -> None:
    import json

    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def parse_symbol_list(text: str | None) -> list[str] | None:
    if not text:
        return None
    symbols = [part.strip().upper() for part in text.split(",") if part.strip()]
    return symbols or None


def _select_symbols(
    cfg: BotConfig,
    filters: dict[str, SymbolFilter],
    tickers: list[MarketSnapshot],
    symbols: list[str] | None,
) -> list[str]:
    if symbols is not None:
        available = {ticker.symbol for ticker in tickers}
        return [symbol for symbol in symbols if symbol in filters and symbol in available]
    limit = max(cfg.candidate_limit, int(getattr(cfg, "market_data_prefetch_limit", cfg.candidate_limit)))
    return tradable_symbols(cfg, filters, tickers, limit=limit)


def _safe_historical_metrics(
    client: Any,
    symbol: str,
    interval: str,
    candles: list[Candle],
    limit: int,
) -> list[dict[str, Any]]:
    metrics_fn = getattr(client, "historical_candidate_metrics", None)
    if metrics_fn is None or not candles:
        return []
    try:
        rows = metrics_fn(
            symbol,
            period=interval,
            limit=min(500, max(1, int(limit))),
            start_time=candles[0].open_time,
            end_time=candles[-1].open_time,
        )
    except Exception:
        return []
    return rows if isinstance(rows, list) else []


def _ticker_payload(ticker: MarketSnapshot) -> dict[str, Any]:
    return {
        "symbol": ticker.symbol,
        "last_price": ticker.last_price,
        "quote_volume_24h": ticker.quote_volume_24h,
        "price_change_pct_24h": ticker.price_change_pct_24h,
    }


def _filter_payload(symbol_filter: SymbolFilter) -> dict[str, Any]:
    return {
        "min_qty": symbol_filter.min_qty,
        "step_size": symbol_filter.step_size,
        "min_notional": symbol_filter.min_notional,
    }


def _candle_payload(candle: Candle) -> list[float]:
    return [
        candle.open_time,
        candle.open,
        candle.high,
        candle.low,
        candle.close,
        candle.volume,
    ]


def _derived_ticker_history(candles: list[Candle]) -> list[dict[str, float | int]]:
    rows: list[dict[str, float | int]] = []
    for index, candle in enumerate(candles):
        window = candles[max(0, index - 287) : index + 1]
        base_close = window[0].close if window else 0.0
        change = candle.close / base_close - 1.0 if base_close > 0 else 0.0
        rows.append(
            {
                "timestamp": candle.open_time,
                "last_price": candle.close,
                "quote_volume_24h": sum(max(0.0, row.close * row.volume) for row in window),
                "price_change_pct_24h": change,
            }
        )
    return rows
