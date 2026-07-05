import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from urllib.error import URLError

from bot.binance_public import BinancePublicClient, UrllibTransport


class FakeHttpResponse:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self.body


class FakeTransport:
    def __init__(self):
        self.urls = []

    def get_json(self, url):
        self.urls.append(url)
        if url.endswith("/fapi/v1/exchangeInfo"):
            return {
                "symbols": [
                    {
                        "symbol": "DOGEUSDT",
                        "status": "TRADING",
                        "quoteAsset": "USDT",
                        "filters": [
                            {"filterType": "LOT_SIZE", "minQty": "1", "stepSize": "1"},
                            {"filterType": "MIN_NOTIONAL", "notional": "5"},
                        ],
                    }
                ]
            }
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        if parsed.path == "/fapi/v1/klines":
            assert query["symbol"] == ["DOGEUSDT"]
            assert query["interval"] == ["5m"]
            assert query["limit"] == ["1"]
            return [[1, "1", "2", "0.5", "1.5", "100"]]
        if "/fapi/v1/ticker/24hr" in url:
            return [{"symbol": "DOGEUSDT", "lastPrice": "0.2", "quoteVolume": "50000000", "priceChangePercent": "12"}]
        if parsed.path == "/futures/data/takerlongshortRatio":
            assert query["symbol"] == ["DOGEUSDT"]
            assert query["period"] == ["5m"]
            assert query["limit"] == ["1"]
            return [{"buySellRatio": "1.5", "buyVol": "150", "sellVol": "100", "timestamp": "1"}]
        if parsed.path == "/futures/data/globalLongShortAccountRatio":
            assert query["symbol"] == ["DOGEUSDT"]
            assert query["period"] == ["5m"]
            assert query["limit"] == ["1"]
            return [{"longShortRatio": "1.2", "longAccount": "0.55", "shortAccount": "0.45", "timestamp": "1"}]
        if parsed.path == "/futures/data/openInterestHist":
            assert query["symbol"] == ["DOGEUSDT"]
            assert query["period"] == ["5m"]
            assert query["limit"] == ["2"]
            return [
                {"sumOpenInterest": "100", "sumOpenInterestValue": "20", "timestamp": "1"},
                {"sumOpenInterest": "115", "sumOpenInterestValue": "23", "timestamp": "2"},
            ]
        if parsed.path == "/fapi/v1/premiumIndex":
            assert query["symbol"] == ["DOGEUSDT"]
            return {"symbol": "DOGEUSDT", "lastFundingRate": "0.0003"}
        if parsed.path == "/fapi/v1/depth":
            assert query["symbol"] == ["DOGEUSDT"]
            assert query["limit"] == ["5"]
            return {
                "lastUpdateId": 1,
                "bids": [["0.199", "1000"], ["0.198", "2000"]],
                "asks": [["0.201", "900"], ["0.202", "1800"]],
            }
        if parsed.path == "/fapi/v1/fundingRate":
            assert query["symbol"] == ["DOGEUSDT"]
            assert query["limit"] == ["1"]
            return [{"symbol": "DOGEUSDT", "fundingRate": "0.0003", "fundingTime": 123}]
        raise AssertionError(f"unexpected url {url}")


class HistoricalMetricsTransport:
    def get_json(self, url):
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        assert query["symbol"] == ["DOGEUSDT"]
        assert query["limit"] == ["3"]
        assert query["startTime"] == ["1000"]
        assert query["endTime"] == ["2000"]
        if parsed.path == "/futures/data/openInterestHist":
            assert query["period"] == ["5m"]
            return [
                {"sumOpenInterest": "100", "timestamp": "1000"},
                {"sumOpenInterest": "110", "timestamp": "1300"},
                {"sumOpenInterest": "121", "timestamp": "1600"},
            ]
        if parsed.path == "/futures/data/takerlongshortRatio":
            assert query["period"] == ["5m"]
            return [
                {"buySellRatio": "1.2", "timestamp": "1000"},
                {"buySellRatio": "1.7", "timestamp": "1300"},
                {"buySellRatio": "1.1", "timestamp": "1600"},
            ]
        if parsed.path == "/futures/data/globalLongShortAccountRatio":
            assert query["period"] == ["5m"]
            return [
                {"longShortRatio": "1.1", "timestamp": "1000"},
                {"longShortRatio": "1.3", "timestamp": "1300"},
                {"longShortRatio": "1.0", "timestamp": "1600"},
            ]
        if parsed.path == "/fapi/v1/fundingRate":
            return [
                {"fundingRate": "0.0002", "fundingTime": 1000},
                {"fundingRate": "0.0004", "fundingTime": 1500},
            ]
        raise AssertionError(f"unexpected url {url}")


class BinancePublicClientTests(unittest.TestCase):
    def test_urllib_transport_retries_transient_network_errors(self):
        calls = {"count": 0}

        def fake_urlopen(request, timeout):
            calls["count"] += 1
            if calls["count"] < 3:
                raise URLError("_ssl handshake timed out")
            return FakeHttpResponse(b'{"ok": true}')

        transport = UrllibTransport(timeout_seconds=1, max_retries=2, retry_backoff_seconds=0.01)
        with patch("bot.binance_public.urlopen", side_effect=fake_urlopen), patch("bot.binance_public.time.sleep") as sleep:
            data = transport.get_json("https://example.test/api")

        self.assertEqual(data, {"ok": True})
        self.assertEqual(calls["count"], 3)
        self.assertEqual(sleep.call_count, 2)

    def test_exchange_info_parses_symbol_filter(self):
        client = BinancePublicClient(transport=FakeTransport())
        filters = client.exchange_filters()
        self.assertEqual(filters["DOGEUSDT"].min_qty, 1.0)
        self.assertEqual(filters["DOGEUSDT"].step_size, 1.0)
        self.assertEqual(filters["DOGEUSDT"].min_notional, 5.0)

    def test_klines_and_tickers_parse_numbers(self):
        client = BinancePublicClient(transport=FakeTransport())
        candles = client.klines("DOGEUSDT", "5m", 1)
        tickers = client.tickers_24h()
        self.assertEqual(candles[0].close, 1.5)
        self.assertEqual(tickers[0].symbol, "DOGEUSDT")
        self.assertEqual(tickers[0].quote_volume_24h, 50000000.0)

    def test_taker_ratio_uses_public_endpoint(self):
        transport = FakeTransport()
        client = BinancePublicClient(transport=transport)
        rows = client.taker_buy_sell_ratio("DOGEUSDT", "5m", 1)
        self.assertEqual(rows[-1]["buySellRatio"], "1.5")
        parsed = urlparse(transport.urls[-1])
        query = parse_qs(parsed.query)
        self.assertEqual(parsed.path, "/futures/data/takerlongshortRatio")
        self.assertEqual(query["symbol"], ["DOGEUSDT"])
        self.assertEqual(query["period"], ["5m"])
        self.assertEqual(query["limit"], ["1"])

    def test_candidate_metrics_combines_public_flow_endpoints(self):
        client = BinancePublicClient(transport=FakeTransport())
        metrics = client.candidate_metrics("DOGEUSDT")
        self.assertEqual(metrics["taker_buy_sell_ratio"], 1.5)
        self.assertEqual(metrics["long_short_ratio"], 1.2)
        self.assertEqual(metrics["funding_rate"], 0.0003)
        self.assertAlmostEqual(metrics["oi_change"], 0.15)

    def test_historical_candidate_metrics_aligns_flow_rows_by_timestamp(self):
        client = BinancePublicClient(transport=HistoricalMetricsTransport())

        rows = client.historical_candidate_metrics(
            "DOGEUSDT",
            period="5m",
            limit=3,
            start_time=1000,
            end_time=2000,
        )

        self.assertEqual([row["timestamp"] for row in rows], [1000, 1300, 1600])
        self.assertAlmostEqual(rows[0]["oi_change"], 0.0)
        self.assertAlmostEqual(rows[1]["oi_change"], 0.10)
        self.assertAlmostEqual(rows[2]["oi_change"], 0.10)
        self.assertEqual(rows[1]["taker_buy_sell_ratio"], 1.7)
        self.assertEqual(rows[1]["long_short_ratio"], 1.3)
        self.assertEqual(rows[2]["funding_rate"], 0.0004)

    def test_order_book_parses_depth_levels(self):
        client = BinancePublicClient(transport=FakeTransport())
        book = client.order_book("DOGEUSDT", limit=5)

        self.assertEqual(book.symbol, "DOGEUSDT")
        self.assertEqual(book.bids[0], (0.199, 1000.0))
        self.assertEqual(book.asks[0], (0.201, 900.0))
        self.assertAlmostEqual(book.mid_price, 0.2)

    def test_funding_rate_history_uses_public_endpoint(self):
        transport = FakeTransport()
        client = BinancePublicClient(transport=transport)
        rows = client.funding_rate_history("DOGEUSDT", limit=1)

        self.assertEqual(rows[0]["fundingRate"], "0.0003")
        parsed = urlparse(transport.urls[-1])
        query = parse_qs(parsed.query)
        self.assertEqual(parsed.path, "/fapi/v1/fundingRate")
        self.assertEqual(query["symbol"], ["DOGEUSDT"])
        self.assertEqual(query["limit"], ["1"])


if __name__ == "__main__":
    unittest.main()
