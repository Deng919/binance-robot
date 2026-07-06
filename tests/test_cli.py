import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from bot.cost_model import FeeRates
from bot.cli import main
from bot.cost_model import OrderBook
from bot.models import Candle, MarketSnapshot, SymbolFilter


class CliTests(unittest.TestCase):
    def test_report_command_prints_report_from_empty_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "events.jsonl"
            code = main(["report", "--journal", str(journal)])
        self.assertEqual(code, 0)

    def test_dry_run_accepts_iterations_zero(self):
        code = main(["dry-run", "--iterations", "0"])
        self.assertEqual(code, 0)

    def test_paper_loop_accepts_iterations_zero(self):
        code = main(["paper-loop", "--iterations", "0"])
        self.assertEqual(code, 0)

    def test_paper_loop_accepts_account_state_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            account_state = Path(tmp) / "account-state.json"
            code = main(["paper-loop", "--iterations", "0", "--account-state", str(account_state)])
        self.assertEqual(code, 0)

    def test_paper_loop_builds_live_fee_cost_model_when_credentials_exist(self):
        class FakeCostClient:
            def futures_commission_rate(self, symbol):
                return FeeRates(maker=0.0001, taker=0.0003, source="live-test")

        captured = {}

        def fake_loop(*args, **kwargs):
            captured["cost_model"] = kwargs["cost_model"]
            return {"candidates": 0, "signals": 0, "opened": 0, "closed": 0, "loop_errors": 0}

        with patch("bot.cli.load_binance_credentials", return_value=object()):
            with patch("bot.cli.BinanceSignedClient", return_value=FakeCostClient()):
                with patch("bot.cli.run_paper_strategy_loop", side_effect=fake_loop):
                    code = main(["paper-loop", "--iterations", "0"])

        fill = captured["cost_model"].estimate_fill("BTCUSDT", "BUY", 1.0, 100.0, order_type="LIMIT")
        self.assertEqual(code, 0)
        self.assertEqual(fill.fee_rate, 0.0001)

    def test_replay_strategy_command_writes_closed_trade(self):
        replay_data = {
            "market_regime": "STRONG",
            "tickers": [
                {
                    "symbol": "DOGEUSDT",
                    "last_price": 111.0,
                    "quote_volume_24h": 80_000_000,
                    "price_change_pct_24h": 0.18,
                }
            ],
            "filters": {"DOGEUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5}},
            "candles": {"DOGEUSDT": self._breakout_replay_candles()},
            "metrics": {
                "DOGEUSDT": {
                    "oi_change": 0.03,
                    "taker_buy_sell_ratio": 1.8,
                    "funding_rate": 0.0001,
                    "long_short_ratio": 1.2,
                    "is_basket_leader": True,
                }
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            replay_path = Path(tmp) / "replay.json"
            journal_path = Path(tmp) / "strategy-events.jsonl"
            replay_path.write_text(json.dumps(replay_data), encoding="utf-8")

            code = main(["replay-strategy", "--input", str(replay_path), "--journal", str(journal_path)])

            rows = [json.loads(line) for line in journal_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(code, 0)
        self.assertIn("closed_trade", [row["type"] for row in rows])

    def test_parameter_scan_command_outputs_ranked_results(self):
        replay_data = {
            "market_regime": "STRONG",
            "tickers": [
                {
                    "symbol": "DOGEUSDT",
                    "last_price": 111.0,
                    "quote_volume_24h": 80_000_000,
                    "price_change_pct_24h": 0.18,
                }
            ],
            "filters": {"DOGEUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5}},
            "candles": {"DOGEUSDT": self._breakout_replay_candles()},
            "metrics": {
                "DOGEUSDT": {
                    "oi_change": 0.03,
                    "taker_buy_sell_ratio": 1.8,
                    "funding_rate": 0.0001,
                    "long_short_ratio": 1.2,
                    "is_basket_leader": True,
                }
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            replay_path = Path(tmp) / "replay.json"
            replay_path.write_text(json.dumps(replay_data), encoding="utf-8")
            output = StringIO()

            with redirect_stdout(output):
                code = main(["parameter-scan", "--input", str(replay_path), "--min-entry-scores", "45,70", "--directions", "LONG"])

        rows = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertGreaterEqual(len(rows), 2)
        self.assertIn("report", rows[0])
        self.assertIn("min_entry_score", rows[0]["config"])

    def test_walk_forward_command_outputs_out_of_sample_report(self):
        replay_data = {
            "market_regime": "STRONG",
            "tickers": [
                {
                    "symbol": "DOGEUSDT",
                    "last_price": 115.0,
                    "quote_volume_24h": 80_000_000,
                    "price_change_pct_24h": 0.18,
                }
            ],
            "filters": {"DOGEUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5}},
            "candles": {"DOGEUSDT": self._two_breakout_windows()},
            "metrics": {
                "DOGEUSDT": {
                    "oi_change": 0.03,
                    "taker_buy_sell_ratio": 1.8,
                    "funding_rate": 0.0001,
                    "long_short_ratio": 1.2,
                    "is_basket_leader": True,
                }
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            replay_path = Path(tmp) / "history.json"
            replay_path.write_text(json.dumps(replay_data), encoding="utf-8")
            output = StringIO()

            with redirect_stdout(output):
                code = main(
                    [
                        "walk-forward",
                        "--input",
                        str(replay_path),
                        "--min-entry-scores",
                        "45,70",
                        "--directions",
                        "LONG",
                        "--train-window",
                        "90",
                        "--test-window",
                        "90",
                        "--step",
                        "90",
                        "--min-oos-trades",
                        "1",
                    ]
                )

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["diagnostics"]["window_count"], 1)
        self.assertIn("aggregate", payload)
        self.assertIn("verdict", payload)

    def test_capture_replay_command_writes_historical_metrics_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "captured.json"
            with patch("bot.cli.BinancePublicClient", return_value=CaptureReplayCliFakeClient()):
                code = main(
                    [
                        "capture-replay",
                        "--output",
                        str(output_path),
                        "--symbols",
                        "DOGEUSDT",
                        "--limit",
                        "3",
                    ]
                )

            payload = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["symbols"], ["DOGEUSDT"])
        self.assertEqual(payload["metrics_history"]["DOGEUSDT"][1]["taker_buy_sell_ratio"], 1.7)

    def test_capture_free_snapshot_command_appends_store_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "metrics.jsonl"
            with patch("bot.cli.BinancePublicClient", return_value=FreeDataCliFakeClient()):
                code = main(
                    [
                        "capture-free-snapshot",
                        "--symbols",
                        "DOGEUSDT",
                        "--store",
                        str(store),
                    ]
                )

            rows = [json.loads(line) for line in store.read_text(encoding="utf-8").splitlines()]

        self.assertEqual(code, 0)
        self.assertEqual(rows[0]["data"]["DOGEUSDT"]["metrics"]["taker_buy_sell_ratio"], 1.8)

    def test_free_store_to_replay_command_merges_metrics_history(self):
        replay_data = {
            "symbols": ["DOGEUSDT"],
            "candles": {"DOGEUSDT": [[1000, 1, 1, 1, 1, 1], [1300, 1, 1, 1, 1, 1]]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            replay_path = Path(tmp) / "replay.json"
            store_path = Path(tmp) / "metrics.jsonl"
            output_path = Path(tmp) / "merged.json"
            replay_path.write_text(json.dumps(replay_data), encoding="utf-8")
            store_path.write_text(
                json.dumps(
                    {
                        "timestamp": 1300,
                        "data": {
                            "DOGEUSDT": {
                                "metrics": {
                                    "taker_buy_sell_ratio": 1.9,
                                    "oi_change": 0.02,
                                }
                            }
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            code = main(
                [
                    "free-store-to-replay",
                    "--input-replay",
                    str(replay_path),
                    "--store",
                    str(store_path),
                    "--output",
                    str(output_path),
                ]
            )
            payload = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["metrics_history"]["DOGEUSDT"][0]["timestamp"], 1300)

    def test_binance_vision_download_command_uses_free_data_downloader(self):
        captured = {}

        def fake_download(**kwargs):
            captured.update(kwargs)
            Path(kwargs["output_dir"]).mkdir(parents=True, exist_ok=True)
            path = Path(kwargs["output_dir"]) / "DOGEUSDT-5m-2026-07-01.zip"
            path.write_bytes(b"zip")
            return [path]

        with tempfile.TemporaryDirectory() as tmp:
            with patch("bot.cli.download_binance_vision_files", side_effect=fake_download):
                code = main(
                    [
                        "binance-vision-download",
                        "--symbols",
                        "DOGEUSDT",
                        "--data-type",
                        "klines",
                        "--interval",
                        "5m",
                        "--start-date",
                        "2026-07-01",
                        "--end-date",
                        "2026-07-01",
                        "--output-dir",
                        tmp,
                    ]
                )

        self.assertEqual(code, 0)
        self.assertEqual(captured["symbols"], ["DOGEUSDT"])
        self.assertEqual(captured["data_type"], "klines")

    def test_medium_term_command_prints_replay_analysis(self):
        replay_data = {
            "tickers": [
                {
                    "symbol": "ALPHAUSDT",
                    "last_price": 190.0,
                    "quote_volume_24h": 90_000_000,
                    "price_change_pct_24h": 0.12,
                }
            ],
            "filters": {"ALPHAUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5}},
            "candles": {
                "ALPHAUSDT": [
                    [i, 100.0 + i, 102.0 + i, 99.0 + i, 100.0 + i, 1000.0 + i]
                    for i in range(90)
                ]
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            replay_path = Path(tmp) / "medium-replay.json"
            replay_path.write_text(json.dumps(replay_data), encoding="utf-8")
            output = StringIO()

            with redirect_stdout(output):
                code = main(["medium-term", "--input", str(replay_path)])

        rows = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(rows[0]["symbol"], "ALPHAUSDT")
        self.assertEqual(rows[0]["action"], "FAVORABLE")

    def test_account_command_prints_read_only_summary(self):
        class FakeAccountClient:
            def account_information(self):
                return {
                    "totalWalletBalance": "25.0",
                    "totalUnrealizedProfit": "0.5",
                    "availableBalance": "20.0",
                    "assets": [{"asset": "USDT", "walletBalance": "25.0", "unrealizedProfit": "0.5"}],
                    "positions": [{"symbol": "DOGEUSDT", "positionAmt": "10", "entryPrice": "0.2"}],
                }

            def spot_account_information(self):
                return {
                    "balances": [
                        {"asset": "USDT", "free": "5.0", "locked": "1.0"},
                        {"asset": "BNB", "free": "0", "locked": "0"},
                    ]
                }

        output = StringIO()
        with patch("bot.cli.load_binance_credentials", return_value=object()):
            with patch("bot.cli.BinanceSignedClient", return_value=FakeAccountClient()):
                with redirect_stdout(output):
                    code = main(["account"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["mode"], "read_only")
        self.assertEqual(payload["account"]["futures"]["total_wallet_balance"], "25.0")
        self.assertEqual(payload["account"]["spot"]["total_usdt_balance"], "6")
        self.assertEqual(payload["account"]["total_wallet_balance"], "25.0")
        self.assertNotIn("secret", output.getvalue().lower())

    def test_experiment_loop_command_runs_selected_strategies(self):
        captured = {}

        def fake_experiment_loop(**kwargs):
            captured.update(kwargs)
            return {"rounds": 1, "strategies": [{"name": "trend_breakout"}]}

        output = StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            with patch("bot.cli.run_experiment_loop", side_effect=fake_experiment_loop):
                with redirect_stdout(output):
                    code = main(
                        [
                            "experiment-loop",
                            "--root",
                            tmp,
                            "--strategies",
                            "trend_breakout,range_reversion",
                            "--iterations",
                            "1",
                            "--interval-seconds",
                            "0",
                        ]
                    )

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["rounds"], 1)
        self.assertEqual(captured["root"], Path(tmp))
        self.assertEqual([row.name for row in captured["strategies"]], ["trend_breakout", "range_reversion"])
        self.assertEqual(captured["iterations"], 1)

    def test_experiment_report_command_prints_strategy_comparison(self):
        report = {
            "root": "data/paper/experiments",
            "best": {"name": "trend_breakout"},
            "strategies": [{"name": "trend_breakout", "rank": 1}],
        }
        output = StringIO()
        with patch("bot.cli.build_experiment_report", return_value=report):
            with redirect_stdout(output):
                code = main(["experiment-report", "--root", "data/paper/experiments"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["best"]["name"], "trend_breakout")
        self.assertEqual(payload["strategies"][0]["rank"], 1)

    @staticmethod
    def _breakout_replay_candles():
        rows = []
        for i in range(70):
            rows.append([i, 100.0, 101.0, 99.0, 100.0, 100.0])
        rows.append([70, 100.0, 112.0, 99.0, 111.0, 1000.0])
        rows.append([71, 111.0, 116.0, 110.0, 115.0, 900.0])
        return rows

    @staticmethod
    def _two_breakout_windows():
        rows = []
        for i in range(180):
            rows.append([i, 100.0, 101.0, 99.0, 100.0, 100.0])
        rows[70] = [70, 100.0, 112.0, 99.0, 111.0, 1000.0]
        rows[71] = [71, 111.0, 116.0, 110.0, 115.0, 900.0]
        rows[160] = [160, 100.0, 112.0, 99.0, 111.0, 1000.0]
        rows[161] = [161, 111.0, 116.0, 110.0, 115.0, 900.0]
        return rows


class CaptureReplayCliFakeClient:
    def exchange_filters(self):
        return {"DOGEUSDT": SymbolFilter("DOGEUSDT", 1, 1, 5)}

    def tickers_24h(self):
        return [MarketSnapshot("DOGEUSDT", 0.2, 50_000_000, 0.12)]

    def klines(self, symbol, interval, limit):
        return [
            Candle(1000, 1.0, 1.1, 0.9, 1.0, 100),
            Candle(1300, 1.0, 1.2, 0.9, 1.1, 140),
            Candle(1600, 1.1, 1.3, 1.0, 1.2, 180),
        ]

    def historical_candidate_metrics(self, symbol, period, limit, start_time=None, end_time=None):
        return [
            {"timestamp": 1000, "taker_buy_sell_ratio": 1.1},
            {"timestamp": 1300, "taker_buy_sell_ratio": 1.7},
            {"timestamp": 1600, "taker_buy_sell_ratio": 1.4},
        ]


class FreeDataCliFakeClient:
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
            bids=[(0.199, 1000.0)],
            asks=[(0.201, 900.0)],
        )


if __name__ == "__main__":
    unittest.main()
