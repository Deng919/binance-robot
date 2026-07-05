import unittest
from dataclasses import replace
from unittest.mock import patch

from bot.config import BotConfig
from bot.crowding import crowding_penalty
from bot.entry_modes import (
    break_retest_long,
    break_retest_short,
    direct_breakout_long,
    direct_breakout_short,
    range_reversion_long,
    range_reversion_short,
)
from bot.models import Candidate, Candle
from bot.narrative_basket import mark_basket_leaders
from bot.scoring import score_candidate


class ScoringStackTests(unittest.TestCase):
    def test_direct_breakout_requires_close_above_prior_high(self):
        candles = [Candle(i, 10, 11, 9, 10, 100) for i in range(20)]
        candles.append(Candle(21, 10, 13, 10, 12, 400))
        self.assertTrue(direct_breakout_long(candles, lookback=20))

        failed = candles[:-1] + [Candle(21, 10, 13, 10, 10.5, 400)]
        self.assertFalse(direct_breakout_long(failed, lookback=20))

    def test_direct_breakout_requires_configured_buffer(self):
        candles = [Candle(i, 100, 100, 99, 99.5, 100) for i in range(20)]

        small_break = candles + [Candle(21, 100, 101, 99, 100.05, 400)]
        clean_break = candles + [Candle(22, 100, 101, 99, 100.2, 400)]

        self.assertFalse(direct_breakout_long(small_break, lookback=20, buffer_pct=0.001))
        self.assertTrue(direct_breakout_long(clean_break, lookback=20, buffer_pct=0.001))

        small_short_break = candles + [Candle(23, 100, 101, 98, 98.95, 400)]
        clean_short_break = candles + [Candle(24, 100, 101, 98, 98.8, 400)]

        self.assertFalse(direct_breakout_short(small_short_break, lookback=20, buffer_pct=0.001))
        self.assertTrue(direct_breakout_short(clean_short_break, lookback=20, buffer_pct=0.001))

    def test_direct_breakout_long_requires_strong_candle_quality_when_configured(self):
        base = [Candle(i, 100, 100, 99, 99.5, 100) for i in range(20)]
        kwargs = {
            "lookback": 20,
            "min_close_position": 0.65,
            "max_wick_pct": 0.35,
            "min_volume_ratio": 1.5,
        }

        clean = base + [Candle(21, 100, 102, 99, 101.5, 200)]
        long_upper_wick = base + [Candle(21, 100, 104, 99, 100.8, 200)]
        bearish_body = base + [Candle(21, 102, 103, 99, 101.0, 200)]
        weak_volume = base + [Candle(21, 100, 102, 99, 101.5, 120)]

        self.assertTrue(direct_breakout_long(clean, **kwargs))
        self.assertFalse(direct_breakout_long(long_upper_wick, **kwargs))
        self.assertFalse(direct_breakout_long(bearish_body, **kwargs))
        self.assertFalse(direct_breakout_long(weak_volume, **kwargs))

    def test_direct_breakout_short_requires_strong_candle_quality_when_configured(self):
        base = [Candle(i, 101, 102, 100, 101, 100) for i in range(20)]
        kwargs = {
            "lookback": 20,
            "min_close_position": 0.65,
            "max_wick_pct": 0.35,
            "min_volume_ratio": 1.5,
        }

        clean = base + [Candle(21, 101, 102, 98, 98.5, 200)]
        long_lower_wick = base + [Candle(21, 101, 102, 96, 99.0, 200)]
        bullish_body = base + [Candle(21, 98, 102, 97, 99.0, 200)]
        weak_volume = base + [Candle(21, 101, 102, 98, 98.5, 120)]

        self.assertTrue(direct_breakout_short(clean, **kwargs))
        self.assertFalse(direct_breakout_short(long_lower_wick, **kwargs))
        self.assertFalse(direct_breakout_short(bullish_body, **kwargs))
        self.assertFalse(direct_breakout_short(weak_volume, **kwargs))

    def test_entry_modes_return_false_for_non_positive_lookback(self):
        candles = [
            Candle(1, 10, 11, 9, 10, 100),
            Candle(2, 10, 12, 10, 12.5, 100),
            Candle(3, 12, 13, 11, 11.5, 100),
            Candle(4, 11, 12, 10, 12.2, 100),
        ]

        self.assertFalse(direct_breakout_long(candles, lookback=0))
        self.assertFalse(direct_breakout_short(candles, lookback=0))
        self.assertFalse(break_retest_long(candles, lookback=0))
        self.assertFalse(break_retest_short(candles, lookback=0))

    def test_break_retest_long_requires_break_retest_and_reclaim(self):
        candles = [
            Candle(1, 10, 11, 9, 10, 100),
            Candle(2, 10, 12, 9, 10, 100),
            Candle(3, 10, 13, 12, 12.5, 100),
            Candle(4, 12.5, 13, 12, 12.3, 100),
            Candle(5, 12.2, 13, 12.1, 12.8, 100),
        ]

        self.assertTrue(break_retest_long(candles, lookback=2))

    def test_range_reversion_long_requires_support_reclaim(self):
        base = [Candle(i, 100, 105, 95, 100, 100) for i in range(20)]
        reclaim = base + [Candle(21, 96, 99, 95.2, 98, 180)]
        failed_chase = base + [Candle(22, 101, 104, 100, 103, 180)]
        failed_bearish = base + [Candle(23, 98, 99, 95.2, 96, 180)]

        self.assertTrue(range_reversion_long(reclaim, lookback=20, edge_pct=0.25, min_volume_ratio=1.2))
        self.assertFalse(range_reversion_long(failed_chase, lookback=20, edge_pct=0.25, min_volume_ratio=1.2))
        self.assertFalse(range_reversion_long(failed_bearish, lookback=20, edge_pct=0.25, min_volume_ratio=1.2))

    def test_range_reversion_long_requires_confirmed_support_touches(self):
        base = [Candle(i, 100, 101, 99, 100, 100) for i in range(18)]
        single_support_touch = base + [
            Candle(18, 100, 105, 95, 100, 100),
            Candle(19, 100, 101, 99, 100, 100),
        ]
        second_support_touch = base + [
            Candle(18, 100, 105, 95, 100, 100),
            Candle(19, 100, 101, 95.5, 100, 100),
        ]
        reclaim = Candle(21, 96, 99, 95.2, 98, 180)

        self.assertFalse(
            range_reversion_long(
                single_support_touch + [reclaim],
                lookback=20,
                edge_pct=0.25,
                min_volume_ratio=1.2,
                min_boundary_touches=2,
            )
        )
        self.assertTrue(
            range_reversion_long(
                second_support_touch + [reclaim],
                lookback=20,
                edge_pct=0.25,
                min_volume_ratio=1.2,
                min_boundary_touches=2,
            )
        )

    def test_range_reversion_rejects_too_narrow_ranges(self):
        base = [Candle(i, 100.0, 100.2, 99.8, 100.0, 100.0) for i in range(20)]
        reclaim = Candle(21, 99.9, 100.0, 99.8, 99.95, 180.0)

        self.assertFalse(
            range_reversion_long(
                base + [reclaim],
                lookback=20,
                edge_pct=0.25,
                min_volume_ratio=1.2,
                min_width_pct=0.01,
            )
        )

    def test_range_reversion_short_requires_resistance_rejection(self):
        base = [Candle(i, 100, 105, 95, 100, 100) for i in range(20)]
        rejection = base + [Candle(21, 104, 104.8, 101, 102, 180)]
        failed_chase = base + [Candle(22, 99, 100, 96, 97, 180)]
        failed_bullish = base + [Candle(23, 102, 104.8, 101, 104, 180)]

        self.assertTrue(range_reversion_short(rejection, lookback=20, edge_pct=0.25, min_volume_ratio=1.2))
        self.assertFalse(range_reversion_short(failed_chase, lookback=20, edge_pct=0.25, min_volume_ratio=1.2))
        self.assertFalse(range_reversion_short(failed_bullish, lookback=20, edge_pct=0.25, min_volume_ratio=1.2))

    def test_range_reversion_short_requires_confirmed_resistance_touches(self):
        base = [Candle(i, 100, 101, 99, 100, 100) for i in range(18)]
        single_resistance_touch = base + [
            Candle(18, 100, 105, 95, 100, 100),
            Candle(19, 100, 101, 99, 100, 100),
        ]
        second_resistance_touch = base + [
            Candle(18, 100, 105, 95, 100, 100),
            Candle(19, 100, 104.5, 99, 100, 100),
        ]
        rejection = Candle(21, 104, 104.8, 101, 102, 180)

        self.assertFalse(
            range_reversion_short(
                single_resistance_touch + [rejection],
                lookback=20,
                edge_pct=0.25,
                min_volume_ratio=1.2,
                min_boundary_touches=2,
            )
        )
        self.assertTrue(
            range_reversion_short(
                second_resistance_touch + [rejection],
                lookback=20,
                edge_pct=0.25,
                min_volume_ratio=1.2,
                min_boundary_touches=2,
            )
        )

    def test_basket_leaders_marks_only_strongest_names(self):
        candidates = [
            Candidate("AUSDT", 1, 50_000_000, 0.03, 0.10, 3.0, 0.1),
            Candidate("BUSDT", 1, 40_000_000, 0.02, 0.08, 2.0, 0.1),
            Candidate("CUSDT", 1, 30_000_000, 0.01, 0.03, 2.0, 0.1),
            Candidate("DUSDT", 1, 30_000_000, 0.01, 0.02, 2.0, 0.1),
        ]
        marked = mark_basket_leaders(candidates)
        self.assertTrue(marked[0].is_basket_leader)
        self.assertTrue(marked[1].is_basket_leader)
        self.assertFalse(marked[2].is_basket_leader)

    def test_basket_leaders_returns_new_list_when_basket_is_too_small(self):
        candidates = [
            Candidate("AUSDT", 1, 50_000_000, 0.03, 0.10, 3.0, 0.1),
            Candidate("BUSDT", 1, 40_000_000, 0.02, 0.08, 2.0, 0.1),
        ]

        marked = mark_basket_leaders(candidates)

        self.assertEqual(candidates, marked)
        self.assertIsNot(candidates, marked)

    def test_basket_name_applies_only_to_selected_basket_members(self):
        candidates = [
            Candidate("AUSDT", 1, 50_000_000, 0.03, 0.10, 3.0, 0.1),
            Candidate("BUSDT", 1, 40_000_000, 0.02, 0.08, 2.0, 0.1),
            Candidate("CUSDT", 1, 30_000_000, 0.01, 0.03, 2.0, 0.1),
            Candidate("DUSDT", 1, 30_000_000, 0.01, 0.02, 2.0, 0.1),
            Candidate("EUSDT", 1, 30_000_000, 0.01, 0.04, 1.0, 0.1),
        ]
        marked = mark_basket_leaders(candidates)

        self.assertEqual("SYNC_UP", marked[0].basket_name)
        self.assertIsNone(marked[4].basket_name)
        self.assertFalse(marked[4].is_basket_leader)

    def test_crowding_penalty_detects_extreme_long_bias(self):
        cfg = BotConfig.default()
        candidate = Candidate("DOGEUSDT", 1, 50_000_000, 0.03, 0.10, 3.0, 0.1, funding_rate=0.002, long_short_ratio=3.0)
        penalty = crowding_penalty(cfg, candidate, direction="LONG")
        self.assertLess(penalty, 0)

    def test_crowding_penalty_detects_extreme_short_bias(self):
        cfg = BotConfig.default()
        candidate = Candidate(
            "DOGEUSDT",
            1,
            50_000_000,
            -0.03,
            -0.10,
            3.0,
            0.1,
            funding_rate=-0.002,
            long_short_ratio=0.2,
            taker_buy_sell_ratio=1.2,
        )
        penalty = crowding_penalty(cfg, candidate, direction="SHORT")
        self.assertLess(penalty, 0)

    def test_crowding_penalty_skips_invalid_long_short_threshold(self):
        cfg = replace(BotConfig.default(), extreme_long_short_ratio=0)
        candidate = Candidate("DOGEUSDT", 1, 50_000_000, -0.03, -0.10, 3.0, 0.1, long_short_ratio=0.0)

        penalty = crowding_penalty(cfg, candidate, direction="SHORT")

        self.assertEqual(0.0, penalty)

    def test_score_candidate_produces_a_grade_for_clean_leader(self):
        cfg = BotConfig.default()
        candidate = Candidate(
            "DOGEUSDT",
            0.2,
            80_000_000,
            0.04,
            0.12,
            4.0,
            0.1,
            oi_change=0.03,
            taker_buy_sell_ratio=1.8,
            funding_rate=0.0001,
            long_short_ratio=1.2,
            is_basket_leader=True,
        )
        score = score_candidate(cfg, candidate, direction="LONG", market_regime="STRONG")
        self.assertEqual(score.grade, "A")
        self.assertGreaterEqual(score.total, 80)
        self.assertIn("price_momentum", score.factors)

    def test_score_candidate_short_non_positive_taker_ratio_gets_no_taker_flow(self):
        cfg = BotConfig.default()
        zero_ratio = Candidate("DOGEUSDT", 1, 50_000_000, -0.03, -0.06, 2.0, 0.1, taker_buy_sell_ratio=0.0)
        negative_ratio = Candidate("SOLUSDT", 1, 50_000_000, -0.03, -0.06, 2.0, 0.1, taker_buy_sell_ratio=-1.0)

        zero_score = score_candidate(cfg, zero_ratio, direction="SHORT", market_regime="WEAK")
        negative_score = score_candidate(cfg, negative_ratio, direction="SHORT", market_regime="WEAK")

        self.assertEqual(0.0, zero_score.factors["taker_flow"])
        self.assertEqual(0.0, negative_score.factors["taker_flow"])

    def test_score_candidate_adds_thin_fast_move_penalty(self):
        cfg = BotConfig.default()
        candidate = Candidate("DOGEUSDT", 1, 50_000_000, 0.09, 0.02, 1.5, 0.1)

        score = score_candidate(cfg, candidate, direction="LONG", market_regime="RANGE")

        self.assertEqual(-6.0, score.penalties["thin_fast_move"])

    def test_score_candidate_clamps_total_to_100(self):
        cfg = BotConfig.default()
        candidate = Candidate(
            "DOGEUSDT",
            1,
            100_000_000,
            0.20,
            0.50,
            10.0,
            0.1,
            oi_change=0.10,
            taker_buy_sell_ratio=3.0,
            is_basket_leader=True,
        )

        with patch("bot.scoring._market_regime_points", return_value=50.0):
            score = score_candidate(cfg, candidate, direction="LONG", market_regime="STRONG")

        self.assertEqual(100, score.total)

    def test_score_candidate_clamps_total_to_0(self):
        cfg = BotConfig.default()
        candidate = Candidate(
            "DOGEUSDT",
            1,
            50_000_000,
            -0.09,
            -0.20,
            1.0,
            0.1,
            funding_rate=0.002,
            long_short_ratio=3.0,
            taker_buy_sell_ratio=0.5,
        )

        score = score_candidate(cfg, candidate, direction="LONG", market_regime="DOWNSIDE_RISK")

        self.assertEqual(0, score.total)

    def test_score_candidate_applies_negative_market_regime_path(self):
        cfg = BotConfig.default()
        candidate = Candidate("DOGEUSDT", 1, 50_000_000, 0.01, 0.02, 2.0, 0.1)

        score = score_candidate(cfg, candidate, direction="LONG", market_regime="DOWNSIDE_RISK")

        self.assertEqual(-10.0, score.factors["market_regime"])

    def test_score_candidate_respects_disabled_optional_factor_toggles(self):
        cfg = replace(
            BotConfig.default(),
            enable_open_interest_factor=False,
            enable_taker_flow_factor=False,
            enable_market_regime_filter=False,
            enable_narrative_basket_factor=False,
            enable_crowding_filter=False,
        )
        candidate = Candidate(
            "DOGEUSDT",
            1,
            100_000_000,
            0.03,
            0.10,
            4.0,
            0.1,
            oi_change=0.20,
            taker_buy_sell_ratio=2.5,
            funding_rate=0.01,
            long_short_ratio=10.0,
            is_basket_leader=True,
        )

        score = score_candidate(cfg, candidate, direction="LONG", market_regime="STRONG")

        self.assertEqual(0.0, score.factors["open_interest"])
        self.assertEqual(0.0, score.factors["taker_flow"])
        self.assertEqual(0.0, score.factors["market_regime"])
        self.assertEqual(0.0, score.factors["basket_leader"])
        self.assertNotIn("crowding", score.penalties)


if __name__ == "__main__":
    unittest.main()
