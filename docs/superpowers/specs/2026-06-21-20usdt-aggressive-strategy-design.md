# 20 USDT Aggressive Paper Strategy Design

## Goal

Make the local paper bot more active for a 20 USDT test account without adding real trading capability. The default strategy remains unchanged. This variant is for paper testing only.

## Design

- Add a separate config file: `config.paper-20usdt-aggressive.yaml`.
- Lower the paper entry threshold for the small-account profile:
  - `min_entry_score: 45`
  - `b_grade_score: 45`
  - `a_grade_score: 65`
  - `candidate_limit: 40`
  - `min_24h_quote_volume_usdt: 10000000`
  - `atr_stop_multiplier: 1.0`
  - `timeout_max_minutes: 30`
- Keep entry shape gating. A signal with `entry_mode=NONE` must still be rejected.
- Keep one concurrent paper position.
- Keep all order execution local through `PaperBroker`.

## Public Metrics

`BinancePublicClient.candidate_metrics(symbol)` combines public market-data endpoints into the existing scoring fields:

- Open interest history -> `oi_change`
- Taker buy/sell ratio -> `taker_buy_sell_ratio`
- Global long/short account ratio -> `long_short_ratio`
- Premium index funding rate -> `funding_rate`

Each metric call is best-effort. A failed public endpoint returns partial metrics instead of stopping the paper loop.

## Safety Boundary

This change does not add API keys, signed requests, account endpoints, real orders, or exchange leverage changes. It only reads Binance public market data and writes local simulation events.
