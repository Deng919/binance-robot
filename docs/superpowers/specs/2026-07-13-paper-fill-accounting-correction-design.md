# Paper Fill Accounting Correction Design

## Goal

Make every paper-trading balance, closed-trade result, report, and risk decision agree with the simulated order-book fill prices. Preserve the strategy reference prices as diagnostics without allowing the candle-to-book price gap to disappear from PnL.

## Root Cause

`PaperBroker` stores order-book fills in `Position.entry_price` and `ClosedTrade.exit_price`, but currently computes `gross_pnl` from `reference_entry_price` and the requested exit price. `CostModel` records only book-mid-to-fill spread and slippage. The reference-price-to-book-mid movement is therefore omitted.

For the reproduced BUSUSDT long trade, the current records report a positive net result even though the simulated buy fill is above the simulated sell fill. The cash balance, daily loss state, consecutive-loss state, reports, and future position sizing all inherit that error.

## Accounting Model

Keep reference-based gross PnL so the report can distinguish strategy movement from execution drag, but add a signed `reference_basis_cost` to every fill:

- BUY: `(book_mid - reference_price) * quantity`
- SELL: `(reference_price - book_mid) * quantity`

For an order-book market fill:

```text
reference_basis_cost + spread_cost + slippage_cost
    = adverse signed movement from reference price to fill price
```

The basis component is intentionally signed. A favorable reference-to-book movement is negative and offsets other costs; it must not be mislabeled as negative slippage.

At close:

```text
gross_pnl = directional(reference_exit - reference_entry) * quantity
total_cost = fees + funding_cost + reference_basis_cost + spread_cost + slippage_cost
net_pnl = gross_pnl - total_cost
```

The required invariant is that `net_pnl` equals fill-to-fill PnL less fees and funding. For a long:

```text
net_pnl = (exit_fill - entry_fill) * quantity - fees - funding_cost
```

The short formula is the directional mirror. Fallback fills remain unchanged because their existing spread and slippage components already span reference price to fill price; their basis cost is zero. Limit fills also have zero basis cost.

## Data Model and Partial Closes

Add `reference_basis_cost` to `FillCost`. Add `entry_reference_basis_cost` to `Position`, persist it in account snapshots, and restore it with a zero default for backward compatibility. Add `reference_basis_cost` to `ClosedTrade` and include it in `total_cost` and reports.

On partial close, allocate entry fee, entry basis cost, entry spread, and entry slippage in proportion to the closed quantity. Subtract the allocated values from the remaining position. The sum of all partial and final closed trades must equal the result of closing the original quantity at the same fills.

## Reporting and Risk Behavior

Reports retain existing `gross_pnl`, `net_pnl`, `fees`, `spread_cost`, `slippage_cost`, `funding_cost`, and `total_cost` fields, and gain `reference_basis_cost`. UI and JSONL readers continue to accept older rows where the new field is absent.

`PaperBroker.cash` changes only by corrected net PnL. `RiskManager.record_closed_trade` continues consuming `trade.net_pnl`, so daily loss, consecutive losses, cooldowns, rankings, and later position sizing automatically follow corrected results.

## Historical Data Decision

Existing paper results are contaminated and will not be mixed with corrected results. During deployment:

1. Stop the main paper and experiment services.
2. Record service state and open positions.
3. Copy all paper account snapshots and journals into a timestamped, read-only backup under `/opt/binance-bot/deploy/backups/paper-accounting-reset-<UTC>/`.
4. Reset the main and every enabled experiment paper account to 40 USDT with no positions and fresh journals.
5. Start the services and verify that every new account reports 40 USDT, zero positions, zero realized PnL, and healthy risk state.

Old data remains available for audit only. It is not rewritten because historical book-mid values were not stored, so exact decomposition of basis, spread, and slippage cannot be reconstructed reliably.

## Failure Handling

Deployment is atomic from the services' perspective: services stay stopped while code/configuration and fresh state are installed. If code validation, state reset, or service startup fails, restore the complete archived data and previous application version before restarting services.

No live-order capability is added. The change affects only paper accounting.

## Verification

Tests must cover:

- the exact BUSUSDT long anomaly;
- the mirrored short case;
- favorable reference-to-book movement;
- reference price equal to book mid;
- fallback and limit fills;
- multi-level and insufficient-depth order books;
- partial plus final close allocation;
- account snapshot save/restore compatibility;
- `gross_pnl - total_cost == net_pnl`;
- fill-to-fill net PnL equivalence;
- broker cash and risk win/loss state using corrected net PnL;
- report aggregation of the new component and legacy-row compatibility.

Local acceptance requires the focused tests and complete suite to pass. VPS acceptance requires clean 40 USDT paper accounts, active services, no new warnings, and a smoke trade whose journal/account arithmetic satisfies the invariants.
