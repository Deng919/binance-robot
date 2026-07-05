# Realistic Paper Account V2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add persistent, mark-to-market paper account state and UI manual close controls while keeping the bot paper-only.

**Architecture:** Add a focused `bot/account_state.py` module that converts broker positions plus mark prices into a JSON account snapshot. Runner writes snapshots after opens, closes, and each loop. UI reads snapshots and exposes a manual paper close endpoint for persisted positions.

**Tech Stack:** Python standard library, existing unittest suite, existing stdlib HTTP UI.

---

### Task 1: Account Snapshot Module

**Files:**
- Create: `bot/account_state.py`
- Test: `tests/test_account_state.py`

- [x] Write failing tests for long/short unrealized PnL, equity, used margin, liquidation estimate, state save/load.
- [x] Implement `position_snapshot`, `build_account_snapshot`, `save_account_snapshot`, and `load_account_snapshot`.
- [x] Run `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_account_state -v`.

### Task 2: Runner State Output

**Files:**
- Modify: `bot/runner.py`
- Test: `tests/test_strategy_loop.py`

- [x] Write failing test proving `run_paper_strategy_loop(..., account_state_path=...)` writes account state after opening.
- [x] Add optional `account_state_path` to paper loop and save snapshots with latest candle close as mark price.
- [x] Run `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_strategy_loop -v`.

### Task 3: UI State and Manual Close

**Files:**
- Modify: `bot/ui_server.py`
- Test: `tests/test_ui_server.py`

- [x] Write failing tests proving UI snapshot includes account state and manual close removes a persisted paper position.
- [x] Add account state path to controller runs and `/api/close-position`.
- [x] Update dashboard HTML to show equity/margin/unrealized PnL and manual close buttons.
- [x] Run `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_ui_server -v`.

### Task 4: Verification

**Files:**
- Modify: `docs/local-paper-runbook.md`
- Modify: `docs/superpowers/progress/2026-06-20-altcoin-bot-checkpoints.md`

- [x] Run full unittest discovery.
- [x] Run safety scan for real trading/account endpoint keywords.
- [x] Start UI and call `/api/state`.
- [x] Update docs with V2 behavior and verification result.
