from __future__ import annotations

import json
import time
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from bot.account_state import empty_account_snapshot, load_account_snapshot
from bot.config import load_config
from bot.journal import JsonlJournal
from bot.models import ClosedTrade
from bot.report import build_report
from bot.runner import run_paper_strategy_loop


@dataclass(frozen=True)
class ExperimentStrategy:
    name: str
    label: str
    config_path: str
    direction: str = "AUTO"


_ALL_STRATEGIES = (
    ExperimentStrategy(
        name="trend_breakout",
        label="趋势突破",
        config_path="config.experiment-trend-breakout.yaml",
    ),
    ExperimentStrategy(
        name="break_retest",
        label="突破回踩",
        config_path="config.experiment-break-retest.yaml",
    ),
    ExperimentStrategy(
        name="range_reversion",
        label="区间反转",
        config_path="config.experiment-range-reversion.yaml",
    ),
    ExperimentStrategy(
        name="conservative_momentum",
        label="保守动量",
        config_path="config.experiment-conservative-momentum.yaml",
    ),
    ExperimentStrategy(
        name="medium_term_trend",
        label="中期趋势",
        config_path="config.paper-medium-term.yaml",
        direction="LONG",
    ),
)

_DEFAULT_STRATEGY_NAMES = (
    "trend_breakout",
    "range_reversion",
    "medium_term_trend",
)


def default_experiment_strategies() -> list[ExperimentStrategy]:
    by_name = {strategy.name: strategy for strategy in _ALL_STRATEGIES}
    return [by_name[name] for name in _DEFAULT_STRATEGY_NAMES]


def select_experiment_strategies(names: str | Sequence[str] | None = None) -> list[ExperimentStrategy]:
    if names is None or names == "" or names == "all":
        return default_experiment_strategies()
    by_name = {strategy.name: strategy for strategy in _ALL_STRATEGIES}
    requested = [item.strip() for item in names.split(",")] if isinstance(names, str) else [str(item).strip() for item in names]
    selected: list[ExperimentStrategy] = []
    for name in requested:
        if not name:
            continue
        strategy = by_name.get(name)
        if strategy is None:
            raise ValueError(f"unknown experiment strategy: {name}")
        selected.append(strategy)
    return selected


def experiment_paths(root: str | Path, strategy_name: str) -> dict[str, Path]:
    strategy_dir = Path(root) / strategy_name
    return {
        "journal": strategy_dir / "events.jsonl",
        "account_state": strategy_dir / "account-state.json",
    }


def run_experiment_loop(
    root: str | Path,
    client: Any,
    strategies: Sequence[ExperimentStrategy] | None = None,
    iterations: int = 1,
    interval_seconds: float = 300.0,
    runner: Callable[..., dict[str, int]] = run_paper_strategy_loop,
    load_config_fn: Callable[[str | Path | None], Any] = load_config,
    cost_model_factory: Callable[[Any], Any] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    selected = list(strategies or default_experiment_strategies())
    root_path = Path(root)
    sleep = sleep_fn or time.sleep
    summaries: dict[str, dict[str, Any]] = {}
    rounds = 0

    while iterations < 0 or rounds < max(0, iterations):
        for strategy in selected:
            paths = experiment_paths(root_path, strategy.name)
            journal = JsonlJournal(paths["journal"])
            try:
                cfg = load_config_fn(strategy.config_path)
                cost_model = cost_model_factory(cfg) if cost_model_factory is not None else None
                summary = runner(
                    cfg,
                    client,
                    journal,
                    iterations=1,
                    direction=strategy.direction,
                    account_state_path=paths["account_state"],
                    cost_model=cost_model,
                )
            except Exception as exc:
                summary = {"candidates": 0, "signals": 0, "opened": 0, "closed": 0, "loop_errors": 1}
                journal.write_event(
                    "experiment_error",
                    {
                        "strategy": strategy.name,
                        "error_type": type(exc).__name__,
                        "message": str(exc),
                    },
                )
            summaries[strategy.name] = summary
        rounds += 1
        if iterations < 0 or rounds < max(0, iterations):
            sleep(max(0.0, float(interval_seconds)))

    report = build_experiment_report(root_path, selected)
    return {
        "root": str(root_path),
        "rounds": rounds,
        "strategies": [
            {
                "name": strategy.name,
                "label": strategy.label,
                "summary": summaries.get(strategy.name, {}),
                "journal": str(experiment_paths(root_path, strategy.name)["journal"]),
                "account_state": str(experiment_paths(root_path, strategy.name)["account_state"]),
            }
            for strategy in selected
        ],
        "report": report,
    }


def build_experiment_report(
    root: str | Path,
    strategies: Sequence[ExperimentStrategy] | None = None,
) -> dict[str, Any]:
    root_path = Path(root)
    selected = list(strategies or default_experiment_strategies())
    rows: list[dict[str, Any]] = []

    for index, strategy in enumerate(selected):
        paths = experiment_paths(root_path, strategy.name)
        if not paths["journal"].exists() and not paths["account_state"].exists():
            continue
        events = list(_read_jsonl_events(paths["journal"]))
        trades = [
            ClosedTrade(**event["data"])
            for event in events
            if event.get("type") == "closed_trade" and isinstance(event.get("data"), dict)
        ]
        account = load_account_snapshot(paths["account_state"]) if paths["account_state"].exists() else empty_account_snapshot()
        event_counts = Counter(str(event.get("type", "unknown")) for event in events)
        market_state = next((event.get("data", {}) for event in reversed(events) if event.get("type") == "market_state"), {})
        rows.append(
            {
                "name": strategy.name,
                "label": strategy.label,
                "direction": strategy.direction,
                "config_path": strategy.config_path,
                "journal": str(paths["journal"]),
                "account_state": str(paths["account_state"]),
                "event_counts": dict(event_counts),
                "market_state": market_state if isinstance(market_state, dict) else {},
                "report": build_report(trades),
                "account": account,
                "_order": index,
            }
        )

    rows.sort(
        key=lambda row: (
            float(row["report"].get("total_net_pnl", 0.0)),
            float(row["report"].get("profit_factor", 0.0)),
            float(row["report"].get("win_rate", 0.0)),
            -float(row["report"].get("max_drawdown", 0.0)),
            -row["_order"],
        ),
        reverse=True,
    )
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
        row.pop("_order", None)
    return {
        "root": str(root_path),
        "strategies": rows,
        "best": rows[0] if rows else None,
    }


def _read_jsonl_events(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                events.append(row)
    return events


def experiment_strategies_asdict() -> list[dict[str, str]]:
    return [asdict(strategy) for strategy in default_experiment_strategies()]
