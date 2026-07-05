# Altcoin Paper Bot Checkpoints

## 2026-06-20

- Current goal: build a local Binance USD-M altcoin futures paper-trading bot.
- Safety boundary: V1 is paper trading only. No API keys, no signed requests, no real account orders, no leverage changes.
- Execution mode: subagent-driven development with TDD, spec review, and code quality review per task.
- Python command: `D:\CodexTools\python\Scripts\python.exe`.
- Workspace: `C:\Users\xun\Desktop\新建文件夹`.
- Git note: `.git` exists but is not a valid repository; do not repair or delete it unless the user explicitly asks.

### Completed

- Task 1: config loader and project skeleton.
  - Files: `bot/__init__.py`, `bot/config.py`, `config.example.yaml`, `tests/test_config.py`.
  - Verified: `tests.test_config` passed 2 tests.
  - Spec review: approved.
  - Code quality review: approved.

### Completed

- Task 2: domain models and indicators.
  - Files: `bot/models.py`, `bot/indicators.py`, `tests/test_models_indicators.py`.
  - Local verification after quality fixes: `tests.test_config tests.test_models_indicators` passed 12 tests.
  - Spec review: approved.
  - Code quality review: approved after fixes.
  - Fixes made:
    - `atr()` should return `0.0` for `lookback <= 0`.
    - `atr()` uses the candle before the selected window as previous close when available.
    - Added tests for ATR edge cases, wick helpers, decimal quantity rounding, and empty candle helpers.

### Completed

- Task 3: Binance public client.
  - Scope: public market-data REST only.
  - Files: `bot/binance_public.py`, `tests/test_binance_public.py`.
  - Safety boundary: no signed endpoints, no API key handling, no real orders.
  - Local verification after fixes: `tests.test_config tests.test_models_indicators tests.test_binance_public` passed 15 tests.
  - Spec review: approved.
  - Code quality review: approved after tightening URL query tests.

### Completed

- Task 4: scanner and market regime.
  - Files: `bot/scanner.py`, `bot/market_regime.py`, `tests/test_scanner_regime.py`.
  - Scope: build altcoin candidates and classify broad market regime.
  - Implementation returned `DONE_WITH_CONCERNS`.
  - Local verification after all fixes: `tests.test_config tests.test_models_indicators tests.test_binance_public tests.test_scanner_regime` passed 21 tests.
  - Clarified regime boundary: ordinary broad strength should return `STRONG`; `UPSIDE_SQUEEZE` is reserved for more extreme positive pressure.
  - Spec review: issues found.
  - Spec review after fixes: approved.
  - Code quality review: approved after adding scanner metric/sorting/limit tests and guarding `candidate_limit <= 0`.

### Completed

- Task 5: entry modes, narrative basket, crowding, and scoring.
  - Files: `bot/entry_modes.py`, `bot/narrative_basket.py`, `bot/crowding.py`, `bot/scoring.py`, `tests/test_scoring_stack.py`.
  - Scope: strategy signal scoring only; no order execution.
  - Implementation returned DONE.
  - Initial local verification: `tests.test_config tests.test_models_indicators tests.test_binance_public tests.test_scanner_regime tests.test_scoring_stack` passed 25 tests.
  - Spec review: issues found.
  - Spec review after fixes: approved.
  - Code quality review: issues found.
  - Local verification after quality fixes: `tests.test_config tests.test_models_indicators tests.test_binance_public tests.test_scanner_regime tests.test_scoring_stack` passed 37 tests.
  - Code quality review after fixes: approved.

### In Progress

- Task 6: risk manager and paper broker.
  - Files: `bot/risk.py`, `bot/paper_broker.py`, `tests/test_risk_broker.py`.
  - Scope: position sizing, risk circuit breakers, and local simulated fills only.
  - Implementation returned DONE.
  - Local verification: `tests.test_config tests.test_models_indicators tests.test_binance_public tests.test_scanner_regime tests.test_scoring_stack tests.test_risk_broker` passed 40 tests.
  - Spec review: approved.
  - Code quality review: issues found.
  - Current quality fix request sent to worker:
    - Fix cash double-counting of entry fee in `PaperBroker.close_position()`.
    - Reject duplicate symbol opens and invalid direction/quantity/price/stop inputs.
    - Add `RiskManager.size_position()` guards for invalid equity, entry price, leverage, and risk pct.
    - Check max notional again after rounding.
    - Add tests for exact cash/PnL, short close, duplicate open, no-position close, invalid inputs, min notional, step rounding, and max leverage cap.
  - Quality fixes implemented.
  - Local verification after quality fixes: `tests.test_config tests.test_models_indicators tests.test_binance_public tests.test_scanner_regime tests.test_scoring_stack tests.test_risk_broker` passed 48 tests.
  - Code quality re-review: one remaining issue.
  - Current fix request sent to worker:
    - `PaperBroker.close_position()` should reject `price <= 0` with `ValueError`.
    - Failed close should leave the position open.
  - Final quality fix implemented.
  - Local verification after final fix: `tests.test_config tests.test_models_indicators tests.test_binance_public tests.test_scanner_regime tests.test_scoring_stack tests.test_risk_broker` passed 49 tests.
  - Final code quality re-review was blocked because subagent credits ran out; manual review confirmed the requested `close_position(price <= 0)` guard is present before position pop, and the test keeps the position open after failed close.

- Task 7: journal, report, and strategy gate.
  - Files: `bot/journal.py`, `bot/report.py`, `bot/strategy.py`, `tests/test_journal_report_strategy.py`.
  - Scope: local JSONL event storage, closed-trade summaries, and signal entry gate.
  - Execution note: implemented manually because subagent credits were exhausted.
  - TDD red: `tests.test_journal_report_strategy` failed with missing `bot.journal`.
  - Local verification: `tests.test_journal_report_strategy` passed 3 tests.
  - Related suite verification: `tests.test_config tests.test_models_indicators tests.test_binance_public tests.test_scanner_regime tests.test_scoring_stack tests.test_risk_broker tests.test_journal_report_strategy` passed 52 tests.

### In Progress

- Task 8: CLI shell for dry run and report.
  - Files: `bot/cli.py`, `tests/test_cli.py`.
  - Scope: command-line shell only; dry-run iteration 0 is a no-op.
  - Execution note: implemented manually because subagent credits were exhausted.
  - TDD red: `tests.test_cli` failed with missing `bot.cli`.
  - Local verification: `tests.test_cli` passed 2 tests.
  - Full suite verification: `unittest discover -s tests -v` passed 54 tests.

### Completed

- Task 9: dry-run scanner and replay integration.
  - Files: `bot/runner.py`, `bot/cli.py`, `tests/test_runner_integration.py`.
  - Scope: write candidate events from public-data client or deterministic replay file.
  - Execution note: implemented manually because subagent credits were exhausted.
  - TDD red: `tests.test_runner_integration` failed with missing `bot.runner`.
  - Local verification: `tests.test_runner_integration` passed 2 tests.
  - CLI regression verification: `tests.test_cli` passed 2 tests.
  - Full suite verification: `unittest discover -s tests -v` passed 56 tests.

### Final Verification

- `D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v`: passed 56 tests.
- `D:\CodexTools\python\Scripts\python.exe -m bot.cli dry-run --iterations 0`: printed `dry-run skipped; mode=paper`.
- `D:\CodexTools\python\Scripts\python.exe -m bot.cli report --journal .\data\paper\events.jsonl`: printed an empty report with `trade_count: 0`.
- Safety scan for `api_key`, `secret`, `signature`, `fapi/v1/order`, `listenKey`, and real leverage/order keywords found no real trading endpoints or account credential handling. Matches were only local `max_leverage` config/risk sizing references.
- Current implementation remains paper/public-data only: no API keys, no signed requests, no account endpoints, no real orders, no exchange leverage changes.

### Recheck 2026-06-20

- Full suite re-run: `D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v` passed 56 tests.
- CLI smoke:
  - `D:\CodexTools\python\Scripts\python.exe -m bot.cli dry-run --iterations 0` passed.
  - `D:\CodexTools\python\Scripts\python.exe -m bot.cli report --journal .\data\paper\events.jsonl` passed.
- Live public-data dry run:
  - `D:\CodexTools\python\Scripts\python.exe -m bot.cli dry-run --iterations 1 --journal .\data\paper\check-events.jsonl`
  - Result: wrote 20 local candidate events.
- Safety re-scan found no API keys, signed requests, real order endpoints, account endpoints, or exchange leverage-change calls.
- Endpoint review: `bot/binance_public.py` only uses public Binance USD-M market-data/data endpoints: `exchangeInfo`, `ticker/24hr`, `klines`, `openInterest`, `premiumIndex`, `takerlongshortRatio`, and `globalLongShortAccountRatio`.

### Task 10: full local paper strategy loop

- User request: implement the missing full loop after review found scanner-only dry run.
- Scope remains paper/public-data only: no API keys, no signed requests, no account endpoints, no real order or leverage calls.
- TDD red: added `tests/test_strategy_loop.py`; it currently fails because `bot.runner.run_replay_strategy_file` does not exist yet.
- Implemented `bot.runner.run_replay_strategy_file` to score replay candidates, apply local risk sizing, simulate open/close through `PaperBroker`, and write `candidate`, `signal`, `open_position`, and `closed_trade` JSONL events.
- Local verification: `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_strategy_loop -v` passed 1 test.
- Added a two-iteration local paper loop test; first run exposed same-symbol re-entry immediately after close.
- Fixed same-iteration re-entry by blocking symbols closed in the current loop iteration.
- Local verification: `D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_strategy_loop -v` passed 2 tests.
- Added CLI commands:
  - `paper-loop` for local in-process paper strategy loop on Binance public market data.
  - `replay-strategy` for deterministic replay open/close simulation.
- Added Chinese runbook: `docs/local-paper-runbook.md`.
- Final verification:
  - `D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v` passed 60 tests.
  - `D:\CodexTools\python\Scripts\python.exe -m bot.cli paper-loop --iterations 0` passed.
  - `D:\CodexTools\python\Scripts\python.exe -m bot.cli paper-loop --iterations 1 --journal .\data\paper\paper-loop-check-events.jsonl` passed with 20 candidates, 20 signals, 0 opens, 0 closes on the current public market snapshot.
  - `D:\CodexTools\python\Scripts\python.exe -m bot.cli report --journal .\data\paper\paper-loop-check-events.jsonl` passed.
  - Code/test/config safety scan found no API keys, signed requests, real order endpoints, account endpoints, or exchange leverage-change calls.
  - Endpoint review still shows only Binance public endpoints in `bot/binance_public.py`; `max_leverage` remains local sizing config only.

### 20 USDT one-hour paper run

- User requested a 20 USDT local paper run for about one hour.
- Created config: `config.paper-20usdt.yaml`.
- Started background command at `2026-06-20T22:48:20`:
  - `D:\CodexTools\python\Scripts\python.exe -m bot.cli paper-loop --config config.paper-20usdt.yaml --iterations 60 --journal data\paper\paper-loop-20usdt-20260620-224820.jsonl`
- PID file: `data\paper\paper-loop-20usdt-20260620-224820.pid.txt`.
- Initial status: process running, first snapshot wrote 40 events: 20 candidates and 20 signals, 0 opens, 0 closes.
- Checkpoint `2026-06-20T22:58:40`: process running, 400 events: 200 candidates and 200 signals, 0 trade events. Top signals were around score 49-51 with `entry_mode=NONE`; stderr empty.
- First run stopped early around `2026-06-20T22:57:54` because Binance public `/exchangeInfo` hit a transient SSL EOF and the loop did not catch market-data errors.
- Root cause fixed with TDD:
  - Added `tests.test_strategy_loop.StrategyLoopTests.test_paper_strategy_loop_logs_market_error_and_continues`.
  - `run_paper_strategy_loop` now writes `loop_error`, increments `loop_errors`, sleeps normally, and continues to the next iteration.
  - Verification: `D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v` passed 61 tests.
- Restarted 20 USDT one-hour run at `2026-06-20T23:10:09`.
  - Run id: `20260620-231009`.
  - PID file: `data\paper\paper-loop-20usdt-20260620-231009.pid.txt`.
  - Journal: `data\paper\paper-loop-20usdt-20260620-231009.jsonl`.
  - Initial status: 40 events: 20 candidates and 20 signals, 0 opens, 0 closes.
  - Checkpoint `2026-06-20T23:26:30`: process running, 520 events: 260 candidates and 260 signals, 0 opens, 0 closes, 0 loop errors. Highest observed signal around score 65/C, below entry threshold 70.
  - Final status `2026-06-21T00:19:43`: completed naturally.
  - Stdout summary: `{"candidates": 1200, "closed": 0, "loop_errors": 0, "opened": 0, "signals": 1200}`.
  - Report: 0 closed trades, 0 PnL, 0 fees.
  - Signal distribution: C=1, IGNORE=1199.
  - Entry mode distribution: BREAK_RETEST=6, DIRECT_BREAKOUT=33, NONE=1161.
  - Highest observed signal: `SIRENUSDT`, score 65, grade C, `DIRECT_BREAKOUT`; below the 70-point entry threshold.

### 20 USDT aggressive strategy change

- User selected the public-flow + small-account threshold approach.
- Added design note: `docs\superpowers\specs\2026-06-21-20usdt-aggressive-strategy-design.md`.
- Added config: `config.paper-20usdt-aggressive.yaml`.
- Added `BinancePublicClient.candidate_metrics(symbol)` using public endpoints only:
  - `openInterestHist` for `oi_change`
  - `takerlongshortRatio` for `taker_buy_sell_ratio`
  - `globalLongShortAccountRatio` for `long_short_ratio`
  - `premiumIndex` for `funding_rate`
- Added tests proving public metric aggregation and lower-score breakout acceptance under the aggressive config.
- Verification:
  - `D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v` passed 63 tests.
  - Code/config safety scan found no API keys, signed requests, real order endpoints, account endpoints, or exchange leverage-change calls.
  - Live public-data smoke: `paper-loop --config .\config.paper-20usdt-aggressive.yaml --iterations 1` produced 40 candidates, 40 signals, 1 local paper open, 0 loop errors.
  - Smoke opened `BICOUSDT` LONG locally with score 73/A and `DIRECT_BREAKOUT`; no real order was sent.

### Local Web UI

- User requested a UI to control the script and view收益 without asking Codex each time.
- Added `bot\ui_server.py`, a stdlib-only local Web dashboard.
- Added CLI command: `D:\CodexTools\python\Scripts\python.exe -m bot.cli ui --host 127.0.0.1 --port 8765`.
- UI capabilities:
  - Choose profile: default, 20U conservative, 20U aggressive.
  - Choose LONG/SHORT and iteration count.
  - Start/stop a local paper-loop subprocess.
  - View running state, candidates, signals, opens, closes, PnL report, open positions, top signals, recent events, stdout/stderr.
- Added tests: `tests\test_ui_server.py`.
- Verification:
  - `D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v` passed 65 tests after UI addition.
  - Started UI at `http://127.0.0.1:8765` with `pythonw.exe`; HTTP `/` returned 200 and `/api/state` returned valid JSON.
  - API start smoke via `/api/start` launched one 20U aggressive paper iteration and returned status correctly.

### Realistic Paper Account V2

- User asked whether the simulator could be more realistic.
- Added persistent local paper account snapshots:
  - File pattern: `data\paper\ui-<profile>-<run_id>.account-state.json`.
  - Fields include cash, equity, unrealized PnL, used margin, free margin, open positions, mark price, estimated liquidation price, stop distance, and liquidation distance.
- Added runner support for `paper-loop --account-state`.
- Added UI support for:
  - Cash, equity, unrealized PnL, used margin.
  - Persisted paper positions.
  - Manual close of local paper positions when the loop is stopped.
- Added `bot\account_state.py`.
- Updated docs:
  - `docs\local-paper-runbook.md`
  - `docs\superpowers\specs\2026-06-21-realistic-paper-account-v2-design.md`
  - `docs\superpowers\plans\2026-06-21-realistic-paper-account-v2.md`
- Fixed mobile layout after browser QA found narrow-screen clipping.
- Verification on `2026-06-21`:
  - `D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v`: passed 71 tests.
  - Safety scan for API keys, signed requests, real order endpoints, account endpoints, and exchange leverage calls: no matches.
  - UI HTTP `/` returned 200 and served V2 HTML.
  - UI `/api/state` returned account state.
  - UI start/stop API returned 200.
  - One 20U aggressive paper smoke iteration wrote account state and journal locally.
  - Manual close API closed the smoke-test paper position locally; current UI state after the smoke test: cash/equity `19.969004`, open positions `0`, closed trades `1`.
  - Browser screenshots written:
    - `output\playwright\dashboard-v2-final-desktop.png`
    - `output\playwright\dashboard-v2-final-mobile.png`
- Current UI process:
  - URL: `http://127.0.0.1:8765`
  - PID file: `data\paper\ui-server.pid.txt`
- Safety boundary remains unchanged: paper-only, public data only, no API keys, no signed requests, no real orders, no real leverage changes.
