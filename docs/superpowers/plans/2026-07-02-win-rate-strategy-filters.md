# Win Rate Strategy Filters Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tighten the paper-trading strategy so it rejects weak-regime breakouts, low-quality breakout candles, low-grade retests, repeated same-symbol stopouts, and cost-heavy trades.

**Architecture:** Keep the current runner/scoring structure. Add small config flags and pure helper functions so behavior is testable outside the live loop. Apply the rules before sizing and order-book cost checks.

**Tech Stack:** Python dataclasses, unittest, existing `bot.runner`, `bot.entry_modes`, `bot.strategy`, and YAML subset config loader.

---

### Task 1: Add Strategy Filter Configuration

**Files:**
- Modify: `bot/config.py`
- Modify: `tests/test_config.py`
- Modify: `config.paper-20usdt-aggressive.yaml`
- Modify: `config.paper-20usdt.yaml`

- [ ] **Step 1: Write failing config tests**

Add assertions that default config exposes these fields:

```python
self.assertEqual(cfg.min_direct_breakout_close_position, 0.65)
self.assertEqual(cfg.max_direct_breakout_wick_pct, 0.35)
self.assertEqual(cfg.min_direct_breakout_volume_ratio, 1.5)
self.assertTrue(cfg.require_strong_regime_alignment)
self.assertEqual(cfg.min_break_retest_grade, "A")
self.assertEqual(cfg.max_symbol_stopouts_per_day, 1)
```

- [ ] **Step 2: Run config test and verify failure**

Run: `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_config -v`

Expected: FAIL because `BotConfig` has no new attributes.

- [ ] **Step 3: Add config fields and defaults**

Add fields to `BotConfig`, default values above, and YAML overrides in both 20 USDT configs. Set aggressive `cooldown_after_stop_minutes: 240` and `min_stop_cost_ratio: 6`.

- [ ] **Step 4: Run config test and verify pass**

Run: `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_config -v`

Expected: PASS.

### Task 2: Tighten Direct Breakout Quality

**Files:**
- Modify: `bot/entry_modes.py`
- Modify: `bot/runner.py`
- Modify: `tests/test_scoring_stack.py`

- [ ] **Step 1: Write failing entry-mode tests**

Add tests that direct long breakouts reject a long upper wick, bearish candle, and insufficient volume. Add equivalent short rejection for long lower wick, bullish candle, and insufficient volume.

- [ ] **Step 2: Run targeted test and verify failure**

Run: `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_scoring_stack -v`

Expected: FAIL because direct breakout functions do not yet accept quality thresholds.

- [ ] **Step 3: Add quality thresholds**

Extend `direct_breakout_long` and `direct_breakout_short` with optional `min_close_position`, `max_wick_pct`, and `min_volume_ratio`. Use average volume of the prior lookback candles. Keep default parameters permissive enough for existing callers.

- [ ] **Step 4: Wire config into runner**

Pass the config thresholds from `_select_entry_mode` to direct breakout helpers.

- [ ] **Step 5: Run targeted test and verify pass**

Run: `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_scoring_stack -v`

Expected: PASS.

### Task 3: Enforce Regime And Retest Eligibility

**Files:**
- Modify: `bot/strategy.py`
- Modify: `bot/runner.py`
- Modify: `tests/test_journal_report_strategy.py` or `tests/test_strategy_loop.py`

- [ ] **Step 1: Write failing strategy tests**

Add tests that a high-scoring long signal is rejected in a non-`STRONG` regime when `require_strong_regime_alignment=True`, and that a B-grade `BREAK_RETEST` is rejected when `min_break_retest_grade="A"`.

- [ ] **Step 2: Run targeted test and verify failure**

Run: `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_strategy_loop -v`

Expected: FAIL because `should_enter_signal` only sees the signal and does not enforce these rules.

- [ ] **Step 3: Add eligibility helper**

Add a small helper in `bot.strategy` that accepts `cfg`, `signal`, and `market_regime`, then checks score, grade, entry mode, regime alignment, and retest grade.

- [ ] **Step 4: Wire runner calls**

Replace `should_enter_signal(cfg, signal)` calls with the new helper while keeping the old function as a compatibility wrapper.

- [ ] **Step 5: Run targeted test and verify pass**

Run: `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_strategy_loop -v`

Expected: PASS.

### Task 4: Add Same-Symbol Daily Stopout Lockout

**Files:**
- Modify: `bot/runner.py`
- Modify: `tests/test_strategy_loop.py`

- [ ] **Step 1: Write failing loop test**

Add a fake client where the first stop happens, the next valid breakout is after the time cooldown but still on the same UTC day. Assert only one position opens and a `symbol_daily_stopout_limit` risk reject is logged.

- [ ] **Step 2: Run targeted test and verify failure**

Run: `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_strategy_loop -v`

Expected: FAIL because only minute cooldown exists.

- [ ] **Step 3: Add daily stop counter**

Track stopped symbols by day bucket inside `run_paper_strategy_loop`. Reject when a symbol reaches `cfg.max_symbol_stopouts_per_day` for the current candle day.

- [ ] **Step 4: Run targeted test and verify pass**

Run: `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_strategy_loop -v`

Expected: PASS.

### Task 5: Verification

**Files:**
- No new production files.

- [ ] **Step 1: Run full test suite**

Run: `D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v`

Expected: PASS.

- [ ] **Step 2: Run dry scan**

Run: `D:\CodexTools\python\Scripts\python.exe -m bot.cli dry-run --iterations 0`

Expected: exits successfully with zero iterations.

- [ ] **Step 3: Run one paper-loop smoke iteration**

Run: `D:\CodexTools\python\Scripts\python.exe -m bot.cli paper-loop --config config.paper-20usdt-aggressive.yaml --iterations 1`

Expected: exits with JSON summary and no unhandled exception.
