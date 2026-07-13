# Trading Integrity Hardening Design

## Goal

Make paper-trading results, replay validation, risk state, and operator actions internally consistent before any strategy result is used to justify real-money trading. This design complements the existing paper-fill accounting and completed-4h-trend-filter designs.

## Delivery Units

The work is split into four independently testable units and delivered in this order:

1. Correct fill accounting and pre-trade risk from reference price through simulated fill.
2. Make replay and walk-forward validation chronological, conservative, and warm-up aware.
3. Make account/config persistence fail closed and prevent UI/service concurrent writes.
4. Add the completed-candle 4h trend filter to new main-strategy direct-breakout entries.

Each unit must pass focused tests and the full suite before the next unit starts. No live-order capability is introduced.

## Unit 1: Accounting and Entry Risk

Use the accounting model defined in `2026-07-13-paper-fill-accounting-correction-design.md`. The simulated fill remains the source of truth for cash, net PnL, stop risk, daily loss, consecutive losses, and reporting. Reference prices remain diagnostics.

Before opening a position, compute quantity from the reference setup and then revalidate the resulting fill-to-stop risk after the order-book preview. Reject the entry when fill-to-stop loss plus entry/estimated exit fees exceeds the per-trade risk budget. If a strategy configured for realistic book execution cannot obtain a usable order book, reject the entry rather than falling back to an unverifiable fill.

## Unit 2: Replay and Walk-Forward Correctness

Replay must process every candle in chronological event order:

1. A signal may only use candles closed before the simulated decision time.
2. A position opened at a candle boundary becomes exposed from the following candle onward.
3. That following candle must never be skipped for stop, target, or trailing-stop processing.
4. Symbols and candidates used in a replay window must be derived only from information available by that window, not from a final ticker snapshot.

When one OHLC candle touches both an active stop and target and no lower-timeframe path is available, use the conservative outcome: stop before target for both long and short. This applies to initial targets, partial targets, breakeven stops, and final targets.

Walk-forward test slices receive a read-only warm-up prefix sufficient for scanner indicators while metrics include only trades whose entry time falls inside the test slice. Defaults must produce at least one evaluable bar after warm-up. A no-loss sample has infinite profit factor when gross profit is positive; a no-trade sample remains insufficient.

## Unit 3: Persistence and Operator Safety

### Strict configuration

An explicitly requested missing or unreadable YAML file is fatal. Empty YAML may use documented defaults only when the file exists. Unknown keys remain fatal.

### Atomic account snapshots

Write account state to a temporary file in the same directory, flush and sync it, then atomically replace the destination. Preserve valid zero cash. Invalid top-level fields, malformed positions, or impossible numeric values must raise a descriptive load error instead of silently resetting or dropping data.

Persist all data that changes future trading behavior, including position high/low watermarks, risk state, cooldown timestamps, and the new accounting fields. Older snapshots receive explicit backward-compatible defaults.

### Single writer

The paper service is the sole writer of the active main account and journal. The UI may request a manual close through a command file/queue that the paper loop consumes between iterations; it must not directly rewrite the account snapshot or append a synthetic close to the active journal. Requests use millisecond timestamps and unique IDs, and processing is idempotent.

If the paper service is unavailable, the UI reports the request as pending; it does not perform an out-of-band close. UI status must detect the externally managed systemd service or clearly report that local process ownership is unknown.

### Journal/snapshot consistency

Snapshot writes include the last applied event/request ID. On restart, command requests already reflected by that ID are not replayed. Journal append remains append-only; account state is the authoritative open-position snapshot.

## Unit 4: Completed 4h Context

Implement `2026-07-13-direct-breakout-4h-trend-filter-design.md`. Only completed 4h candles are analyzed, unavailable context rejects the affected new direct-breakout entry, and existing positions remain manageable without the filter.

The live position `opened_at` timestamp records the actual simulated fill time, not the source signal candle. Position management must not apply pre-entry extrema from a partially formed candle.

## Additional Risk Corrections

Daily loss protection compares current marked equity with start-of-day equity, so unrealized losses can halt new entries. Partial profitable exits do not clear a consecutive-loss streak until the complete position outcome is known. Portfolio notional uses current mark prices where available.

The account snapshot field currently named `realized_pnl` is retained for compatibility but documented and exposed as `realized_pnl_today`; lifetime realized PnL is derived from cash minus initial capital and external cash flows. Reporting must not count every partial exit as an independent completed position.

## Deployment and Data Boundary

The existing contaminated paper results are archived and new accounting-era journals start from clean 40 USDT accounts as specified in the accounting design. Code, configuration, and state reset are deployed while paper and experiment writers are stopped. All enabled experiment accounts are discovered from configuration/directories at deployment time rather than assumed from a fixed count.

The UI, paper loop, experiment loop, and maintenance units are restarted when their loaded code changes. Rollback restores both the previous application tree and the matching archived state; code and state from different accounting eras are never mixed.

## Acceptance Criteria

- Fill-to-fill PnL, cash, reports, and risk state satisfy the same arithmetic invariants.
- Post-fill stop risk cannot exceed the configured per-trade budget after estimated costs.
- Replay catches a stop on the first candle after entry and resolves ambiguous candles conservatively.
- Walk-forward defaults can produce signals after warm-up and never use future universe data.
- Zero cash survives restart; missing config and malformed snapshots stop the process safely.
- UI manual-close requests cannot race the paper service or erase risk state.
- Restart preserves trailing-stop watermarks and cooldown state.
- Main direct breakouts use only completed 4h context; other strategies retain configured behavior.
- Focused tests, the full local suite, deployment smoke checks, and post-deployment journal invariants all pass.

## Real-Money Gate

Completion of these repairs does not by itself approve real-money trading. After deployment, the corrected strategy must collect at least 30 out-of-sample closed positions with positive net return, profit factor at least 1, bounded drawdown, and no accounting/state invariant violations. Any future live-order implementation requires a separate design, isolated credentials, exchange-side limits, and an explicit user decision.
