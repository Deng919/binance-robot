import unittest

from bot.cost_model import CostModel, FeeRates, FillCost, OrderBook


class CostModelTests(unittest.TestCase):
    def test_fill_cost_preserves_legacy_positional_default_field_order(self):
        fill = FillCost(
            "BTCUSDT",
            "BUY",
            "MARKET",
            "TAKER",
            1.0,
            100.0,
            101.0,
            101.0,
            0.0005,
            0.0505,
            1.25,
            2.5,
            False,
        )

        self.assertEqual(fill.spread_cost, 1.25)
        self.assertEqual(fill.slippage_cost, 2.5)
        self.assertFalse(fill.depth_sufficient)
        self.assertEqual(fill.reference_basis_cost, 0.0)

    def test_market_buy_consumes_order_book_and_splits_spread_and_slippage(self):
        model = CostModel(FeeRates(maker=0.0002, taker=0.0005))
        book = OrderBook(
            symbol="BTCUSDT",
            bids=[(99.0, 5.0)],
            asks=[(101.0, 3.0), (102.0, 2.0)],
        )

        fill = model.estimate_fill(
            symbol="BTCUSDT",
            side="BUY",
            quantity=4.0,
            reference_price=100.0,
            order_type="MARKET",
            order_book=book,
        )

        self.assertAlmostEqual(fill.price, 101.25)
        self.assertAlmostEqual(fill.notional, 405.0)
        self.assertAlmostEqual(fill.spread_cost, 4.0)
        self.assertAlmostEqual(fill.slippage_cost, 1.0)
        self.assertEqual(fill.reference_basis_cost, 0.0)
        self.assertAlmostEqual(fill.fee, 0.2025)
        self.assertEqual(fill.liquidity, "TAKER")
        self.assertTrue(fill.depth_sufficient)

    def test_market_fill_marks_insufficient_depth(self):
        model = CostModel(FeeRates(maker=0.0002, taker=0.0005))
        book = OrderBook(
            symbol="BTCUSDT",
            bids=[(99.0, 1.0)],
            asks=[(101.0, 1.0)],
        )

        fill = model.estimate_fill(
            symbol="BTCUSDT",
            side="BUY",
            quantity=3.0,
            reference_price=100.0,
            order_type="MARKET",
            order_book=book,
        )

        self.assertFalse(fill.depth_sufficient)

    def test_market_sell_uses_configured_fallback_when_order_book_is_missing(self):
        model = CostModel(
            FeeRates(maker=0.0002, taker=0.001),
            fallback_spread_cost_pct=0.001,
            fallback_slippage_pct=0.002,
        )

        fill = model.estimate_fill(
            symbol="ETHUSDT",
            side="SELL",
            quantity=2.0,
            reference_price=100.0,
            order_type="MARKET",
            order_book=None,
        )

        self.assertAlmostEqual(fill.price, 99.7)
        self.assertAlmostEqual(fill.spread_cost, 0.2)
        self.assertAlmostEqual(fill.slippage_cost, 0.4)
        self.assertEqual(fill.reference_basis_cost, 0.0)
        self.assertAlmostEqual(fill.fee, 99.7 * 2.0 * 0.001)
        self.assertEqual(fill.liquidity, "TAKER")

    def test_limit_fill_uses_maker_fee_without_execution_drag(self):
        model = CostModel(FeeRates(maker=0.0002, taker=0.0005))

        fill = model.estimate_fill(
            symbol="DOGEUSDT",
            side="BUY",
            quantity=1000.0,
            reference_price=0.2,
            order_type="LIMIT",
        )

        self.assertEqual(fill.price, 0.2)
        self.assertEqual(fill.spread_cost, 0.0)
        self.assertEqual(fill.slippage_cost, 0.0)
        self.assertEqual(fill.reference_basis_cost, 0.0)
        self.assertAlmostEqual(fill.fee, 0.2 * 1000.0 * 0.0002)
        self.assertEqual(fill.liquidity, "MAKER")

    def test_book_fill_reference_basis_is_directional_and_can_be_favorable(self):
        model = CostModel(FeeRates(maker=0.0, taker=0.0))
        book = OrderBook(
            symbol="BUSUSDT",
            bids=[(99.0, 10.0)],
            asks=[(101.0, 10.0)],
        )

        adverse_buy = model.estimate_fill("BUSUSDT", "BUY", 2.0, 99.0, order_book=book)
        adverse_sell = model.estimate_fill("BUSUSDT", "SELL", 2.0, 101.0, order_book=book)
        favorable_buy = model.estimate_fill("BUSUSDT", "BUY", 2.0, 101.0, order_book=book)

        self.assertAlmostEqual(adverse_buy.reference_basis_cost, 2.0)
        self.assertAlmostEqual(adverse_sell.reference_basis_cost, 2.0)
        self.assertAlmostEqual(favorable_buy.reference_basis_cost, -2.0)
        self.assertAlmostEqual(favorable_buy.execution_cost, 0.0)

    def test_fee_rate_provider_is_used_once_per_symbol_and_cached(self):
        calls = []

        def provider(symbol):
            calls.append(symbol)
            return FeeRates(maker=0.0001, taker=0.0003, source="live")

        model = CostModel(FeeRates(maker=0.0002, taker=0.0005), fee_rates_provider=provider)

        first = model.estimate_fill("BTCUSDT", "BUY", 1.0, 100.0, order_type="LIMIT")
        second = model.estimate_fill("BTCUSDT", "BUY", 1.0, 100.0, order_type="LIMIT")

        self.assertEqual(calls, ["BTCUSDT"])
        self.assertEqual(first.fee_rate, 0.0001)
        self.assertEqual(second.fee_rate, 0.0001)

    def test_funding_cost_charges_longs_and_rebates_shorts_when_rate_is_positive(self):
        model = CostModel(FeeRates(maker=0.0002, taker=0.0005), funding_interval_hours=8)

        long_cost = model.estimate_funding_cost(
            direction="LONG",
            quantity=2.0,
            mark_price=100.0,
            funding_rate=0.0001,
            opened_at=0,
            closed_at=16 * 60 * 60 * 1000,
        )
        short_cost = model.estimate_funding_cost(
            direction="SHORT",
            quantity=2.0,
            mark_price=100.0,
            funding_rate=0.0001,
            opened_at=0,
            closed_at=16 * 60 * 60 * 1000,
        )

        self.assertAlmostEqual(long_cost, 0.04)
        self.assertAlmostEqual(short_cost, -0.04)


if __name__ == "__main__":
    unittest.main()
