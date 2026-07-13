import json
import threading
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from urllib.error import URLError

from bot.config import BotConfig
from bot.account_state import load_account_snapshot
from bot.cost_model import CostModel, FeeRates, OrderBook
from bot.journal import JsonlJournal
from bot.models import Candidate, Candle, MarketSnapshot, ScoreBreakdown, SymbolFilter, TradeSignal
from bot.models import Position
from bot.paper_broker import PaperBroker
from bot.risk import RiskManager
from bot.trend_context import TrendContext
from bot.runner import (
    _build_trade_signal,
    _cost_risk_reject,
    _direct_breakout_trend_reject_reason,
    _enrich_live_candidates,
    _live_exit,
    _positions_from_snapshot,
    _restore_loop_account_state,
    _risk_state_snapshot,
    _apply_operator_commands,
    _update_open_positions,
    run_paper_strategy_loop,
    run_replay_strategy_file,
)


def _breakout_replay_candles() -> list[list[float]]:
    rows: list[list[float]] = []
    for i in range(70):
        rows.append([i, 100.0, 101.0, 99.0, 100.0, 100.0])
    rows.append([70, 100.0, 112.0, 99.0, 111.0, 1000.0])
    rows.append([71, 111.0, 116.0, 110.0, 115.0, 900.0])
    return rows


class StrategyLoopTests(unittest.TestCase):
    def test_direct_breakout_trend_filter_is_symmetric_and_mode_scoped(self):
        cfg = replace(
            BotConfig.default(),
            direct_breakout_trend_filter_mode="hard",
            direct_breakout_trend_min_strength=60,
        )
        long_signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 100, 95)
        short_signal = TradeSignal("DOGEUSDT", "SHORT", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 100, 105)
        other_mode = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "RANGE_REVERSION", 100, 95)
        up = TrendContext("DOGEUSDT", "UP", 100, 100, 48, 1, 0.0, "refresh", False)
        down = TrendContext("DOGEUSDT", "DOWN", 100, -100, 48, 1, 0.0, "refresh", False)
        weak = TrendContext("DOGEUSDT", "UP", 40, 40, 48, 1, 0.0, "refresh", False)

        self.assertIsNone(_direct_breakout_trend_reject_reason(cfg, long_signal, up))
        self.assertIsNone(_direct_breakout_trend_reject_reason(cfg, short_signal, down))
        self.assertEqual(_direct_breakout_trend_reject_reason(cfg, short_signal, up), "direct_breakout_trend_countertrend")
        self.assertEqual(_direct_breakout_trend_reject_reason(cfg, long_signal, weak), "direct_breakout_trend_weak")
        self.assertEqual(_direct_breakout_trend_reject_reason(cfg, long_signal, None), "direct_breakout_trend_missing")
        self.assertIsNone(_direct_breakout_trend_reject_reason(cfg, other_mode, None))

    def test_paper_loop_applies_completed_4h_context_to_direct_breakout(self):
        cfg = replace(
            BotConfig.default(),
            direct_breakout_trend_filter_mode="hard",
            direct_breakout_trend_min_strength=60,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
            enable_live_costs=False,
        )
        now_ms = 90 * 4 * 60 * 60_000
        cases = [(True, 1, None), (False, 0, "direct_breakout_trend_countertrend")]
        for upward, expected_opened, expected_reject in cases:
            with self.subTest(upward=upward), tempfile.TemporaryDirectory() as tmp:
                journal = JsonlJournal(Path(tmp) / "events.jsonl")

                summary = run_paper_strategy_loop(
                    cfg,
                    TrendFilteredLoopFakeClient(upward),
                    journal,
                    iterations=1,
                    sleep_fn=lambda _: None,
                    now_ms_fn=lambda: now_ms,
                )
                rows = list(journal.read_events())

            self.assertEqual(summary["opened"], expected_opened)
            market_state = next(row["data"] for row in rows if row["type"] == "market_state")
            self.assertTrue(market_state["direct_breakout_trend_filter"])
            self.assertEqual(market_state["direct_breakout_trend_fresh"], 1)
            if expected_reject is not None:
                rejects = [row["data"]["reason"] for row in rows if row["type"] == "signal_reject"]
                self.assertIn(expected_reject, rejects)

    def test_replay_checks_first_candle_after_entry_for_stop(self):
        candles = _breakout_replay_candles()
        candles[-1] = [71, 111.0, 112.0, 90.0, 110.0, 900.0]
        replay_data = {
            "market_regime": "STRONG",
            "tickers": [{
                "symbol": "DOGEUSDT",
                "last_price": 110.0,
                "quote_volume_24h": 80_000_000,
                "price_change_pct_24h": 0.18,
            }],
            "filters": {"DOGEUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5}},
            "candles": {"DOGEUSDT": candles},
            "metrics": {"DOGEUSDT": {
                "oi_change": 0.03,
                "taker_buy_sell_ratio": 1.8,
                "funding_rate": 0.0,
                "long_short_ratio": 1.2,
                "is_basket_leader": True,
            }},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "first-bar-stop.json"
            path.write_text(json.dumps(replay_data), encoding="utf-8")
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            run_replay_strategy_file(BotConfig.default(), path, journal)
            trades = [row["data"] for row in journal.read_events() if row["type"] == "closed_trade"]

        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["exit_reason"], "STOP")

    def test_replay_does_not_use_future_ticker_volume_for_earlier_signal(self):
        candles = _breakout_replay_candles()
        replay_data = {
            "market_regime": "STRONG",
            "tickers": [{
                "symbol": "DOGEUSDT",
                "last_price": 115.0,
                "quote_volume_24h": 80_000_000,
                "price_change_pct_24h": 0.18,
            }],
            "ticker_history": {
                "DOGEUSDT": [
                    {
                        "timestamp": 70,
                        "last_price": 111.0,
                        "quote_volume_24h": 1_000_000,
                        "price_change_pct_24h": 0.11,
                    },
                    {
                        "timestamp": 71,
                        "last_price": 115.0,
                        "quote_volume_24h": 80_000_000,
                        "price_change_pct_24h": 0.18,
                    },
                ]
            },
            "filters": {"DOGEUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5}},
            "candles": {"DOGEUSDT": candles},
            "metrics": {"DOGEUSDT": {
                "oi_change": 0.03,
                "taker_buy_sell_ratio": 1.8,
                "funding_rate": 0.0,
                "long_short_ratio": 1.2,
                "is_basket_leader": True,
            }},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "future-ticker.json"
            path.write_text(json.dumps(replay_data), encoding="utf-8")
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            run_replay_strategy_file(BotConfig.default(), path, journal)
            rows = list(journal.read_events())

        self.assertFalse(any(row["type"] == "open_position" for row in rows))

    def test_hard_trend_filter_replay_requires_and_uses_completed_4h_history(self):
        cfg = replace(
            BotConfig.default(),
            direct_breakout_trend_filter_mode="hard",
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
        )
        base_time = 48 * 4 * 60 * 60_000
        candles = _breakout_replay_candles()
        for row in candles:
            row[0] = base_time + int(row[0]) * 5 * 60_000
        replay_data = {
            "market_regime": "STRONG",
            "tickers": [{
                "symbol": "DOGEUSDT", "last_price": 111.0,
                "quote_volume_24h": 80_000_000, "price_change_pct_24h": 0.18,
            }],
            "filters": {"DOGEUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5}},
            "candles": {"DOGEUSDT": candles},
            "metrics": {"DOGEUSDT": {
                "oi_change": 0.03, "taker_buy_sell_ratio": 1.8, "funding_rate": 0.0,
                "long_short_ratio": 1.2, "is_basket_leader": True,
            }},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "hard-trend.json"
            journal = JsonlJournal(Path(tmp) / "missing-events.jsonl")
            path.write_text(json.dumps(replay_data), encoding="utf-8")
            run_replay_strategy_file(cfg, path, journal)
            missing_rows = list(journal.read_events())

            replay_data["trend_candles"] = {"DOGEUSDT": [
                [index * 4 * 60 * 60_000, 100 + index, 102 + index, 98 + index, 100 + index, 1000]
                for index in range(48)
            ]}
            path.write_text(json.dumps(replay_data), encoding="utf-8")
            accepted_journal = JsonlJournal(Path(tmp) / "accepted-events.jsonl")
            run_replay_strategy_file(cfg, path, accepted_journal)
            accepted_rows = list(accepted_journal.read_events())

        self.assertFalse(any(row["type"] == "open_position" for row in missing_rows))
        self.assertTrue(any(
            row["type"] == "signal_reject" and row["data"]["reason"] == "direct_breakout_trend_missing"
            for row in missing_rows
        ))
        self.assertTrue(any(row["type"] == "open_position" for row in accepted_rows))

    def test_ambiguous_candle_stops_before_partial_target_for_long_and_short(self):
        cfg = replace(
            BotConfig.default(),
            partial_take_profit_r=1.0,
            partial_take_profit_pct=0.5,
            breakeven_activation_r=0.0,
        )
        cases = [
            ("LONG", 95.0, Candle(2, 100.0, 106.0, 94.0, 100.0, 100.0)),
            ("SHORT", 105.0, Candle(2, 100.0, 106.0, 94.0, 100.0, 100.0)),
        ]
        for direction, stop_price, candle in cases:
            with self.subTest(direction=direction), tempfile.TemporaryDirectory() as tmp:
                broker = PaperBroker(cfg)
                broker.open_position(
                    "TESTUSDT",
                    direction,
                    10.0,
                    100.0,
                    stop_price,
                    "A",
                    "DIRECT_BREAKOUT",
                    1,
                    order_type="LIMIT",
                )
                risk = RiskManager(cfg)
                journal = JsonlJournal(Path(tmp) / "events.jsonl")

                _update_open_positions(
                    cfg,
                    broker,
                    risk,
                    journal,
                    {"TESTUSDT": [candle]},
                    client=None,
                )
                trades = [row["data"] for row in journal.read_events() if row["type"] == "closed_trade"]

                self.assertEqual(len(trades), 1)
                self.assertEqual(trades[0]["exit_reason"], "STOP")
                self.assertEqual(trades[0]["quantity"], 10.0)

    def test_cost_risk_reject_uses_fill_to_stop_risk_budget(self):
        cfg = replace(BotConfig.default(), a_grade_risk_pct=0.008)
        signal = TradeSignal(
            "TESTUSDT",
            "LONG",
            ScoreBreakdown(85, "A"),
            "DIRECT_BREAKOUT",
            100.0,
            95.0,
        )
        book = OrderBook(
            "TESTUSDT",
            bids=[(109.99, 10.0)],
            asks=[(110.01, 10.0)],
        )

        reject = _cost_risk_reject(
            cfg,
            CostModel(FeeRates(maker=0.0002, taker=0.0005)),
            signal,
            quantity=0.064,
            order_book=book,
            risk_budget=0.32,
            require_order_book=True,
        )

        self.assertIsNotNone(reject)
        self.assertEqual(reject["reason"], "post_fill_risk_budget_exceeded")
        self.assertGreater(reject["estimated_stop_loss"], 0.96)
        self.assertEqual(reject["risk_budget"], 0.32)

    def test_cost_risk_reject_requires_order_book_when_configured(self):
        cfg = BotConfig.default()
        signal = TradeSignal(
            "TESTUSDT",
            "LONG",
            ScoreBreakdown(85, "A"),
            "DIRECT_BREAKOUT",
            100.0,
            95.0,
        )

        reject = _cost_risk_reject(
            cfg,
            CostModel(FeeRates(maker=0.0002, taker=0.0005)),
            signal,
            quantity=0.064,
            order_book=None,
            risk_budget=0.32,
            require_order_book=True,
        )

        self.assertEqual(reject["reason"], "order_book_unavailable")

    def test_positions_from_snapshot_restores_entry_reference_basis_cost(self):
        positions = _positions_from_snapshot(
            [
                {
                    "symbol": "BUSUSDT",
                    "direction": "LONG",
                    "quantity": 24.0,
                    "entry_price": 0.2589,
                    "mark_price": 0.2569,
                    "stop_price": 0.25,
                    "opened_at": 1,
                    "entry_reference_basis_cost": 0.0648,
                }
            ]
        )

        self.assertAlmostEqual(positions["BUSUSDT"].entry_reference_basis_cost, 0.0648)

    def test_positions_from_snapshot_restores_recorded_extrema(self):
        positions = _positions_from_snapshot(
            [{
                "symbol": "BUSUSDT",
                "direction": "LONG",
                "quantity": 24.0,
                "entry_price": 0.2589,
                "mark_price": 0.2569,
                "stop_price": 0.25,
                "opened_at": 1,
                "highest_price": 0.31,
                "lowest_price": 0.22,
            }]
        )

        self.assertEqual(positions["BUSUSDT"].highest_price, 0.31)
        self.assertEqual(positions["BUSUSDT"].lowest_price, 0.22)

    def test_positions_from_snapshot_rejects_malformed_position(self):
        with self.assertRaises(ValueError):
            _positions_from_snapshot([{"symbol": "BUSUSDT", "quantity": "bad"}])

        with self.assertRaises(ValueError):
            _positions_from_snapshot([{
                "symbol": "BUSUSDT", "direction": "LONG", "quantity": float("nan"),
                "entry_price": 1.0, "stop_price": 0.9, "opened_at": 1,
            }])

    def test_risk_snapshot_keeps_all_operator_command_ids(self):
        command_ids = {f"command-{index:04d}" for index in range(1005)}

        snapshot = _risk_state_snapshot(RiskManager(BotConfig.default()), {}, command_ids)

        self.assertEqual(set(snapshot["applied_operator_command_ids"]), command_ids)

    def test_restore_account_state_preserves_zero_cash(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        risk = RiskManager(cfg)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "account-state.json"
            path.write_text(json.dumps({"version": 2, "cash": 0.0, "positions": []}), encoding="utf-8")

            _restore_loop_account_state(path, broker, risk, {})

        self.assertEqual(broker.cash, 0.0)

    def test_restore_account_state_rejects_missing_cash(self):
        cfg = BotConfig.default()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "account-state.json"
            path.write_text(json.dumps({"version": 2, "positions": []}), encoding="utf-8")

            with self.assertRaises(ValueError):
                _restore_loop_account_state(path, PaperBroker(cfg), RiskManager(cfg), {})

    def test_operator_close_command_is_applied_exactly_once_by_runner(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        broker.open_position("DOGEUSDT", "LONG", 10.0, 100.0, 95.0, "A", "DIRECT_BREAKOUT", 1)
        risk = RiskManager(cfg)
        applied_ids: set[str] = set()
        command = {
            "id": "close-1",
            "type": "close_position",
            "symbol": "DOGEUSDT",
            "mark_price": 101.0,
            "requested_at": 2,
        }
        with tempfile.TemporaryDirectory() as tmp:
            command_path = Path(tmp) / "commands.jsonl"
            command_path.write_text(json.dumps(command) + "\n", encoding="utf-8")
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            first = _apply_operator_commands(cfg, broker, risk, journal, command_path, applied_ids)
            second = _apply_operator_commands(cfg, broker, risk, journal, command_path, applied_ids)
            events = list(journal.read_events())

        self.assertEqual(first, 1)
        self.assertEqual(second, 0)
        self.assertEqual(applied_ids, {"close-1"})
        self.assertNotIn("DOGEUSDT", broker.positions)
        self.assertEqual(sum(row["type"] == "closed_trade" for row in events), 1)
        self.assertEqual(sum(row["type"] == "operator_command_applied" for row in events), 1)

    def test_build_trade_signal_uses_second_entry_mode_and_structure_stop(self):
        candles = []
        for index in range(20):
            open_price = 90.0 + index * 0.5
            close_price = open_price + 0.35
            candles.append(Candle(index, open_price, close_price + 0.2, open_price - 0.2, close_price, 100.0))
        candles.extend(
            [
                Candle(20, 100.0, 101.2, 99.8, 101.0, 120.0),
                Candle(21, 101.0, 102.2, 100.8, 102.0, 120.0),
                Candle(22, 102.0, 102.1, 101.2, 101.4, 110.0),
                Candle(23, 101.4, 102.5, 101.3, 102.3, 120.0),
                Candle(24, 102.3, 103.2, 102.1, 103.0, 120.0),
                Candle(25, 103.0, 103.05, 102.35, 102.5, 110.0),
                Candle(26, 102.5, 102.55, 102.0, 102.1, 110.0),
                Candle(27, 102.1, 103.2, 102.0, 103.1, 150.0),
            ]
        )
        cfg = replace(
            BotConfig.default(),
            entry_mode_direct_breakout=False,
            entry_mode_break_retest=False,
            enable_range_reversion_entry=False,
            enable_second_entry_trend=True,
        )
        candidate = Candidate("DOGEUSDT", 103.1, 80_000_000, 0.02, 0.06, 2.0, 0.02)

        signal = _build_trade_signal(cfg, candidate, candles, "LONG", "STRONG")

        self.assertEqual(signal.entry_mode, "SECOND_ENTRY_TREND")
        self.assertEqual(signal.stop_price, min(candle.low for candle in candles[-4:]))

    def test_replay_strategy_opens_and_closes_local_paper_trade(self):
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
            "candles": {"DOGEUSDT": _breakout_replay_candles()},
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
            path = Path(tmp) / "replay.json"
            path.write_text(json.dumps(replay_data), encoding="utf-8")
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            count = run_replay_strategy_file(BotConfig.default(), path, journal)
            rows = list(journal.read_events())

        event_types = [row["type"] for row in rows]
        self.assertEqual(count, 1)
        self.assertIn("candidate", event_types)
        self.assertIn("signal", event_types)
        self.assertIn("open_position", event_types)
        self.assertIn("closed_trade", event_types)
        open_position = next(row["data"] for row in rows if row["type"] == "open_position")
        self.assertEqual(open_position["funding_rate"], 0.0001)
        closed_trade = next(row["data"] for row in rows if row["type"] == "closed_trade")
        self.assertEqual(closed_trade["symbol"], "DOGEUSDT")
        self.assertEqual(closed_trade["direction"], "LONG")
        self.assertGreater(closed_trade["net_pnl"], 0)

    def test_replay_strategy_uses_historical_metrics_for_signal_time(self):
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
            "candles": {"DOGEUSDT": _breakout_replay_candles()},
            "metrics": {
                "DOGEUSDT": {
                    "oi_change": 0.0,
                    "taker_buy_sell_ratio": 0.5,
                    "funding_rate": 0.0,
                    "long_short_ratio": 1.0,
                }
            },
            "metrics_history": {
                "DOGEUSDT": [
                    {
                        "timestamp": row[0],
                        "oi_change": 0.02,
                        "taker_buy_sell_ratio": 2.2,
                        "funding_rate": 0.0004,
                        "long_short_ratio": 1.2,
                    }
                    for row in _breakout_replay_candles()
                ]
            },
        }
        cfg = replace(BotConfig.default(), min_entry_score=45, a_grade_score=65, b_grade_score=45, min_stop_cost_ratio=0.0)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "replay.json"
            path.write_text(json.dumps(replay_data), encoding="utf-8")
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            run_replay_strategy_file(cfg, path, journal)
            rows = list(journal.read_events())

        signals = [row["data"] for row in rows if row["type"] == "signal" and row["data"]["symbol"] == "DOGEUSDT"]
        self.assertTrue(signals)
        self.assertEqual(signals[-1]["score"]["factors"]["taker_flow"], 10.0)
        open_position = next(row["data"] for row in rows if row["type"] == "open_position")
        self.assertEqual(open_position["funding_rate"], 0.0004)

    def test_paper_strategy_loop_carries_position_between_iterations(self):
        cfg = replace(BotConfig.default(), timeout_max_minutes=1, enable_live_costs=False)
        client = LoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")
            account_state = Path(tmp) / "account-state.json"

            summary = run_paper_strategy_loop(
                cfg, client, journal, iterations=2, sleep_fn=lambda _: None,
                account_state_path=account_state, now_ms_fn=lambda: 60_000,
            )
            rows = list(journal.read_events())
            state = load_account_snapshot(account_state)

        event_types = [row["type"] for row in rows]
        self.assertEqual(summary["opened"], 1)
        self.assertEqual(summary["closed"], 1)
        self.assertIn("open_position", event_types)
        self.assertIn("closed_trade", event_types)
        open_position = next(row["data"] for row in rows if row["type"] == "open_position")
        self.assertEqual(open_position["opened_at"], 60_000)
        self.assertIn("equity", state)
        self.assertEqual(state["positions"], [])
        closed_trade = next(row["data"] for row in rows if row["type"] == "closed_trade")
        self.assertEqual(closed_trade["exit_reason"], "TIMEOUT")
        self.assertGreater(closed_trade["net_pnl"], 0)

    def test_paper_strategy_loop_uses_order_book_for_entry_fill(self):
        cfg = replace(BotConfig.default(), timeout_max_minutes=999, min_stop_cost_ratio=0.0, max_order_book_spread_pct=0.02)
        client = OrderBookLoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        open_position = next(row["data"] for row in rows if row["type"] == "open_position")
        self.assertEqual(summary["opened"], 1)
        self.assertEqual(open_position["entry_price"], 111.1)
        self.assertGreater(open_position["entry_spread_cost"], 0.0)

    def test_paper_strategy_loop_rejects_missing_order_book_in_live_cost_mode(self):
        cfg = replace(
            BotConfig.default(),
            timeout_max_minutes=999,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
            enable_live_costs=True,
        )
        client = LoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 0)
        rejects = [
            row for row in rows
            if row["type"] == "risk_reject" and row["data"].get("reason") == "order_book_unavailable"
        ]
        self.assertTrue(rejects)

    def test_paper_strategy_loop_ignores_unclosed_current_breakout(self):
        cfg = replace(
            BotConfig.default(),
            timeout_max_minutes=999,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
        )
        client = CurrentCandleBreakoutFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, sleep_fn=lambda _: None)

        self.assertEqual(summary["opened"], 0)

    def test_paper_strategy_loop_restores_persisted_risk_state(self):
        cfg = replace(
            BotConfig.default(),
            timeout_max_minutes=999,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
        )
        client = LoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            account_state = Path(tmp) / "account-state.json"
            account_state.write_text(
                json.dumps(
                    {
                        "cash": 20.0,
                        "positions": [],
                        "risk_state": {
                            "day_bucket": int(time.time() * 1000) // 86_400_000,
                            "start_of_day_equity": 20.0,
                            "realized_pnl_today": -1.0,
                            "consecutive_losses": 3,
                            "symbol_stopouts": [],
                        },
                    }
                ),
                encoding="utf-8",
            )
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, sleep_fn=lambda _: None, account_state_path=account_state)
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 0)
        risk_rejects = [row for row in rows if row["type"] == "risk_reject" and row["data"].get("reason") == "risk_circuit_or_position_limit"]
        self.assertTrue(risk_rejects)

    def test_restore_preserves_cooldowns_and_partial_position_pnl(self):
        cfg = BotConfig.default()
        day_bucket = int(time.time() * 1000) // 86_400_000
        with tempfile.TemporaryDirectory() as tmp:
            account_state = Path(tmp) / "account-state.json"
            account_state.write_text(
                json.dumps({
                    "cash": 20.0,
                    "positions": [],
                    "risk_state": {
                        "day_bucket": day_bucket,
                        "start_of_day_equity": 20.0,
                        "realized_pnl_today": 0.5,
                        "consecutive_losses": 2,
                        "symbol_stopouts": [],
                        "cooldown_until_by_symbol": {"DOGEUSDT": 123456},
                        "position_realized_pnl": {"DOGEUSDT:1": 0.5},
                    },
                }),
                encoding="utf-8",
            )
            risk = RiskManager(cfg)
            cooldowns: dict[str, int] = {}

            _restore_loop_account_state(
                account_state,
                PaperBroker(cfg),
                risk,
                {},
                set(),
                cooldowns,
            )

        self.assertEqual(cooldowns, {"DOGEUSDT": 123456})
        self.assertEqual(risk.position_realized_pnl, {"DOGEUSDT:1": 0.5})

    def test_paper_strategy_loop_restores_daily_entry_count(self):
        cfg = replace(
            BotConfig.default(),
            max_daily_entries=3,
            timeout_max_minutes=999,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
        )
        client = LoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            account_state = Path(tmp) / "account-state.json"
            account_state.write_text(
                json.dumps(
                    {
                        "cash": 10000.0,
                        "positions": [],
                        "risk_state": {
                            "day_bucket": int(time.time() * 1000) // 86_400_000,
                            "start_of_day_equity": 10000.0,
                            "realized_pnl_today": 0.0,
                            "consecutive_losses": 0,
                            "entries_today": 3,
                            "symbol_stopouts": [],
                        },
                    }
                ),
                encoding="utf-8",
            )
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(
                cfg,
                client,
                journal,
                iterations=1,
                sleep_fn=lambda _: None,
                account_state_path=account_state,
            )
            saved = json.loads(account_state.read_text(encoding="utf-8"))

        self.assertEqual(summary["opened"], 0)
        self.assertEqual(saved["risk_state"]["entries_today"], 3)

    def test_live_candidate_metrics_are_loaded_concurrently(self):
        cfg = replace(BotConfig.default(), enable_narrative_basket_factor=False)
        candidates = [
            Candidate(f"COIN{i}USDT", 1.0, 50_000_000, 0.02, 0.05, 2.0, 0.01)
            for i in range(6)
        ]
        client = ConcurrentMetricsFakeClient()

        enriched = _enrich_live_candidates(cfg, client, candidates)

        self.assertEqual(len(enriched), len(candidates))
        self.assertGreater(client.max_active, 1)

    def test_paper_strategy_loop_rejects_trade_when_cost_is_too_large_for_stop_risk(self):
        cfg = replace(
            BotConfig.default(),
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=9999.0,
            enable_live_costs=False,
        )
        client = LoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 0)
        cost_rejects = [row for row in rows if row["type"] == "risk_reject" and row["data"].get("reason") == "cost_too_high"]
        self.assertTrue(cost_rejects)

    def test_paper_strategy_loop_rejects_shallow_order_book_before_open(self):
        cfg = replace(
            BotConfig.default(),
            timeout_max_minutes=999,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
        )
        client = ShallowOrderBookLoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 0)
        depth_rejects = [
            row for row in rows if row["type"] == "risk_reject" and row["data"].get("reason") == "order_book_depth_insufficient"
        ]
        self.assertTrue(depth_rejects)

    def test_paper_strategy_loop_logs_signal_reject_reason(self):
        cfg = replace(
            BotConfig.default(),
            scan_interval_seconds=0,
            timeout_max_minutes=999,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
        )
        client = IndexDumpClosedBreakoutLoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            run_paper_strategy_loop(cfg, client, journal, iterations=1, sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        rejects = [row for row in rows if row["type"] == "signal_reject"]
        self.assertTrue(rejects)
        self.assertEqual(rejects[0]["data"]["reason"], "market_regime_not_aligned")

    def test_paper_strategy_loop_opens_range_reversion_in_range_market(self):
        cfg = replace(
            BotConfig.default(),
            scan_interval_seconds=0,
            timeout_max_minutes=999,
            min_entry_score=55,
            a_grade_score=70,
            b_grade_score=55,
            min_range_reversion_score=55,
            min_stop_cost_ratio=0.0,
            enable_live_costs=False,
        )
        client = RangeReversionLoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 1)
        open_position = next(row["data"] for row in rows if row["type"] == "open_position")
        self.assertEqual(open_position["entry_mode"], "RANGE_REVERSION")

    def test_paper_strategy_loop_auto_direction_opens_short_in_weak_market(self):
        cfg = replace(
            BotConfig.default(),
            scan_interval_seconds=0,
            timeout_max_minutes=999,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
            enable_live_costs=False,
        )
        client = WeakShortLoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, direction="AUTO", sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 1)
        open_position = next(row["data"] for row in rows if row["type"] == "open_position")
        self.assertEqual(open_position["direction"], "SHORT")

    def test_paper_strategy_loop_auto_direction_opens_short_in_downside_risk(self):
        cfg = replace(
            BotConfig.default(),
            scan_interval_seconds=0,
            timeout_max_minutes=999,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
            enable_live_costs=False,
        )
        client = DownsideRiskShortLoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, direction="AUTO", sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 1)
        market_state = next(row["data"] for row in rows if row["type"] == "market_state")
        self.assertEqual(market_state["market_regime"], "DOWNSIDE_RISK")
        open_position = next(row["data"] for row in rows if row["type"] == "open_position")
        self.assertEqual(open_position["direction"], "SHORT")

    def test_update_open_positions_partially_takes_profit_and_sets_breakeven_stop(self):
        cfg = replace(
            BotConfig.default(),
            partial_take_profit_r=1.0,
            partial_take_profit_pct=0.5,
            breakeven_activation_r=1.0,
            timeout_max_minutes=999,
        )
        broker = PaperBroker(cfg)
        broker.open_position("DOGEUSDT", "LONG", quantity=10, price=100, stop_price=95, grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=0)
        candles_by_symbol = {
            "DOGEUSDT": [
                Candle(0, 100, 101, 99, 100, 100),
                Candle(60_000, 100, 106, 101, 105, 100),
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            closed_count, _, _ = _update_open_positions(cfg, broker, RiskManager(cfg), journal, candles_by_symbol, client=None)
            rows = list(journal.read_events())

        self.assertEqual(closed_count, 1)
        self.assertEqual(broker.positions["DOGEUSDT"].quantity, 5)
        self.assertGreater(broker.positions["DOGEUSDT"].stop_price, broker.positions["DOGEUSDT"].reference_entry_price)
        self.assertTrue(any(row["type"] == "position_update" and row["data"]["reason"] == "breakeven_stop" for row in rows))
        self.assertTrue(any(row["type"] == "closed_trade" and row["data"]["exit_reason"] == "TAKE_PROFIT" for row in rows))
        remaining = broker.positions["DOGEUSDT"]
        breakeven_trade = broker.close_position(
            "DOGEUSDT",
            price=remaining.stop_price,
            reason="STOP",
            timestamp=120_000,
        )
        self.assertGreaterEqual(breakeven_trade.net_pnl, -1e-8)

    def test_short_breakeven_stop_covers_estimated_round_trip_costs(self):
        cfg = replace(
            BotConfig.default(),
            partial_take_profit_r=0.0,
            breakeven_activation_r=1.0,
            trailing_activation_r=0.0,
            timeout_max_minutes=999,
        )
        from bot.paper_broker import PaperBroker
        from bot.risk import RiskManager

        broker = PaperBroker(cfg)
        broker.open_position("DOGEUSDT", "SHORT", quantity=10, price=100, stop_price=105, grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=0)
        candles_by_symbol = {
            "DOGEUSDT": [Candle(60_000, 100, 99.5, 94, 95, 100)],
        }
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            _update_open_positions(cfg, broker, RiskManager(cfg), journal, candles_by_symbol, client=None)

        position = broker.positions["DOGEUSDT"]
        self.assertLess(position.stop_price, position.reference_entry_price)
        breakeven_trade = broker.close_position(
            "DOGEUSDT",
            price=position.stop_price,
            reason="STOP",
            timestamp=120_000,
        )
        self.assertGreaterEqual(breakeven_trade.net_pnl, -1e-8)

    def test_partial_take_profit_uses_reference_entry_for_profit_target(self):
        cfg = replace(
            BotConfig.default(),
            partial_take_profit_r=1.0,
            partial_take_profit_pct=0.5,
            breakeven_activation_r=0.0,
            trailing_activation_r=0.0,
            timeout_max_minutes=999,
        )
        from bot.paper_broker import PaperBroker
        from bot.risk import RiskManager

        broker = PaperBroker(cfg)
        broker.positions["DOGEUSDT"] = Position(
            "DOGEUSDT",
            "LONG",
            quantity=1.0,
            entry_price=98.0,
            stop_price=97.0,
            opened_at=0,
            grade="A",
            entry_mode="DIRECT_BREAKOUT",
            highest_price=98.0,
            lowest_price=98.0,
            reference_entry_price=100.0,
            initial_stop_price=97.0,
        )
        candles_by_symbol = {
            "DOGEUSDT": [
                Candle(60_000, 100.0, 103.5, 99.0, 102.0, 100.0),
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            closed_count, _, _ = _update_open_positions(cfg, broker, RiskManager(cfg), journal, candles_by_symbol, client=None)
            rows = list(journal.read_events())

        self.assertEqual(closed_count, 1)
        trade = next(row["data"] for row in rows if row["type"] == "closed_trade")
        self.assertEqual(trade["exit_reason"], "TAKE_PROFIT")
        self.assertEqual(trade["reference_exit_price"], 103.0)
        self.assertGreater(trade["gross_pnl"], 0)

    def test_full_take_profit_does_not_run_second_exit_check(self):
        cfg = replace(
            BotConfig.default(),
            partial_take_profit_r=1.0,
            partial_take_profit_pct=1.0,
            breakeven_activation_r=0.0,
            trailing_activation_r=0.0,
            timeout_max_minutes=999,
        )
        from bot.paper_broker import PaperBroker
        from bot.risk import RiskManager

        broker = PaperBroker(cfg)
        broker.positions["DOGEUSDT"] = Position(
            "DOGEUSDT",
            "LONG",
            quantity=1.0,
            entry_price=100.0,
            stop_price=95.0,
            opened_at=0,
            grade="A",
            entry_mode="DIRECT_BREAKOUT",
            highest_price=100.0,
            lowest_price=100.0,
            reference_entry_price=100.0,
            initial_stop_price=95.0,
        )
        candles_by_symbol = {
            "DOGEUSDT": [
                Candle(60_000, 100.0, 106.0, 99.0, 105.0, 100.0),
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            closed_count, _, _ = _update_open_positions(cfg, broker, RiskManager(cfg), journal, candles_by_symbol, client=None)
            rows = list(journal.read_events())

        self.assertEqual(closed_count, 1)
        self.assertNotIn("DOGEUSDT", broker.positions)
        self.assertEqual([row["type"] for row in rows].count("closed_trade"), 1)

    def test_paper_strategy_loop_logs_market_state(self):
        cfg = replace(BotConfig.default(), scan_interval_seconds=0)
        client = LoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            run_paper_strategy_loop(cfg, client, journal, iterations=1, sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        market_state = next(row["data"] for row in rows if row["type"] == "market_state")
        self.assertIn("market_regime", market_state)
        self.assertIn("candidate_count", market_state)

    def test_paper_strategy_loop_logs_market_error_and_continues(self):
        cfg = replace(BotConfig.default(), scan_interval_seconds=0)
        client = FailingOnceLoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=2, sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        event_types = [row["type"] for row in rows]
        self.assertIn("loop_error", event_types)
        self.assertGreaterEqual(summary["signals"], 1)

    def test_live_exit_trails_long_after_activation(self):
        cfg = replace(BotConfig.default(), trailing_activation_r=1.0, trailing_atr_multiplier=0.5, timeout_max_minutes=999)
        position = Position("DOGEUSDT", "LONG", 10.0, 100.0, 95.0, 0, "A", "DIRECT_BREAKOUT", 112.0, 100.0)
        candles = [
            Candle(0, 100.0, 103.0, 99.0, 102.0, 100.0),
            Candle(60_000, 102.0, 112.0, 101.0, 111.0, 100.0),
            Candle(120_000, 111.0, 112.0, 109.0, 110.0, 100.0),
        ]

        exit_price, exit_reason = _live_exit(cfg, position, candles)

        self.assertEqual(exit_reason, "TRAILING")
        self.assertGreater(exit_price, position.entry_price)

    def test_live_exit_ignores_entry_candle_extremes(self):
        cfg = replace(BotConfig.default(), timeout_max_minutes=999)
        position = Position("DOGEUSDT", "LONG", 10.0, 100.0, 95.0, 120_000, "A", "DIRECT_BREAKOUT", 100.0, 100.0)
        candles = [Candle(120_000, 100.0, 101.0, 94.0, 96.0, 100.0)]

        exit_price, exit_reason = _live_exit(cfg, position, candles)

        self.assertIsNone(exit_price)
        self.assertIsNone(exit_reason)

    def test_live_exit_times_out_when_position_makes_no_progress(self):
        cfg = replace(BotConfig.default(), timeout_no_progress_minutes=30, timeout_max_minutes=999)
        position = Position("DOGEUSDT", "LONG", 10.0, 100.0, 95.0, 0, "A", "DIRECT_BREAKOUT", 100.5, 100.0)
        candles = [Candle(31 * 60_000, 100.0, 100.5, 99.8, 100.2, 100.0)]

        exit_price, exit_reason = _live_exit(cfg, position, candles)

        self.assertEqual(exit_reason, "TIMEOUT")
        self.assertEqual(exit_price, 100.2)

    def test_paper_strategy_loop_applies_symbol_cooldown_after_stop(self):
        cfg = replace(
            BotConfig.default(),
            scan_interval_seconds=0,
            timeout_max_minutes=999,
            cooldown_after_stop_minutes=60,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            enable_live_costs=False,
        )
        client = StopThenReentryFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(
                cfg, client, journal, iterations=3, sleep_fn=lambda _: None,
                now_ms_fn=lambda: 72 * 60_000,
            )
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 1)
        self.assertEqual(summary["closed"], 1)
        cooldown_rejects = [row for row in rows if row["type"] == "risk_reject" and row["data"].get("reason") == "symbol_cooldown"]
        self.assertTrue(cooldown_rejects)

    def test_paper_strategy_loop_blocks_same_symbol_after_daily_stopout_limit(self):
        cfg = replace(
            BotConfig.default(),
            scan_interval_seconds=0,
            timeout_max_minutes=999,
            cooldown_after_stop_minutes=1,
            max_symbol_stopouts_per_day=1,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
            enable_live_costs=False,
        )
        client = StopThenLateSameDayReentryFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(
                cfg, client, journal, iterations=3, sleep_fn=lambda _: None,
                now_ms_fn=lambda: 72 * 60_000,
            )
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 1)
        self.assertEqual(summary["closed"], 1)
        daily_rejects = [
            row
            for row in rows
            if row["type"] == "risk_reject" and row["data"].get("reason") == "symbol_daily_stopout_limit"
        ]
        self.assertTrue(daily_rejects)

    def test_paper_strategy_loop_uses_btc_eth_regime_to_block_long_breakout(self):
        cfg = replace(
            BotConfig.default(),
            scan_interval_seconds=0,
            timeout_max_minutes=999,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
        )
        client = IndexDumpLoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        self.assertEqual(summary["signals"], 1)
        self.assertEqual(summary["opened"], 0)
        signal = next(row["data"] for row in rows if row["type"] == "signal")
        self.assertEqual(signal["score"]["factors"]["market_regime"], -10.0)

    def test_paper_strategy_loop_rejects_signal_when_medium_term_filter_unfavorable(self):
        cfg = replace(
            BotConfig.default(),
            scan_interval_seconds=0,
            market_data_interval="1h",
            market_data_limit=72,
            medium_term_interval="4h",
            medium_term_kline_limit=90,
            enable_medium_term_filter=True,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
            timeout_max_minutes=999,
            enable_live_costs=False,
        )
        client = MediumTermFilterLoopFakeClient(favorable=False)
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, direction="LONG", sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 0)
        self.assertIn(("DOGEUSDT", "4h"), client.kline_requests)
        rejects = [row for row in rows if row["type"] == "signal_reject"]
        self.assertTrue(any(row["data"]["reason"] == "medium_term_filter_not_favorable" for row in rejects))

    def test_paper_strategy_loop_allows_signal_when_medium_term_filter_favorable(self):
        cfg = replace(
            BotConfig.default(),
            scan_interval_seconds=0,
            market_data_interval="1h",
            market_data_limit=72,
            medium_term_interval="4h",
            medium_term_kline_limit=90,
            enable_medium_term_filter=True,
            min_entry_score=45,
            a_grade_score=65,
            b_grade_score=45,
            min_stop_cost_ratio=0.0,
            timeout_max_minutes=999,
            enable_live_costs=False,
        )
        client = MediumTermFilterLoopFakeClient(favorable=True)
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, direction="LONG", sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 1)
        open_position = next(row["data"] for row in rows if row["type"] == "open_position")
        self.assertEqual(open_position["symbol"], "DOGEUSDT")

    def test_paper_strategy_loop_opens_medium_term_pullback_without_short_term_breakout(self):
        cfg = replace(
            BotConfig.default(),
            scan_interval_seconds=0,
            market_data_interval="1h",
            market_data_limit=80,
            medium_term_interval="4h",
            medium_term_kline_limit=90,
            enable_medium_term_filter=True,
            enable_medium_term_entry=True,
            min_entry_score=58,
            a_grade_score=72,
            b_grade_score=58,
            min_stop_cost_ratio=0.0,
            max_order_book_spread_pct=0.02,
            timeout_max_minutes=4320,
            enable_live_costs=False,
        )
        client = MediumTermEntryLoopFakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")

            summary = run_paper_strategy_loop(cfg, client, journal, iterations=1, direction="LONG", sleep_fn=lambda _: None)
            rows = list(journal.read_events())

        self.assertEqual(summary["opened"], 1)
        self.assertIn(("DOGEUSDT", "4h"), client.kline_requests)
        signal = next(row["data"] for row in rows if row["type"] == "signal" and row["data"]["symbol"] == "DOGEUSDT")
        self.assertEqual(signal["entry_mode"], "MEDIUM_TERM_PULLBACK")
        open_position = next(row["data"] for row in rows if row["type"] == "open_position")
        self.assertEqual(open_position["entry_mode"], "MEDIUM_TERM_PULLBACK")


class LoopFakeClient:
    def __init__(self):
        self.iteration = 0

    def exchange_filters(self):
        return {"DOGEUSDT": SymbolFilter("DOGEUSDT", 1, 1, 5)}

    def tickers_24h(self):
        self.iteration += 1
        last_price = 111.0 if self.iteration == 1 else 115.0
        return [MarketSnapshot("DOGEUSDT", last_price, 80_000_000, 0.18)]

    def klines(self, symbol, interval, limit):
        rows = _breakout_replay_candles()
        if self.iteration == 1:
            return [Candle(int(row[0]), row[1], row[2], row[3], row[4], row[5]) for row in rows]
        live_rows = rows[:-1] + [[120_000, 111.0, 116.0, 110.0, 115.0, 900.0]]
        return [Candle(int(row[0]), row[1], row[2], row[3], row[4], row[5]) for row in live_rows]

    def candidate_metrics(self, symbol):
        return {
            "oi_change": 0.03,
            "taker_buy_sell_ratio": 1.8,
            "funding_rate": 0.0001,
            "long_short_ratio": 1.2,
            "is_basket_leader": True,
        }


class TrendFilteredLoopFakeClient(LoopFakeClient):
    def __init__(self, upward: bool):
        super().__init__()
        self.upward = upward

    def klines(self, symbol, interval, limit):
        if interval == "4h":
            direction = 1 if self.upward else -1
            return [
                Candle(index * 4 * 60 * 60_000, 100 + direction * index, 102 + direction * index,
                       98 + direction * index, 100 + direction * index, 1000)
                for index in range(90)
            ]
        return super().klines(symbol, interval, limit)


class FailingOnceLoopFakeClient(LoopFakeClient):
    def __init__(self):
        super().__init__()
        self.exchange_filter_calls = 0

    def exchange_filters(self):
        self.exchange_filter_calls += 1
        if self.exchange_filter_calls == 1:
            raise URLError("ssl eof")
        return super().exchange_filters()


class OrderBookLoopFakeClient(LoopFakeClient):
    def order_book(self, symbol, limit=20):
        return OrderBook(symbol, bids=[(110.9, 10_000.0)], asks=[(111.1, 10_000.0)])


class ShallowOrderBookLoopFakeClient(LoopFakeClient):
    def order_book(self, symbol, limit=20):
        return OrderBook(symbol, bids=[(110.0, 0.01)], asks=[(112.0, 0.01)])


class CurrentCandleBreakoutFakeClient(LoopFakeClient):
    def klines(self, symbol, interval, limit):
        rows = _breakout_replay_candles()[:-1]
        return [Candle(int(row[0]), row[1], row[2], row[3], row[4], row[5]) for row in rows]


class StopThenReentryFakeClient(LoopFakeClient):
    def klines(self, symbol, interval, limit):
        base = _breakout_replay_candles()[:-1]
        if self.iteration == 1:
            rows = base + [[72, 111.0, 112.0, 110.0, 111.0, 1000.0]]
            return [Candle(int(row[0]) * 60_000, row[1], row[2], row[3], row[4], row[5]) for row in rows]
        if self.iteration == 2:
            stopped = base + [[80, 111.0, 112.0, 90.0, 94.0, 1000.0]]
            return [Candle(int(row[0]) * 60_000, row[1], row[2], row[3], row[4], row[5]) for row in stopped]
        reentry = base + [[90, 100.0, 118.0, 99.0, 117.0, 1200.0]]
        return [Candle(int(row[0]) * 60_000, row[1], row[2], row[3], row[4], row[5]) for row in reentry]


class StopThenLateSameDayReentryFakeClient(LoopFakeClient):
    def klines(self, symbol, interval, limit):
        base = _breakout_replay_candles()[:-1]
        if self.iteration == 1:
            rows = base + [[72, 111.0, 112.0, 110.0, 111.0, 1000.0]]
            return [Candle(int(row[0]) * 60_000, row[1], row[2], row[3], row[4], row[5]) for row in rows]
        if self.iteration == 2:
            stopped = base + [[80, 111.0, 112.0, 90.0, 94.0, 1000.0]]
            return [Candle(int(row[0]) * 60_000, row[1], row[2], row[3], row[4], row[5]) for row in stopped]
        reentry = base + [[200, 100.0, 118.0, 99.0, 117.0, 1200.0], [201, 117.0, 118.0, 116.0, 117.0, 1000.0]]
        return [Candle(int(row[0]) * 60_000, row[1], row[2], row[3], row[4], row[5]) for row in reentry]


class IndexDumpLoopFakeClient(LoopFakeClient):
    def exchange_filters(self):
        filters = super().exchange_filters()
        filters["BTCUSDT"] = SymbolFilter("BTCUSDT", 0.001, 0.001, 5)
        filters["ETHUSDT"] = SymbolFilter("ETHUSDT", 0.001, 0.001, 5)
        return filters

    def tickers_24h(self):
        self.iteration += 1
        return [
            MarketSnapshot("DOGEUSDT", 111.0, 80_000_000, 0.18),
            MarketSnapshot("BTCUSDT", 93_000.0, 1_000_000_000, -0.07),
            MarketSnapshot("ETHUSDT", 3_000.0, 900_000_000, 0.0),
        ]

    def klines(self, symbol, interval, limit):
        if symbol == "BTCUSDT":
            return [
                Candle(0, 100.0, 101.0, 99.0, 100.0, 100.0),
                Candle(60_000, 100.0, 100.0, 92.0, 93.0, 100.0),
                Candle(120_000, 93.0, 94.0, 92.0, 93.0, 100.0),
            ]
        if symbol == "ETHUSDT":
            return [
                Candle(0, 100.0, 101.0, 99.0, 100.0, 100.0),
                Candle(60_000, 100.0, 101.0, 99.0, 100.0, 100.0),
                Candle(120_000, 100.0, 101.0, 99.0, 100.0, 100.0),
            ]
        return [Candle(int(row[0]), row[1], row[2], row[3], row[4], row[5]) for row in _breakout_replay_candles()[:-1]]


class IndexDumpClosedBreakoutLoopFakeClient(IndexDumpLoopFakeClient):
    def klines(self, symbol, interval, limit):
        if symbol in {"BTCUSDT", "ETHUSDT"}:
            return super().klines(symbol, interval, limit)
        return [Candle(int(row[0]), row[1], row[2], row[3], row[4], row[5]) for row in _breakout_replay_candles()]


class RangeReversionLoopFakeClient(LoopFakeClient):
    def exchange_filters(self):
        return {"DOGEUSDT": SymbolFilter("DOGEUSDT", 1, 1, 5)}

    def tickers_24h(self):
        self.iteration += 1
        return [
            MarketSnapshot("DOGEUSDT", 98.0, 80_000_000, -0.01),
            MarketSnapshot("BTCUSDT", 100.0, 1_000_000_000, 0.0),
            MarketSnapshot("ETHUSDT", 100.0, 900_000_000, 0.0),
        ]

    def klines(self, symbol, interval, limit):
        if symbol in {"BTCUSDT", "ETHUSDT"}:
            return [
                Candle(0, 100.0, 101.0, 99.0, 100.0, 100.0),
                Candle(60_000, 100.0, 101.0, 99.0, 100.0, 100.0),
            ]
        base = [Candle(i * 60_000, 100.0, 105.0, 95.0, 100.0, 100.0) for i in range(65)]
        reclaim = Candle(65 * 60_000, 96.0, 99.0, 95.2, 98.0, 180.0)
        current = Candle(66 * 60_000, 98.0, 99.0, 97.0, 98.2, 100.0)
        return base + [reclaim, current]

    def candidate_metrics(self, symbol):
        return {
            "oi_change": 0.03,
            "taker_buy_sell_ratio": 1.8,
            "funding_rate": 0.0001,
            "long_short_ratio": 1.0,
            "is_basket_leader": True,
        }


class WeakShortLoopFakeClient(LoopFakeClient):
    def exchange_filters(self):
        filters = super().exchange_filters()
        filters["BTCUSDT"] = SymbolFilter("BTCUSDT", 0.001, 0.001, 5)
        filters["ETHUSDT"] = SymbolFilter("ETHUSDT", 0.001, 0.001, 5)
        return filters

    def tickers_24h(self):
        self.iteration += 1
        return [
            MarketSnapshot("DOGEUSDT", 89.0, 80_000_000, -0.18),
            MarketSnapshot("BTCUSDT", 93_000.0, 1_000_000_000, -0.02),
            MarketSnapshot("ETHUSDT", 3_000.0, 900_000_000, -0.02),
        ]

    def klines(self, symbol, interval, limit):
        if symbol in {"BTCUSDT", "ETHUSDT"}:
            return [
                Candle(0, 100.0, 101.0, 99.0, 100.0, 100.0),
                Candle(60_000, 100.0, 100.0, 97.0, 98.0, 100.0),
                Candle(120_000, 98.0, 99.0, 97.0, 98.0, 100.0),
            ]
        rows = [[i, 100.0, 101.0, 99.0, 100.0, 100.0] for i in range(70)]
        rows.append([70, 100.0, 101.0, 88.0, 89.0, 1000.0])
        rows.append([71, 89.0, 90.0, 86.0, 87.0, 900.0])
        return [Candle(int(row[0]), row[1], row[2], row[3], row[4], row[5]) for row in rows]

    def candidate_metrics(self, symbol):
        return {
            "oi_change": 0.03,
            "taker_buy_sell_ratio": 0.55,
            "funding_rate": -0.0001,
            "long_short_ratio": 0.8,
            "is_basket_leader": True,
        }


class DownsideRiskShortLoopFakeClient(WeakShortLoopFakeClient):
    def klines(self, symbol, interval, limit):
        if symbol in {"BTCUSDT", "ETHUSDT"}:
            return [
                Candle(0, 100.0, 102.0, 99.0, 100.0, 100.0),
                Candle(60_000, 100.0, 100.0, 90.0, 92.0, 100.0),
                Candle(120_000, 92.0, 93.0, 91.0, 92.0, 100.0),
            ]
        return super().klines(symbol, interval, limit)


class ConcurrentMetricsFakeClient:
    def __init__(self):
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def candidate_metrics(self, symbol):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(0.02)
        with self.lock:
            self.active -= 1
        return {"oi_change": 0.01}


class MediumTermFilterLoopFakeClient(LoopFakeClient):
    def __init__(self, favorable):
        super().__init__()
        self.favorable = favorable
        self.kline_requests = []

    def klines(self, symbol, interval, limit):
        self.kline_requests.append((symbol, interval))
        if interval == "4h":
            closes = [100 + i for i in range(90)] if self.favorable else [200 - i for i in range(90)]
            return [
                Candle(index * 4 * 60 * 60_000, close, close * 1.01, close * 0.99, close, 1000 + index)
                for index, close in enumerate(closes)
            ]
        return [
            Candle(int(row[0]) * 60 * 60_000, row[1], row[2], row[3], row[4], row[5])
            for row in _breakout_replay_candles()
        ]


class MediumTermEntryLoopFakeClient(MediumTermFilterLoopFakeClient):
    def __init__(self):
        super().__init__(favorable=True)

    def klines(self, symbol, interval, limit):
        self.kline_requests.append((symbol, interval))
        if symbol in {"BTCUSDT", "ETHUSDT"}:
            return [
                Candle(0, 100.0, 101.0, 99.0, 100.0, 100.0),
                Candle(60_000, 100.0, 101.0, 99.0, 100.0, 100.0),
                Candle(120_000, 100.0, 101.0, 99.0, 100.0, 100.0),
            ]
        if interval == "4h":
            closes = [100 + i * 0.6 for i in range(78)] + [145.0, 142.0, 138.0, 134.0, 130.0, 126.0, 142.0]
            return [
                Candle(index * 4 * 60 * 60_000, close, close * 1.01, close * 0.99, close, 1000 + index)
                for index, close in enumerate(closes)
            ]
        rows = [[i, 142.0, 143.0, 141.0, 142.0, 100.0] for i in range(75)]
        rows.append([75, 142.0, 143.0, 141.0, 142.0, 110.0])
        return [Candle(int(row[0]) * 60 * 60_000, row[1], row[2], row[3], row[4], row[5]) for row in rows]


if __name__ == "__main__":
    unittest.main()
