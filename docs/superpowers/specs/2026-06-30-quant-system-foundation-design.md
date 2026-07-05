# Quant System Foundation Design

Date: 2026-06-30

## Goal

Build the first practical foundation for a simple quantitative trading system that supports the existing short-term paper trading workflow and adds a separate medium-term investment analysis workflow.

This phase does not add API keys, signed requests, testnet orders, live orders, or account access. It remains market-data-only plus local simulation and analysis.

## Scope

This phase includes:

- Configurable market-data interval and candle limit for the short-term paper loop.
- A focused market-data helper that removes repeated symbol filtering and hard-coded K-line settings from `runner.py`.
- A medium-term analysis module using higher-timeframe candles.
- A CLI command that can run medium-term analysis from replay JSON or live public market data.
- Better report metrics for evaluating strategy quality.

This phase excludes:

- Binance signed endpoints.
- Testnet or live order placement.
- Database storage.
- Machine-learning models.
- UI redesign.

## Architecture

The project keeps its current small Python package layout. The short-term trading path remains centered on the existing scanner, scoring, risk, and paper broker modules, while `bot.market_data` becomes the shared boundary for loading tradable symbols and candles. The medium-term workflow lives in `bot.medium_term` and returns analysis rows instead of trading orders.

Data flow:

1. CLI or runner loads `BotConfig`.
2. `bot.market_data` selects tradable symbols and loads candles with configured interval and limit.
3. Short-term paper trading continues through `scanner -> scoring -> strategy -> risk -> paper_broker`.
4. Medium-term analysis uses `medium_term.rank_medium_term_candidates` and outputs JSON rows.
5. Reports summarize closed trades with added drawdown and expectancy metrics.

## Component Boundaries

- `bot/config.py`: owns user-tunable settings.
- `bot/market_data.py`: owns tradable symbol filtering and public candle loading.
- `bot/medium_term.py`: owns medium-term scoring and ranking.
- `bot/runner.py`: orchestrates workflows but delegates loading and analysis.
- `bot/cli.py`: exposes user-facing commands.
- `bot/report.py`: summarizes closed-trade performance.

## Testing

Each behavior is covered by unit tests before implementation:

- Config defaults expose short-term and medium-term data settings.
- Market-data loader uses configured interval and limit.
- Medium-term analysis ranks clean uptrends above weak or high-risk symbols.
- CLI can run medium-term analysis from replay JSON without network access.
- Report includes max drawdown and expectancy metrics.

