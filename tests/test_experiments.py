import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bot.experiments import (
    build_experiment_report,
    default_experiment_strategies,
    experiment_paths,
    run_experiment_loop,
    select_experiment_strategies,
)
from bot.models import ClosedTrade


class ExperimentTests(unittest.TestCase):
    def test_default_experiment_strategies_cover_distinct_entry_styles(self):
        rows = default_experiment_strategies()
        names = [row.name for row in rows]

        self.assertEqual(
            names,
            [
                "trend_breakout",
                "range_reversion",
                "medium_term_trend",
                "second_entry_trend",
            ],
        )
        self.assertEqual(len({row.config_path for row in rows}), 4)
        self.assertEqual(rows[2].direction, "LONG")
        self.assertEqual(rows[-1].direction, "AUTO")

        retired = select_experiment_strategies("break_retest,conservative_momentum")
        self.assertEqual([row.name for row in retired], ["break_retest", "conservative_momentum"])
        second_entry = select_experiment_strategies("second_entry_trend")
        self.assertEqual(second_entry[0].config_path, "config.experiment-second-entry-trend.yaml")

    def test_select_experiment_strategies_rejects_unknown_name(self):
        with self.assertRaisesRegex(ValueError, "unknown experiment strategy"):
            select_experiment_strategies("trend_breakout,missing_strategy")

    def test_experiment_paths_keep_each_strategy_account_separate(self):
        root = Path("data/paper/experiments")

        paths = experiment_paths(root, "trend_breakout")

        self.assertEqual(paths["journal"], root / "trend_breakout" / "events.jsonl")
        self.assertEqual(paths["account_state"], root / "trend_breakout" / "account-state.json")

    def test_build_experiment_report_ranks_by_net_pnl_and_includes_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_closed_trade(root / "trend_breakout" / "events.jsonl", "DOGEUSDT", 0.3, "DIRECT_BREAKOUT")
            _write_closed_trade(root / "break_retest" / "events.jsonl", "SOLUSDT", -0.2, "BREAK_RETEST")
            account_state = root / "trend_breakout" / "account-state.json"
            account_state.parent.mkdir(parents=True, exist_ok=True)
            account_state.write_text(json.dumps({"equity": 20.3, "positions": []}), encoding="utf-8")

            report = build_experiment_report(
                root,
                strategies=select_experiment_strategies("trend_breakout,break_retest"),
            )

        rows = report["strategies"]
        self.assertEqual(report["best"]["name"], "trend_breakout")
        self.assertEqual(rows[0]["name"], "trend_breakout")
        self.assertEqual(rows[0]["rank"], 1)
        self.assertEqual(rows[0]["report"]["total_net_pnl"], 0.3)
        self.assertEqual(rows[0]["account"]["equity"], 20.3)
        self.assertEqual(rows[1]["name"], "break_retest")
        self.assertEqual(rows[1]["rank"], 2)

    def test_build_experiment_report_combines_gzip_segment_and_current_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal = root / "range_reversion" / "events.jsonl"
            _write_closed_trade(journal, "SOLUSDT", 0.2, "RANGE_REVERSION")
            historical = ClosedTrade(
                symbol="DOGEUSDT",
                direction="LONG",
                entry_price=1.0,
                exit_price=1.3,
                quantity=1.0,
                gross_pnl=0.3,
                fees=0.0,
                net_pnl=0.3,
                exit_reason="MANUAL",
                grade="A",
                entry_mode="RANGE_REVERSION",
                strategy_name="range_reversion",
            )
            with gzip.open(journal.with_name("events.jsonl.20260713T010000Z.gz"), "wt", encoding="utf-8") as handle:
                handle.write(json.dumps({"type": "closed_trade", "data": historical.__dict__}) + "\n")

            result = build_experiment_report(root, select_experiment_strategies("range_reversion"))

        report = result["strategies"][0]["report"]
        self.assertEqual(report["trade_count"], 2)
        self.assertEqual(report["total_net_pnl"], 0.5)

    def test_build_experiment_report_caches_immutable_gzip_segments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal = root / "range_reversion" / "events.jsonl"
            _write_closed_trade(journal, "SOLUSDT", 0.2, "RANGE_REVERSION")
            segment = journal.with_name("events.jsonl.20260713T010000Z.gz")
            segment.parent.mkdir(parents=True, exist_ok=True)
            historical = ClosedTrade("DOGEUSDT", "LONG", 1, 1.3, 1, 0.3, 0, 0.3, "MANUAL", "A", "RANGE_REVERSION")
            with gzip.open(segment, "wt", encoding="utf-8") as handle:
                handle.write(json.dumps({"type": "closed_trade", "data": historical.__dict__}) + "\n")

            with patch("bot.journal.gzip.open", wraps=gzip.open) as gzip_open:
                build_experiment_report(root, select_experiment_strategies("range_reversion"))
                _write_closed_trade(journal, "BTCUSDT", 0.1, "RANGE_REVERSION", append=True)
                result = build_experiment_report(root, select_experiment_strategies("range_reversion"))

        self.assertEqual(1, gzip_open.call_count)
        self.assertEqual(3, result["strategies"][0]["report"]["trade_count"])

    def test_build_experiment_report_tracks_appended_plain_segment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal = root / "range_reversion" / "events.jsonl"
            segment = journal.with_name("events.jsonl.20260713T010000Z")
            segment.parent.mkdir(parents=True)
            _write_closed_trade(segment, "SOLUSDT", 0.2, "RANGE_REVERSION")
            strategies = select_experiment_strategies("range_reversion")
            first = build_experiment_report(root, strategies)
            _write_closed_trade(segment, "BTCUSDT", 0.1, "RANGE_REVERSION", append=True)
            second = build_experiment_report(root, strategies)

        self.assertEqual(1, first["strategies"][0]["report"]["trade_count"])
        self.assertEqual(2, second["strategies"][0]["report"]["trade_count"])

    def test_run_experiment_loop_runs_every_strategy_with_isolated_files(self):
        calls = []

        def fake_runner(cfg, client, journal, iterations, direction, account_state_path, cost_model):
            calls.append(
                {
                    "config": cfg.config_path,
                    "journal": journal.path,
                    "iterations": iterations,
                    "direction": direction,
                    "account_state_path": Path(account_state_path),
                    "cost_model": cost_model,
                }
            )
            journal.write_event("market_state", {"candidate_count": 1, "signal_count": 0, "opened_count": 0})
            return {"candidates": 1, "signals": 0, "opened": 0, "closed": 0, "loop_errors": 0}

        def fake_load_config(path):
            return type("Cfg", (), {"config_path": str(path)})()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = run_experiment_loop(
                root=root,
                client=object(),
                strategies=select_experiment_strategies("trend_breakout,range_reversion"),
                iterations=1,
                interval_seconds=0,
                runner=fake_runner,
                load_config_fn=fake_load_config,
                cost_model_factory=lambda cfg: f"cost:{cfg.config_path}",
                sleep_fn=lambda seconds: None,
            )

        self.assertEqual(result["rounds"], 1)
        self.assertEqual([call["config"] for call in calls], ["config.experiment-trend-breakout.yaml", "config.experiment-range-reversion.yaml"])
        self.assertEqual(calls[0]["journal"], root / "trend_breakout" / "events.jsonl")
        self.assertEqual(calls[1]["journal"], root / "range_reversion" / "events.jsonl")
        self.assertEqual(calls[0]["account_state_path"], root / "trend_breakout" / "account-state.json")
        self.assertEqual(calls[1]["account_state_path"], root / "range_reversion" / "account-state.json")
        self.assertEqual(calls[0]["direction"], "AUTO")
        self.assertEqual(calls[0]["cost_model"], "cost:config.experiment-trend-breakout.yaml")


def _write_closed_trade(path: Path, symbol: str, pnl: float, entry_mode: str, append: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    trade = ClosedTrade(
        symbol=symbol,
        direction="LONG",
        entry_price=1.0,
        exit_price=1.0 + pnl,
        quantity=1.0,
        gross_pnl=pnl,
        fees=0.0,
        net_pnl=pnl,
        exit_reason="MANUAL",
        grade="A",
        entry_mode=entry_mode,
        strategy_name=entry_mode.lower(),
    )
    with path.open("a" if append else "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"type": "closed_trade", "data": trade.__dict__}) + "\n")


if __name__ == "__main__":
    unittest.main()
