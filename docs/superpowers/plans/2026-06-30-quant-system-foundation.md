# Quant System Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a first-phase foundation for configurable short-term scanning, medium-term investment analysis, and stronger paper-trading performance reports.

**Architecture:** Keep the existing Python package and test style. Add `bot.market_data` as a small shared market-data boundary, add `bot.medium_term` as an analysis-only workflow, and update `runner.py`/`cli.py` to call those modules without adding real trading capability.

**Tech Stack:** Python standard library, dataclasses, `unittest`, existing JSON replay format, Binance public-market client abstraction.

---

## File Structure

- Create `bot/market_data.py`: select tradable symbols and load configured candle data from a client.
- Create `bot/medium_term.py`: score and rank symbols using medium-term candles.
- Modify `bot/config.py`: add market-data and medium-term settings with defaults.
- Modify `bot/runner.py`: delegate live market loading and add medium-term scan/replay functions.
- Modify `bot/cli.py`: add `medium-term` command.
- Modify `bot/report.py`: add expectancy and drawdown metrics.
- Modify `config.example.yaml`, `config.paper-20usdt.yaml`, and `config.paper-20usdt-aggressive.yaml`: document new config keys.
- Add `tests/test_market_data.py`: cover symbol filtering and configured candle loading.
- Add `tests/test_medium_term.py`: cover medium-term scoring, ranking, and replay output.
- Modify `tests/test_config.py`, `tests/test_cli.py`, and `tests/test_journal_report_strategy.py`: cover new config, CLI, and report behavior.

### Task 1: Configurable Market Data Boundary

**Files:**
- Create: `bot/market_data.py`
- Modify: `bot/config.py`
- Modify: `bot/runner.py`
- Test: `tests/test_market_data.py`
- Test: `tests/test_config.py`

- [ ] **Step 1: Write failing config and market-data tests**

Add tests that assert `BotConfig.default()` has `market_data_interval == "5m"`, `market_data_limit == 70`, `medium_term_interval == "4h"`, `medium_term_kline_limit == 90`, and that live loading calls `client.klines(symbol, cfg.market_data_interval, cfg.market_data_limit)`.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_config tests.test_market_data -v
```

Expected: failure because `bot.market_data` and new config fields do not exist.

- [ ] **Step 3: Implement config fields and `bot.market_data`**

Add config fields with defaults and create functions:

```python
def tradable_symbols(cfg, filters, tickers, limit=None) -> list[str]:
    ...

def load_live_market(cfg, client, interval=None, limit=None):
    ...
```

- [ ] **Step 4: Update `runner.py` to use `bot.market_data`**

Replace repeated hard-coded live market loading with the new helper.

- [ ] **Step 5: Run task tests**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_config tests.test_market_data tests.test_runner_integration tests.test_strategy_loop -v
```

Expected: all selected tests pass.

### Task 2: Medium-Term Analysis Workflow

**Files:**
- Create: `bot/medium_term.py`
- Modify: `bot/runner.py`
- Modify: `bot/cli.py`
- Test: `tests/test_medium_term.py`
- Test: `tests/test_cli.py`

- [ ] **Step 1: Write failing medium-term tests**

Add tests for:

- A steady uptrend with acceptable drawdown ranks as `FAVORABLE`.
- A steady downtrend ranks as `AVOID`.
- `run_medium_term_replay_file` returns JSON-serializable rows sorted by total score.
- CLI command `medium-term --input replay.json` prints JSON rows.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_medium_term tests.test_cli -v
```

Expected: failure because `bot.medium_term` and CLI command do not exist.

- [ ] **Step 3: Implement `bot.medium_term`**

Add:

```python
@dataclass(frozen=True)
class MediumTermAnalysis:
    symbol: str
    last_price: float
    quote_volume_24h: float
    trend_score: int
    risk_score: int
    total_score: int
    action: str
    metrics: dict[str, float]
```

Use recent change, medium change, moving-average position, drawdown, and return volatility to produce deterministic scores.

- [ ] **Step 4: Add runner functions**

Add `run_medium_term_scan(cfg, client)` and `run_medium_term_replay_file(cfg, path)` returning `list[dict[str, Any]]`.

- [ ] **Step 5: Add CLI command**

Add:

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli medium-term --input .\data\replay\your-replay.json
```

Output is JSON for analysis rows.

- [ ] **Step 6: Run task tests**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_medium_term tests.test_cli -v
```

Expected: all selected tests pass.

### Task 3: Stronger Paper Report Metrics

**Files:**
- Modify: `bot/report.py`
- Test: `tests/test_journal_report_strategy.py`

- [ ] **Step 1: Write failing report test**

Add a test that feeds a trade sequence with wins and losses and asserts `expectancy`, `average_win`, `average_loss`, `max_drawdown`, and `payoff_ratio`.

- [ ] **Step 2: Run test to verify failure**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_journal_report_strategy -v
```

Expected: failure because the new keys do not exist.

- [ ] **Step 3: Implement metrics**

Compute metrics from the ordered closed-trade list:

- `average_win`
- `average_loss`
- `payoff_ratio`
- `expectancy`
- `max_drawdown`

- [ ] **Step 4: Run report tests**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_journal_report_strategy -v
```

Expected: all selected tests pass.

### Task 4: Config Files and Full Verification

**Files:**
- Modify: `config.example.yaml`
- Modify: `config.paper-20usdt.yaml`
- Modify: `config.paper-20usdt-aggressive.yaml`

- [ ] **Step 1: Add new config keys to YAML files**

Add:

```yaml
market_data_interval: 5m
market_data_limit: 70
medium_term_interval: 4h
medium_term_kline_limit: 90
medium_term_candidate_limit: 20
```

- [ ] **Step 2: Run full test suite**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v
```

Expected: all tests pass.

## Self-Review

- Spec coverage: The plan covers configurable short-term data loading, medium-term analysis, CLI exposure, report metrics, and config file updates.
- Placeholder scan: No `TBD`, vague implementation-only steps, or deferred behavior remain.
- Type consistency: New public functions return plain Python dataclasses or JSON-serializable dictionaries and reuse existing `BotConfig`, `Candle`, `MarketSnapshot`, and `SymbolFilter` types.

