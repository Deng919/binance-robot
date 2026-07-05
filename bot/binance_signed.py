from __future__ import annotations

import hmac
import json
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from bot.cost_model import FeeRates


@dataclass(frozen=True)
class BinanceCredentials:
    api_key: str
    api_secret: str
    base_url: str = "https://fapi.binance.com"
    recv_window: int = 5000
    spot_base_url: str = "https://api.binance.com"
    request_timeout_seconds: int = 15


class SignedUrllibTransport:
    def __init__(self, timeout_seconds: int = 15):
        self.timeout_seconds = max(1, int(timeout_seconds))

    def get_json(self, url: str, headers: dict[str, str]) -> Any:
        request = Request(url, headers={"User-Agent": "altcoin-paper-bot/0.1", **headers})
        with urlopen(request, timeout=self.timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))


class BinanceSignedClient:
    def __init__(
        self,
        credentials: BinanceCredentials,
        transport: Any | None = None,
        time_ms: Callable[[], int] | None = None,
    ):
        self.credentials = credentials
        self.base_url = credentials.base_url.rstrip("/")
        self.transport = transport or SignedUrllibTransport(credentials.request_timeout_seconds)
        self.time_ms = time_ms or (lambda: int(time.time() * 1000))

    def account_information(self) -> dict[str, Any]:
        return self.signed_get("/fapi/v3/account")

    def spot_account_information(self) -> dict[str, Any]:
        return self.signed_get(
            "/api/v3/account",
            base_url=self.credentials.spot_base_url.rstrip("/"),
            time_path="/api/v3/time",
        )

    def spot_ticker_prices(self) -> dict[str, str]:
        base_url = self.credentials.spot_base_url.rstrip("/")
        data = self.transport.get_json(f"{base_url}/api/v3/ticker/price", headers={})
        if not isinstance(data, list):
            return {}
        prices: dict[str, str] = {}
        for row in data:
            if not isinstance(row, dict):
                continue
            symbol = row.get("symbol")
            price = row.get("price")
            if symbol is not None and price is not None:
                prices[str(symbol)] = str(price)
        return prices

    def futures_commission_rate(self, symbol: str) -> FeeRates:
        data = self.signed_get("/fapi/v1/commissionRate", params={"symbol": symbol})
        return FeeRates(
            maker=_to_float(data.get("makerCommissionRate")),
            taker=_to_float(data.get("takerCommissionRate")),
            source="binance_futures",
        )

    def spot_trade_fee(self, symbol: str) -> FeeRates:
        data = self.signed_get(
            "/sapi/v1/asset/tradeFee",
            params={"symbol": symbol},
            base_url=self.credentials.spot_base_url.rstrip("/"),
            time_path="/api/v3/time",
        )
        row = data[0] if isinstance(data, list) and data else data
        if not isinstance(row, dict):
            row = {}
        return FeeRates(
            maker=_to_float(row.get("makerCommission")),
            taker=_to_float(row.get("takerCommission")),
            source="binance_spot",
        )

    def server_time_ms(self, base_url: str | None = None, time_path: str = "/fapi/v1/time") -> int:
        selected_base_url = (base_url or self.base_url).rstrip("/")
        data = self.transport.get_json(f"{selected_base_url}{time_path}", headers={})
        try:
            return int(data.get("serverTime"))
        except (AttributeError, TypeError, ValueError):
            return self.time_ms()

    def signed_get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        base_url: str | None = None,
        time_path: str = "/fapi/v1/time",
    ) -> Any:
        selected_base_url = (base_url or self.base_url).rstrip("/")
        signed_params: dict[str, Any] = dict(params or {})
        signed_params["recvWindow"] = self.credentials.recv_window
        signed_params["timestamp"] = self.server_time_ms(selected_base_url, time_path)
        unsigned_query = urlencode(signed_params)
        signature = hmac.new(
            self.credentials.api_secret.encode("utf-8"),
            unsigned_query.encode("utf-8"),
            sha256,
        ).hexdigest()
        query = f"{unsigned_query}&signature={signature}"
        return self.transport.get_json(
            f"{selected_base_url}{path}?{query}",
            headers={"X-MBX-APIKEY": self.credentials.api_key},
        )


def summarize_account_info(account: dict[str, Any]) -> dict[str, Any]:
    return {
        "account_type": "futures",
        "total_wallet_balance": str(account.get("totalWalletBalance", "0")),
        "total_unrealized_profit": str(account.get("totalUnrealizedProfit", "0")),
        "available_balance": str(account.get("availableBalance", "0")),
        "assets": [
            _asset_summary(asset)
            for asset in account.get("assets", [])
            if _is_non_zero_row(asset, ["walletBalance", "unrealizedProfit", "marginBalance"])
        ],
        "positions": [
            _position_summary(position)
            for position in account.get("positions", [])
            if _to_float(position.get("positionAmt")) != 0.0
        ],
    }


def summarize_spot_account_info(account: dict[str, Any]) -> dict[str, Any]:
    assets = [
        _spot_asset_summary(balance)
        for balance in account.get("balances", [])
        if _to_decimal(balance.get("free")) + _to_decimal(balance.get("locked")) != Decimal("0")
    ]
    earn_assets = [asset for asset in assets if _is_earn_asset(asset["asset"])]
    trade_assets = [asset for asset in assets if not _is_earn_asset(asset["asset"])]
    usdt = next((asset for asset in assets if asset["asset"] == "USDT"), None)
    return {
        "account_type": "spot",
        "total_usdt_balance": usdt["total_balance"] if usdt else "0",
        "available_usdt_balance": usdt["free_balance"] if usdt else "0",
        "asset_count": len(assets),
        "trade_asset_count": len(trade_assets),
        "earn_asset_count": len(earn_assets),
        "assets": assets,
        "trade_assets": trade_assets,
        "earn_assets": earn_assets,
    }


def estimate_account_value_usdt(
    futures: dict[str, Any],
    spot: dict[str, Any],
    prices: dict[str, Any],
    usdt_cny_rate: Any = "0",
) -> dict[str, Any]:
    futures_wallet = _to_decimal(futures.get("total_wallet_balance"))
    futures_unrealized = _to_decimal(futures.get("total_unrealized_profit"))
    futures_total = futures_wallet + futures_unrealized
    spot_total = Decimal("0")
    priced_assets: list[dict[str, str]] = []
    unpriced_assets: list[dict[str, str]] = []

    for asset in spot.get("assets", []):
        if not isinstance(asset, dict):
            continue
        asset_name = str(asset.get("asset", "")).upper()
        quantity = _to_decimal(asset.get("total_balance"))
        if not asset_name or quantity == Decimal("0"):
            continue
        underlying_asset = _underlying_spot_asset(asset_name)
        price = Decimal("1") if underlying_asset == "USDT" else _to_decimal(prices.get(f"{underlying_asset}USDT"))
        if price <= Decimal("0"):
            unpriced_assets.append(
                {
                    "asset": asset_name,
                    "underlying_asset": underlying_asset,
                    "total_balance": _format_decimal(quantity),
                }
            )
            continue
        value = quantity * price
        spot_total += value
        priced_assets.append(
            {
                "asset": asset_name,
                "underlying_asset": underlying_asset,
                "total_balance": _format_decimal(quantity),
                "usdt_price": _format_decimal(price),
                "estimated_value_usdt": _format_decimal(value),
            }
        )

    total_usdt = futures_total + spot_total
    cny_rate = _to_decimal(usdt_cny_rate)
    total_cny = total_usdt * cny_rate if cny_rate > Decimal("0") else Decimal("0")

    return {
        "valuation_currency": "USDT",
        "estimated_futures_usdt": _format_decimal(futures_total),
        "estimated_spot_usdt": _format_decimal(spot_total),
        "estimated_total_usdt": _format_decimal(total_usdt),
        "usdt_cny_rate": _format_decimal(cny_rate),
        "estimated_total_cny": _format_decimal(total_cny),
        "priced_assets": priced_assets,
        "unpriced_assets": unpriced_assets,
        "unpriced_asset_count": len(unpriced_assets),
    }


def _asset_summary(asset: dict[str, Any]) -> dict[str, str]:
    return {
        "asset": str(asset.get("asset", "")),
        "wallet_balance": str(asset.get("walletBalance", "0")),
        "unrealized_profit": str(asset.get("unrealizedProfit", "0")),
        "margin_balance": str(asset.get("marginBalance", "0")),
        "available_balance": str(asset.get("availableBalance", "0")),
    }


def _position_summary(position: dict[str, Any]) -> dict[str, str]:
    return {
        "symbol": str(position.get("symbol", "")),
        "position_amt": str(position.get("positionAmt", "0")),
        "entry_price": str(position.get("entryPrice", "0")),
        "unrealized_profit": str(position.get("unrealizedProfit", "0")),
        "leverage": str(position.get("leverage", "0")),
    }


def _spot_asset_summary(balance: dict[str, Any]) -> dict[str, str]:
    free = _to_decimal(balance.get("free"))
    locked = _to_decimal(balance.get("locked"))
    return {
        "asset": str(balance.get("asset", "")),
        "free_balance": _format_decimal(free),
        "locked_balance": _format_decimal(locked),
        "total_balance": _format_decimal(free + locked),
    }


def _is_earn_asset(asset: str) -> bool:
    return asset.upper().startswith("LD")


def _underlying_spot_asset(asset: str) -> str:
    asset = asset.upper()
    if asset.startswith("LD") and len(asset) > 2:
        return asset[2:]
    return asset


def _is_non_zero_row(row: dict[str, Any], keys: list[str]) -> bool:
    return any(_to_float(row.get(key)) != 0.0 for key in keys)


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _to_decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0"))
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _format_decimal(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"
