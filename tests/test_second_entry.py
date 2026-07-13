import unittest

from bot.models import Candle
from bot.second_entry import (
    is_barbwire,
    second_entry_structure_stop,
    second_entry_trend_long,
    second_entry_trend_short,
)


def _long_h2_candles() -> list[Candle]:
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
    return candles


def _mirror_prices(candles: list[Candle], center: float = 300.0) -> list[Candle]:
    return [
        Candle(
            candle.open_time,
            center - candle.open,
            center - candle.low,
            center - candle.high,
            center - candle.close,
            candle.volume,
        )
        for candle in candles
    ]


class SecondEntryTrendTests(unittest.TestCase):
    def test_long_accepts_two_pullback_legs_and_strong_confirmation(self):
        self.assertTrue(second_entry_trend_long(_long_h2_candles()))

    def test_short_accepts_two_pullback_legs_and_strong_confirmation(self):
        self.assertTrue(second_entry_trend_short(_mirror_prices(_long_h2_candles())))

    def test_long_rejects_weak_confirmation_body(self):
        candles = _long_h2_candles()
        candles[-1] = Candle(27, 102.6, 103.2, 102.5, 102.7, 150.0)

        self.assertFalse(second_entry_trend_long(candles))

    def test_barbwire_requires_overlap_and_small_bodies(self):
        candles = [
            Candle(1, 100.0, 101.0, 99.5, 100.1, 100.0),
            Candle(2, 100.1, 101.1, 99.6, 100.0, 100.0),
            Candle(3, 100.0, 101.0, 99.5, 100.15, 100.0),
            Candle(4, 100.15, 101.05, 99.55, 100.05, 100.0),
            Candle(5, 100.05, 101.0, 99.5, 100.1, 100.0),
        ]

        self.assertTrue(is_barbwire(candles, overlap_pct=0.6))

    def test_long_rejects_h2_inside_barbwire(self):
        candles = _long_h2_candles()
        candles[-6:-1] = [
            Candle(22, 102.3, 102.8, 101.8, 102.1, 110.0),
            Candle(23, 102.1, 102.9, 101.9, 102.3, 110.0),
            Candle(24, 102.3, 103.0, 102.0, 102.5, 110.0),
            Candle(25, 102.5, 103.0, 102.0, 102.3, 110.0),
            Candle(26, 102.3, 102.9, 101.9, 102.1, 110.0),
        ]

        self.assertFalse(second_entry_trend_long(candles))

    def test_long_rejects_second_pullback_wider_than_atr_limit(self):
        self.assertFalse(second_entry_trend_long(_long_h2_candles(), max_pullback_atr=0.5))

    def test_long_rejects_entry_too_far_from_second_pullback_low(self):
        candles = _long_h2_candles()
        candles[-3] = Candle(25, 102.2, 102.25, 101.8, 102.0, 110.0)
        candles[-2] = Candle(26, 101.9, 101.95, 101.6, 101.8, 110.0)

        self.assertFalse(second_entry_trend_long(candles))

    def test_doji_does_not_split_one_pullback_into_two_legs(self):
        candles = _long_h2_candles()
        candles[-5] = Candle(23, 102.3, 102.8, 102.0, 102.3, 110.0)
        candles[-4] = Candle(24, 102.4, 103.0, 102.1, 102.4, 110.0)

        self.assertFalse(second_entry_trend_long(candles))

    def test_structure_stop_uses_local_pullback_extreme(self):
        long_candles = _long_h2_candles()
        short_candles = _mirror_prices(long_candles)

        self.assertEqual(second_entry_structure_stop(long_candles, "LONG"), min(candle.low for candle in long_candles[-4:]))
        self.assertEqual(second_entry_structure_stop(short_candles, "SHORT"), max(candle.high for candle in short_candles[-4:]))

    def test_long_rejects_structure_stop_beyond_atr_limit(self):
        self.assertFalse(second_entry_trend_long(_long_h2_candles(), max_stop_atr=0.5))

    def test_long_rejects_only_one_pullback_leg(self):
        candles = _long_h2_candles()
        candles[-6] = Candle(22, 101.4, 102.1, 101.2, 102.0, 110.0)

        self.assertFalse(second_entry_trend_long(candles))

    def test_long_rejects_ema_direction_mismatch(self):
        candles = _long_h2_candles()
        for index in range(20):
            open_price = 120.0 - index * 0.5
            close_price = open_price - 0.35
            candles[index] = Candle(index, open_price, open_price + 0.2, close_price - 0.2, close_price, 100.0)

        self.assertFalse(second_entry_trend_long(candles))

    def test_long_rejects_confirmation_close_below_position_threshold(self):
        candles = _long_h2_candles()
        candles[-1] = Candle(27, 100.2, 105.0, 100.0, 103.0, 150.0)

        self.assertFalse(second_entry_trend_long(candles, max_stop_atr=10.0))

    def test_short_rejects_entry_too_far_from_second_pullback_high(self):
        candles = _long_h2_candles()
        candles[-3] = Candle(25, 102.2, 102.25, 101.8, 102.0, 110.0)
        candles[-2] = Candle(26, 101.9, 101.95, 101.6, 101.8, 110.0)

        self.assertFalse(second_entry_trend_short(_mirror_prices(candles)))


if __name__ == "__main__":
    unittest.main()
