import unittest

from bot.indicators import (
    atr,
    candle_direction_consistency,
    lower_wick_ratio,
    median_volume,
    percent_change,
    upper_wick_ratio,
)
from bot.models import Candle, SymbolFilter


class ModelsIndicatorsTests(unittest.TestCase):
    def test_symbol_filter_rounds_quantity_down_to_step(self):
        filt = SymbolFilter(symbol="DOGEUSDT", min_qty=1.0, step_size=1.0, min_notional=5.0)
        self.assertEqual(filt.round_quantity(123.9), 123.0)
        self.assertTrue(filt.valid_notional(quantity=10.0, price=1.0))
        self.assertFalse(filt.valid_notional(quantity=2.0, price=1.0))

    def test_symbol_filter_rounds_decimal_quantity_down_to_step(self):
        filt = SymbolFilter(symbol="ETHUSDT", min_qty=0.001, step_size=0.001, min_notional=5.0)
        self.assertEqual(filt.round_quantity(1.2349), 1.234)

    def test_percent_change_handles_zero_start(self):
        self.assertEqual(percent_change(0.0, 10.0), 0.0)
        self.assertAlmostEqual(percent_change(100.0, 112.5), 0.125)

    def test_atr_uses_true_range_average(self):
        candles = [
            Candle(0, 10, 12, 9, 11, 100),
            Candle(1, 11, 13, 10, 12, 120),
            Candle(2, 12, 15, 11, 14, 160),
        ]
        self.assertAlmostEqual(atr(candles, lookback=3), 10 / 3)

    def test_atr_handles_non_positive_lookback(self):
        candles = [
            Candle(0, 10, 12, 9, 11, 100),
            Candle(1, 11, 13, 10, 12, 120),
        ]
        self.assertEqual(atr(candles, lookback=0), 0.0)
        self.assertEqual(atr(candles, lookback=-1), 0.0)

    def test_atr_window_uses_previous_close_before_selected_candles(self):
        candles = [
            Candle(0, 90, 101, 89, 100, 100),
            Candle(1, 111, 112, 111, 111, 120),
            Candle(2, 111, 113, 110, 112, 160),
        ]
        self.assertAlmostEqual(atr(candles, lookback=2), 7.5)

    def test_volume_and_direction_helpers(self):
        candles = [
            Candle(0, 1, 2, 1, 2, 10),
            Candle(1, 2, 3, 2, 3, 20),
            Candle(2, 3, 4, 2, 2, 30),
        ]
        self.assertEqual(median_volume(candles), 20)
        self.assertAlmostEqual(candle_direction_consistency(candles), 1 / 3)

    def test_empty_candle_helpers_return_zero(self):
        self.assertEqual(median_volume([]), 0.0)
        self.assertEqual(atr([], lookback=3), 0.0)
        self.assertEqual(candle_direction_consistency([]), 0.0)

    def test_wick_ratios(self):
        candle = Candle(0, 10, 15, 8, 12, 100)
        self.assertAlmostEqual(upper_wick_ratio(candle), 3 / 7)
        self.assertAlmostEqual(lower_wick_ratio(candle), 2 / 7)

    def test_wick_ratios_return_zero_for_empty_range(self):
        candle = Candle(0, 10, 10, 10, 10, 100)
        self.assertEqual(upper_wick_ratio(candle), 0.0)
        self.assertEqual(lower_wick_ratio(candle), 0.0)


if __name__ == "__main__":
    unittest.main()
