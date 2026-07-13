from __future__ import annotations

import json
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
            _profit_factor_value(row["report"]),
            row["report"].get("trade_count", 0),
        ),
        reverse=True,
    )
    return rows


def run_walk_forward_file(
    cfg: BotConfig,
    path: str | Path,
    min_entry_scores: list[int],
    directions: list[str],
    train_window: int,
    test_window: int,
    step: int | None = None,
    min_oos_trades: int = 30,
) -> dict[str, Any]:
    if train_window <= 0:
        raise ValueError("train_window must be positive")
    if test_window <= 0:
        raise ValueError("test_window must be positive")
    selected_step = step if step is not None else test_window
    if selected_step <= 0:
        raise ValueError("step must be positive")

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    total_bars = _replay_bar_count(data)
    warmup_bars = max(61, int(cfg.market_data_limit))
    windows: list[dict[str, Any]] = []
    out_of_sample_trades: list[ClosedTrade] = []

    start = 0
    while start + train_window + test_window <= total_bars:
        train_start = start
        train_end = start + train_window
        test_start = train_end
        test_end = test_start + test_window
        warmup_start = max(0, test_start - warmup_bars)
        train_data = _slice_replay_data(data, train_start, train_end)
        test_data = _slice_replay_data(data, warmup_start, test_end)
        test_start_times, test_end_times = _window_boundary_times(data, test_start, test_end)

        with tempfile.TemporaryDirectory() as tmp:
            train_path = Path(tmp) / "train.json"
            test_path = Path(tmp) / "test.json"
            train_path.write_text(json.dumps(train_data), encoding="utf-8")
            test_path.write_text(json.dumps(test_data), encoding="utf-8")

            train_rows = run_parameter_scan_file(cfg, train_path, min_entry_scores, directions)
            best = train_rows[0] if train_rows else {"config": {}, "report": build_report([])}
            test_trades = _run_replay_and_collect_trades(
                replace(cfg, min_entry_score=int(best["config"].get("min_entry_score", cfg.min_entry_score))),
                test_path,
                direction=str(best["config"].get("direction", "AUTO")),
            )
            test_trades = _filter_out_of_sample_trades(test_trades, test_start_times, test_end_times)

        out_of_sample_trades.extend(test_trades)
        test_report = build_report(test_trades)
        windows.append(
            {
                "index": len(windows),
                "train": {
                    "start_index": train_start,
                    "end_index": train_end,
                    "best_config": best["config"],
                    "best_report": best["report"],
                    "candidate_count": len(train_rows),
                },
                "test": {
                    "start_index": test_start,
                    "end_index": test_end,
                    "warmup_start_index": warmup_start,
                    "report": test_report,
                },
            }
        )
        start += selected_step

    aggregate = build_report(out_of_sample_trades)
    positive_windows = sum(1 for window in windows if window["test"]["report"].get("total_net_pnl", 0.0) > 0)
    negative_windows = sum(1 for window in windows if window["test"]["report"].get("total_net_pnl", 0.0) < 0)
    verdict = _walk_forward_verdict(aggregate, positive_windows, negative_windows, min_oos_trades)
    return {
        "config_space": {
            "min_entry_scores": [int(value) for value in min_entry_scores],
            "directions": directions,
        },
        "diagnostics": {
            "total_bars": total_bars,
            "train_window": train_window,
            "test_window": test_window,
            "warmup_bars": warmup_bars,
            "step": selected_step,
            "window_count": len(windows),
            "min_oos_trades": min_oos_trades,
            "positive_oos_windows": positive_windows,
            "negative_oos_windows": negative_windows,
        },
        "windows": windows,
        "aggregate": aggregate,
        "verdict": verdict,
    }


def _run_replay_and_collect_trades(cfg: BotConfig, path: Path, direction: str) -> list[ClosedTrade]:
    with tempfile.TemporaryDirectory() as tmp:
        journal = JsonlJournal(Path(tmp) / "events.jsonl")
        run_replay_strategy_file(cfg, path, journal, direction=direction)
        return [
            ClosedTrade(**event["data"])
            for event in journal.read_events()
            if event.get("type") == "closed_trade"
        ]


def _replay_bar_count(data: dict[str, Any]) -> int:
    candles = data.get("candles") or {}
    if not isinstance(candles, dict) or not candles:
        return 0
    return max((len(rows) for rows in candles.values() if isinstance(rows, list)), default=0)


def _window_boundary_times(
    data: dict[str, Any],
    start: int,
    end: int,
) -> tuple[dict[str, int], dict[str, int]]:
    start_times: dict[str, int] = {}
    end_times: dict[str, int] = {}
    candles = data.get("candles") or {}
    if not isinstance(candles, dict):
        return start_times, end_times
    for symbol, rows in candles.items():
        if not isinstance(rows, list) or start >= len(rows) or end <= start:
            continue
        last_index = min(end, len(rows)) - 1
        start_times[str(symbol)] = _row_open_time(rows[start])
        end_times[str(symbol)] = _row_open_time(rows[last_index])
    return start_times, end_times


def _filter_out_of_sample_trades(
    trades: list[ClosedTrade],
    start_times: dict[str, int],
    end_times: dict[str, int],
) -> list[ClosedTrade]:
    return [
        trade
        for trade in trades
        if trade.symbol in start_times
        and start_times[trade.symbol] <= trade.opened_at <= end_times[trade.symbol]
    ]


def _slice_replay_data(data: dict[str, Any], start: int, end: int) -> dict[str, Any]:
    sliced = dict(data)
    candles = data.get("candles") or {}
    sliced["candles"] = {
        symbol: rows[start:end]
        for symbol, rows in candles.items()
        if isinstance(rows, list)
    }
    sliced["metrics_history"] = _slice_metrics_history(data.get("metrics_history"), sliced["candles"])
    if isinstance(data.get("ticker_history"), dict):
        sliced["ticker_history"] = _slice_metrics_history(data.get("ticker_history"), sliced["candles"])
    else:
        sliced.pop("ticker_history", None)
    return sliced


def _slice_metrics_history(history: Any, candles_by_symbol: dict[str, list[Any]]) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(history, dict):
        return {}
    sliced: dict[str, list[dict[str, Any]]] = {}
    for symbol, rows in history.items():
        candles = candles_by_symbol.get(symbol, [])
        if not candles or not isinstance(rows, list):
            continue
        start_time = _row_open_time(candles[0])
        end_time = _row_open_time(candles[-1])
        selected = [
            row
            for row in rows
            if isinstance(row, dict) and start_time <= _metric_timestamp(row) <= end_time
        ]
        if selected:
            sliced[symbol] = selected
    return sliced


def _row_open_time(row: Any) -> int:
    try:
        return int(float(row[0]))
    except (TypeError, ValueError, IndexError):
        return 0


def _metric_timestamp(row: dict[str, Any]) -> int:
    try:
        return int(float(row.get("timestamp")))
    except (TypeError, ValueError):
        return 0


def _walk_forward_verdict(
    aggregate: dict[str, Any],
    positive_windows: int,
    negative_windows: int,
    min_oos_trades: int,
) -> str:
    if aggregate.get("trade_count", 0) < min_oos_trades:
        return "INSUFFICIENT_SAMPLE"
    if (
        aggregate.get("total_net_pnl", 0.0) > 0
        and _profit_factor_value(aggregate) >= 1.0
        and positive_windows >= negative_windows
    ):
        return "PASS"
    return "FAIL"


def _profit_factor_value(report: dict[str, Any]) -> float:
    try:
        return float(report.get("profit_factor", 0.0))
    except (TypeError, ValueError):
        return 0.0


def parse_int_list(text: str) -> list[int]:
    return [int(part.strip()) for part in text.split(",") if part.strip()]


def parse_direction_list(text: str) -> list[str]:
    allowed = {"LONG", "SHORT", "AUTO"}
    directions = [part.strip().upper() for part in text.split(",") if part.strip()]
    invalid = [direction for direction in directions if direction not in allowed]
    if invalid:
        raise ValueError(f"invalid directions: {', '.join(invalid)}")
    return directions or ["AUTO"]
