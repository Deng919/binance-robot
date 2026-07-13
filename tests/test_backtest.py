import json
import tempfile
import unittest
from pathlib import Path

from bot.backtest import _filter_out_of_sample_trades, run_walk_forward_file
from bot.config import BotConfig
from bot.models import ClosedTrade
from bot.report import build_report


class BacktestTests(unittest.TestCase):
    def test_walk_forward_test_slice_includes_warmup_bars(self):
        payload = _walk_forward_replay_payload()
        payload["candles"]["DOGEUSDT"] = _warmup_dependent_breakout_window()
        payload["tickers"][0]["last_price"] = 111.0
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.json"
            path.write_text(json.dumps(payload), encoding="utf-8")

            result = run_walk_forward_file(
                BotConfig.default(),
                path,
                min_entry_scores=[45],
                directions=["LONG"],
                train_window=90,
                test_window=30,
                step=30,
                min_oos_trades=1,
            )

        self.assertEqual(result["diagnostics"]["warmup_bars"], 70)
        self.assertEqual(result["windows"][0]["test"]["warmup_start_index"], 20)
        self.assertEqual(result["windows"][0]["test"]["report"]["trade_count"], 1)

    def test_out_of_sample_filter_attributes_trade_by_entry_time(self):
        before = ClosedTrade(
            "DOGEUSDT", "LONG", 1.0, 1.1, 1.0, 0.1, 0.0, 0.1,
            "MANUAL", "A", "DIRECT_BREAKOUT", opened_at=89, closed_at=95,
        )
        inside = ClosedTrade(
            "DOGEUSDT", "LONG", 1.0, 1.1, 1.0, 0.1, 0.0, 0.1,
            "MANUAL", "A", "DIRECT_BREAKOUT", opened_at=90, closed_at=95,
        )

        selected = _filter_out_of_sample_trades(
            [before, inside],
            {"DOGEUSDT": 90},
            {"DOGEUSDT": 119},
        )

        self.assertEqual(selected, [inside])

    def test_all_winning_report_has_infinite_profit_factor(self):
        trade = ClosedTrade(
            "DOGEUSDT", "LONG", 1.0, 1.1, 1.0, 0.1, 0.0, 0.1,
            "MANUAL", "A", "DIRECT_BREAKOUT",
        )

        report = build_report([trade])

        self.assertEqual(report["profit_factor"], "Infinity")
        json.dumps(report, allow_nan=False)

    def test_walk_forward_selects_on_train_and_reports_out_of_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.json"
            path.write_text(json.dumps(_walk_forward_replay_payload()), encoding="utf-8")

            result = run_walk_forward_file(
                BotConfig.default(),
                path,
                min_entry_scores=[45, 70],
                directions=["LONG"],
                train_window=90,
                test_window=90,
                step=90,
                min_oos_trades=1,
            )

        self.assertEqual(result["diagnostics"]["window_count"], 1)
        self.assertEqual(result["diagnostics"]["train_window"], 90)
        self.assertEqual(result["diagnostics"]["test_window"], 90)
        self.assertEqual(result["windows"][0]["train"]["best_config"]["direction"], "LONG")
        self.assertIn(result["windows"][0]["train"]["best_config"]["min_entry_score"], {45, 70})
        self.assertIn("report", result["windows"][0]["test"])
        self.assertEqual(
            result["aggregate"]["trade_count"],
            result["windows"][0]["test"]["report"]["trade_count"],
        )
        self.assertIn(result["verdict"], {"PASS", "FAIL", "INSUFFICIENT_SAMPLE"})


def _walk_forward_replay_payload():
    return {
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
        "candles": {"DOGEUSDT": _two_breakout_windows()},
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


def _two_breakout_windows():
    rows = []
    for i in range(180):
        rows.append([i, 100.0, 101.0, 99.0, 100.0, 100.0])
    rows[70] = [70, 100.0, 112.0, 99.0, 111.0, 1000.0]
    rows[71] = [71, 111.0, 116.0, 110.0, 115.0, 900.0]
    rows[160] = [160, 100.0, 112.0, 99.0, 111.0, 1000.0]
    rows[161] = [161, 111.0, 116.0, 110.0, 115.0, 900.0]
    return rows


def _warmup_dependent_breakout_window():
    rows = []
    for i in range(120):
        rows.append([i, 100.0, 101.0, 99.0, 100.0, 100.0])
    rows[100] = [100, 100.0, 112.0, 99.0, 111.0, 1000.0]
    rows[101] = [101, 111.0, 116.0, 110.0, 115.0, 900.0]
    return rows


if __name__ == "__main__":
    unittest.main()
