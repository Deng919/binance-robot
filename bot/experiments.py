from __future__ import annotations

import time
import threading
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from bot.account_state import empty_account_snapshot, load_account_snapshot
from bot.config import load_config
from bot.journal import JsonlJournal
from bot.models import ClosedTrade
from bot.report import build_report
from bot.runner import run_paper_strategy_loop


_EXPERIMENT_SEGMENT_CACHE: dict[str, dict[str, dict[str, Any]]] = {}
_EXPERIMENT_ACTIVE_CACHE: dict[str, dict[str, Any]] = {}
_EXPERIMENT_PLAIN_SEGMENT_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
_EXPERIMENT_SEGMENT_CACHE_LOCK = threading.Lock()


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
    ExperimentStrategy(
        name="second_entry_trend",
        label="顺势二次入场",
        config_path="config.experiment-second-entry-trend.yaml",
    ),
)

_DEFAULT_STRATEGY_NAMES = (
    "trend_breakout",
    "range_reversion",
    "medium_term_trend",
    "second_entry_trend",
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
        journal = JsonlJournal(paths["journal"])
        if not journal.segment_paths() and not paths["account_state"].exists():
            continue
        trades: list[ClosedTrade] = []
        event_counts: Counter[str] = Counter()
        market_state: dict[str, Any] = {}
        with _EXPERIMENT_SEGMENT_CACHE_LOCK:
            journal_key = str(paths["journal"].resolve())
            segment_cache = _EXPERIMENT_SEGMENT_CACHE.setdefault(journal_key, {})
            for segment_path in journal.segment_paths():
                if segment_path == paths["journal"]:
                    stat = segment_path.stat()
                    identity = (stat.st_dev, stat.st_ino)
                    active = _EXPERIMENT_ACTIVE_CACHE.get(journal_key)
                    if active is None or active["identity"] != identity or stat.st_size < active["offset"]:
                        active = {"identity": identity, "offset": 0, "summary": _empty_experiment_summary()}
                        _EXPERIMENT_ACTIVE_CACHE[journal_key] = active
                    active["offset"] = journal.consume_plain_path(
                        segment_path,
                        lambda event: _apply_experiment_event(active["summary"], event),
                        active["offset"],
                    )
                    summary = active["summary"]
                else:
                    logical_name = segment_path.name.removesuffix(".gz")
                    if segment_path.suffix == ".gz":
                        summary = segment_cache.get(logical_name)
                        if summary is None:
                            summary = _summarize_experiment_events(journal.read_path(segment_path))
                            segment_cache[logical_name] = summary
                    else:
                        plain_key = (journal_key, logical_name)
                        stat = segment_path.stat()
                        identity = (stat.st_dev, stat.st_ino)
                        plain = _EXPERIMENT_PLAIN_SEGMENT_CACHE.get(plain_key)
                        if plain is None or plain["identity"] != identity or stat.st_size < plain["offset"]:
                            plain = {"identity": identity, "offset": 0, "summary": _empty_experiment_summary()}
                            _EXPERIMENT_PLAIN_SEGMENT_CACHE[plain_key] = plain
                        plain["offset"] = journal.consume_plain_path(
                            segment_path,
                            lambda event: _apply_experiment_event(plain["summary"], event),
                            plain["offset"],
                        )
                        summary = plain["summary"]
                event_counts.update(summary["event_counts"])
                trades.extend(summary["trades"])
                if summary["market_state"] is not None:
                    market_state = summary["market_state"]
        account = load_account_snapshot(paths["account_state"]) if paths["account_state"].exists() else empty_account_snapshot()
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


def _empty_experiment_summary() -> dict[str, Any]:
    return {"event_counts": Counter(), "trades": [], "market_state": None}


def _apply_experiment_event(summary: dict[str, Any], event: dict[str, Any]) -> None:
    event_type = str(event.get("type", "unknown"))
    data = event.get("data", {})
    data = data if isinstance(data, dict) else {}
    summary["event_counts"][event_type] += 1
    if event_type == "market_state":
        summary["market_state"] = data
    elif event_type == "closed_trade":
        try:
            summary["trades"].append(ClosedTrade(**data))
        except TypeError:
            pass


def _summarize_experiment_events(events: Any) -> dict[str, Any]:
    summary = _empty_experiment_summary()
    for event in events:
        _apply_experiment_event(summary, event)
    return summary

def experiment_strategies_asdict() -> list[dict[str, str]]:
    return [asdict(strategy) for strategy in default_experiment_strategies()]
