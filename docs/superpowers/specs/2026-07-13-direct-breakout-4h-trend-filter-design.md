# Direct Breakout 4h Trend Filter Design

## Goal

Require the main strategy's 5-minute `DIRECT_BREAKOUT` entries to align with a strong completed 4-hour trend in the same direction, while preserving all other entry modes and experiment profiles.

## Scope and Isolation

This is a new symmetric filter, separate from the existing bullish-only `enable_medium_term_filter` and `MEDIUM_TERM_PULLBACK` experiment. Defaults remain off. Only `config.paper-20usdt-aggressive.yaml` enables the new hard filter.

The filter applies only after a valid 5-minute `DIRECT_BREAKOUT` signal is produced and before position sizing/order-book checks:

- LONG requires 4h direction `UP` and strength at least 60.
- SHORT requires 4h direction `DOWN` and strength at least 60.
- neutral, weak, countertrend, or unavailable context rejects that symbol's signal.
- `BREAK_RETEST`, `RANGE_REVERSION`, `MEDIUM_TERM_PULLBACK`, and `SECOND_ENTRY_TREND` are unaffected.

## Trend Model

Create a dedicated direction-neutral 4h analyzer instead of reusing the existing long-biased medium-term score. It consumes at least 48 completed candles and calculates:

- latest close versus 48-candle slow SMA: weight 30;
- 12-candle fast SMA versus 48-candle slow SMA: weight 30;
- 12-candle return direction: weight 20;
- 42-candle return direction: weight 20.

Each component contributes its positive weight when bullish, its negative weight when bearish, and zero when equal/undefined. The signed score is clamped to `[-100, 100]`:

- score greater than zero: direction `UP`, strength `abs(score)`;
- score less than zero: direction `DOWN`, strength `abs(score)`;
- zero: direction `NEUTRAL`, strength 0.

The hard filter then applies the configured minimum strength. This makes long and short decisions exact mirrors and keeps the model inspectable in journal diagnostics.

## Completed-Candle Rule

The Binance response may contain the currently forming 4h candle. A candle is eligible only when:

```text
candle.open_time + interval_duration_ms <= current_time_ms
```

The analyzer never receives unfinished candles. If fewer than 48 completed candles remain, that fetch is unusable.

## Configuration

Add backward-compatible defaults:

```yaml
direct_breakout_trend_filter_mode: off
direct_breakout_trend_min_strength: 60
direct_breakout_trend_failure_policy: stale_then_reject
medium_term_cache_seconds: 900
medium_term_max_stale_seconds: 18000
```

The main aggressive profile sets `direct_breakout_trend_filter_mode: hard`. Existing experiment YAML files inherit `off` and keep their current behavior.

## Cache and Failure Policy

Instantiate one process-local loader for the lifetime of `run_paper_strategy_loop`.

- Fresh cache: reuse context for 900 seconds without an API call.
- Refresh: fetch stale or missing symbols concurrently using `live_kline_workers` and the existing 4h interval/limit.
- Failed refresh: reuse the last successful context up to 18,000 seconds old and mark it stale in diagnostics.
- No valid context: reject only that symbol with `direct_breakout_trend_missing`; do not increment loop errors or stop other candidates.
- Weak/misaligned context: reject with a distinct reason so monitoring can separate missing data, weak trend, and countertrend.

The cache starts cold after a process restart. A lock protects cache access so future concurrent callers cannot race, though one strategy loop remains the expected caller.

## Observability

`market_state` records whether the new filter is enabled and counts fresh/stale/missing contexts. Signal rejection events include direction, strength, cache age/source, and one of:

- `direct_breakout_trend_missing`
- `direct_breakout_trend_weak`
- `direct_breakout_trend_countertrend`

Accepted signals retain their existing event shape and add the 4h context as diagnostics. Existing medium-term fields remain unchanged.

## Deployment Behavior

Deploy code and the main YAML atomically with the paper-accounting correction. Existing positions are managed to exit using the current exit rules; the filter affects only new entries. Because the approved accounting reset starts all paper services empty, no position migration is expected in this deployment.

Expected operational impact is fewer main-strategy entries and added 4h API calls only on cache refresh. Monitor scan duration, rejection reasons, API errors, and long/short acceptance balance after restart.

## Verification

Tests must cover:

- default and experiment profiles remain off;
- main profile enables hard mode at strength 60;
- strong UP allows LONG and rejects SHORT;
- strong DOWN allows SHORT and rejects LONG;
- neutral/weak context rejects both directions;
- non-`DIRECT_BREAKOUT` signals bypass the filter;
- unfinished 4h candles are excluded;
- fewer than 48 completed candles yields missing context;
- fresh cache avoids refetching;
- expiry triggers concurrent refresh;
- failed refresh uses bounded stale data;
- expired/no stale data rejects one symbol without failing the loop;
- existing bullish medium-term experiment behavior is unchanged.

Local acceptance requires focused and complete tests to pass. VPS acceptance requires active services, main configuration showing hard mode, healthy first scans, visible 4h diagnostics, and no new warnings or loop-level failures.
