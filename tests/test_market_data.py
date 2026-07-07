import unittest
import threading
import time
from dataclasses import replace

from bot.config import BotConfig
from bot.market_data import load_live_market, tradable_symbols
from bot.models import Candle, MarketSnapshot, SymbolFilter


class RecordingClient:
    def __init__(self):
        self.calls = []

    def exchange_filters(self):
        return {
            "DOGEUSDT": SymbolFilter("DOGEUSDT", 1, 1, 5),
            "SOLUSDT": SymbolFilter("SOLUSDT", 0.1, 0.1, 5),
            "BTCUSDT": SymbolFilter("BTCUSDT", 0.001, 0.001, 5),
            "BNBUSDT": SymbolFilter("BNBUSDT", 0.01, 0.01, 5),
        }

    def tickers_24h(self):
        return [
            MarketSnapshot("DOGEUSDT", 0.2, 50_000_000, 0.12),
            MarketSnapshot("SOLUSDT", 120.0, 5_000_000, 0.03),
            MarketSnapshot("BTCUSDT", 60000.0, 1_000_000_000, 0.02),
            MarketSnapshot("BNBUSDT", 600.0, 700_000_000, 0.05),
            MarketSnapshot("MISSINGUSDT", 1.0, 80_000_000, 0.05),
        ]

    def klines(self, symbol, interval, limit):
        self.calls.append((symbol, interval, limit))
        return [Candle(i, 1.0, 1.1, 0.9, 1.0, 100.0) for i in range(limit)]


class ConcurrentKlineClient:
    def __init__(self):
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def exchange_filters(self):
        return {
            f"COIN{i}USDT": SymbolFilter(f"COIN{i}USDT", 1, 1, 5)
            for i in range(4)
        }

    def tickers_24h(self):
        return [
            MarketSnapshot(f"COIN{i}USDT", 1.0, 20_000_000 + i, 0.01)
            for i in range(4)
        ]

    def klines(self, symbol, interval, limit):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(0.02)
        with self.lock:
            self.active -= 1
        return [Candle(i, 1.0, 1.1, 0.9, 1.0, 100.0) for i in range(limit)]


class MarketDataTests(unittest.TestCase):
    def test_tradable_symbols_includes_btc_and_filters_missing_and_low_volume_symbols(self):
        cfg = replace(BotConfig.default(), min_24h_quote_volume_usdt=10_000_000, candidate_limit=10)
        client = RecordingClient()

        symbols = tradable_symbols(cfg, client.exchange_filters(), client.tickers_24h())

        self.assertEqual(symbols, ["BTCUSDT", "BNBUSDT", "DOGEUSDT"])

    def test_load_live_market_uses_configured_interval_and_limit(self):
        cfg = replace(
            BotConfig.default(),
            min_24h_quote_volume_usdt=10_000_000,
            candidate_limit=10,
            market_data_interval="15m",
            market_data_limit=96,
        )
        client = RecordingClient()

        filters, tickers, candles_by_symbol = load_live_market(cfg, client)

        self.assertIn("DOGEUSDT", filters)
        self.assertEqual([ticker.symbol for ticker in tickers][:2], ["DOGEUSDT", "SOLUSDT"])
        self.assertEqual(list(candles_by_symbol), ["BTCUSDT", "BNBUSDT", "DOGEUSDT"])
        self.assertEqual(len(candles_by_symbol["DOGEUSDT"]), 96)
        self.assertEqual(
            client.calls,
            [("BTCUSDT", "15m", 96), ("BNBUSDT", "15m", 96), ("DOGEUSDT", "15m", 96)],
        )

    def test_load_live_market_prefetches_more_symbols_than_candidate_limit(self):
        cfg = replace(
            BotConfig.default(),
            min_24h_quote_volume_usdt=1_000_000,
            candidate_limit=1,
            market_data_prefetch_limit=3,
        )
        client = RecordingClient()

        load_live_market(cfg, client)

        self.assertEqual(
            [symbol for symbol, _, _ in client.calls],
            ["BTCUSDT", "BNBUSDT", "DOGEUSDT"],
        )

    def test_load_live_market_fetches_klines_concurrently(self):
        cfg = replace(
            BotConfig.default(),
            min_24h_quote_volume_usdt=1_000_000,
            candidate_limit=4,
            market_data_prefetch_limit=4,
            live_kline_workers=4,
        )
        client = ConcurrentKlineClient()

        load_live_market(cfg, client)

        self.assertGreater(client.max_active, 1)

    def test_tradable_symbols_prefers_liquid_and_active_symbols_before_limit(self):
        cfg = replace(BotConfig.default(), min_24h_quote_volume_usdt=1_000_000, candidate_limit=2)
        filters = {
            symbol: SymbolFilter(symbol, 1, 1, 5)
            for symbol in ["SLOWUSDT", "ACTIVEUSDT", "LIQUIDUSDT"]
        }
        tickers = [
            MarketSnapshot("SLOWUSDT", 1.0, 10_000_000, 0.01),
            MarketSnapshot("ACTIVEUSDT", 1.0, 8_000_000, 0.20),
            MarketSnapshot("LIQUIDUSDT", 1.0, 100_000_000, 0.02),
        ]

        symbols = tradable_symbols(cfg, filters, tickers)

        self.assertEqual(symbols, ["LIQUIDUSDT", "ACTIVEUSDT"])


if __name__ == "__main__":
    unittest.main()
