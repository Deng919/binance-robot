from __future__ import annotations

import json
import math
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from bot.config import BotConfig
from bot.models import Position


def build_account_snapshot(
    cfg: BotConfig,
    cash: float,
    positions: dict[str, Position],
    mark_prices: dict[str, float],
    realized_pnl: float = 0.0,
    risk_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    position_rows = [
        position_snapshot(cfg, position, mark_prices.get(symbol, position.entry_price))
        for symbol, position in positions.items()
    ]
    unrealized = sum(row["unrealized_pnl"] for row in position_rows)
    used_margin = sum(row["used_margin"] for row in position_rows)
    equity = cash + unrealized
    snapshot = {
        "version": 2,
        "updated_at": int(time.time()),
        "cash": round(cash, 8),
        "realized_pnl": round(realized_pnl, 8),
        "realized_pnl_today": round(realized_pnl, 8),
        "unrealized_pnl": round(unrealized, 8),
        "equity": round(equity, 8),
        "used_margin": round(used_margin, 8),
        "free_margin": round(equity - used_margin, 8),
        "positions": position_rows,
    }
    if risk_state is not None:
        snapshot["risk_state"] = risk_state
    return snapshot


def position_snapshot(cfg: BotConfig, position: Position, mark_price: float) -> dict[str, Any]:
    mark = mark_price if mark_price > 0 else position.entry_price
    if position.direction == "LONG":
        unrealized = (mark - position.entry_price) * position.quantity
        liquidation = position.entry_price * (1 - 1 / cfg.max_leverage) if cfg.max_leverage > 0 else 0.0
        stop_distance = (mark - position.stop_price) / mark if mark else 0.0
        liquidation_distance = (mark - liquidation) / mark if mark else 0.0
    else:
        unrealized = (position.entry_price - mark) * position.quantity
        liquidation = position.entry_price * (1 + 1 / cfg.max_leverage) if cfg.max_leverage > 0 else 0.0
        stop_distance = (position.stop_price - mark) / mark if mark else 0.0
        liquidation_distance = (liquidation - mark) / mark if mark else 0.0
    notional = abs(mark * position.quantity)
    used_margin = notional / cfg.max_leverage if cfg.max_leverage > 0 else notional
    return {
        "symbol": position.symbol,
        "direction": position.direction,
        "quantity": position.quantity,
        "entry_price": round(position.entry_price, 12),
        "mark_price": round(mark, 12),
        "stop_price": round(position.stop_price, 12),
        "notional": round(notional, 8),
        "used_margin": round(used_margin, 8),
        "unrealized_pnl": round(unrealized, 8),
        "estimated_liquidation_price": round(max(liquidation, 0.0), 12),
        "stop_distance_pct": round(stop_distance, 8),
        "liquidation_distance_pct": round(liquidation_distance, 8),
        "opened_at": position.opened_at,
        "grade": position.grade,
        "entry_mode": position.entry_mode,
        "reference_entry_price": round(position.reference_entry_price, 12),
        "entry_fee": round(position.entry_fee, 12),
        "entry_reference_basis_cost": round(position.entry_reference_basis_cost, 12),
        "entry_slippage_cost": round(position.entry_slippage_cost, 12),
        "entry_spread_cost": round(position.entry_spread_cost, 12),
        "funding_rate": round(position.funding_rate, 12),
        "entry_order_type": position.entry_order_type,
        "entry_liquidity": position.entry_liquidity,
        "initial_quantity": round(position.initial_quantity or position.quantity, 12),
        "initial_stop_price": round(position.initial_stop_price or position.stop_price, 12),
        "partial_take_profit_done": bool(position.partial_take_profit_done),
        "breakeven_stop_set": bool(position.breakeven_stop_set),
        "highest_price": round(position.highest_price, 12),
        "lowest_price": round(position.lowest_price, 12),
    }


def save_account_snapshot(path: str | Path, snapshot: dict[str, Any]) -> None:
    state_path = Path(path)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=state_path.parent,
            prefix=f".{state_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, state_path)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def load_account_snapshot(path: str | Path) -> dict[str, Any]:
    state_path = Path(path)
    if not state_path.exists():
        return empty_account_snapshot()
    snapshot = json.loads(state_path.read_text(encoding="utf-8"))
    _validate_account_snapshot(snapshot)
    snapshot.setdefault("realized_pnl_today", float(snapshot.get("realized_pnl", 0.0)))
    for position in snapshot.get("positions", []):
        if isinstance(position, dict):
            position.setdefault("entry_reference_basis_cost", 0.0)
    return snapshot


def _validate_account_snapshot(snapshot: Any) -> None:
    if not isinstance(snapshot, dict):
        raise ValueError("account snapshot must be an object")
    version = snapshot.get("version", 2)
    if not isinstance(version, int) or isinstance(version, bool) or version != 2:
        raise ValueError(f"unsupported account snapshot version: {version!r}")
    if "cash" in snapshot:
        cash = snapshot.get("cash")
        if (
            not isinstance(cash, (int, float))
            or isinstance(cash, bool)
            or not math.isfinite(float(cash))
            or float(cash) < 0
        ):
            raise ValueError("account snapshot cash must be a finite non-negative number")
    positions = snapshot.get("positions")
    if not isinstance(positions, list) or any(not isinstance(row, dict) for row in positions):
        raise ValueError("account snapshot positions must be a list of objects")
    risk_state = snapshot.get("risk_state")
    if risk_state is not None and not isinstance(risk_state, dict):
        raise ValueError("account snapshot risk_state must be an object")


def empty_account_snapshot() -> dict[str, Any]:
    return {
        "version": 2,
        "updated_at": 0,
        "cash": 0.0,
        "realized_pnl": 0.0,
        "realized_pnl_today": 0.0,
        "unrealized_pnl": 0.0,
        "equity": 0.0,
        "used_margin": 0.0,
        "free_margin": 0.0,
        "positions": [],
        "risk_state": {},
    }
