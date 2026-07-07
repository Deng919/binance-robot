import json
import tempfile
import unittest
from pathlib import Path

from bot.config import BotConfig
from bot.journal import JsonlJournal
from bot.models import Candle, MarketSnapshot, SymbolFilter
from bot.runner import run_dry_scan, run_replay_file


class FakeClient:
    def exchange_filters(self):
        return {
            "DOGEUSDT": SymbolFilter("DOGEUSDT", 1, 1, 5),
            "BTCUSDT": SymbolFilter("BTCUSDT", 0.001, 0.001, 5),
        }

    def tickers_24h(self):
        return [
            MarketSnapshot("DOGEUSDT", 0.2, 50_000_000, 0.10),
            MarketSnapshot("BTCUSDT", 60000, 1_000_000_000, 0.05),
        ]

    def klines(self, symbol, interval, limit):
        if symbol == "DOGEUSDT":
            return [
                Candle(i, 1 + i * 0.01, 1.1 + i * 0.01, 0.9 + i * 0.01, 1.05 + i * 0.01, 100 + i)
                for i in range(70)
            ]
        return [Candle(i, 100, 101, 99, 100, 1) for i in range(70)]


class RunnerIntegrationTests(unittest.TestCase):
    def test_run_dry_scan_writes_candidate_events(self):
        cfg = BotConfig.default()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")
            count = run_dry_scan(cfg, FakeClient(), journal, iterations=1)
            rows = list(journal.read_events())
        self.assertGreaterEqual(count, 1)
        symbols = [row["data"]["symbol"] for row in rows if row["type"] == "candidate"]
        self.assertGreaterEqual(len(symbols), 2)
        self.assertEqual(symbols[0], "BTCUSDT")
        self.assertIn("DOGEUSDT", symbols)

    def test_replay_file_is_deterministic(self):
        candles = [
            [i, 1 + i * 0.01, 1.1 + i * 0.01, 0.9 + i * 0.01, 1.05 + i * 0.01, 100 + i]
            for i in range(70)
        ]
        replay_data = {
            "tickers": [
                {
                    "symbol": "DOGEUSDT",
                    "last_price": 0.2,
                    "quote_volume_24h": 50_000_000,
                    "price_change_pct_24h": 0.1,
                }
            ],
            "filters": {"DOGEUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5}},
            "candles": {"DOGEUSDT": candles},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "replay.json"
            path.write_text(json.dumps(replay_data), encoding="utf-8")
            journal1 = JsonlJournal(Path(tmp) / "events1.jsonl")
            journal2 = JsonlJournal(Path(tmp) / "events2.jsonl")
            count1 = run_replay_file(BotConfig.default(), path, journal1)
            count2 = run_replay_file(BotConfig.default(), path, journal2)
        self.assertEqual(count1, count2)
        self.assertEqual(count1, 1)


if __name__ == "__main__":
    unittest.main()
