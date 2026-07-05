from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urlencode
from urllib.error import URLError
from urllib.request import Request, urlopen

from bot.cost_model import OrderBook
from bot.models import Candle, MarketSnapshot, SymbolFilter


class UrllibTransport:
    def __init__(self, timeout_seconds: int = 15, max_retries: int = 2, retry_backoff_seconds: float = 0.25):
        self.timeout_seconds = max(1, int(timeout_seconds))
        self.max_retries = max(0, int(max_retries))
        self.retry_backoff_seconds = max(0.0, float(retry_backoff_seconds))

    def get_json(self, url: str) -> Any:
        for attempt in range(self.max_retries + 1):
            request = Request(url, headers={"User-Agent": "altcoin-paper-bot/0.1"})
            try:
                with urlopen(request, timeout=self.timeout_seconds) as response:
                    return json.loads(response.read().decode("utf-8"))
            except (TimeoutError, URLError):
                if attempt >= self.max_retries:
                    raise
                if self.retry_backoff_seconds > 0:
                    time.sleep(self.retry_backoff_seconds * (attempt + 1))
        raise RuntimeError("unreachable retry state")


class BinancePublicClient:
    def __init__(self, base_url: str = "https://fapi.binance.com", transport: Any | None = None):
        self.base_url = base_url.rstrip("/")
        self.transport = transport or UrllibTransport()

    def exchange_filters(self) -> dict[str, SymbolFilter]:
        data = self.transport.get_json(f"{self.base_url}/fapi/v1/exchangeInfo")
        result: dict[str, SymbolFilter] = {}
        for symbol in data.get("symbols", []):
            if symbol.get("status") != "TRADING" or symbol.get("quoteAsset") != "USDT":
                continue
            filters = {item["filterType"]: item for item in symbol.get("filters", [])}
            lot = filters.get("LOT_SIZE", {})
            min_notional = filters.get("MIN_NOTIONAL", {})
            result[symbol["symbol"]] = SymbolFilter(
                symbol=symbol["symbol"],
                min_qty=float(lot.get("minQty", 0)),
                step_size=float(lot.get("stepSize", 0)),
                min_notional=float(min_notional.get("notional", min_notional.get("minNotional", 0))),
            )
        return result

    def tickers_24h(self) -> list[MarketSnapshot]:
        data = self.transport.get_json(f"{self.base_url}/fapi/v1/ticker/24hr")
        return [
            MarketSnapshot(
                symbol=row["symbol"],
                last_price=float(row["lastPrice"]),
                quote_volume_24h=float(row["quoteVolume"]),
                price_change_pct_24h=float(row["priceChangePercent"]) / 100.0,
            )
            for row in data
        ]

    def klines(self, symbol: str, interval: str, limit: int) -> list[Candle]:
        query = urlencode({"symbol": symbol, "interval": interval, "limit": limit})
        data = self.transport.get_json(f"{self.base_url}/fapi/v1/klines?{query}")
        return [
            Candle(
                open_time=int(row[0]),
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
            )
            for row in data
        ]

    def order_book(self, symbol: str, limit: int = 20) -> OrderBook:
        query = urlencode({"symbol": symbol, "limit": limit})
        data = self.transport.get_json(f"{self.base_url}/fapi/v1/depth?{query}")
        return OrderBook(
            symbol=symbol,
            bids=[(float(price), float(quantity)) for price, quantity in data.get("bids", [])],
            asks=[(float(price), float(quantity)) for price, quantity in data.get("asks", [])],
        )

    def funding_rate_history(self, symbol: str, limit: int = 1) -> list[dict[str, Any]]:
        query = urlencode({"symbol": symbol, "limit": limit})
        return self.transport.get_json(f"{self.base_url}/fapi/v1/fundingRate?{query}")

    def open_interest(self, symbol: str) -> dict[str, Any]:
        query = urlencode({"symbol": symbol})
        return self.transport.get_json(f"{self.base_url}/fapi/v1/openInterest?{query}")

    def open_interest_history(self, symbol: str, period: str, limit: int) -> list[dict[str, Any]]:
        query = urlencode({"symbol": symbol, "period": period, "limit": limit})
        return self.transport.get_json(f"{self.base_url}/futures/data/openInterestHist?{query}")

    def premium_index(self, symbol: str) -> dict[str, Any]:
        query = urlencode({"symbol": symbol})
        return self.transport.get_json(f"{self.base_url}/fapi/v1/premiumIndex?{query}")

    def taker_buy_sell_ratio(self, symbol: str, period: str, limit: int) -> list[dict[str, Any]]:
        query = urlencode({"symbol": symbol, "period": period, "limit": limit})
        return self.transport.get_json(f"{self.base_url}/futures/data/takerlongshortRatio?{query}")

    def long_short_ratio(self, symbol: str, period: str, limit: int) -> list[dict[str, Any]]:
        query = urlencode({"symbol": symbol, "period": period, "limit": limit})
        return self.transport.get_json(f"{self.base_url}/futures/data/globalLongShortAccountRatio?{query}")

    def candidate_metrics(self, symbol: str) -> dict[str, float]:
        metrics: dict[str, float] = {}
        oi_rows = self._safe_public_call(self.open_interest_history, symbol, "5m", 2)
        if isinstance(oi_rows, list) and len(oi_rows) >= 2:
            previous = _to_float(oi_rows[-2].get("sumOpenInterest"))
            current = _to_float(oi_rows[-1].get("sumOpenInterest"))
            if previous > 0:
                metrics["oi_change"] = (current - previous) / previous

        taker_rows = self._safe_public_call(self.taker_buy_sell_ratio, symbol, "5m", 1)
        if isinstance(taker_rows, list) and taker_rows:
            ratio = _to_float(taker_rows[-1].get("buySellRatio"))
            if ratio > 0:
                metrics["taker_buy_sell_ratio"] = ratio

        long_short_rows = self._safe_public_call(self.long_short_ratio, symbol, "5m", 1)
        if isinstance(long_short_rows, list) and long_short_rows:
            ratio = _to_float(long_short_rows[-1].get("longShortRatio"))
            if ratio > 0:
                metrics["long_short_ratio"] = ratio

        premium = self._safe_public_call(self.premium_index, symbol)
        if isinstance(premium, dict):
            metrics["funding_rate"] = _to_float(premium.get("lastFundingRate"))
        return metrics

    def _safe_public_call(self, fn: Any, *args: Any) -> Any:
        try:
            return fn(*args)
        except Exception:
            return None


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
