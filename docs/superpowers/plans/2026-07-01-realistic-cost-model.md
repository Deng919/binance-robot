# Realistic Cost Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make paper trading account for real Binance maker/taker fees, order-book slippage, spread cost, and futures funding cost without enabling live orders.

**Architecture:** Add a focused cost model used by `PaperBroker`, extend signed/public Binance clients with read-only cost endpoints, and expand reports to show gross PnL and each cost component. Existing fixed-fee behavior remains as a fallback when live cost data is unavailable.

**Tech Stack:** Python dataclasses, urllib-based Binance clients, existing `unittest` suite.

---

### Task 1: Cost Model

**Files:**
- Create: `bot/cost_model.py`
- Modify: `bot/models.py`
- Test: `tests/test_cost_model.py`

- [ ] Write tests for market order fill simulation using book levels, fallback spread/slippage, maker/taker fee selection, and funding cost.
- [ ] Implement `OrderBook`, `FeeRates`, `FillCost`, and `CostModel`.
- [ ] Verify `tests.test_cost_model` passes.

### Task 2: Paper Broker Integration

**Files:**
- Modify: `bot/paper_broker.py`
- Modify: `bot/runner.py`
- Test: `tests/test_risk_broker.py`, `tests/test_strategy_loop.py`

- [ ] Write tests proving closed trades expose entry fee, exit fee, slippage cost, spread cost, funding cost, and net PnL after all costs.
- [ ] Inject `CostModel` into `PaperBroker`.
- [ ] Pass candidate funding rate into positions from the strategy loop.
- [ ] Verify broker and strategy loop tests pass.

### Task 3: Binance Read-Only Cost Endpoints

**Files:**
- Modify: `bot/binance_signed.py`
- Modify: `bot/binance_public.py`
- Test: `tests/test_binance_signed.py`, `tests/test_binance_public.py`

- [ ] Add tests for futures commission rate, spot trade fee, futures funding rate, and order book parsing.
- [ ] Implement read-only methods for those endpoints.
- [ ] Verify Binance client tests pass without network by using fake transports.

### Task 4: Reporting

**Files:**
- Modify: `bot/report.py`
- Modify: `bot/ui_server.py` if needed for field compatibility
- Test: `tests/test_journal_report_strategy.py`, `tests/test_ui_server.py`

- [ ] Write report tests for total gross PnL, fees, slippage, spread, funding, total cost, cost drag, and strategy grouping fallback.
- [ ] Implement the report fields while keeping existing keys compatible.
- [ ] Verify report and UI tests pass.

### Task 5: Final Verification

**Files:**
- Existing test suite

- [ ] Run `D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v`.
- [ ] Run a one-iteration paper-loop smoke test with the realistic cost model.
- [ ] Summarize which costs are directly read from Binance and which are simulated from current market data.
