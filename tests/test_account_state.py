import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bot.account_state import build_account_snapshot, load_account_snapshot, save_account_snapshot
from bot.config import BotConfig
from bot.models import Position


class AccountStateTests(unittest.TestCase):
    def test_snapshot_marks_long_position_to_market(self):
        cfg = BotConfig.default()
        position = Position("BICOUSDT", "LONG", 100.0, 0.04, 0.038, 1, "A", "DIRECT_BREAKOUT", 0.04, 0.04)

        snapshot = build_account_snapshot(cfg, cash=19.99, positions={"BICOUSDT": position}, mark_prices={"BICOUSDT": 0.05}, realized_pnl=0.0)

        pos = snapshot["positions"][0]
        self.assertEqual(pos["symbol"], "BICOUSDT")
        self.assertAlmostEqual(pos["unrealized_pnl"], 1.0)
        self.assertAlmostEqual(snapshot["equity"], 20.99)
        self.assertAlmostEqual(pos["notional"], 5.0)
        self.assertAlmostEqual(pos["used_margin"], 5.0 / cfg.max_leverage)
        self.assertGreater(pos["stop_distance_pct"], 0)
        self.assertLess(pos["estimated_liquidation_price"], position.entry_price)

    def test_snapshot_marks_short_position_to_market(self):
        cfg = BotConfig.default()
        position = Position("DOGEUSDT", "SHORT", 100.0, 0.10, 0.11, 1, "B", "DIRECT_BREAKOUT", 0.10, 0.10)

        snapshot = build_account_snapshot(cfg, cash=20.0, positions={"DOGEUSDT": position}, mark_prices={"DOGEUSDT": 0.08}, realized_pnl=0.0)

        pos = snapshot["positions"][0]
        self.assertAlmostEqual(pos["unrealized_pnl"], 2.0)
        self.assertAlmostEqual(snapshot["equity"], 22.0)
        self.assertGreater(pos["estimated_liquidation_price"], position.entry_price)

    def test_snapshot_round_trips_to_json_file(self):
        cfg = BotConfig.default()
        position = Position(
            "BICOUSDT",
            "LONG",
            100.0,
            0.04,
            0.038,
            1,
            "A",
            "DIRECT_BREAKOUT",
            0.04,
            0.04,
            reference_entry_price=0.0399,
            entry_fee=0.002,
            entry_reference_basis_cost=0.0015,
            entry_slippage_cost=0.001,
            entry_spread_cost=0.0005,
            funding_rate=0.0001,
        )
        position.highest_price = 0.061
        position.lowest_price = 0.037
        risk_state = {"day_bucket": 123, "realized_pnl_today": -1.5, "consecutive_losses": 2}
        snapshot = build_account_snapshot(
            cfg,
            cash=19.99,
            positions={"BICOUSDT": position},
            mark_prices={"BICOUSDT": 0.05},
            realized_pnl=0.0,
            risk_state=risk_state,
        )

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "account-state.json"
            save_account_snapshot(path, snapshot)
            loaded = load_account_snapshot(path)

        self.assertEqual(loaded["positions"][0]["symbol"], "BICOUSDT")
        self.assertAlmostEqual(loaded["positions"][0]["entry_fee"], 0.002)
        self.assertAlmostEqual(loaded["positions"][0]["entry_reference_basis_cost"], 0.0015)
        self.assertAlmostEqual(loaded["positions"][0]["entry_slippage_cost"], 0.001)
        self.assertAlmostEqual(loaded["positions"][0]["entry_spread_cost"], 0.0005)
        self.assertAlmostEqual(loaded["positions"][0]["funding_rate"], 0.0001)
        self.assertAlmostEqual(loaded["positions"][0]["highest_price"], 0.061)
        self.assertAlmostEqual(loaded["positions"][0]["lowest_price"], 0.037)
        self.assertAlmostEqual(loaded["equity"], snapshot["equity"])
        self.assertEqual(loaded["realized_pnl_today"], loaded["realized_pnl"])
        self.assertEqual(loaded["risk_state"], risk_state)

    def test_save_account_snapshot_uses_atomic_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "account-state.json"
            snapshot = {"version": 2, "cash": 0.0, "positions": []}

            with patch("bot.account_state.os.replace", wraps=os.replace) as replace_mock:
                save_account_snapshot(path, snapshot)

            replace_mock.assert_called_once()
            self.assertEqual(load_account_snapshot(path)["cash"], 0.0)
            self.assertEqual(list(path.parent.glob(f".{path.name}.*.tmp")), [])

    def test_load_account_snapshot_rejects_malformed_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "account-state.json"
            path.write_text(json.dumps({"version": 2, "cash": "invalid", "positions": {}}), encoding="utf-8")

            with self.assertRaises(ValueError):
                load_account_snapshot(path)

    def test_load_account_snapshot_rejects_negative_cash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "account-state.json"
            path.write_text(json.dumps({"version": 2, "cash": -0.01, "positions": []}), encoding="utf-8")

            with self.assertRaises(ValueError):
                load_account_snapshot(path)

    def test_load_account_snapshot_rejects_unknown_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "account-state.json"
            path.write_text(json.dumps({"version": 99, "cash": 40.0, "positions": []}), encoding="utf-8")

            with self.assertRaises(ValueError):
                load_account_snapshot(path)

    def test_load_legacy_snapshot_defaults_missing_entry_reference_basis_to_zero(self):
        legacy = {
            "version": 2,
            "cash": 20.0,
            "positions": [{"symbol": "BUSUSDT", "entry_fee": 0.01}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy-account-state.json"
            path.write_text(json.dumps(legacy), encoding="utf-8")

            loaded = load_account_snapshot(path)

        self.assertEqual(loaded["positions"][0]["entry_reference_basis_cost"], 0.0)


if __name__ == "__main__":
    unittest.main()
