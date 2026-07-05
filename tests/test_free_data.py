import json
import tempfile
import unittest
from pathlib import Path

from bot.config import BotConfig
from bot.cost_model import OrderBook
from bot.free_data import (
    append_jsonl,
    binance_vision_url,
    build_metrics_history_from_store,
    capture_free_snapshot,
    merge_metrics_store_into_replay,
    run_capture_free_loop,
)


class FreeDataTests(unittest.TestCase):
    def test_binance_vision_url_builds_usdm_daily_kline_path(self):
        url = binance_vision_url(
            market="um",
            frequency="daily",
            data_type="klines",
            symbol="dogeusdt",
            date="2026-07-01",
            interval="5m",
        )

        self.assertEqual(
            url,
            "https://data.binance.vision/data/futures/um/daily/klines/DOGEUSDT/5m/DOGEUSDT-5m-2026-07-01.zip",
        )

    def test_binance_vision_url_builds_monthly_agg_trades_path(self):
        url = binance_vision_url(
            market="um",
            frequency="monthly",
            data_type="aggTrades",
            symbol="DOGEUSDT",
            date="2026-07",
        )

        self.assertEqual(
            url,
            "https://data.binance.vision/data/futures/um/monthly/aggTrades/DOGEUSDT/DOGEUSDT-aggTrades-2026-07.zip",
        )

    def test_capture_free_snapshot_records_metrics_and_order_book(self):
        snapshot = capture_free_snapshot(BotConfig.default(), FreeDataFakeClient(), symbols=["DOGEUSDT"], depth_limit=5)

        self.assertEqual(snapshot["symbols"], ["DOGEUSDT"])
        self.assertEqual(snapshot["data"]["DOGEUSDT"]["metrics"]["taker_buy_sell_ratio"], 1.8)
        self.assertEqual(snapshot["data"]["DOGEUSDT"]["order_book"]["bids"][0], [0.199, 1000.0])
        self.assertEqual(snapshot["data"]["DOGEUSDT"]["order_book"]["asks"][0], [0.201, 900.0])

    def test_store_rows_convert_to_metrics_history_for_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "metrics.jsonl"
            append_jsonl(
                store,
                {
                    "timestamp": 1000,
                    "data": {
                        "DOGEUSDT": {
                            "metrics": {
                                "oi_change": 0.03,
                                "taker_buy_sell_ratio": 1.8,
                            }
                        }
                    },
                },
            )
            append_jsonl(
                store,
                {
                    "timestamp": 1300,
                    "data": {
                        "DOGEUSDT": {
                            "metrics": {
                                "oi_change": 0.04,
                                "taker_buy_sell_ratio": 1.6,
                            }
                        }
                    },
                },
            )

            history = build_metrics_history_from_store(store)

        self.assertEqual(history["DOGEUSDT"][0]["timestamp"], 1000)
        self.assertEqual(history["DOGEUSDT"][1]["taker_buy_sell_ratio"], 1.6)

    def test_merge_metrics_store_into_existing_replay(self):
        replay = {
            "symbols": ["DOGEUSDT"],
            "candles": {"DOGEUSDT": [[1000, 1, 1, 1, 1, 1], [1300, 1, 1, 1, 1, 1]]},
            "metrics_history": {"DOGEUSDT": [{"timestamp": 1000, "taker_buy_sell_ratio": 1.1}]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "metrics.jsonl"
            append_jsonl(
                store,
                {
                    "timestamp": 1300,
                    "data": {"DOGEUSDT": {"metrics": {"taker_buy_sell_ratio": 1.9}}},
                },
            )

            merged = merge_metrics_store_into_replay(replay, store)

        self.assertEqual(len(merged["metrics_history"]["DOGEUSDT"]), 2)
        self.assertEqual(merged["metrics_history"]["DOGEUSDT"][-1]["timestamp"], 1300)
        self.assertEqual(merged["metrics_history"]["DOGEUSDT"][-1]["taker_buy_sell_ratio"], 1.9)

    def test_capture_free_loop_appends_multiple_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "metrics.jsonl"

            written = run_capture_free_loop(
                BotConfig.default(),
                FreeDataFakeClient(),
                symbols=["DOGEUSDT"],
                store_path=store,
                iterations=2,
                interval_seconds=0,
                sleep_fn=lambda _: None,
            )
            rows = store.read_text(encoding="utf-8").splitlines()

        self.assertEqual(written, 2)
        self.assertEqual(len(rows), 2)


class FreeDataFakeClient:
    def candidate_metrics(self, symbol):
        return {
            "oi_change": 0.03,
            "taker_buy_sell_ratio": 1.8,
            "funding_rate": 0.0001,
            "long_short_ratio": 1.2,
        }

    def order_book(self, symbol, limit=20):
        return OrderBook(
            symbol=symbol,
            bids=[(0.199, 1000.0), (0.198, 2000.0)],
            asks=[(0.201, 900.0), (0.202, 1800.0)],
        )


if __name__ == "__main__":
    unittest.main()
