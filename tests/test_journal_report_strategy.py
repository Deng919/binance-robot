import gzip
import json
import tempfile
import unittest
from pathlib import Path

from bot.config import BotConfig, load_config
from bot.journal import JsonlJournal
from bot.models import Candidate, ClosedTrade, ScoreBreakdown, TradeSignal
from bot.report import build_report
from bot.scoring import score_candidate
from bot.strategy import should_enter_signal, should_enter_signal_for_regime


class JournalReportStrategyTests(unittest.TestCase):
    def test_journal_round_trips_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")
            journal.write_event("signal", {"symbol": "DOGEUSDT", "score": 82})
            rows = list(journal.read_events())
        self.assertEqual(rows[0]["type"], "signal")
        self.assertEqual(rows[0]["data"]["symbol"], "DOGEUSDT")

    def test_journal_reads_plain_and_gzip_segments_before_current_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            first = {"type": "candidate", "data": {"sequence": 1}}
            second = {"type": "signal", "data": {"sequence": 2}}
            current = {"type": "closed_trade", "data": {"sequence": 3}}
            path.with_name("events.jsonl.20260713T010000Z").write_text(
                json.dumps(first) + "\n",
                encoding="utf-8",
            )
            with gzip.open(path.with_name("events.jsonl.20260713T020000Z.gz"), "wt", encoding="utf-8") as handle:
                handle.write(json.dumps(second) + "\n")
            path.write_text("not-json\n" + json.dumps(current) + "\n", encoding="utf-8")

            rows = list(JsonlJournal(path).read_events())

        self.assertEqual([row["data"]["sequence"] for row in rows], [1, 2, 3])

    def test_journal_reads_direct_gzip_archive_in_place_of_current_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            with gzip.open(f"{path}.gz", "wt", encoding="utf-8") as handle:
                handle.write(json.dumps({"type": "candidate", "data": {"sequence": 1}}) + "\n")

            rows = list(JsonlJournal(path).read_events())

        self.assertEqual([1], [event["data"]["sequence"] for event in rows])

    def test_journal_does_not_double_count_plain_and_gzip_copy_of_same_segment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            row = json.dumps({"type": "signal", "data": {"sequence": 1}}) + "\n"
            plain = path.with_name("events.jsonl.20260713T010000Z")
            plain.write_text(row, encoding="utf-8")
            with gzip.open(f"{plain}.gz", "wt", encoding="utf-8") as handle:
                handle.write(row)

            rows = list(JsonlJournal(path).read_events())

        self.assertEqual([event["data"]["sequence"] for event in rows], [1])

    def test_consume_plain_path_resumes_at_last_complete_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            first = json.dumps({"type": "candidate", "data": {"sequence": 1}})
            second = json.dumps({"type": "signal", "data": {"sequence": 2}})
            split = len(second) // 2
            path.write_text(first + "\n" + second[:split], encoding="utf-8")
            rows = []

            offset = JsonlJournal.consume_plain_path(path, rows.append)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(second[split:] + "\n")
            offset = JsonlJournal.consume_plain_path(path, rows.append, offset)
            expected_size = path.stat().st_size

        self.assertEqual([1, 2], [event["data"]["sequence"] for event in rows])
        self.assertEqual(expected_size, offset)

    def test_report_summarizes_closed_trades(self):
        trade = ClosedTrade("DOGEUSDT", "LONG", 1.0, 1.2, 10, 2.0, 0.1, 1.9, "MANUAL", "A", "DIRECT_BREAKOUT")
        report = build_report([trade])
        self.assertEqual(report["trade_count"], 1)
        self.assertEqual(report["win_rate"], 1.0)
        self.assertEqual(report["total_net_pnl"], 1.9)
        self.assertEqual(report["reference_basis_cost"], 0.0)

    def test_report_breaks_out_realistic_cost_components(self):
        trade = ClosedTrade(
            "BTCUSDT",
            "LONG",
            100.3,
            109.67,
            10,
            100.0,
            1.04985,
            92.43015,
            "MANUAL",
            "A",
            "DIRECT_BREAKOUT",
            entry_fee=0.5015,
            exit_fee=0.54835,
            slippage_cost=4.2,
            spread_cost=2.1,
            funding_cost=0.22,
            total_cost=7.56985,
            strategy_name="breakout",
        )

        report = build_report([trade])

        self.assertEqual(report["total_gross_pnl"], 100.0)
        self.assertEqual(report["fees"], 1.04985)
        self.assertEqual(report["slippage_cost"], 4.2)
        self.assertEqual(report["spread_cost"], 2.1)
        self.assertEqual(report["funding_cost"], 0.22)
        self.assertEqual(report["total_cost"], 7.56985)
        self.assertAlmostEqual(report["cost_drag_pct"], 0.0756985)
        self.assertEqual(report["by_strategy"]["breakout"], 92.43015)

    def test_report_aggregates_reference_basis_and_preserves_explicit_zero_total(self):
        trades = [
            ClosedTrade(
                "AUSDT", "LONG", 100.0, 101.0, 1.0, 2.0, 1.0, -1.0,
                "MANUAL", "A", "DIRECT_BREAKOUT",
                reference_basis_cost=2.0,
                total_cost=3.0,
            ),
            ClosedTrade(
                "BUSDT", "LONG", 100.0, 101.0, 1.0, 0.0, 1.0, 0.0,
                "MANUAL", "A", "DIRECT_BREAKOUT",
                reference_basis_cost=-1.0,
                total_cost=0.0,
            ),
        ]

        report = build_report(trades)

        self.assertEqual(report["reference_basis_cost"], 1.0)
        self.assertEqual(report["total_cost"], 3.0)

    def test_report_reconstructs_total_cost_when_legacy_trade_omits_it(self):
        trade = ClosedTrade(
            "LEGACYUSDT",
            "LONG",
            100.0,
            101.0,
            1.0,
            2.0,
            1.0,
            -1.0,
            "MANUAL",
            "A",
            "DIRECT_BREAKOUT",
            slippage_cost=0.2,
            spread_cost=0.3,
            funding_cost=0.4,
            reference_basis_cost=0.5,
        )

        report = build_report([trade])

        self.assertEqual(report["total_cost"], 2.4)

    def test_report_includes_expectancy_payoff_and_drawdown(self):
        trades = [
            ClosedTrade("AUSDT", "LONG", 1.0, 1.1, 100, 10.0, 0.0, 10.0, "MANUAL", "A", "DIRECT_BREAKOUT"),
            ClosedTrade("BUSDT", "LONG", 1.0, 0.96, 100, -4.0, 0.0, -4.0, "STOP", "B", "DIRECT_BREAKOUT"),
            ClosedTrade("CUSDT", "SHORT", 1.0, 0.94, 100, 6.0, 0.0, 6.0, "MANUAL", "A", "BREAK_RETEST"),
            ClosedTrade("DUSDT", "SHORT", 1.0, 1.02, 100, -2.0, 0.0, -2.0, "STOP", "B", "BREAK_RETEST"),
        ]

        report = build_report(trades)

        self.assertEqual(report["average_win"], 8.0)
        self.assertEqual(report["average_loss"], -3.0)
        self.assertAlmostEqual(report["payoff_ratio"], 2.66666667)
        self.assertEqual(report["expectancy"], 2.5)
        self.assertEqual(report["max_drawdown"], 4.0)

    def test_report_counts_partial_and_final_exit_as_one_position(self):
        partial = ClosedTrade(
            "DOGEUSDT", "LONG", 1.0, 1.1, 5, 0.5, 0.0, 0.5,
            "TAKE_PROFIT", "A", "DIRECT_BREAKOUT", opened_at=10, closed_at=11,
            position_closed=False,
        )
        final = ClosedTrade(
            "DOGEUSDT", "LONG", 1.0, 0.9, 5, -0.5, 0.0, -0.5,
            "STOP", "A", "DIRECT_BREAKOUT", opened_at=10, closed_at=12,
            position_closed=True,
        )

        report = build_report([partial, final])

        self.assertEqual(report["trade_count"], 1)
        self.assertEqual(report["exit_fill_count"], 2)

    def test_strategy_rejects_c_grade_and_accepts_a_grade(self):
        cfg = BotConfig.default()
        a_signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 1.0, 0.9)
        c_signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(65, "C"), "DIRECT_BREAKOUT", 1.0, 0.9)
        self.assertTrue(should_enter_signal(cfg, a_signal))
        self.assertFalse(should_enter_signal(cfg, c_signal))

    def test_strategy_rejects_signal_when_market_regime_is_not_aligned(self):
        cfg = BotConfig.default()
        signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(90, "A"), "DIRECT_BREAKOUT", 1.0, 0.9)

        self.assertTrue(should_enter_signal_for_regime(cfg, signal, "STRONG"))
        self.assertFalse(should_enter_signal_for_regime(cfg, signal, "RANGE"))
        self.assertFalse(should_enter_signal_for_regime(cfg, signal, "WEAK"))

    def test_strategy_allows_short_signal_during_downside_risk(self):
        cfg = BotConfig.default()
        signal = TradeSignal("DOGEUSDT", "SHORT", ScoreBreakdown(90, "A"), "DIRECT_BREAKOUT", 1.0, 1.1)

        self.assertTrue(should_enter_signal_for_regime(cfg, signal, "DOWNSIDE_RISK"))

    def test_strategy_rejects_low_grade_break_retest_when_configured(self):
        cfg = BotConfig.default()
        b_retest = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(75, "B"), "BREAK_RETEST", 1.0, 0.9)
        a_retest = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "BREAK_RETEST", 1.0, 0.9)

        self.assertFalse(should_enter_signal_for_regime(cfg, b_retest, "STRONG"))
        self.assertTrue(should_enter_signal_for_regime(cfg, a_retest, "STRONG"))

    def test_strategy_allows_only_a_grade_retest_during_upside_squeeze(self):
        cfg = BotConfig.default()
        direct = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(90, "A"), "DIRECT_BREAKOUT", 1.0, 0.9)
        b_retest = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(75, "B"), "BREAK_RETEST", 1.0, 0.9)
        a_retest = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(90, "A"), "BREAK_RETEST", 1.0, 0.9)

        self.assertFalse(should_enter_signal_for_regime(cfg, direct, "UPSIDE_SQUEEZE"))
        self.assertFalse(should_enter_signal_for_regime(cfg, b_retest, "UPSIDE_SQUEEZE"))
        self.assertTrue(should_enter_signal_for_regime(cfg, a_retest, "UPSIDE_SQUEEZE"))

    def test_aggressive_20usdt_config_rejects_weak_cost_sensitive_breakouts(self):
        candidate = Candidate("SIRENUSDT", 0.04, 50_000_000, 0.01, 0.04, 4.0, 0.04)
        default_score = score_candidate(BotConfig.default(), candidate, "LONG", "STRONG")
        default_signal = TradeSignal("SIRENUSDT", "LONG", default_score, "DIRECT_BREAKOUT", 0.04, 0.038)
        aggressive_cfg = load_config("config.paper-20usdt-aggressive.yaml")
        aggressive_score = score_candidate(aggressive_cfg, candidate, "LONG", "STRONG")
        aggressive_signal = TradeSignal("SIRENUSDT", "LONG", aggressive_score, "DIRECT_BREAKOUT", 0.04, 0.038)

        self.assertFalse(should_enter_signal(BotConfig.default(), default_signal))
        self.assertEqual(aggressive_score.grade, "IGNORE")
        self.assertFalse(should_enter_signal(aggressive_cfg, aggressive_signal))

        stronger_candidate = Candidate(
            "SIRENUSDT",
            0.04,
            50_000_000,
            0.02,
            0.08,
            4.0,
            0.04,
            oi_change=0.02,
            taker_buy_sell_ratio=1.5,
            is_basket_leader=True,
        )
        stronger_score = score_candidate(aggressive_cfg, stronger_candidate, "LONG", "STRONG")
        stronger_signal = TradeSignal("SIRENUSDT", "LONG", stronger_score, "DIRECT_BREAKOUT", 0.04, 0.038)
        self.assertIn(stronger_score.grade, {"A", "B"})
        self.assertTrue(should_enter_signal(aggressive_cfg, stronger_signal))


if __name__ == "__main__":
    unittest.main()
