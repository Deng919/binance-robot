import hmac
import json
import unittest
from hashlib import sha256
from urllib.parse import parse_qs, urlparse

from bot.binance_signed import (
    BinanceCredentials,
    BinanceSignedClient,
    estimate_account_value_usdt,
    summarize_account_info,
    summarize_spot_account_info,
)


class FakeSignedTransport:
    def __init__(self):
        self.calls = []

    def get_json(self, url, headers):
        self.calls.append((url, headers))
        if url.endswith("/fapi/v1/time"):
            return {"serverTime": 1234567890000}
        if url.endswith("/api/v3/time"):
            return {"serverTime": 1234567890000}
        parsed = urlparse(url)
        if parsed.path == "/fapi/v1/commissionRate":
            return {
                "symbol": "BTCUSDT",
                "makerCommissionRate": "0.000200",
                "takerCommissionRate": "0.000500",
            }
        if parsed.path == "/sapi/v1/asset/tradeFee":
            return [
                {
                    "symbol": "BTCUSDT",
                    "makerCommission": "0.001",
                    "takerCommission": "0.001",
                }
            ]
        if parsed.path == "/api/v3/ticker/price":
            return [
                {"symbol": "BTCUSDT", "price": "100000"},
                {"symbol": "SOLUSDT", "price": "20"},
            ]
        if "/api/v3/account" in url:
            return {
                "balances": [
                    {"asset": "USDT", "free": "21.5", "locked": "1.0"},
                    {"asset": "BNB", "free": "0", "locked": "0"},
                ]
            }
        return {
            "totalWalletBalance": "100.5",
            "totalUnrealizedProfit": "2.5",
            "availableBalance": "80.0",
            "assets": [
                {"asset": "USDT", "walletBalance": "100.5", "unrealizedProfit": "2.5", "marginBalance": "103.0"},
                {"asset": "BTC", "walletBalance": "0", "unrealizedProfit": "0", "marginBalance": "0"},
            ],
            "positions": [
                {
                    "symbol": "DOGEUSDT",
                    "positionAmt": "12",
                    "entryPrice": "0.2",
                    "unrealizedProfit": "1.5",
                    "leverage": "3",
                },
                {
                    "symbol": "BTCUSDT",
                    "positionAmt": "0",
                    "entryPrice": "0",
                    "unrealizedProfit": "0",
                    "leverage": "1",
                },
            ],
        }


class BinanceSignedClientTests(unittest.TestCase):
    def test_account_information_signs_query_and_uses_api_key_header(self):
        transport = FakeSignedTransport()
        creds = BinanceCredentials("api-key", "api-secret", "https://fapi.binance.com", 5000)
        client = BinanceSignedClient(creds, transport=transport, time_ms=lambda: 1234567890000)

        client.account_information()

        url, headers = transport.calls[-1]
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        unsigned_query = "recvWindow=5000&timestamp=1234567890000"
        expected_signature = hmac.new(b"api-secret", unsigned_query.encode("utf-8"), sha256).hexdigest()
        self.assertEqual(parsed.path, "/fapi/v3/account")
        self.assertEqual(headers["X-MBX-APIKEY"], "api-key")
        self.assertEqual(query["recvWindow"], ["5000"])
        self.assertEqual(query["timestamp"], ["1234567890000"])
        self.assertEqual(query["signature"], [expected_signature])
        self.assertTrue(transport.calls[0][0].endswith("/fapi/v1/time"))

    def test_account_information_uses_server_time_for_signature(self):
        transport = FakeSignedTransport()
        creds = BinanceCredentials("api-key", "api-secret", "https://fapi.binance.com", 5000)
        client = BinanceSignedClient(creds, transport=transport, time_ms=lambda: 9999999999999)

        client.account_information()

        parsed = urlparse(transport.calls[-1][0])
        query = parse_qs(parsed.query)
        self.assertEqual(query["timestamp"], ["1234567890000"])

    def test_spot_account_information_uses_spot_base_url_and_time_path(self):
        transport = FakeSignedTransport()
        creds = BinanceCredentials(
            "api-key",
            "api-secret",
            "https://fapi.binance.com",
            5000,
            spot_base_url="https://api.binance.com",
        )
        client = BinanceSignedClient(creds, transport=transport, time_ms=lambda: 1234567890000)

        client.spot_account_information()

        self.assertTrue(transport.calls[-2][0].endswith("/api/v3/time"))
        parsed = urlparse(transport.calls[-1][0])
        self.assertEqual(parsed.scheme + "://" + parsed.netloc, "https://api.binance.com")
        self.assertEqual(parsed.path, "/api/v3/account")

    def test_futures_commission_rate_returns_fee_rates(self):
        transport = FakeSignedTransport()
        creds = BinanceCredentials("api-key", "api-secret", "https://fapi.binance.com", 5000)
        client = BinanceSignedClient(creds, transport=transport, time_ms=lambda: 1234567890000)

        rates = client.futures_commission_rate("BTCUSDT")

        parsed = urlparse(transport.calls[-1][0])
        query = parse_qs(parsed.query)
        self.assertEqual(parsed.path, "/fapi/v1/commissionRate")
        self.assertEqual(query["symbol"], ["BTCUSDT"])
        self.assertEqual(rates.maker, 0.0002)
        self.assertEqual(rates.taker, 0.0005)
        self.assertEqual(rates.source, "binance_futures")

    def test_spot_trade_fee_returns_fee_rates(self):
        transport = FakeSignedTransport()
        creds = BinanceCredentials(
            "api-key",
            "api-secret",
            "https://fapi.binance.com",
            5000,
            spot_base_url="https://api.binance.com",
        )
        client = BinanceSignedClient(creds, transport=transport, time_ms=lambda: 1234567890000)

        rates = client.spot_trade_fee("BTCUSDT")

        parsed = urlparse(transport.calls[-1][0])
        query = parse_qs(parsed.query)
        self.assertEqual(parsed.path, "/sapi/v1/asset/tradeFee")
        self.assertEqual(query["symbol"], ["BTCUSDT"])
        self.assertEqual(rates.maker, 0.001)
        self.assertEqual(rates.taker, 0.001)
        self.assertEqual(rates.source, "binance_spot")

    def test_summarize_account_info_filters_zero_rows(self):
        summary = summarize_account_info(FakeSignedTransport().get_json("unused", {}))

        self.assertEqual(summary["total_wallet_balance"], "100.5")
        self.assertEqual(summary["available_balance"], "80.0")
        self.assertEqual([asset["asset"] for asset in summary["assets"]], ["USDT"])
        self.assertEqual([position["symbol"] for position in summary["positions"]], ["DOGEUSDT"])

    def test_summary_is_json_serializable(self):
        summary = summarize_account_info(FakeSignedTransport().get_json("unused", {}))

        json.dumps(summary, ensure_ascii=False, sort_keys=True)

    def test_summarize_spot_account_info_filters_zero_balances(self):
        summary = summarize_spot_account_info(
            {
                "balances": [
                    {"asset": "USDT", "free": "21.5", "locked": "1.0"},
                    {"asset": "SOL", "free": "2", "locked": "0.5"},
                    {"asset": "BNB", "free": "0", "locked": "0"},
                ]
            }
        )

        self.assertEqual(summary["total_usdt_balance"], "22.5")
        self.assertEqual(summary["available_usdt_balance"], "21.5")
        self.assertEqual(summary["asset_count"], 2)
        self.assertEqual([asset["asset"] for asset in summary["assets"]], ["USDT", "SOL"])

    def test_summarize_spot_account_info_classifies_ld_earn_assets(self):
        summary = summarize_spot_account_info(
            {
                "balances": [
                    {"asset": "LDUSDT", "free": "0.5", "locked": "0"},
                    {"asset": "LDBTC", "free": "0.01", "locked": "0"},
                    {"asset": "USDT", "free": "2", "locked": "0"},
                    {"asset": "SOL", "free": "1", "locked": "0"},
                ]
            }
        )

        self.assertEqual(summary["total_usdt_balance"], "2")
        self.assertEqual(summary["available_usdt_balance"], "2")
        self.assertEqual(summary["asset_count"], 4)
        self.assertEqual(summary["trade_asset_count"], 2)
        self.assertEqual(summary["earn_asset_count"], 2)
        self.assertEqual([asset["asset"] for asset in summary["trade_assets"]], ["USDT", "SOL"])
        self.assertEqual([asset["asset"] for asset in summary["earn_assets"]], ["LDUSDT", "LDBTC"])

    def test_estimate_account_value_usdt_values_spot_earn_and_futures_assets(self):
        futures = {"total_wallet_balance": "5", "total_unrealized_profit": "1"}
        spot = summarize_spot_account_info(
            {
                "balances": [
                    {"asset": "LDUSDT", "free": "0.5", "locked": "0"},
                    {"asset": "LDBTC", "free": "0.01", "locked": "0"},
                    {"asset": "USDT", "free": "2", "locked": "0"},
                    {"asset": "SOL", "free": "1", "locked": "0"},
                    {"asset": "LDOPG", "free": "3", "locked": "0"},
                ]
            }
        )

        estimate = estimate_account_value_usdt(futures, spot, {"BTCUSDT": "100000", "SOLUSDT": "20"}, usdt_cny_rate="7.2")

        self.assertEqual(estimate["estimated_futures_usdt"], "6")
        self.assertEqual(estimate["estimated_spot_usdt"], "1022.5")
        self.assertEqual(estimate["estimated_total_usdt"], "1028.5")
        self.assertEqual(estimate["usdt_cny_rate"], "7.2")
        self.assertEqual(estimate["estimated_total_cny"], "7405.2")
        self.assertEqual(estimate["unpriced_asset_count"], 1)
        self.assertEqual(estimate["unpriced_assets"][0]["asset"], "LDOPG")

    def test_spot_ticker_prices_returns_price_map(self):
        transport = FakeSignedTransport()
        creds = BinanceCredentials("api-key", "api-secret", "https://fapi.binance.com", 5000)
        client = BinanceSignedClient(creds, transport=transport, time_ms=lambda: 1234567890000)

        prices = client.spot_ticker_prices()

        self.assertEqual(prices["BTCUSDT"], "100000")
        self.assertEqual(prices["SOLUSDT"], "20")


if __name__ == "__main__":
    unittest.main()
