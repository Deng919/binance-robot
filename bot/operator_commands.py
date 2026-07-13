from __future__ import annotations

import json
import math
import threading
import time
import uuid
from pathlib import Path
from typing import Any


_APPEND_LOCK = threading.Lock()


def operator_commands_path(account_state_path: str | Path) -> Path:
    account_path = Path(account_state_path)
    name = account_path.name
    if name == "account-state.json":
        name = "operator-commands.jsonl"
    elif name.endswith(".account-state.json"):
        name = f"{name[:-len('.account-state.json')]}.operator-commands.jsonl"
    else:
        name = f"{account_path.stem}.operator-commands.jsonl"
    return account_path.with_name(name)


def enqueue_close_position(
    path: str | Path,
    symbol: str,
    mark_price: float | None = None,
) -> dict[str, Any]:
    normalized_symbol = str(symbol).strip().upper()
    if not normalized_symbol:
        raise ValueError("symbol is required")
    price = None if mark_price is None else float(mark_price)
    if price is not None and (not math.isfinite(price) or price <= 0):
        raise ValueError("mark_price must be positive")
    command: dict[str, Any] = {
        "id": uuid.uuid4().hex,
        "type": "close_position",
        "symbol": normalized_symbol,
        "requested_at": int(time.time() * 1000),
    }
    if price is not None:
        command["mark_price"] = price
    command_path = Path(path)
    command_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(command, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n"
    with _APPEND_LOCK:
        with command_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
    return command


def read_operator_commands(path: str | Path) -> list[dict[str, Any]]:
    command_path = Path(path)
    if not command_path.exists():
        return []
    commands: list[dict[str, Any]] = []
    for line_number, line in enumerate(command_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid operator command at line {line_number}: {exc}") from exc
        commands.append(_validated_command(row, line_number))
    return commands


def _validated_command(row: Any, line_number: int) -> dict[str, Any]:
    if not isinstance(row, dict):
        raise ValueError(f"operator command at line {line_number} must be an object")
    command_id = str(row.get("id", "")).strip()
    symbol = str(row.get("symbol", "")).strip().upper()
    command_type = str(row.get("type", ""))
    requested_at = row.get("requested_at")
    if not command_id or command_type != "close_position" or not symbol:
        raise ValueError(f"invalid operator command at line {line_number}")
    if not isinstance(requested_at, int) or isinstance(requested_at, bool) or requested_at < 0:
        raise ValueError(f"invalid operator command timestamp at line {line_number}")
    validated = dict(row)
    validated["id"] = command_id
    validated["symbol"] = symbol
    if row.get("mark_price") is not None:
        mark_price = float(row["mark_price"])
        if not math.isfinite(mark_price) or mark_price <= 0:
            raise ValueError(f"invalid operator command mark price at line {line_number}")
        validated["mark_price"] = mark_price
    return validated
