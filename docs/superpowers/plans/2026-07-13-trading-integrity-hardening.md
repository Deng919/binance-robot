# Trading Integrity Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make paper accounting, entry risk, replay validation, persistence, operator actions, and the main direct-breakout 4h context reliable enough to begin a fresh evidence-collection period.

**Architecture:** Keep the existing strategy/broker/risk boundaries, but make simulated fills the accounting source of truth, add conservative chronological replay behavior, validate and atomically persist all trading state, route UI close requests through the paper loop, and add a cached completed-candle 4h context provider. Each task is test-first and independently committed.

**Tech Stack:** Python 3.13, dataclasses, unittest, JSON/JSONL, pathlib/os atomic replacement, concurrent futures, systemd deployment.

---

### Task 1: Fill Accounting Invariants

**Files:**
- Modify: `bot/cost_model.py`
- Modify: `bot/models.py`
- Modify: `bot/paper_broker.py`
- Modify: `bot/account_state.py`
- Modify: `bot/report.py`
- Test: `tests/test_cost_model.py`
- Test: `tests/test_risk_broker.py`
- Test: `tests/test_account_state.py`
- Test: `tests/test_journal_report_strategy.py`

- [ ] Add failing tests for the reproduced BUSUSDT long, mirrored short, favorable basis, zero basis, partial-close allocation, legacy snapshot, and report aggregation.
- [ ] Run `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_cost_model tests.test_risk_broker tests.test_account_state tests.test_journal_report_strategy -v` and confirm failures are caused by missing `reference_basis_cost`.
- [ ] Add `reference_basis_cost` to `FillCost` and `ClosedTrade`, and `entry_reference_basis_cost` to `Position` with zero defaults.
- [ ] For book fills calculate BUY basis as `(mid-reference)*quantity` and SELL basis as `(reference-mid)*quantity`; keep fallback/limit basis zero.
- [ ] Include allocated entry basis plus exit basis in close `total_cost`, reduce the remaining position allocation after partial close, and preserve `gross_pnl - total_cost == net_pnl` plus fill-to-fill equivalence.
- [ ] Persist/restore the new position field and aggregate the new report field without using truthiness fallback for a valid zero total.
- [ ] Re-run the focused command and commit `fix: account for reference to fill basis`.

### Task 2: Post-Fill Entry Risk and Book Fail-Closed

**Files:**
- Modify: `bot/cost_model.py`
- Modify: `bot/runner.py`
- Modify: `bot/risk.py`
- Test: `tests/test_strategy_loop.py`
- Test: `tests/test_risk_broker.py`

- [ ] Add a failing regression test where reference entry 100, stop 95, and book near 110 produces about three times the configured stop risk.
- [ ] Add a failing test proving realistic live-cost mode rejects a missing/invalid order book before opening.
- [ ] Run the two focused test modules and verify both failures.
- [ ] Add a side-effect-free fill preview and compute `abs(fill.price-stop)*quantity + entry fee + estimated exit fee`; reject when it exceeds the grade risk budget or remaining portfolio risk.
- [ ] Pass current mark prices into notional/risk checks and use fill entry basis for open-position stop risk.
- [ ] Make realistic book execution fail closed while replay/fallback configurations retain explicit fallback behavior.
- [ ] Re-run focused tests and commit `fix: enforce post-fill entry risk budget`.

### Task 3: Chronological and Conservative Replay

**Files:**
- Modify: `bot/runner.py`
- Modify: `bot/replay_capture.py`
- Test: `tests/test_runner_integration.py`
- Test: `tests/test_replay_capture.py`

- [ ] Add a failing test where bar 70 signals entry and bar 71 crosses the stop; assert a stop trade rather than a later manual exit.
- [ ] Add failing long and short tests where one candle touches stop and target; assert stop-first behavior.
- [ ] Add a failing replay-universe test proving a future ticker snapshot cannot admit a symbol in an earlier step.
- [ ] Run focused tests and confirm the expected optimistic/skip behavior causes failure.
- [ ] Refactor replay into explicit per-step phases: manage positions exposed to the current candle, build signals from previously closed candles, then open positions at the current boundary for exposure beginning next step.
- [ ] Resolve ambiguous OHLC paths stop-first before partial target/trailing changes and source ticker/universe state from timestamped replay history when present.
- [ ] Re-run focused tests and commit `fix: make replay chronological and conservative`.

### Task 4: Walk-Forward Warm-Up and Metrics

**Files:**
- Modify: `bot/backtest.py`
- Modify: `bot/cli.py`
- Modify: `bot/report.py`
- Test: `tests/test_backtest.py`
- Test: `tests/test_cli.py`
- Test: `tests/test_journal_report_strategy.py`

- [ ] Add failing tests for a 60-bar test window with scanner warm-up, exclusion of warm-up entries from OOS metrics, all-winning infinite profit factor, and no-trade insufficiency.
- [ ] Run focused tests and verify current zero-trade/default-profit-factor behavior fails.
- [ ] Prefix each test slice with `market_data_limit` warm-up bars, retain original timestamps, and filter collected trades by entry time at or after the true test start.
- [ ] Add entry/open timestamps to closed-trade records if needed for exact OOS attribution.
- [ ] Return `float('inf')` profit factor for positive gross wins with no losses and zero for no wins/no losses; keep JSON CLI output standards-compliant by exposing an additional finite display value or serializing infinity explicitly as a documented string.
- [ ] Re-run focused tests and commit `fix: warm up walk forward validation`.

### Task 5: Strict Configuration and Atomic State

**Files:**
- Modify: `bot/config.py`
- Modify: `bot/account_state.py`
- Modify: `bot/runner.py`
- Test: `tests/test_config.py`
- Test: `tests/test_account_state.py`
- Test: `tests/test_strategy_loop.py`

- [ ] Add failing tests for missing config, zero-cash restore, malformed numeric fields/positions, atomic replacement, and persisted high/low watermarks.
- [ ] Run focused tests and verify current fallback/reset behavior fails.
- [ ] Raise `FileNotFoundError` for an explicit missing config and preserve defaults only for `path=None` or an existing empty file.
- [ ] Validate snapshot version, finite non-negative cash, list/object shapes, position enums/positive quantities/prices, and risk-state types before restoration.
- [ ] Save through a same-directory temporary file, flush, `os.fsync`, and `os.replace`; clean the temporary file on failure without changing the previous snapshot.
- [ ] Restore cash including zero and fail the loop startup on corrupt state rather than swallowing it.
- [ ] Persist/restore highest and lowest prices plus every accounting field.
- [ ] Re-run focused tests and commit `fix: fail closed on invalid trading state`.

### Task 6: Single-Writer Manual Close Queue

**Files:**
- Create: `bot/operator_commands.py`
- Modify: `bot/runner.py`
- Modify: `bot/ui_server.py`
- Modify: `bot/account_state.py`
- Test: `tests/test_strategy_loop.py`
- Test: `tests/test_ui_server.py`

- [ ] Add failing tests proving UI close creates one millisecond-timestamped request without changing snapshot/journal, the paper loop applies it once, duplicate/restart processing is idempotent, and risk state is preserved.
- [ ] Run focused tests and verify direct UI mutation fails the contract.
- [ ] Implement append-only JSONL command requests with UUID request IDs and an atomic/locked append boundary.
- [ ] Add `last_operator_request_id` to snapshots and have the paper loop consume pending requests between market load and position management, closing through `PaperBroker` and normal risk/journal paths.
- [ ] Replace UI direct close with queue submission and report externally managed process ownership as `unknown/external` rather than stopped.
- [ ] Ensure partial close journal events do not remove the remaining open position in UI reconstruction.
- [ ] Re-run focused tests and commit `fix: serialize manual closes through paper loop`.

### Task 7: Risk-State Corrections

**Files:**
- Modify: `bot/risk.py`
- Modify: `bot/runner.py`
- Modify: `bot/account_state.py`
- Test: `tests/test_risk_broker.py`
- Test: `tests/test_strategy_loop.py`

- [ ] Add failing tests for unrealized daily drawdown blocking entries, profitable partial close not clearing a loss streak, cooldown persistence, and mark-price portfolio notional.
- [ ] Run focused tests and verify current behavior fails.
- [ ] Compare current equity with start-of-day equity in the daily circuit breaker.
- [ ] Track position-level cumulative realized PnL and update consecutive losses only after the position is fully closed.
- [ ] Persist/restore cooldown timestamps, stopout counts, and position-level close accumulator in risk/account state.
- [ ] Use current mark prices for leverage/notional checks where available.
- [ ] Re-run focused tests and commit `fix: preserve portfolio risk semantics`.

### Task 8: Completed 4h Direct-Breakout Context

**Files:**
- Create: `bot/trend_context.py`
- Modify: `bot/config.py`
- Modify: `bot/runner.py`
- Modify: `config.paper-20usdt-aggressive.yaml`
- Test: `tests/test_trend_context.py`
- Test: `tests/test_config.py`
- Test: `tests/test_strategy_loop.py`

- [ ] Add failing tests for mirrored UP/DOWN scoring, strength threshold, unfinished-candle exclusion, insufficient history, cache freshness/staleness, failure policy, direct-breakout-only scope, and main/experiment config isolation.
- [ ] Run focused tests and confirm the new API/config is absent.
- [ ] Implement the signed 48-candle trend analyzer and a process-lifetime thread-safe cache that receives only candles satisfying `open_time + 4h <= now_ms`.
- [ ] Add backward-compatible config fields and enable hard mode at strength 60 only in the main aggressive profile.
- [ ] Apply the filter after normal signal validation and before sizing; emit distinct missing/weak/countertrend diagnostics.
- [ ] Record actual fill time for live `opened_at` and prevent pre-entry extrema from affecting management.
- [ ] Re-run focused tests and commit `feat: gate direct breakouts with completed 4h trend`.

### Task 9: Full Verification and Review

**Files:**
- Verify: `bot/`
- Verify: `tests/`

- [ ] Run `D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v` and require zero failures.
- [ ] Run `git diff --check` and a dry-run CLI smoke test with zero iterations.
- [ ] Run invariant fixtures for BUSUSDT, first-post-entry stop, zero-cash restart, malformed state, command idempotency, and completed-candle filtering.
- [ ] Request an independent code review against commits after `454d9ad`; fix every critical/important finding with a failing regression test first.
- [ ] Re-run the complete verification suite after review fixes.

### Task 10: Merge, Deploy, Reset, and Smoke Check

**Files:**
- Verify: `deploy/`
- Verify: `README.md`

- [ ] Confirm the feature branch is clean and all commits are present, then merge it into `main` without discarding unrelated user changes.
- [ ] Push `main` to GitHub and verify the remote commit.
- [ ] On VPS, stop paper, experiment, and UI writers; archive the deployed code plus every discovered paper account/journal under a UTC timestamped backup.
- [ ] Deploy the verified main commit and main configuration, reset discovered paper accounts/journals to a clean 40 USDT accounting era, and leave archived data read-only.
- [ ] Restart paper, experiment, UI, and affected maintenance services; verify active status, zero restart loops, clean accounts, no positions, and expected 4h diagnostics.
- [ ] Run a non-mutating arithmetic/state smoke check and document backup path, deployed commit, service state, and the start time of the new evidence period.
