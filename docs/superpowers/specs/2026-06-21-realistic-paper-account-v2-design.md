# Realistic Paper Account V2 Design

## Goal

Make the local paper-trading bot feel closer to a real Binance USD-M futures account while staying paper-only.

## Scope

This V2 adds persistent paper account state, mark-to-market PnL, margin/risk metrics, funding accrual, and UI manual close controls. It does not add API keys, signed requests, real orders, account endpoints, or exchange leverage changes.

## Account State

The paper account writes a JSON state file under `data/paper/account-state.json` by default. The file stores:

- Cash balance after realized PnL and fees.
- Open positions.
- Mark prices by symbol.
- Unrealized PnL.
- Equity.
- Used margin.
- Estimated liquidation price.
- Risk distance to stop and liquidation.
- Last update timestamp.

State is rebuilt from the active process broker state while the bot runs. UI can read it even after the current iteration completes.

## Execution Realism

The existing `PaperBroker` already simulates taker fee and slippage. V2 keeps that and adds reporting around:

- Position notional.
- Initial margin estimate using local configured leverage.
- Mark-to-market unrealized PnL.
- Liquidation estimate based on entry price and local max leverage.
- Funding accrual events for longer runs, using candidate funding rates when available.

## UI

The UI will show:

- Cash, equity, realized PnL, unrealized PnL, used margin.
- Open positions with mark price, unrealized PnL, risk distance to stop, estimated liquidation price.
- Manual close button for each open paper position.
- Current journal/report as before.

Manual close is paper-only. It appends a local `manual_close_request` or directly closes the local persisted paper position when the loop is not running.

## Safety Boundary

No real trading functionality is added. All execution remains inside the local simulation. The code must continue to pass safety scans for API keys, signed requests, real order endpoints, account endpoints, and exchange leverage-changing calls.
