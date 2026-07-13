from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, get_args, get_origin, get_type_hints


@dataclass(frozen=True)
class BotConfig:
    mode: str
    initial_equity_usdt: float
    scan_interval_seconds: int
    market_data_interval: str
    market_data_limit: int
    market_data_prefetch_limit: int
    live_kline_workers: int
    medium_term_interval: str
    medium_term_kline_limit: int
    medium_term_candidate_limit: int
    direct_breakout_trend_filter_mode: str
    direct_breakout_trend_min_strength: int
    direct_breakout_trend_failure_policy: str
    medium_term_cache_seconds: int
    medium_term_max_stale_seconds: int
    enable_medium_term_filter: bool
    medium_term_min_total_score: int
    medium_term_min_trend_score: int
    medium_term_min_risk_score: int
    enable_medium_term_entry: bool
    medium_term_entry_pullback_lookback: int
    medium_term_entry_max_pullback_sma_pct: float
    medium_term_entry_min_reclaim_sma_pct: float
    symbols_exclude: list[str]
    pinned_symbols: list[str]
    min_24h_quote_volume_usdt: float
    candidate_limit: int
    min_entry_score: int
    a_grade_score: int
    b_grade_score: int
    a_grade_risk_pct: float
    b_grade_risk_pct: float
    enable_open_interest_factor: bool
    enable_taker_flow_factor: bool
    enable_market_regime_filter: bool
    enable_narrative_basket_factor: bool
    enable_crowding_filter: bool
    entry_mode_direct_breakout: bool
    entry_mode_break_retest: bool
    min_breakout_buffer_pct: float
    min_direct_breakout_close_position: float
    max_direct_breakout_wick_pct: float
    min_direct_breakout_volume_ratio: float
    require_strong_regime_alignment: bool
    min_break_retest_grade: str
    max_symbol_stopouts_per_day: int
    min_stop_cost_ratio: float
    max_order_book_spread_pct: float
    extreme_funding_rate_abs: float
    extreme_long_short_ratio: float
    max_concurrent_positions: int
    max_daily_entries: int
    max_same_direction_positions: int
    max_portfolio_risk_pct: float
    daily_max_loss_pct: float
    max_leverage: float
    max_slippage_pct: float
    maker_fee_pct: float
    taker_fee_pct: float
    fallback_spread_cost_pct: float
    fallback_slippage_pct: float
    entry_order_type: str
    exit_order_type: str
    funding_interval_hours: int
    enable_live_costs: bool
    atr_lookback: int
    atr_stop_multiplier: float
    trailing_activation_r: float
    trailing_atr_multiplier: float
    breakeven_activation_r: float
    partial_take_profit_r: float
    partial_take_profit_pct: float
    timeout_no_progress_minutes: int
    timeout_max_minutes: int
    cooldown_after_stop_minutes: int
    enable_range_reversion_entry: bool
    range_reversion_lookback: int
    range_reversion_edge_pct: float
    min_range_reversion_volume_ratio: float
    min_range_reversion_score: int
    range_reversion_score_bonus: float
    min_range_reversion_boundary_touches: int
    min_range_reversion_width_pct: float
    enable_second_entry_trend: bool
    second_entry_ema_period: int
    second_entry_trend_lookback: int
    second_entry_min_aligned_closes: int
    second_entry_pullback_window: int
    second_entry_max_pullback_atr: float
    second_entry_min_signal_body_pct: float
    second_entry_min_signal_close_position: float
    second_entry_barbwire_overlap_pct: float
    second_entry_max_stop_atr: float

    @classmethod
    def default(cls) -> "BotConfig":
        return cls(
            mode="paper",
            initial_equity_usdt=10000.0,
            scan_interval_seconds=60,
            market_data_interval="5m",
            market_data_limit=70,
            market_data_prefetch_limit=80,
            live_kline_workers=8,
            medium_term_interval="4h",
            medium_term_kline_limit=90,
            medium_term_candidate_limit=20,
            direct_breakout_trend_filter_mode="off",
            direct_breakout_trend_min_strength=60,
            direct_breakout_trend_failure_policy="stale_then_reject",
            medium_term_cache_seconds=900,
            medium_term_max_stale_seconds=18000,
            enable_medium_term_filter=False,
            medium_term_min_total_score=70,
            medium_term_min_trend_score=60,
            medium_term_min_risk_score=55,
            enable_medium_term_entry=False,
            medium_term_entry_pullback_lookback=6,
            medium_term_entry_max_pullback_sma_pct=0.025,
            medium_term_entry_min_reclaim_sma_pct=0.001,
            symbols_exclude=[],
            pinned_symbols=["BTCUSDT", "ETHUSDT", "BNBUSDT"],
            min_24h_quote_volume_usdt=25_000_000.0,
            candidate_limit=20,
            min_entry_score=70,
            a_grade_score=80,
            b_grade_score=70,
            a_grade_risk_pct=0.01,
            b_grade_risk_pct=0.006,
            enable_open_interest_factor=True,
            enable_taker_flow_factor=True,
            enable_market_regime_filter=True,
            enable_narrative_basket_factor=True,
            enable_crowding_filter=True,
            entry_mode_direct_breakout=True,
            entry_mode_break_retest=True,
            min_breakout_buffer_pct=0.001,
            min_direct_breakout_close_position=0.65,
            max_direct_breakout_wick_pct=0.35,
            min_direct_breakout_volume_ratio=1.5,
            require_strong_regime_alignment=True,
            min_break_retest_grade="A",
            max_symbol_stopouts_per_day=1,
            min_stop_cost_ratio=4.0,
            max_order_book_spread_pct=0.003,
            extreme_funding_rate_abs=0.001,
            extreme_long_short_ratio=2.5,
            max_concurrent_positions=3,
            max_daily_entries=0,
            max_same_direction_positions=0,
            max_portfolio_risk_pct=0.0,
            daily_max_loss_pct=0.08,
            max_leverage=3.0,
            max_slippage_pct=0.0025,
            maker_fee_pct=0.0002,
            taker_fee_pct=0.0005,
            fallback_spread_cost_pct=0.0002,
            fallback_slippage_pct=0.0005,
            entry_order_type="MARKET",
            exit_order_type="MARKET",
            funding_interval_hours=8,
            enable_live_costs=True,
            atr_lookback=14,
            atr_stop_multiplier=1.5,
            trailing_activation_r=1.5,
            trailing_atr_multiplier=1.0,
            breakeven_activation_r=0.0,
            partial_take_profit_r=0.0,
            partial_take_profit_pct=0.0,
            timeout_no_progress_minutes=30,
            timeout_max_minutes=90,
            cooldown_after_stop_minutes=60,
            enable_range_reversion_entry=True,
            range_reversion_lookback=20,
            range_reversion_edge_pct=0.25,
            min_range_reversion_volume_ratio=1.4,
            min_range_reversion_score=65,
            range_reversion_score_bonus=15.0,
            min_range_reversion_boundary_touches=2,
            min_range_reversion_width_pct=0.006,
            enable_second_entry_trend=False,
            second_entry_ema_period=20,
            second_entry_trend_lookback=8,
            second_entry_min_aligned_closes=6,
            second_entry_pullback_window=12,
            second_entry_max_pullback_atr=1.5,
            second_entry_min_signal_body_pct=0.5,
            second_entry_min_signal_close_position=0.65,
            second_entry_barbwire_overlap_pct=0.6,
            second_entry_max_stop_atr=2.0,
        )


def load_config(path: str | Path | None = None) -> BotConfig:
    defaults = BotConfig.default()
    if path is None:
        return defaults
    cfg_path = Path(path)
    if not cfg_path.exists():
        raise FileNotFoundError(f"config file not found: {cfg_path}")
    overrides = _parse_yaml_subset(cfg_path.read_text(encoding="utf-8"))
    values = {field.name: getattr(defaults, field.name) for field in fields(BotConfig)}
    annotations = get_type_hints(BotConfig)
    for key, raw_value in overrides.items():
        if key not in values:
            raise ValueError(f"unknown config key: {key}")
        values[key] = _coerce_value(raw_value, annotations[key])
    return BotConfig(**values)


def _parse_yaml_subset(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            raise ValueError(f"invalid config line {line_number}: {line}")
        key, value = stripped.split(":", 1)
        values[key.strip()] = value.strip()
    return values


def _coerce_value(raw: str, target_type: Any) -> Any:
    if target_type is bool:
        lowered = raw.lower()
        if lowered in {"true", "yes", "1"}:
            return True
        if lowered in {"false", "no", "0"}:
            return False
        raise ValueError(f"invalid bool value: {raw}")
    if target_type is int:
        return int(raw)
    if target_type is float:
        return float(raw)
    if target_type is str:
        return raw.strip('"').strip("'")
    if get_origin(target_type) is list and get_args(target_type) == (str,):
        if not raw.startswith("[") or not raw.endswith("]"):
            raise ValueError(f"invalid string list value: {raw}")
        inner = raw[1:-1].strip()
        if not inner:
            return []
        return [part.strip().strip('"').strip("'") for part in inner.split(",")]
    raise TypeError(f"unsupported config type: {target_type}")
