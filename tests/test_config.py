import tempfile
import unittest
from pathlib import Path

from bot.config import BotConfig, load_config


class ConfigTests(unittest.TestCase):
    def test_load_config_rejects_explicit_missing_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.yaml"

            with self.assertRaises(FileNotFoundError):
                load_config(missing)

    def test_default_config_matches_aggressive_paper_profile(self):
        cfg = BotConfig.default()
        self.assertEqual(cfg.mode, "paper")
        self.assertEqual(cfg.initial_equity_usdt, 10000.0)
        self.assertEqual(cfg.symbols_exclude, [])
        self.assertEqual(cfg.pinned_symbols, ["BTCUSDT", "ETHUSDT", "BNBUSDT"])
        self.assertEqual(cfg.max_concurrent_positions, 3)
        self.assertEqual(cfg.max_daily_entries, 0)
        self.assertEqual(cfg.max_same_direction_positions, 0)
        self.assertEqual(cfg.max_portfolio_risk_pct, 0.0)
        self.assertEqual(cfg.a_grade_risk_pct, 0.01)
        self.assertEqual(cfg.b_grade_risk_pct, 0.006)
        self.assertEqual(cfg.daily_max_loss_pct, 0.08)
        self.assertEqual(cfg.max_leverage, 3.0)
        self.assertTrue(cfg.enable_market_regime_filter)
        self.assertTrue(cfg.enable_narrative_basket_factor)
        self.assertTrue(cfg.enable_crowding_filter)
        self.assertFalse(hasattr(cfg, "enable_liquidation_stream_filter"))
        self.assertFalse(hasattr(cfg, "entry_mode_prior_high_low"))
        self.assertEqual(cfg.market_data_interval, "5m")
        self.assertEqual(cfg.market_data_limit, 70)
        self.assertEqual(cfg.market_data_prefetch_limit, 80)
        self.assertEqual(cfg.live_kline_workers, 8)
        self.assertEqual(cfg.medium_term_interval, "4h")
        self.assertEqual(cfg.medium_term_kline_limit, 90)
        self.assertEqual(cfg.medium_term_candidate_limit, 20)
        self.assertEqual(cfg.direct_breakout_trend_filter_mode, "off")
        self.assertEqual(cfg.direct_breakout_trend_min_strength, 60)
        self.assertEqual(cfg.medium_term_cache_seconds, 900)
        self.assertEqual(cfg.medium_term_max_stale_seconds, 18000)
        self.assertFalse(cfg.enable_medium_term_entry)
        self.assertEqual(cfg.medium_term_entry_pullback_lookback, 6)
        self.assertEqual(cfg.medium_term_entry_max_pullback_sma_pct, 0.025)
        self.assertEqual(cfg.medium_term_entry_min_reclaim_sma_pct, 0.001)
        self.assertEqual(cfg.min_breakout_buffer_pct, 0.001)
        self.assertEqual(cfg.min_stop_cost_ratio, 4.0)
        self.assertEqual(cfg.min_direct_breakout_close_position, 0.65)
        self.assertEqual(cfg.max_direct_breakout_wick_pct, 0.35)
        self.assertEqual(cfg.min_direct_breakout_volume_ratio, 1.5)
        self.assertTrue(cfg.require_strong_regime_alignment)
        self.assertEqual(cfg.min_break_retest_grade, "A")
        self.assertEqual(cfg.max_symbol_stopouts_per_day, 1)
        self.assertEqual(cfg.max_order_book_spread_pct, 0.003)
        self.assertEqual(cfg.maker_fee_pct, 0.0002)
        self.assertEqual(cfg.taker_fee_pct, 0.0005)
        self.assertEqual(cfg.entry_order_type, "MARKET")
        self.assertEqual(cfg.exit_order_type, "MARKET")
        self.assertEqual(cfg.funding_interval_hours, 8)
        self.assertTrue(cfg.enable_live_costs)
        self.assertTrue(cfg.enable_range_reversion_entry)
        self.assertEqual(cfg.min_range_reversion_score, 65)
        self.assertEqual(cfg.range_reversion_score_bonus, 15.0)
        self.assertEqual(cfg.min_range_reversion_boundary_touches, 2)
        self.assertEqual(cfg.min_range_reversion_width_pct, 0.006)
        self.assertEqual(cfg.breakeven_activation_r, 0.0)
        self.assertEqual(cfg.partial_take_profit_r, 0.0)
        self.assertEqual(cfg.partial_take_profit_pct, 0.0)
        self.assertFalse(cfg.enable_second_entry_trend)
        self.assertEqual(cfg.second_entry_ema_period, 20)
        self.assertEqual(cfg.second_entry_trend_lookback, 8)
        self.assertEqual(cfg.second_entry_min_aligned_closes, 6)
        self.assertEqual(cfg.second_entry_pullback_window, 12)
        self.assertEqual(cfg.second_entry_max_pullback_atr, 1.5)
        self.assertEqual(cfg.second_entry_min_signal_body_pct, 0.5)
        self.assertEqual(cfg.second_entry_min_signal_close_position, 0.65)
        self.assertEqual(cfg.second_entry_barbwire_overlap_pct, 0.6)
        self.assertEqual(cfg.second_entry_max_stop_atr, 2.0)

    def test_load_config_overrides_defaults_with_yaml_subset(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(
                "\n".join(
                    [
                        "initial_equity_usdt: 2500",
                        "scan_interval_seconds: 30",
                        "symbols_exclude: [BTCUSDT, ETHUSDT, BNBUSDT]",
                        "pinned_symbols: [BTCUSDT, BNBUSDT]",
                        "max_leverage: 5",
                        "market_data_interval: 15m",
                        "market_data_limit: 96",
                        "market_data_prefetch_limit: 150",
                        "live_kline_workers: 4",
                        "medium_term_interval: 1d",
                        "medium_term_kline_limit: 120",
                        "medium_term_candidate_limit: 12",
                        "enable_medium_term_filter: true",
                        "medium_term_min_total_score: 72",
                        "medium_term_min_trend_score: 62",
                        "medium_term_min_risk_score: 58",
                        "enable_medium_term_entry: true",
                        "medium_term_entry_pullback_lookback: 8",
                        "medium_term_entry_max_pullback_sma_pct: 0.03",
                        "medium_term_entry_min_reclaim_sma_pct: 0.002",
                        "min_breakout_buffer_pct: 0.002",
                        "min_stop_cost_ratio: 5",
                        "min_direct_breakout_close_position: 0.7",
                        "max_direct_breakout_wick_pct: 0.25",
                        "min_direct_breakout_volume_ratio: 2",
                        "require_strong_regime_alignment: false",
                        "min_break_retest_grade: B",
                        "max_symbol_stopouts_per_day: 2",
                        "max_order_book_spread_pct: 0.0015",
                        "maker_fee_pct: 0.0001",
                        "fallback_spread_cost_pct: 0.0003",
                        "fallback_slippage_pct: 0.0007",
                        "entry_order_type: LIMIT",
                        "exit_order_type: MARKET",
                        "funding_interval_hours: 4",
                        "enable_live_costs: false",
                        "enable_range_reversion_entry: false",
                        "min_range_reversion_score: 60",
                        "range_reversion_score_bonus: 10",
                        "min_range_reversion_boundary_touches: 3",
                        "min_range_reversion_width_pct: 0.012",
                        "breakeven_activation_r: 1.1",
                        "partial_take_profit_r: 1.8",
                        "partial_take_profit_pct: 0.4",
                    ]
                ),
                encoding="utf-8",
            )
            cfg = load_config(path)

        self.assertEqual(cfg.initial_equity_usdt, 2500.0)
        self.assertEqual(cfg.scan_interval_seconds, 30)
        self.assertEqual(cfg.symbols_exclude, ["BTCUSDT", "ETHUSDT", "BNBUSDT"])
        self.assertEqual(cfg.pinned_symbols, ["BTCUSDT", "BNBUSDT"])
        self.assertEqual(cfg.max_leverage, 5.0)
        self.assertEqual(cfg.market_data_interval, "15m")
        self.assertEqual(cfg.market_data_limit, 96)
        self.assertEqual(cfg.market_data_prefetch_limit, 150)
        self.assertEqual(cfg.live_kline_workers, 4)
        self.assertEqual(cfg.medium_term_interval, "1d")
        self.assertEqual(cfg.medium_term_kline_limit, 120)
        self.assertEqual(cfg.medium_term_candidate_limit, 12)
        self.assertTrue(cfg.enable_medium_term_filter)
        self.assertEqual(cfg.medium_term_min_total_score, 72)
        self.assertEqual(cfg.medium_term_min_trend_score, 62)
        self.assertEqual(cfg.medium_term_min_risk_score, 58)
        self.assertTrue(cfg.enable_medium_term_entry)
        self.assertEqual(cfg.medium_term_entry_pullback_lookback, 8)
        self.assertEqual(cfg.medium_term_entry_max_pullback_sma_pct, 0.03)
        self.assertEqual(cfg.medium_term_entry_min_reclaim_sma_pct, 0.002)
        self.assertEqual(cfg.min_breakout_buffer_pct, 0.002)
        self.assertEqual(cfg.min_stop_cost_ratio, 5.0)
        self.assertEqual(cfg.min_direct_breakout_close_position, 0.7)
        self.assertEqual(cfg.max_direct_breakout_wick_pct, 0.25)
        self.assertEqual(cfg.min_direct_breakout_volume_ratio, 2.0)
        self.assertFalse(cfg.require_strong_regime_alignment)
        self.assertEqual(cfg.min_break_retest_grade, "B")
        self.assertEqual(cfg.max_symbol_stopouts_per_day, 2)
        self.assertEqual(cfg.max_order_book_spread_pct, 0.0015)
        self.assertEqual(cfg.maker_fee_pct, 0.0001)
        self.assertEqual(cfg.fallback_spread_cost_pct, 0.0003)
        self.assertEqual(cfg.fallback_slippage_pct, 0.0007)
        self.assertEqual(cfg.entry_order_type, "LIMIT")
        self.assertEqual(cfg.exit_order_type, "MARKET")
        self.assertEqual(cfg.funding_interval_hours, 4)
        self.assertFalse(cfg.enable_live_costs)
        self.assertFalse(cfg.enable_range_reversion_entry)
        self.assertEqual(cfg.min_range_reversion_score, 60)
        self.assertEqual(cfg.range_reversion_score_bonus, 10.0)
        self.assertEqual(cfg.min_range_reversion_boundary_touches, 3)
        self.assertEqual(cfg.min_range_reversion_width_pct, 0.012)
        self.assertEqual(cfg.breakeven_activation_r, 1.1)
        self.assertEqual(cfg.partial_take_profit_r, 1.8)
        self.assertEqual(cfg.partial_take_profit_pct, 0.4)

    def test_20usdt_profiles_scan_broader_symbol_universe_with_cost_guards(self):
        conservative = load_config("config.paper-20usdt.yaml")
        aggressive = load_config("config.paper-20usdt-aggressive.yaml")

        self.assertEqual(conservative.candidate_limit, 30)
        self.assertEqual(conservative.market_data_prefetch_limit, 80)
        self.assertEqual(conservative.live_kline_workers, 6)
        self.assertEqual(conservative.min_24h_quote_volume_usdt, 15_000_000.0)
        self.assertEqual(conservative.breakeven_activation_r, 1.2)
        self.assertEqual(conservative.partial_take_profit_r, 2.0)
        self.assertEqual(conservative.partial_take_profit_pct, 0.5)
        self.assertEqual(conservative.min_stop_cost_ratio, 4.0)
        self.assertEqual(aggressive.candidate_limit, 60)
        self.assertEqual(aggressive.market_data_prefetch_limit, 120)
        self.assertEqual(aggressive.live_kline_workers, 8)
        self.assertEqual(aggressive.initial_equity_usdt, 40.0)
        self.assertEqual(aggressive.max_concurrent_positions, 3)
        self.assertEqual(aggressive.max_daily_entries, 3)
        self.assertEqual(aggressive.max_same_direction_positions, 2)
        self.assertEqual(aggressive.max_portfolio_risk_pct, 0.025)
        self.assertEqual(aggressive.min_24h_quote_volume_usdt, 35_000_000.0)
        self.assertEqual(aggressive.min_entry_score, 60)
        self.assertEqual(aggressive.atr_stop_multiplier, 1.4)
        self.assertEqual(aggressive.trailing_activation_r, 2.2)
        self.assertEqual(aggressive.breakeven_activation_r, 1.4)
        self.assertEqual(aggressive.partial_take_profit_r, 2.5)
        self.assertEqual(aggressive.partial_take_profit_pct, 0.5)
        self.assertEqual(aggressive.timeout_no_progress_minutes, 45)
        self.assertEqual(aggressive.timeout_max_minutes, 180)
        self.assertEqual(aggressive.min_breakout_buffer_pct, 0.001)
        self.assertEqual(aggressive.min_direct_breakout_close_position, 0.65)
        self.assertEqual(aggressive.max_direct_breakout_wick_pct, 0.4)
        self.assertEqual(aggressive.min_direct_breakout_volume_ratio, 1.5)
        self.assertFalse(aggressive.entry_mode_break_retest)
        self.assertFalse(aggressive.enable_range_reversion_entry)
        self.assertEqual(aggressive.min_break_retest_grade, "B")
        self.assertEqual(aggressive.min_stop_cost_ratio, 9.0)
        self.assertEqual(aggressive.max_order_book_spread_pct, 0.0008)
        self.assertEqual(aggressive.min_range_reversion_volume_ratio, 1.2)
        self.assertEqual(aggressive.min_range_reversion_score, 66)
        self.assertEqual(aggressive.range_reversion_score_bonus, 14.0)
        self.assertEqual(aggressive.min_range_reversion_boundary_touches, 1)
        self.assertEqual(aggressive.min_range_reversion_width_pct, 0.006)
        self.assertEqual(aggressive.cooldown_after_stop_minutes, 360)
        self.assertEqual(aggressive.max_symbol_stopouts_per_day, 1)
        self.assertEqual(aggressive.direct_breakout_trend_filter_mode, "hard")
        self.assertEqual(aggressive.direct_breakout_trend_min_strength, 60)

    def test_experiment_profiles_load_distinct_strategy_shapes(self):
        trend = load_config("config.experiment-trend-breakout.yaml")
        retest = load_config("config.experiment-break-retest.yaml")
        range_reversion = load_config("config.experiment-range-reversion.yaml")
        conservative = load_config("config.experiment-conservative-momentum.yaml")
        medium = load_config("config.paper-medium-term.yaml")
        second_entry = load_config("config.experiment-second-entry-trend.yaml")

        self.assertTrue(trend.entry_mode_direct_breakout)
        self.assertFalse(trend.entry_mode_break_retest)
        self.assertFalse(trend.enable_range_reversion_entry)
        self.assertEqual(trend.direct_breakout_trend_filter_mode, "off")
        self.assertFalse(retest.entry_mode_direct_breakout)
        self.assertTrue(retest.entry_mode_break_retest)
        self.assertFalse(retest.enable_range_reversion_entry)
        self.assertFalse(range_reversion.entry_mode_direct_breakout)
        self.assertFalse(range_reversion.entry_mode_break_retest)
        self.assertTrue(range_reversion.enable_range_reversion_entry)
        self.assertGreaterEqual(conservative.min_entry_score, trend.min_entry_score)
        self.assertGreater(conservative.min_stop_cost_ratio, trend.min_stop_cost_ratio)
        self.assertEqual(medium.market_data_interval, "1h")
        self.assertTrue(medium.enable_medium_term_filter)
        self.assertTrue(medium.enable_medium_term_entry)
        self.assertFalse(medium.enable_range_reversion_entry)
        self.assertEqual(medium.medium_term_min_total_score, 64)
        self.assertEqual(medium.medium_term_min_trend_score, 55)
        self.assertEqual(medium.medium_term_min_risk_score, 50)
        self.assertEqual(medium.medium_term_entry_max_pullback_sma_pct, 0.035)
        self.assertEqual(medium.medium_term_entry_min_reclaim_sma_pct, 0.0005)
        self.assertEqual(medium.atr_stop_multiplier, 2.2)
        self.assertEqual(medium.trailing_activation_r, 2.5)
        self.assertEqual(medium.trailing_atr_multiplier, 2.0)
        self.assertEqual(medium.breakeven_activation_r, 1.6)
        self.assertEqual(medium.partial_take_profit_r, 3.0)
        self.assertEqual(medium.timeout_no_progress_minutes, 1440)
        self.assertEqual(medium.timeout_max_minutes, 10080)
        self.assertFalse(second_entry.entry_mode_direct_breakout)
        self.assertFalse(second_entry.entry_mode_break_retest)
        self.assertFalse(second_entry.enable_range_reversion_entry)
        self.assertFalse(second_entry.enable_medium_term_entry)
        self.assertTrue(second_entry.enable_second_entry_trend)
        self.assertEqual(second_entry.second_entry_ema_period, 20)
        self.assertEqual(second_entry.second_entry_pullback_window, 12)
        self.assertEqual(second_entry.second_entry_max_stop_atr, 2.0)
        for profile in (trend, retest, range_reversion, conservative, medium, second_entry):
            self.assertEqual(profile.initial_equity_usdt, 40.0)
            self.assertEqual(profile.max_concurrent_positions, 3)
        self.assertEqual(retest.candidate_limit, 60)
        self.assertEqual(range_reversion.symbols_exclude, [])


if __name__ == "__main__":
    unittest.main()
