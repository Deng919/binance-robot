# Second-Entry Trend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a deterministic H2/L2 trend-continuation strategy as a fourth isolated paper-trading experiment.

**Architecture:** Put H2/L2 recognition, EMA context, barbwire rejection, and structural-stop calculation in a focused `bot/second_entry.py` module. Wire the module into the existing signal builder behind default-off configuration fields, then add one experiment profile and preserve all existing broker, cost, risk, and exit behavior.

**Tech Stack:** Python 3.13, frozen dataclasses, `unittest`, YAML-subset configuration, existing paper broker and experiment runner.

---

### Task 1: Add deterministic H2/L2 recognition

**Files:**
- Create: `bot/second_entry.py`
- Create: `tests/test_second_entry.py`

- [ ] **Step 1: Write failing long and short signal tests**

Create synthetic uptrend and downtrend candles with two countertrend runs. Assert that `second_entry_trend_long` and `second_entry_trend_short` accept a strong confirmation candle that closes through the preceding candle extreme.

- [ ] **Step 2: Run the focused test and verify RED**

Run:

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest tests.test_second_entry -v
```

Expected: import failure because `bot.second_entry` does not exist.

- [ ] **Step 3: Implement the minimal signal module**

Expose `second_entry_trend_long` and `second_entry_trend_short` with identical keyword-only arguments: `ema_period=20`, `trend_lookback=8`, `min_aligned_closes=6`, `pullback_window=12`, `max_pullback_atr=1.5`, `min_signal_body_pct=0.5`, `min_signal_close_position=0.65`, `barbwire_overlap_pct=0.6`, and `max_stop_atr=2.0`. Also expose `second_entry_structure_stop(candles, direction, lookback=4)` and `is_barbwire(candles, overlap_pct=0.6, lookback=5)`.

Use an internal EMA series, compare the two 4-bar halves of the pre-signal trend window, count distinct countertrend candle runs, require the bar immediately before confirmation to be countertrend, and use existing `atr()` for pullback and stop limits.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: all positive-path tests pass.

- [ ] **Step 5: Add failing rejection tests**

Add one-behavior tests for one pullback only, misaligned EMA, weak confirmation body, barbwire context, pullback range above 1.5 ATR, and structural stop above 2 ATR.

- [ ] **Step 6: Run RED, implement the filters, then run GREEN**

Run the focused command after each behavior. Each test must first fail for the missing filter and then pass after the minimal implementation.

### Task 2: Add default-off configuration and experiment profile

**Files:**
- Modify: `bot/config.py`
- Modify: `tests/test_config.py`
- Create: `config.experiment-second-entry-trend.yaml`

- [ ] **Step 1: Write failing configuration assertions**

Assert that defaults contain the ten design values and keep `enable_second_entry_trend` false. Load the new profile and assert that direct breakout, break/retest, range reversion, and medium-term entry are disabled while second entry is enabled.

- [ ] **Step 2: Run configuration tests and verify RED**

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest tests.test_config -v
```

Expected: missing `BotConfig` attributes or missing profile assertions.

- [ ] **Step 3: Add fields, defaults, and YAML profile**

Add exactly these fields to `BotConfig`: `enable_second_entry_trend`, `second_entry_ema_period`, `second_entry_trend_lookback`, `second_entry_min_aligned_closes`, `second_entry_pullback_window`, `second_entry_max_pullback_atr`, `second_entry_min_signal_body_pct`, `second_entry_min_signal_close_position`, `second_entry_barbwire_overlap_pct`, and `second_entry_max_stop_atr`.

Create a 40 USDT paper profile with only the new entry switch enabled, strong-regime alignment enabled, conservative risk, and the design defaults.

- [ ] **Step 4: Run configuration tests and verify GREEN**

Run the command from Step 2. Expected: all configuration tests pass.

### Task 3: Wire the mode into signal construction

**Files:**
- Modify: `bot/models.py`
- Modify: `bot/runner.py`
- Modify: `tests/test_strategy_loop.py`

- [ ] **Step 1: Write a failing signal-construction test**

Build H2 candles and a candidate, call `_build_trade_signal`, and assert:

```python
self.assertEqual(signal.entry_mode, "SECOND_ENTRY_TREND")
self.assertEqual(signal.stop_price, min(candle.low for candle in candles[-4:]))
```

- [ ] **Step 2: Run the focused test and verify RED**

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest tests.test_strategy_loop -v
```

Expected: entry mode is `NONE` or the mode is not accepted by the model type.

- [ ] **Step 3: Add the mode and runner integration**

Add `SECOND_ENTRY_TREND` to `EntryMode`. Import the new recognition functions in `runner.py`, read the ten configuration values in `_select_entry_mode`, and evaluate the new mode only when enabled. In `_build_trade_signal`, replace the generic ATR stop with `second_entry_structure_stop` only for the new mode.

- [ ] **Step 4: Run the focused tests and verify GREEN**

Run the command from Step 2. Expected: all strategy-loop tests pass.

### Task 4: Register the fourth isolated experiment

**Files:**
- Modify: `bot/experiments.py`
- Modify: `tests/test_experiments.py`

- [ ] **Step 1: Update the expected default list first**

Expect `second_entry_trend` after `medium_term_trend`, four distinct config paths, AUTO direction for the new strategy, and selection by explicit name.

- [ ] **Step 2: Run experiment tests and verify RED**

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest tests.test_experiments -v
```

Expected: the default list has only three strategies.

- [ ] **Step 3: Register the experiment**

Add `ExperimentStrategy(name="second_entry_trend", label="顺势二次入场", config_path="config.experiment-second-entry-trend.yaml")` to `_ALL_STRATEGIES` and `_DEFAULT_STRATEGY_NAMES`.

- [ ] **Step 4: Run experiment tests and verify GREEN**

Run the command from Step 2. Expected: all experiment tests pass.

### Task 5: Preserve strategy attribution in closed trades

**Files:**
- Modify: `bot/paper_broker.py`
- Modify: `tests/test_risk_broker.py`

- [ ] **Step 1: Write a failing attribution test**

Open and close a `SECOND_ENTRY_TREND` position and assert `closed.strategy_name == "second_entry_trend"`. Also assert the existing modes map to `breakout`, `break_retest`, `range_reversion`, and `medium_term`.

- [ ] **Step 2: Run broker tests and verify RED**

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest tests.test_risk_broker -v
```

Expected: the new trade is incorrectly reported as `breakout`.

- [ ] **Step 3: Implement one mapping helper**

Add a private dictionary-backed helper in `paper_broker.py` and pass its result as `strategy_name` when constructing `ClosedTrade`.

- [ ] **Step 4: Run broker tests and verify GREEN**

Run the command from Step 2. Expected: all broker tests pass.

### Task 6: Verify the complete change

**Files:**
- Modify: `docs/superpowers/plans/2026-07-13-second-entry-trend.md` only to check completed boxes if desired

- [ ] **Step 1: Run all focused suites together**

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest tests.test_second_entry tests.test_config tests.test_strategy_loop tests.test_experiments tests.test_risk_broker -v
```

Expected: zero failures.

- [ ] **Step 2: Run the complete test suite**

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest discover -s tests -v
```

Expected: zero failures.

- [ ] **Step 3: Check formatting and scope**

```powershell
git -c safe.directory='D:/Desktop/币安机器人' diff --check
git -c safe.directory='D:/Desktop/币安机器人' status --short
```

Confirm that the six pre-existing untracked historical plan/spec files remain untouched and are not staged.

- [ ] **Step 4: Commit the implementation**

Stage only the new strategy code, tests, profile, models/config/runner/experiment/broker changes, and this plan. Commit with `feat: add second-entry trend paper strategy`.
