from __future__ import annotations

import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from bot.config import BotConfig
from bot.journal import JsonlJournal
from bot.models import ClosedTrade
from bot.report import build_report
from bot.runner import run_replay_strategy_file


def run_parameter_scan_file(
    cfg: BotConfig,
    path: str | Path,
    min_entry_scores: list[int],
    directions: list[str],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for min_entry_score in min_entry_scores:
        cfg_variant = replace(cfg, min_entry_score=int(min_entry_score))
        for direction in directions:
            with tempfile.TemporaryDirectory() as tmp:
                journal_path = Path(tmp) / "events.jsonl"
                journal = JsonlJournal(journal_path)
                run_replay_strategy_file(cfg_variant, path, journal, direction=direction)
                trades = [
                    ClosedTrade(**event["data"])
                    for event in journal.read_events()
                    if event.get("type") == "closed_trade"
                ]
            report = build_report(trades)
            rows.append(
                {
                    "config": {
                        "min_entry_score": int(min_entry_score),
                        "direction": direction,
                    },
                    "report": report,
                }
            )
    rows.sort(
        key=lambda row: (
            row["report"].get("total_net_pnl", 0.0),
            row["report"].get("profit_factor", 0.0),
            row["report"].get("trade_count", 0),
        ),
        reverse=True,
    )
    return rows


def parse_int_list(text: str) -> list[int]:
    return [int(part.strip()) for part in text.split(",") if part.strip()]


def parse_direction_list(text: str) -> list[str]:
    allowed = {"LONG", "SHORT", "AUTO"}
    directions = [part.strip().upper() for part in text.split(",") if part.strip()]
    invalid = [direction for direction in directions if direction not in allowed]
    if invalid:
        raise ValueError(f"invalid directions: {', '.join(invalid)}")
    return directions or ["AUTO"]
