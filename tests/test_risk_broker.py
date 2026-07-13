import unittest
from dataclasses import replace

from bot.config import BotConfig
from bot.cost_model import CostModel, FeeRates, OrderBook
from bot.models import Position, SymbolFilter, TradeSignal, ScoreBreakdown
from bot.paper_broker import PaperBroker
from bot.risk import RiskManager


class RiskBrokerTests(unittest.TestCase):
    def test_position_size_respects_a_grade_risk_and_symbol_filter(self):
        cfg = BotConfig.default()
        risk = RiskManager(cfg)
        filt = SymbolFilter("DOGEUSDT", min_qty=1, step_size=1, min_notional=5)
        signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 0.2, 0.18)
        qty = risk.size_position(equity=10000, signal=signal, symbol_filter=filt)
        self.assertEqual(qty, 4918.0)

    def test_position_size_reserves_entry_and_stop_exit_fees(self):
        cfg = BotConfig.default()
        risk = RiskManager(cfg)
        filt = SymbolFilter("TESTUSDT", min_qty=0.001, step_size=0.001, min_notional=1.0)
        signal = TradeSignal(
            "TESTUSDT",
            "LONG",
            ScoreBreakdown(85, "A"),
            "DIRECT_BREAKOUT",
            100.0,
            95.0,
        )

        quantity = risk.size_position(10_000.0, signal, filt)
        fallback_pct = cfg.fallback_spread_cost_pct + cfg.fallback_slippage_pct
        entry_fill = 100.0 * (1 + fallback_pct)
        stop_exit_fill = 95.0 * (1 - fallback_pct)
        estimated_loss = quantity * (
            entry_fill - 95.0
            + entry_fill * cfg.taker_fee_pct
            + stop_exit_fill * cfg.taker_fee_pct
        )

        self.assertLessEqual(estimated_loss, 10_000.0 * cfg.a_grade_risk_pct)

    def test_daily_loss_circuit_breaker_blocks_entries(self):
        cfg = BotConfig.default()
        risk = RiskManager(cfg)
        self.assertTrue(risk.can_open_new_position(equity=10000, open_positions=[]))
        risk.mark_realized_pnl(-801)
        self.assertFalse(risk.can_open_new_position(equity=9199, open_positions=[]))

    def test_unrealized_daily_drawdown_blocks_entries(self):
        cfg = replace(BotConfig.default(), daily_max_loss_pct=0.08)
        risk = RiskManager(cfg)
        self.assertTrue(risk.can_open_new_position(1000.0, [], day_bucket=10))

        self.assertFalse(risk.can_open_new_position(919.0, [], day_bucket=10))

    def test_profitable_partial_close_does_not_clear_loss_streak(self):
        risk = RiskManager(BotConfig.default())
        risk.consecutive_losses = 2

        risk.mark_realized_pnl(1.0, position_key="DOGEUSDT:1", position_closed=False)
        self.assertEqual(risk.consecutive_losses, 2)
        risk.mark_realized_pnl(-3.0, position_key="DOGEUSDT:1", position_closed=True)

        self.assertEqual(risk.consecutive_losses, 3)
        self.assertEqual(risk.position_realized_pnl, {})

    def test_daily_loss_state_resets_when_day_bucket_changes(self):
        cfg = BotConfig.default()
        risk = RiskManager(cfg)
        self.assertTrue(risk.can_open_new_position(equity=10000, open_positions=[], day_bucket=10))
        risk.mark_realized_pnl(-801)
        self.assertFalse(risk.can_open_new_position(equity=9199, open_positions=[], day_bucket=10))

        self.assertTrue(risk.can_open_new_position(equity=9199, open_positions=[], day_bucket=11))
        self.assertEqual(risk.realized_pnl_today, 0.0)
        self.assertEqual(risk.consecutive_losses, 0)
        self.assertEqual(risk.start_of_day_equity, 9199)

    def test_daily_entry_limit_blocks_new_positions_and_resets_next_day(self):
        cfg = replace(BotConfig.default(), max_daily_entries=2)
        risk = RiskManager(cfg)

        self.assertTrue(risk.can_open_new_position(1000, [], day_bucket=10, direction="LONG"))
        risk.mark_position_opened()
        risk.mark_position_opened()

        self.assertFalse(risk.can_open_new_position(1000, [], day_bucket=10, direction="LONG"))
        self.assertTrue(risk.can_open_new_position(1000, [], day_bucket=11, direction="LONG"))
        self.assertEqual(risk.entries_today, 0)

    def test_same_direction_position_limit_allows_opposite_direction(self):
        cfg = replace(BotConfig.default(), max_same_direction_positions=2)
        risk = RiskManager(cfg)
        open_positions = [
            Position("BTCUSDT", "LONG", 1.0, 100.0, 95.0, 1, "A", "DIRECT_BREAKOUT", 100.0, 100.0),
            Position("ETHUSDT", "LONG", 1.0, 100.0, 95.0, 1, "A", "DIRECT_BREAKOUT", 100.0, 100.0),
        ]

        self.assertFalse(risk.can_open_new_position(1000, open_positions, direction="LONG"))
        self.assertTrue(risk.can_open_new_position(1000, open_positions, direction="SHORT"))

    def test_paper_broker_opens_and_closes_with_fee(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        position = broker.open_position("DOGEUSDT", "LONG", quantity=1000, price=0.2, stop_price=0.18, grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=1)
        trade = broker.close_position(position.symbol, price=0.22, reason="MANUAL", timestamp=2)
        self.assertGreater(trade.net_pnl, 0)
        self.assertGreater(trade.fees, 0)
        self.assertAlmostEqual(broker.cash, cfg.initial_equity_usdt + trade.net_pnl)
        self.assertEqual(len(broker.positions), 0)
        self.assertEqual(trade.opened_at, 1)
        self.assertEqual(trade.closed_at, 2)

    def test_closed_trade_preserves_entry_mode_strategy_name(self):
        broker = PaperBroker(BotConfig.default())
        expected = {
            "DIRECT_BREAKOUT": "breakout",
            "BREAK_RETEST": "break_retest",
            "RANGE_REVERSION": "range_reversion",
            "MEDIUM_TERM_PULLBACK": "medium_term",
            "SECOND_ENTRY_TREND": "second_entry_trend",
        }

        for index, (entry_mode, strategy_name) in enumerate(expected.items(), start=1):
            symbol = f"TEST{index}USDT"
            broker.open_position(symbol, "LONG", 1, 100, 95, "A", entry_mode, index)
            trade = broker.close_position(symbol, 101, "MANUAL", index + 100)
            self.assertEqual(trade.strategy_name, strategy_name)

    def test_paper_broker_records_execution_drag_and_funding_costs(self):
        cfg = BotConfig.default()
        cost_model = CostModel(
            FeeRates(maker=0.0002, taker=0.0005),
            fallback_spread_cost_pct=0.001,
            fallback_slippage_pct=0.002,
            funding_interval_hours=8,
        )
        broker = PaperBroker(cfg, cost_model=cost_model)

        position = broker.open_position(
            "BTCUSDT",
            "LONG",
            quantity=10,
            price=100,
            stop_price=95,
            grade="A",
            entry_mode="DIRECT_BREAKOUT",
            timestamp=0,
            funding_rate=0.0001,
        )
        trade = broker.close_position(
            position.symbol,
            price=110,
            reason="MANUAL",
            timestamp=16 * 60 * 60 * 1000,
        )

        self.assertAlmostEqual(position.entry_price, 100.3)
        self.assertAlmostEqual(trade.entry_fee, 0.5015)
        self.assertAlmostEqual(trade.exit_fee, 0.54835)
        self.assertAlmostEqual(trade.fees, 1.04985)
        self.assertAlmostEqual(trade.spread_cost, 2.1)
        self.assertAlmostEqual(trade.slippage_cost, 4.2)
        self.assertAlmostEqual(trade.funding_cost, 0.22)
        self.assertAlmostEqual(trade.gross_pnl, 100.0)
        self.assertAlmostEqual(trade.total_cost, 7.56985)
        self.assertAlmostEqual(trade.net_pnl, 92.43015)
        self.assertAlmostEqual(broker.cash, cfg.initial_equity_usdt + trade.net_pnl)

    def test_exact_bususdt_long_anomaly_flips_from_legacy_profit_to_fill_loss(self):
        cfg = BotConfig.default()
        cost_model = CostModel(
            FeeRates(maker=0.0, taker=0.0005),
            fallback_spread_cost_pct=0.0,
            fallback_slippage_pct=0.0,
        )
        broker = PaperBroker(cfg, cost_model=cost_model)
        risk = RiskManager(cfg)
        entry_book = OrderBook("BUSUSDT", bids=[(0.2587, 24.0)], asks=[(0.2589, 24.0)])
        exit_book = OrderBook("BUSUSDT", bids=[(0.2569, 24.0)], asks=[(0.2569, 24.0)])

        broker.open_position(
            "BUSUSDT", "LONG", 24.0, 0.2561, 0.25, "A", "DIRECT_BREAKOUT", 1,
            order_book=entry_book,
        )
        trade = broker.close_position("BUSUSDT", 0.2565872228, "MANUAL", 2, order_book=exit_book)
        risk.mark_realized_pnl(trade.net_pnl)

        omitted_basis_net = trade.gross_pnl - (
            trade.fees + trade.spread_cost + trade.slippage_cost + trade.funding_cost
        )
        expected_fill_net = (0.2569 - 0.2589) * 24.0 - trade.fees - trade.funding_cost
        self.assertAlmostEqual(omitted_basis_net, 0.0031037472)
        self.assertGreater(omitted_basis_net, 0.0)
        self.assertAlmostEqual(trade.reference_basis_cost, 0.0572933472)
        self.assertAlmostEqual(trade.gross_pnl - trade.total_cost, trade.net_pnl)
        self.assertAlmostEqual(trade.net_pnl, expected_fill_net)
        self.assertAlmostEqual(trade.net_pnl, -0.0541896)
        self.assertLess(trade.net_pnl, 0.0)
        self.assertAlmostEqual(broker.cash, cfg.initial_equity_usdt + trade.net_pnl)
        self.assertEqual(risk.consecutive_losses, 1)

    def test_bususdt_short_mirrors_reference_basis_and_fill_to_fill_pnl(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        entry_book = OrderBook("BUSUSDT", bids=[(105.0, 10.0)], asks=[(107.0, 10.0)])
        exit_book = OrderBook("BUSUSDT", bids=[(106.0, 10.0)], asks=[(108.0, 10.0)])

        broker.open_position(
            "BUSUSDT", "SHORT", 10.0, 110.0, 115.0, "A", "DIRECT_BREAKOUT", 1,
            order_book=entry_book,
        )
        trade = broker.close_position("BUSUSDT", 100.0, "MANUAL", 2, order_book=exit_book)

        expected_fill_net = (105.0 - 108.0) * 10.0 - trade.fees - trade.funding_cost
        self.assertAlmostEqual(trade.reference_basis_cost, 110.0)
        self.assertAlmostEqual(trade.gross_pnl - trade.total_cost, trade.net_pnl)
        self.assertAlmostEqual(trade.net_pnl, expected_fill_net)
        self.assertLess(trade.net_pnl, 0.0)

    def test_paper_broker_rejects_duplicate_symbol_position(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        broker.open_position("DOGEUSDT", "LONG", quantity=1000, price=0.2, stop_price=0.18, grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=1)
        with self.assertRaises(ValueError):
            broker.open_position("DOGEUSDT", "LONG", quantity=500, price=0.21, stop_price=0.19, grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=2)

    def test_paper_broker_validates_open_position_inputs(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        invalid_cases = [
            {"direction": "SIDEWAYS", "quantity": 1000, "price": 0.2, "stop_price": 0.18},
            {"direction": "LONG", "quantity": 0, "price": 0.2, "stop_price": 0.18},
            {"direction": "LONG", "quantity": -1, "price": 0.2, "stop_price": 0.18},
            {"direction": "LONG", "quantity": 1000, "price": 0, "stop_price": 0.18},
            {"direction": "LONG", "quantity": 1000, "price": -0.2, "stop_price": 0.18},
            {"direction": "LONG", "quantity": 1000, "price": 0.2, "stop_price": 0},
            {"direction": "LONG", "quantity": 1000, "price": 0.2, "stop_price": -0.18},
        ]
        for kwargs in invalid_cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    broker.open_position("DOGEUSDT", grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=1, **kwargs)

    def test_paper_broker_rejects_close_without_position(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        with self.assertRaises(ValueError):
            broker.close_position("DOGEUSDT", price=0.22, reason="MANUAL", timestamp=2)

    def test_paper_broker_rejects_non_positive_close_price_and_keeps_position(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        broker.open_position("DOGEUSDT", "LONG", quantity=1000, price=0.2, stop_price=0.18, grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=1)
        for price in (0, -0.01):
            with self.subTest(price=price):
                with self.assertRaises(ValueError):
                    broker.close_position("DOGEUSDT", price=price, reason="MANUAL", timestamp=2)
                self.assertIn("DOGEUSDT", broker.positions)
                self.assertEqual(len(broker.positions), 1)

    def test_paper_broker_short_profit_path_includes_fees(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        position = broker.open_position("DOGEUSDT", "SHORT", quantity=1000, price=0.2, stop_price=0.22, grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=1)
        trade = broker.close_position(position.symbol, price=0.18, reason="MANUAL", timestamp=2)
        self.assertGreater(trade.net_pnl, 0)
        self.assertGreater(trade.fees, 0)
        self.assertAlmostEqual(broker.cash, cfg.initial_equity_usdt + trade.net_pnl)
        self.assertEqual(len(broker.positions), 0)

    def test_mark_to_market_equity_includes_unrealized_pnl(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        broker.open_position("DOGEUSDT", "LONG", quantity=1000, price=0.2, stop_price=0.18, grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=1)

        marked_equity = broker.mark_to_market_equity({"DOGEUSDT": 0.25})

        self.assertGreater(marked_equity, broker.cash)
        self.assertAlmostEqual(marked_equity, broker.cash + (0.25 - broker.positions["DOGEUSDT"].entry_price) * 1000)

    def test_size_position_defensively_returns_zero_for_invalid_inputs(self):
        base_cfg = BotConfig.default()
        filt = SymbolFilter("DOGEUSDT", min_qty=1, step_size=1, min_notional=5)
        cases = [
            (base_cfg, 0, TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 0.2, 0.18)),
            (base_cfg, -1, TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 0.2, 0.18)),
            (base_cfg, 10000, TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 0, 0.18)),
            (base_cfg, 10000, TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", -0.2, 0.18)),
            (replace(base_cfg, max_leverage=0), 10000, TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 0.2, 0.18)),
            (replace(base_cfg, a_grade_risk_pct=0), 10000, TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 0.2, 0.18)),
            (replace(base_cfg, b_grade_risk_pct=0), 10000, TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(75, "B"), "DIRECT_BREAKOUT", 0.2, 0.18)),
        ]
        for cfg, equity, signal in cases:
            with self.subTest(cfg=cfg, equity=equity, signal=signal):
                self.assertEqual(RiskManager(cfg).size_position(equity=equity, signal=signal, symbol_filter=filt), 0.0)

    def test_size_position_returns_zero_when_min_notional_not_met(self):
        cfg = BotConfig.default()
        risk = RiskManager(cfg)
        filt = SymbolFilter("DOGEUSDT", min_qty=1, step_size=1, min_notional=1000)
        signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 0.2, 0.18)
        self.assertEqual(risk.size_position(equity=100, signal=signal, symbol_filter=filt), 0.0)

    def test_size_position_step_rounding_does_not_exceed_risk_budget(self):
        cfg = BotConfig.default()
        risk = RiskManager(cfg)
        filt = SymbolFilter("DOGEUSDT", min_qty=1, step_size=1, min_notional=5)
        signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 10.0, 9.004)
        qty = risk.size_position(equity=10000, signal=signal, symbol_filter=filt)
        self.assertEqual(qty, 98.0)
        fallback_pct = cfg.fallback_spread_cost_pct + cfg.fallback_slippage_pct
        entry_fill = signal.entry_price * (1 + fallback_pct)
        stop_exit_fill = signal.stop_price * (1 - fallback_pct)
        fee_risk = qty * (
            entry_fill * cfg.taker_fee_pct + stop_exit_fill * cfg.taker_fee_pct
        )
        self.assertLessEqual(
            qty * abs(entry_fill - signal.stop_price) + fee_risk,
            10000 * cfg.a_grade_risk_pct,
        )

    def test_size_position_respects_max_leverage_after_rounding(self):
        cfg = replace(BotConfig.default(), max_leverage=0.1)
        risk = RiskManager(cfg)
        filt = SymbolFilter("DOGEUSDT", min_qty=1, step_size=1, min_notional=5)
        signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 10.0, 9.9)
        qty = risk.size_position(equity=1000, signal=signal, symbol_filter=filt)
        self.assertEqual(qty, 10.0)
        self.assertLessEqual(qty * signal.entry_price, 1000 * cfg.max_leverage)

    def test_size_position_respects_existing_notional_exposure(self):
        cfg = replace(BotConfig.default(), max_leverage=1.0)
        risk = RiskManager(cfg)
        filt = SymbolFilter("SOLUSDT", min_qty=1, step_size=1, min_notional=5)
        open_position = Position("DOGEUSDT", "LONG", 90.0, 10.0, 9.0, 1, "A", "DIRECT_BREAKOUT", 10.0, 10.0)
        signal = TradeSignal("SOLUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 10.0, 9.0)

        qty = risk.size_position(equity=1000, signal=signal, symbol_filter=filt, open_positions=[open_position])

        self.assertEqual(qty, 9.0)

    def test_size_position_uses_current_marks_for_existing_notional(self):
        cfg = replace(BotConfig.default(), max_leverage=1.0, a_grade_risk_pct=1.0)
        risk = RiskManager(cfg)
        filt = SymbolFilter("SOLUSDT", min_qty=1, step_size=1, min_notional=5)
        signal = TradeSignal("SOLUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 100.0, 99.0)
        open_position = Position("BTCUSDT", "LONG", 5.0, 100.0, 95.0, 1, "A", "DIRECT_BREAKOUT", 100.0, 100.0)

        qty = risk.size_position(
            equity=1000,
            signal=signal,
            symbol_filter=filt,
            open_positions=[open_position],
            mark_prices={"BTCUSDT": 180.0},
        )

        self.assertEqual(qty, 1.0)

    def test_size_position_respects_portfolio_stop_risk_cap(self):
        cfg = replace(BotConfig.default(), max_portfolio_risk_pct=0.02)
        risk = RiskManager(cfg)
        filt = SymbolFilter("SOLUSDT", min_qty=1, step_size=1, min_notional=5)
        open_position = Position("DOGEUSDT", "LONG", 15.0, 100.0, 99.0, 1, "A", "DIRECT_BREAKOUT", 100.0, 100.0)
        signal = TradeSignal("SOLUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 100.0, 99.0)

        qty = risk.size_position(equity=1000, signal=signal, symbol_filter=filt, open_positions=[open_position])

        self.assertEqual(qty, 4.0)

    def test_available_risk_budget_uses_fill_price_for_existing_positions(self):
        cfg = replace(
            BotConfig.default(),
            a_grade_risk_pct=0.008,
            max_portfolio_risk_pct=0.025,
        )
        risk = RiskManager(cfg)
        existing = Position(
            "OLDUSDT",
            "LONG",
            0.05,
            110.0,
            95.0,
            1,
            "A",
            "DIRECT_BREAKOUT",
            110.0,
            110.0,
            reference_entry_price=100.0,
        )
        signal = TradeSignal(
            "NEWUSDT",
            "LONG",
            ScoreBreakdown(85, "A"),
            "DIRECT_BREAKOUT",
            100.0,
            95.0,
        )

        budget = risk.available_risk_budget(40.0, signal, [existing])

        self.assertAlmostEqual(budget, 0.25)

    def test_paper_broker_can_close_partial_position(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        broker.open_position("DOGEUSDT", "LONG", quantity=10, price=100, stop_price=95, grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=1)

        trade = broker.close_position("DOGEUSDT", price=105, reason="TAKE_PROFIT", timestamp=2, quantity=4)

        self.assertEqual(trade.quantity, 4)
        self.assertIn("DOGEUSDT", broker.positions)
        self.assertEqual(broker.positions["DOGEUSDT"].quantity, 6)

    def test_partial_close_allocates_and_subtracts_entry_reference_basis(self):
        cost_model = CostModel(FeeRates(maker=0.0, taker=0.0))
        broker = PaperBroker(BotConfig.default(), cost_model=cost_model)
        entry_book = OrderBook("BUSUSDT", bids=[(101.0, 10.0)], asks=[(103.0, 10.0)])
        position = broker.open_position(
            "BUSUSDT", "LONG", 10.0, 100.0, 95.0, "A", "DIRECT_BREAKOUT", 1,
            order_book=entry_book,
        )

        partial = broker.close_position("BUSUSDT", 110.0, "TAKE_PROFIT", 2, quantity=4.0, order_type="LIMIT")

        self.assertAlmostEqual(partial.reference_basis_cost, 8.0)
        self.assertAlmostEqual(position.entry_reference_basis_cost, 12.0)
        self.assertAlmostEqual(partial.net_pnl, (110.0 - 103.0) * 4.0)

        final = broker.close_position("BUSUSDT", 110.0, "MANUAL", 3, order_type="LIMIT")

        self.assertAlmostEqual(final.reference_basis_cost, 12.0)
        self.assertAlmostEqual(partial.reference_basis_cost + final.reference_basis_cost, 20.0)
        self.assertAlmostEqual(partial.net_pnl + final.net_pnl, (110.0 - 103.0) * 10.0)


if __name__ == "__main__":
    unittest.main()
