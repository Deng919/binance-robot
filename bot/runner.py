from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, fields, replace
from pathlib import Path
from typing import Any, Callable

from bot.account_state import build_account_snapshot, load_account_snapshot, save_account_snapshot
from bot.config import BotConfig
from bot.cost_model import CostModel
from bot.entry_modes import (
    break_retest_long,
    break_retest_short,
    direct_breakout_long,
    direct_breakout_short,
    range_reversion_long,
    range_reversion_short,
)
from bot.indicators import atr
from bot.journal import JsonlJournal
from bot.market_data import load_live_market
from bot.market_data import tradable_symbols
from bot.market_regime import classify_market_regime
from bot.medium_term import (
    MediumTermAnalysis,
    analyze_medium_term_candidate,
    build_medium_term_entry_signal,
    rank_medium_term_candidates,
)
from bot.models import Candle, Candidate, Direction, MarketSnapshot, Position, SymbolFilter, TradeSignal
from bot.narrative_basket import mark_basket_leaders
from bot.operator_commands import operator_commands_path, read_operator_commands
from bot.paper_broker import PaperBroker
from bot.risk import RiskManager
from bot.scanner import build_candidates
from bot.scoring import score_candidate
from bot.second_entry import second_entry_structure_stop, second_entry_trend_long, second_entry_trend_short
from bot.strategy import signal_reject_reason
from bot.trend_context import (
    TrendContext,
    TrendContextLoader,
    analyze_completed_trend,
    completed_candles,
)


def run_dry_scan(cfg: BotConfig, client: Any, journal: JsonlJournal, iterations: int) -> int:
    total = 0
    for _ in range(iterations):
        filters, tickers, candles_by_symbol = load_live_market(cfg, client)
        candidates = build_candidates(cfg, filters, tickers, candles_by_symbol)
        for candidate in candidates:
            journal.write_event(
                "candidate",
                {
                    "symbol": candidate.symbol,
                    "change_5m": candidate.change_5m,
                    "change_15m": candidate.change_15m,
                    "volume_ratio_5m": candidate.volume_ratio_5m,
                    "quote_volume_24h": candidate.quote_volume_24h,
                },
            )
        total += len(candidates)
    return total


def run_replay_file(cfg: BotConfig, path: str | Path, journal: JsonlJournal) -> int:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    filters, tickers, candles_by_symbol = _parse_replay_market_data(data)
    candidates = build_candidates(cfg, filters, tickers, candles_by_symbol)
    for candidate in candidates:
        journal.write_event("candidate", _candidate_event(candidate))
    return len(candidates)


def run_replay_strategy_file(
    cfg: BotConfig,
    path: str | Path,
    journal: JsonlJournal,
    direction: Direction | str = "LONG",
) -> int:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    filters, tickers, full_candles_by_symbol = _parse_replay_market_data(data)
    broker = PaperBroker(cfg)
    risk = RiskManager(cfg)
    closed_count = 0
    max_steps = max((len(candles) for candles in full_candles_by_symbol.values()), default=0)
    market_regime_override = data.get("market_regime")

    for step in range(2, max_steps):
        visible_candles_by_symbol = {
            symbol: candles[: step + 1]
            for symbol, candles in full_candles_by_symbol.items()
            if len(candles) > step
        }
        risk.ensure_day(_latest_day_bucket(visible_candles_by_symbol), broker.mark_to_market_equity(_latest_mark_prices(visible_candles_by_symbol)))
        closed, closed_symbols, _ = _update_open_positions(cfg, broker, risk, journal, visible_candles_by_symbol, client=None)
        closed_count += closed

        signal_candles_by_symbol = _closed_signal_candles_by_symbol(visible_candles_by_symbol)
        step_tickers = _replay_tickers_for_signal_candles(data, tickers, signal_candles_by_symbol)
        candidates = build_candidates(cfg, filters, step_tickers, signal_candles_by_symbol)
        candidates = _apply_candidate_metrics(candidates, _replay_metrics_for_signal_candles(data, signal_candles_by_symbol))
        market_regime = market_regime_override or _infer_candidate_regime(
            candidates,
            btc_candles=signal_candles_by_symbol.get("BTCUSDT"),
            eth_candles=signal_candles_by_symbol.get("ETHUSDT"),
        )
        journal.write_event(
            "market_state",
            {
                "market_regime": market_regime,
                "candidate_count": len(candidates),
                "direction": direction,
            },
        )
        risk_equity = broker.mark_to_market_equity(_latest_mark_prices(visible_candles_by_symbol))

        for candidate in candidates:
            if candidate.symbol in broker.positions or candidate.symbol in closed_symbols:
                continue
            candles = signal_candles_by_symbol.get(candidate.symbol, [])
            symbol_filter = filters.get(candidate.symbol)
            if symbol_filter is None or not candles:
                continue
            journal.write_event("candidate", _candidate_event(candidate))
            signal = _first_tradeable_signal(cfg, candidate, candles, direction, market_regime)
            trend_context = _replay_direct_breakout_trend_context(
                cfg,
                data,
                candidate.symbol,
                candles[-1].open_time,
            )
            signal_event = asdict(signal)
            if signal.entry_mode == "DIRECT_BREAKOUT" and trend_context is not None:
                signal_event["direct_breakout_trend"] = asdict(trend_context)
            journal.write_event("signal", signal_event)
            reject_reason = signal_reject_reason(cfg, signal, market_regime)
            if reject_reason is not None:
                journal.write_event("signal_reject", _signal_reject_event(signal, market_regime, reject_reason))
                continue
            trend_reject = _direct_breakout_trend_reject_reason(cfg, signal, trend_context)
            if trend_reject is not None:
                journal.write_event(
                    "signal_reject",
                    _signal_reject_event(
                        signal,
                        market_regime,
                        trend_reject,
                        direct_breakout_trend=trend_context,
                    ),
                )
                continue
            if not risk.can_open_new_position(
                risk_equity,
                list(broker.positions.values()),
                day_bucket=risk.day_bucket,
                direction=signal.direction,
            ):
                journal.write_event("risk_reject", {"symbol": candidate.symbol, "reason": "risk_circuit_or_position_limit"})
                continue
            quantity = risk.size_position(
                risk_equity,
                signal,
                symbol_filter,
                open_positions=list(broker.positions.values()),
                mark_prices=_latest_mark_prices(visible_candles_by_symbol),
            )
            if quantity <= 0:
                journal.write_event("risk_reject", {"symbol": candidate.symbol, "reason": "position_size_zero"})
                continue
            cost_reject = _cost_risk_reject(
                cfg,
                broker.cost_model,
                signal,
                quantity,
                order_book=None,
                risk_budget=risk.available_risk_budget(
                    risk_equity,
                    signal,
                    list(broker.positions.values()),
                ),
            )
            if cost_reject is not None:
                journal.write_event("risk_reject", cost_reject)
                continue
            position = broker.open_position(
                signal.symbol,
                signal.direction,
                quantity=quantity,
                price=signal.entry_price,
                stop_price=signal.stop_price,
                grade=signal.score.grade,
                entry_mode=signal.entry_mode,
                timestamp=visible_candles_by_symbol[candidate.symbol][-1].open_time,
                funding_rate=candidate.funding_rate,
            )
            risk.mark_position_opened()
            journal.write_event("open_position", asdict(position))
            first_bar_closed, _, _ = _update_open_positions(
                cfg,
                broker,
                risk,
                journal,
                {candidate.symbol: [visible_candles_by_symbol[candidate.symbol][-1]]},
                client=None,
                include_open_candle=True,
            )
            closed_count += first_bar_closed

    for symbol, position in list(broker.positions.items()):
        candles = full_candles_by_symbol.get(symbol, [])
        if not candles:
            continue
        latest = candles[-1]
        trade = broker.close_position(symbol, price=latest.close, reason="MANUAL", timestamp=latest.open_time)
        _mark_trade_result(risk, trade)
        journal.write_event("closed_trade", asdict(trade))
        closed_count += 1

    return closed_count


def run_medium_term_scan(cfg: BotConfig, client: Any) -> list[dict[str, Any]]:
    filters = client.exchange_filters()
    tickers = client.tickers_24h()
    symbols = tradable_symbols(cfg, filters, tickers, limit=cfg.medium_term_candidate_limit)
    candles_by_symbol = {
        symbol: client.klines(symbol, cfg.medium_term_interval, cfg.medium_term_kline_limit)
        for symbol in symbols
    }
    rows = rank_medium_term_candidates(cfg, filters, tickers, candles_by_symbol)
    return [asdict(row) for row in rows]


def run_medium_term_replay_file(cfg: BotConfig, path: str | Path) -> list[dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    filters, tickers, candles_by_symbol = _parse_replay_market_data(data)
    rows = rank_medium_term_candidates(cfg, filters, tickers, candles_by_symbol)
    return [asdict(row) for row in rows]


def run_paper_strategy_loop(
    cfg: BotConfig,
    client: Any,
    journal: JsonlJournal,
    iterations: int,
    direction: Direction | str = "LONG",
    sleep_fn: Callable[[float], None] | None = None,
    account_state_path: str | Path | None = None,
    cost_model: CostModel | None = None,
    now_ms_fn: Callable[[], int] | None = None,
) -> dict[str, int]:
    broker = PaperBroker(cfg, cost_model=cost_model)
    risk = RiskManager(cfg)
    cooldown_until_by_symbol: dict[str, int] = {}
    stopout_count_by_symbol_day: dict[tuple[str, int], int] = {}
    applied_operator_command_ids: set[str] = set()
    current_time_ms = now_ms_fn or (lambda: int(time.time() * 1000))
    _restore_loop_account_state(
        account_state_path,
        broker,
        risk,
        stopout_count_by_symbol_day,
        applied_operator_command_ids,
        cooldown_until_by_symbol,
    )
    commands_path = operator_commands_path(account_state_path) if account_state_path is not None else None
    trend_loader = (
        TrendContextLoader(cfg, client, now_ms_fn=current_time_ms)
        if str(getattr(cfg, "direct_breakout_trend_filter_mode", "off")).lower() == "hard"
        else None
    )
    summary = {"candidates": 0, "signals": 0, "opened": 0, "closed": 0, "loop_errors": 0}
    sleep = sleep_fn or time.sleep

    for iteration_index in range(max(0, iterations)):
        try:
            filters, tickers, candles_by_symbol = load_live_market(cfg, client)
        except Exception as exc:
            journal.write_event(
                "loop_error",
                {"iteration": iteration_index + 1, "error_type": type(exc).__name__, "message": str(exc)},
            )
            summary["loop_errors"] += 1
            _save_loop_account_state(
                cfg, broker, risk, candles_by_symbol={}, account_state_path=account_state_path,
                stopout_counts=stopout_count_by_symbol_day,
                applied_operator_command_ids=applied_operator_command_ids,
                cooldown_until_by_symbol=cooldown_until_by_symbol,
            )
            if iteration_index < iterations - 1:
                sleep(float(cfg.scan_interval_seconds))
            continue
        for symbol in broker.positions:
            if symbol not in candles_by_symbol:
                candles_by_symbol[symbol] = client.klines(symbol, cfg.market_data_interval, cfg.market_data_limit)

        risk_day = int(current_time_ms()) // 86_400_000
        risk.ensure_day(risk_day, broker.mark_to_market_equity(_latest_mark_prices(candles_by_symbol)))
        _drop_old_stopout_counts(stopout_count_by_symbol_day, risk_day)
        positions_before_commands = set(broker.positions)
        operator_closed_count = _apply_operator_commands(
            cfg,
            broker,
            risk,
            journal,
            commands_path,
            applied_operator_command_ids,
            _latest_mark_prices(candles_by_symbol),
        )
        operator_closed_symbols = positions_before_commands - set(broker.positions)
        summary["closed"] += operator_closed_count

        closed_count, closed_symbols, stopped_symbols = _update_open_positions(cfg, broker, risk, journal, candles_by_symbol, client)
        closed_symbols.update(operator_closed_symbols)
        summary["closed"] += closed_count
        current_stopout_day = risk.day_bucket if risk.day_bucket is not None else _current_day_bucket()
        for symbol, closed_at in stopped_symbols.items():
            cooldown_until_by_symbol[symbol] = closed_at + cfg.cooldown_after_stop_minutes * 60_000
            day_bucket = current_stopout_day
            stopout_key = (symbol, day_bucket)
            stopout_count_by_symbol_day[stopout_key] = stopout_count_by_symbol_day.get(stopout_key, 0) + 1
        _save_loop_account_state(
            cfg, broker, risk, candles_by_symbol, account_state_path, stopout_count_by_symbol_day,
            applied_operator_command_ids,
            cooldown_until_by_symbol,
        )

        signal_candles_by_symbol = _closed_signal_candles_by_symbol(candles_by_symbol)
        candidates = build_candidates(cfg, filters, tickers, signal_candles_by_symbol)
        candidates = _enrich_live_candidates(cfg, client, candidates)
        market_regime = _infer_live_market_regime(cfg, client, candidates, signal_candles_by_symbol, tickers)
        trend_context_by_symbol = (
            trend_loader.load([candidate.symbol for candidate in candidates])
            if trend_loader is not None
            else {}
        )
        trend_fresh_count = sum(1 for context in trend_context_by_symbol.values() if not context.stale)
        trend_stale_count = sum(1 for context in trend_context_by_symbol.values() if context.stale)
        trend_missing_count = max(0, len(candidates) - len(trend_context_by_symbol)) if trend_loader is not None else 0
        medium_term_context_by_symbol = _medium_term_context_for_candidates(cfg, client, tickers, candidates)
        medium_term_by_symbol = {symbol: context[0] for symbol, context in medium_term_context_by_symbol.items()}
        journal.write_event(
            "market_state",
            {
                "market_regime": market_regime,
                "candidate_count": len(candidates),
                "direction": direction,
                "medium_term_filter": bool(getattr(cfg, "enable_medium_term_filter", False)),
                "medium_term_count": len(medium_term_by_symbol),
                "direct_breakout_trend_filter": trend_loader is not None,
                "direct_breakout_trend_fresh": trend_fresh_count,
                "direct_breakout_trend_stale": trend_stale_count,
                "direct_breakout_trend_missing": trend_missing_count,
            },
        )
        risk_equity = broker.mark_to_market_equity(_latest_mark_prices(candles_by_symbol))
        for candidate in candidates:
            if candidate.symbol in broker.positions or candidate.symbol in closed_symbols:
                continue
            candles = signal_candles_by_symbol.get(candidate.symbol, [])
            symbol_filter = filters.get(candidate.symbol)
            if symbol_filter is None or not candles:
                continue
            cooldown_until = cooldown_until_by_symbol.get(candidate.symbol, 0)
            if candles[-1].open_time < cooldown_until:
                journal.write_event(
                    "risk_reject",
                    {
                        "symbol": candidate.symbol,
                        "reason": "symbol_cooldown",
                        "cooldown_until": cooldown_until,
                    },
                )
                continue
            max_daily_stopouts = max(0, int(getattr(cfg, "max_symbol_stopouts_per_day", 0)))
            day_bucket = risk.day_bucket if risk.day_bucket is not None else _current_day_bucket()
            daily_stopouts = stopout_count_by_symbol_day.get((candidate.symbol, day_bucket), 0)
            if max_daily_stopouts > 0 and daily_stopouts >= max_daily_stopouts:
                journal.write_event(
                    "risk_reject",
                    {
                        "symbol": candidate.symbol,
                        "reason": "symbol_daily_stopout_limit",
                        "day_bucket": day_bucket,
                        "stopouts": daily_stopouts,
                        "max_symbol_stopouts_per_day": max_daily_stopouts,
                    },
                )
                continue
            journal.write_event("candidate", _candidate_event(candidate))
            summary["candidates"] += 1
            if bool(getattr(cfg, "enable_medium_term_entry", False)):
                medium_context = medium_term_context_by_symbol.get(candidate.symbol)
                signal = build_medium_term_entry_signal(
                    cfg,
                    candidate,
                    medium_context[0] if medium_context is not None else None,
                    medium_context[1] if medium_context is not None else [],
                )
                signal_market_regime = None
            else:
                signal = _first_tradeable_signal(cfg, candidate, candles, direction, market_regime)
                signal_market_regime = market_regime
            signal_event = asdict(signal)
            trend_context = trend_context_by_symbol.get(candidate.symbol)
            if signal.entry_mode == "DIRECT_BREAKOUT" and trend_context is not None:
                signal_event["direct_breakout_trend"] = asdict(trend_context)
            journal.write_event("signal", signal_event)
            summary["signals"] += 1
            reject_reason = signal_reject_reason(cfg, signal, signal_market_regime)
            if reject_reason is not None:
                journal.write_event("signal_reject", _signal_reject_event(signal, market_regime, reject_reason))
                continue
            medium_reject = (
                None
                if bool(getattr(cfg, "enable_medium_term_entry", False))
                else _medium_term_filter_reject_reason(cfg, signal, medium_term_by_symbol.get(candidate.symbol))
            )
            if medium_reject is not None:
                journal.write_event(
                    "signal_reject",
                    _signal_reject_event(
                        signal,
                        market_regime,
                        medium_reject,
                        medium_term=medium_term_by_symbol.get(candidate.symbol),
                    ),
                )
                continue
            trend_reject = _direct_breakout_trend_reject_reason(cfg, signal, trend_context)
            if trend_reject is not None:
                journal.write_event(
                    "signal_reject",
                    _signal_reject_event(
                        signal,
                        market_regime,
                        trend_reject,
                        direct_breakout_trend=trend_context,
                    ),
                )
                continue
            if not risk.can_open_new_position(
                risk_equity,
                list(broker.positions.values()),
                day_bucket=risk.day_bucket,
                direction=signal.direction,
            ):
                journal.write_event("risk_reject", {"symbol": candidate.symbol, "reason": "risk_circuit_or_position_limit"})
                continue
            quantity = risk.size_position(
                risk_equity,
                signal,
                symbol_filter,
                open_positions=list(broker.positions.values()),
                mark_prices=_latest_mark_prices(candles_by_symbol),
            )
            if quantity <= 0:
                journal.write_event("risk_reject", {"symbol": candidate.symbol, "reason": "position_size_zero"})
                continue
            entry_order_book = _safe_order_book(client, candidate.symbol)
            cost_reject = _cost_risk_reject(
                cfg,
                broker.cost_model,
                signal,
                quantity,
                order_book=entry_order_book,
                risk_budget=risk.available_risk_budget(
                    risk_equity,
                    signal,
                    list(broker.positions.values()),
                ),
                require_order_book=bool(getattr(cfg, "enable_live_costs", False)),
            )
            if cost_reject is not None:
                journal.write_event("risk_reject", cost_reject)
                continue
            position = broker.open_position(
                signal.symbol,
                signal.direction,
                quantity=quantity,
                price=signal.entry_price,
                stop_price=signal.stop_price,
                grade=signal.score.grade,
                entry_mode=signal.entry_mode,
                timestamp=int(current_time_ms()),
                funding_rate=candidate.funding_rate,
                order_book=entry_order_book,
            )
            risk.mark_position_opened()
            journal.write_event("open_position", asdict(position))
            summary["opened"] += 1
            _save_loop_account_state(
                cfg, broker, risk, candles_by_symbol, account_state_path, stopout_count_by_symbol_day,
                applied_operator_command_ids,
                cooldown_until_by_symbol,
            )

        _save_loop_account_state(
            cfg, broker, risk, candles_by_symbol, account_state_path, stopout_count_by_symbol_day,
            applied_operator_command_ids,
            cooldown_until_by_symbol,
        )
        if iteration_index < iterations - 1:
            sleep(float(cfg.scan_interval_seconds))

    return summary


def _load_live_market(
    cfg: BotConfig,
    client: Any,
) -> tuple[dict[str, SymbolFilter], list[MarketSnapshot], dict[str, list[Candle]]]:
    return load_live_market(cfg, client)


def _parse_replay_market_data(
    data: dict[str, Any],
) -> tuple[dict[str, SymbolFilter], list[MarketSnapshot], dict[str, list[Candle]]]:
    filters = {
        symbol: SymbolFilter(
            symbol=symbol,
            min_qty=float(values["min_qty"]),
            step_size=float(values["step_size"]),
            min_notional=float(values["min_notional"]),
        )
        for symbol, values in data["filters"].items()
    }
    tickers = [
        MarketSnapshot(
            symbol=row["symbol"],
            last_price=float(row["last_price"]),
            quote_volume_24h=float(row["quote_volume_24h"]),
            price_change_pct_24h=float(row["price_change_pct_24h"]),
        )
        for row in data["tickers"]
    ]
    candles_by_symbol = {
        symbol: [
            Candle(int(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5]))
            for row in rows
        ]
        for symbol, rows in data["candles"].items()
    }
    return filters, tickers, candles_by_symbol


def _replay_tickers_for_signal_candles(
    data: dict[str, Any],
    legacy_tickers: list[MarketSnapshot],
    signal_candles_by_symbol: dict[str, list[Candle]],
) -> list[MarketSnapshot]:
    history = data.get("ticker_history")
    if not isinstance(history, dict):
        return legacy_tickers
    tickers: list[MarketSnapshot] = []
    for symbol, candles in signal_candles_by_symbol.items():
        if not candles:
            continue
        row = _latest_historical_metrics(history.get(symbol), candles[-1].open_time)
        if row is None:
            continue
        try:
            tickers.append(
                MarketSnapshot(
                    symbol=symbol,
                    last_price=float(row["last_price"]),
                    quote_volume_24h=float(row["quote_volume_24h"]),
                    price_change_pct_24h=float(row["price_change_pct_24h"]),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return tickers


def _replay_direct_breakout_trend_context(
    cfg: BotConfig,
    data: dict[str, Any],
    symbol: str,
    signal_time: int,
) -> TrendContext | None:
    if str(getattr(cfg, "direct_breakout_trend_filter_mode", "off")).lower() != "hard":
        return None
    history = data.get("trend_candles")
    if not isinstance(history, dict):
        return None
    rows = history.get(symbol)
    if not isinstance(rows, list):
        return None
    try:
        candles = [
            Candle(int(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5]))
            for row in rows
        ]
        eligible = completed_candles(candles, cfg.medium_term_interval, int(signal_time))
        context = analyze_completed_trend(symbol, eligible)
        return replace(context, source="replay", stale=False) if context is not None else None
    except (TypeError, ValueError, IndexError):
        return None


def _candidate_event(candidate: Candidate) -> dict[str, Any]:
    return {
        "symbol": candidate.symbol,
        "change_5m": candidate.change_5m,
        "change_15m": candidate.change_15m,
        "volume_ratio_5m": candidate.volume_ratio_5m,
        "quote_volume_24h": candidate.quote_volume_24h,
    }


def _signal_reject_event(
    signal: TradeSignal,
    market_regime: str | None,
    reason: str,
    medium_term: MediumTermAnalysis | None = None,
    direct_breakout_trend: TrendContext | None = None,
) -> dict[str, Any]:
    event = {
        "symbol": signal.symbol,
        "reason": reason,
        "entry_mode": signal.entry_mode,
        "grade": signal.score.grade,
        "score": signal.score.total,
        "market_regime": market_regime,
    }
    if medium_term is not None:
        event["medium_term"] = {
            "trend_score": medium_term.trend_score,
            "risk_score": medium_term.risk_score,
            "total_score": medium_term.total_score,
            "action": medium_term.action,
        }
    if direct_breakout_trend is not None:
        event["direct_breakout_trend"] = asdict(direct_breakout_trend)
    return event


def _apply_candidate_metrics(candidates: list[Candidate], metrics_by_symbol: Any) -> list[Candidate]:
    if not isinstance(metrics_by_symbol, dict):
        return candidates
    candidate_fields = {field.name for field in fields(Candidate)}
    enriched: list[Candidate] = []
    for candidate in candidates:
        raw_metrics = metrics_by_symbol.get(candidate.symbol, {})
        if not isinstance(raw_metrics, dict):
            enriched.append(candidate)
            continue
        allowed_metrics = {key: value for key, value in raw_metrics.items() if key in candidate_fields and key != "symbol"}
        enriched.append(replace(candidate, **allowed_metrics))
    return enriched


def _replay_metrics_for_signal_candles(
    data: dict[str, Any],
    signal_candles_by_symbol: dict[str, list[Candle]],
) -> dict[str, dict[str, Any]]:
    metrics = _static_replay_metrics(data.get("metrics", {}))
    history = data.get("metrics_history", {})
    if not isinstance(history, dict):
        return metrics
    for symbol, candles in signal_candles_by_symbol.items():
        if not candles:
            continue
        historical = _latest_historical_metrics(history.get(symbol), candles[-1].open_time)
        if historical is None:
            continue
        merged = dict(metrics.get(symbol, {}))
        merged.update(historical)
        merged.pop("timestamp", None)
        metrics[symbol] = merged
    return metrics


def _static_replay_metrics(raw_metrics: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw_metrics, dict):
        return {}
    metrics: dict[str, dict[str, Any]] = {}
    for symbol, values in raw_metrics.items():
        if isinstance(symbol, str) and isinstance(values, dict):
            metrics[symbol] = dict(values)
    return metrics


def _latest_historical_metrics(rows: Any, timestamp: int) -> dict[str, Any] | None:
    if not isinstance(rows, list):
        return None
    selected: dict[str, Any] | None = None
    selected_timestamp = -1
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_timestamp = _safe_int(row.get("timestamp"))
        if selected_timestamp < row_timestamp <= timestamp:
            selected = row
            selected_timestamp = row_timestamp
    return dict(selected) if selected is not None else None


def _safe_int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _enrich_live_candidates(cfg: BotConfig, client: Any, candidates: list[Candidate]) -> list[Candidate]:
    enriched = mark_basket_leaders(candidates) if cfg.enable_narrative_basket_factor else list(candidates)
    if not enriched:
        return enriched
    metrics_by_symbol: dict[str, Any] = {}
    max_workers = min(8, len(enriched))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        results = executor.map(lambda candidate: (candidate.symbol, _live_candidate_metrics(client, candidate.symbol)), enriched)
        for symbol, metrics in results:
            if metrics:
                metrics_by_symbol[symbol] = metrics
    return _apply_candidate_metrics(enriched, metrics_by_symbol)


def _live_candidate_metrics(client: Any, symbol: str) -> dict[str, Any]:
    metrics_fn = getattr(client, "candidate_metrics", None)
    if metrics_fn is None:
        return {}
    try:
        metrics = metrics_fn(symbol)
    except Exception:
        return {}
    return metrics if isinstance(metrics, dict) else {}


def _medium_term_analysis_for_candidates(
    cfg: BotConfig,
    client: Any,
    tickers: list[MarketSnapshot],
    candidates: list[Candidate],
) -> dict[str, MediumTermAnalysis]:
    return {
        symbol: context[0]
        for symbol, context in _medium_term_context_for_candidates(cfg, client, tickers, candidates).items()
    }


def _medium_term_context_for_candidates(
    cfg: BotConfig,
    client: Any,
    tickers: list[MarketSnapshot],
    candidates: list[Candidate],
) -> dict[str, tuple[MediumTermAnalysis, list[Candle]]]:
    if not bool(getattr(cfg, "enable_medium_term_filter", False)) or not candidates:
        return {}
    snapshots = {ticker.symbol: ticker for ticker in tickers}
    symbols = [candidate.symbol for candidate in candidates if candidate.symbol in snapshots]
    if not symbols:
        return {}
    max_workers = min(max(1, int(getattr(cfg, "live_kline_workers", 1))), len(symbols))
    if max_workers <= 1:
        results = [
            (symbol, _safe_klines(client, symbol, cfg.medium_term_interval, cfg.medium_term_kline_limit))
            for symbol in symbols
        ]
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            results = list(
                executor.map(
                    lambda symbol: (symbol, _safe_klines(client, symbol, cfg.medium_term_interval, cfg.medium_term_kline_limit)),
                    symbols,
                )
            )

    contexts: dict[str, tuple[MediumTermAnalysis, list[Candle]]] = {}
    for symbol, candles in results:
        snapshot = snapshots.get(symbol)
        if snapshot is None or len(candles) < 30:
            continue
        contexts[symbol] = (analyze_medium_term_candidate(snapshot, candles), candles)
    return contexts


def _medium_term_filter_reject_reason(
    cfg: BotConfig,
    signal: TradeSignal,
    analysis: MediumTermAnalysis | None,
) -> str | None:
    if not bool(getattr(cfg, "enable_medium_term_filter", False)):
        return None
    if analysis is None:
        return "medium_term_missing"
    if signal.direction != "LONG":
        return "medium_term_short_not_supported"
    if (
        analysis.action != "FAVORABLE"
        or analysis.total_score < int(getattr(cfg, "medium_term_min_total_score", 70))
        or analysis.trend_score < int(getattr(cfg, "medium_term_min_trend_score", 60))
        or analysis.risk_score < int(getattr(cfg, "medium_term_min_risk_score", 55))
    ):
        return "medium_term_filter_not_favorable"
    return None


def _direct_breakout_trend_reject_reason(
    cfg: BotConfig,
    signal: TradeSignal,
    context: TrendContext | None,
) -> str | None:
    mode = str(getattr(cfg, "direct_breakout_trend_filter_mode", "off")).strip().lower()
    if mode != "hard" or signal.entry_mode != "DIRECT_BREAKOUT":
        return None
    if context is None:
        return "direct_breakout_trend_missing"
    minimum = max(0, int(getattr(cfg, "direct_breakout_trend_min_strength", 60)))
    if context.strength < minimum or context.direction == "NEUTRAL":
        return "direct_breakout_trend_weak"
    expected = "UP" if signal.direction == "LONG" else "DOWN"
    if context.direction != expected:
        return "direct_breakout_trend_countertrend"
    return None


def _closed_signal_candles_by_symbol(candles_by_symbol: dict[str, list[Candle]]) -> dict[str, list[Candle]]:
    return {
        symbol: candles[:-1]
        for symbol, candles in candles_by_symbol.items()
        if len(candles) >= 2
    }


def _infer_live_market_regime(
    cfg: BotConfig,
    client: Any,
    candidates: list[Candidate],
    candles_by_symbol: dict[str, list[Candle]],
    tickers: list[MarketSnapshot],
) -> str:
    btc_candles = candles_by_symbol.get("BTCUSDT") or (
        _safe_klines(client, "BTCUSDT", cfg.market_data_interval, cfg.market_data_limit)
        if _ticker_symbols_include(tickers, "BTCUSDT")
        else []
    )
    eth_candles = candles_by_symbol.get("ETHUSDT") or (
        _safe_klines(client, "ETHUSDT", cfg.market_data_interval, cfg.market_data_limit)
        if _ticker_symbols_include(tickers, "ETHUSDT")
        else []
    )
    return _infer_candidate_regime(candidates, btc_candles=btc_candles, eth_candles=eth_candles)


def _infer_candidate_regime(
    candidates: list[Candidate],
    btc_candles: list[Candle] | None = None,
    eth_candles: list[Candle] | None = None,
) -> str:
    up_count = sum(1 for candidate in candidates if candidate.change_15m > 0)
    down_count = sum(1 for candidate in candidates if candidate.change_15m < 0)
    if btc_candles or eth_candles:
        return classify_market_regime(btc_candles or [], eth_candles or [], alt_up_count=up_count, alt_down_count=down_count)
    if up_count > down_count:
        return "STRONG"
    if down_count > up_count:
        return "WEAK"
    return "RANGE"


def _safe_klines(client: Any, symbol: str, interval: str, limit: int) -> list[Candle]:
    try:
        candles = client.klines(symbol, interval, limit)
    except Exception:
        return []
    return candles if isinstance(candles, list) else []


def _ticker_symbols_include(tickers: list[MarketSnapshot], symbol: str) -> bool:
    return any(ticker.symbol == symbol for ticker in tickers)


def _build_trade_signal(
    cfg: BotConfig,
    candidate: Candidate,
    candles: list[Candle],
    direction: Direction,
    market_regime: str,
) -> TradeSignal:
    entry_price = candles[-1].close
    entry_mode = _select_entry_mode(cfg, candles, direction, market_regime)
    if entry_mode == "SECOND_ENTRY_TREND":
        stop_price = second_entry_structure_stop(candles, direction)
    else:
        stop_distance = max(atr(candles, cfg.atr_lookback) * cfg.atr_stop_multiplier, entry_price * 0.005)
        if direction == "LONG":
            stop_price = max(entry_price - stop_distance, entry_price * 0.01)
        else:
            stop_price = entry_price + stop_distance
    score = score_candidate(cfg, candidate, direction=direction, market_regime=market_regime)
    if entry_mode == "RANGE_REVERSION":
        score = _boost_range_reversion_score(cfg, score)
    return TradeSignal(
        symbol=candidate.symbol,
        direction=direction,
        score=score,
        entry_mode=entry_mode,
        entry_price=entry_price,
        stop_price=stop_price,
    )


def _first_tradeable_signal(
    cfg: BotConfig,
    candidate: Candidate,
    candles: list[Candle],
    requested_direction: Direction | str,
    market_regime: str,
) -> TradeSignal:
    signals = [
        _build_trade_signal(cfg, candidate, candles, direction, market_regime)
        for direction in _candidate_directions(requested_direction, market_regime, candidate)
    ]
    for signal in signals:
        if signal_reject_reason(cfg, signal, market_regime) is None:
            return signal
    return signals[0]


def _candidate_directions(requested_direction: Direction | str, market_regime: str, candidate: Candidate) -> list[Direction]:
    if requested_direction in {"LONG", "SHORT"}:
        return [requested_direction]  # type: ignore[list-item]
    if market_regime in {"WEAK", "DOWNSIDE_RISK"}:
        return ["SHORT", "LONG"]
    if market_regime in {"STRONG", "UPSIDE_SQUEEZE"}:
        return ["LONG", "SHORT"]
    if candidate.change_15m > 0:
        return ["SHORT", "LONG"]
    return ["LONG", "SHORT"]


def _select_entry_mode(cfg: BotConfig, candles: list[Candle], direction: Direction, market_regime: str | None = None) -> str:
    buffer_pct = max(0.0, float(getattr(cfg, "min_breakout_buffer_pct", 0.0)))
    min_close_position = max(0.0, float(getattr(cfg, "min_direct_breakout_close_position", 0.0)))
    max_wick_pct = max(0.0, float(getattr(cfg, "max_direct_breakout_wick_pct", 1.0)))
    min_volume_ratio = max(0.0, float(getattr(cfg, "min_direct_breakout_volume_ratio", 0.0)))
    range_lookback = max(1, int(getattr(cfg, "range_reversion_lookback", 20)))
    range_edge_pct = max(0.0, float(getattr(cfg, "range_reversion_edge_pct", 0.25)))
    range_volume_ratio = max(0.0, float(getattr(cfg, "min_range_reversion_volume_ratio", 1.0)))
    range_boundary_touches = max(1, int(getattr(cfg, "min_range_reversion_boundary_touches", 1)))
    range_width_pct = max(0.0, float(getattr(cfg, "min_range_reversion_width_pct", 0.0)))
    second_entry_kwargs = {
        "ema_period": max(1, int(getattr(cfg, "second_entry_ema_period", 20))),
        "trend_lookback": max(4, int(getattr(cfg, "second_entry_trend_lookback", 8))),
        "min_aligned_closes": max(1, int(getattr(cfg, "second_entry_min_aligned_closes", 6))),
        "pullback_window": max(1, int(getattr(cfg, "second_entry_pullback_window", 12))),
        "max_pullback_atr": max(0.0, float(getattr(cfg, "second_entry_max_pullback_atr", 1.5))),
        "min_signal_body_pct": max(0.0, float(getattr(cfg, "second_entry_min_signal_body_pct", 0.5))),
        "min_signal_close_position": max(0.0, float(getattr(cfg, "second_entry_min_signal_close_position", 0.65))),
        "barbwire_overlap_pct": max(0.0, float(getattr(cfg, "second_entry_barbwire_overlap_pct", 0.6))),
        "max_stop_atr": max(0.0, float(getattr(cfg, "second_entry_max_stop_atr", 2.0))),
    }
    if direction == "LONG":
        if cfg.entry_mode_direct_breakout and direct_breakout_long(
            candles,
            buffer_pct=buffer_pct,
            min_close_position=min_close_position,
            max_wick_pct=max_wick_pct,
            min_volume_ratio=min_volume_ratio,
        ):
            return "DIRECT_BREAKOUT"
        if cfg.entry_mode_break_retest and break_retest_long(candles):
            return "BREAK_RETEST"
        if getattr(cfg, "enable_second_entry_trend", False) and second_entry_trend_long(candles, **second_entry_kwargs):
            return "SECOND_ENTRY_TREND"
        if (
            getattr(cfg, "enable_range_reversion_entry", False)
            and market_regime == "RANGE"
            and range_reversion_long(
                candles,
                lookback=range_lookback,
                edge_pct=range_edge_pct,
                min_volume_ratio=range_volume_ratio,
                min_boundary_touches=range_boundary_touches,
                min_width_pct=range_width_pct,
            )
        ):
            return "RANGE_REVERSION"
    else:
        if cfg.entry_mode_direct_breakout and direct_breakout_short(
            candles,
            buffer_pct=buffer_pct,
            min_close_position=min_close_position,
            max_wick_pct=max_wick_pct,
            min_volume_ratio=min_volume_ratio,
        ):
            return "DIRECT_BREAKOUT"
        if cfg.entry_mode_break_retest and break_retest_short(candles):
            return "BREAK_RETEST"
        if getattr(cfg, "enable_second_entry_trend", False) and second_entry_trend_short(candles, **second_entry_kwargs):
            return "SECOND_ENTRY_TREND"
        if (
            getattr(cfg, "enable_range_reversion_entry", False)
            and market_regime == "RANGE"
            and range_reversion_short(
                candles,
                lookback=range_lookback,
                edge_pct=range_edge_pct,
                min_volume_ratio=range_volume_ratio,
                min_boundary_touches=range_boundary_touches,
                min_width_pct=range_width_pct,
            )
        ):
            return "RANGE_REVERSION"
    return "NONE"


def _boost_range_reversion_score(cfg: BotConfig, score: Any) -> Any:
    factors = dict(score.factors)
    bonus = max(0.0, float(getattr(cfg, "range_reversion_score_bonus", 0.0)))
    factors["range_reversion"] = bonus
    total = max(0, min(100, int(round(score.total + bonus))))
    grade = _grade_for_total(cfg, total)
    if total >= int(getattr(cfg, "min_range_reversion_score", cfg.min_entry_score)) and grade not in {"A", "B"}:
        grade = "B"
    return replace(score, total=total, grade=grade, factors=factors)


def _grade_for_total(cfg: BotConfig, total: int) -> str:
    if total >= cfg.a_grade_score:
        return "A"
    if total >= cfg.b_grade_score:
        return "B"
    if total >= 60:
        return "C"
    return "IGNORE"


def _cost_risk_reject(
    cfg: BotConfig,
    cost_model: CostModel,
    signal: TradeSignal,
    quantity: float,
    order_book: Any | None,
    risk_budget: float | None = None,
    require_order_book: bool = False,
) -> dict[str, Any] | None:
    entry_order_type = str(getattr(cfg, "entry_order_type", "MARKET")).upper()
    if require_order_book and entry_order_type == "MARKET" and not _usable_order_book(order_book, signal.direction):
        return {"symbol": signal.symbol, "reason": "order_book_unavailable"}
    entry_fill, exit_fill = _estimate_round_trip_fills(cfg, cost_model, signal, quantity, order_book)
    if not getattr(entry_fill, "depth_sufficient", True):
        return {
            "symbol": signal.symbol,
            "reason": "order_book_depth_insufficient",
            "quantity": round(quantity, 12),
            "estimated_entry_notional": round(entry_fill.notional, 8),
        }
    max_spread_pct = max(0.0, float(getattr(cfg, "max_order_book_spread_pct", 0.0)))
    spread_pct = _cost_pct(entry_fill.spread_cost, entry_fill.notional)
    if max_spread_pct > 0 and spread_pct > max_spread_pct:
        return {
            "symbol": signal.symbol,
            "reason": "order_book_spread_too_wide",
            "spread_pct": round(spread_pct, 8),
            "max_order_book_spread_pct": max_spread_pct,
        }
    max_slippage_pct = max(0.0, float(getattr(cfg, "max_slippage_pct", 0.0)))
    slippage_pct = _cost_pct(entry_fill.slippage_cost, entry_fill.notional)
    if max_slippage_pct > 0 and slippage_pct > max_slippage_pct:
        return {
            "symbol": signal.symbol,
            "reason": "order_book_slippage_too_high",
            "slippage_pct": round(slippage_pct, 8),
            "max_slippage_pct": max_slippage_pct,
        }
    if risk_budget is not None:
        stop_distance = (
            max(0.0, entry_fill.price - signal.stop_price)
            if signal.direction == "LONG"
            else max(0.0, signal.stop_price - entry_fill.price)
        )
        stop_exit = cost_model.estimate_fill(
            symbol=signal.symbol,
            side="SELL" if signal.direction == "LONG" else "BUY",
            quantity=quantity,
            reference_price=signal.stop_price,
            order_type=str(getattr(cfg, "exit_order_type", "MARKET")).upper(),
            order_book=None,
        )
        estimated_stop_loss = stop_distance * quantity + entry_fill.fee + stop_exit.fee
        if estimated_stop_loss > max(0.0, float(risk_budget)) * 1.000001:
            return {
                "symbol": signal.symbol,
                "reason": "post_fill_risk_budget_exceeded",
                "estimated_stop_loss": round(estimated_stop_loss, 8),
                "risk_budget": round(max(0.0, float(risk_budget)), 8),
                "fill_price": round(entry_fill.price, 12),
                "stop_price": round(signal.stop_price, 12),
            }
    min_ratio = max(0.0, float(getattr(cfg, "min_stop_cost_ratio", 0.0)))
    if min_ratio <= 0:
        return None
    stop_risk = abs(signal.entry_price - signal.stop_price) * quantity
    if stop_risk <= 0:
        return {
            "symbol": signal.symbol,
            "reason": "cost_too_high",
            "stop_risk": round(stop_risk, 8),
            "estimated_round_trip_cost": 0.0,
            "min_stop_cost_ratio": min_ratio,
        }
    estimated_cost = entry_fill.fee + entry_fill.execution_cost + exit_fill.fee + exit_fill.execution_cost
    if estimated_cost * min_ratio <= stop_risk:
        return None
    return {
        "symbol": signal.symbol,
        "reason": "cost_too_high",
        "stop_risk": round(stop_risk, 8),
        "estimated_round_trip_cost": round(estimated_cost, 8),
        "min_stop_cost_ratio": min_ratio,
    }


def _estimate_round_trip_cost(
    cfg: BotConfig,
    cost_model: CostModel,
    signal: TradeSignal,
    quantity: float,
    order_book: Any | None,
) -> float:
    entry_fill, exit_fill = _estimate_round_trip_fills(cfg, cost_model, signal, quantity, order_book)
    return entry_fill.fee + entry_fill.execution_cost + exit_fill.fee + exit_fill.execution_cost


def _estimate_round_trip_fills(
    cfg: BotConfig,
    cost_model: CostModel,
    signal: TradeSignal,
    quantity: float,
    order_book: Any | None,
) -> tuple[Any, Any]:
    entry_side = "BUY" if signal.direction == "LONG" else "SELL"
    exit_side = "SELL" if signal.direction == "LONG" else "BUY"
    entry_fill = cost_model.estimate_fill(
        symbol=signal.symbol,
        side=entry_side,
        quantity=quantity,
        reference_price=signal.entry_price,
        order_type=str(getattr(cfg, "entry_order_type", "MARKET")).upper(),
        order_book=order_book,
    )
    exit_fill = cost_model.estimate_fill(
        symbol=signal.symbol,
        side=exit_side,
        quantity=quantity,
        reference_price=signal.entry_price,
        order_type=str(getattr(cfg, "exit_order_type", "MARKET")).upper(),
        order_book=None,
    )
    return entry_fill, exit_fill


def _cost_pct(cost: float, notional: float) -> float:
    if notional <= 0:
        return 0.0
    return max(0.0, float(cost)) / notional


def _usable_order_book(order_book: Any | None, direction: str) -> bool:
    if order_book is None or float(getattr(order_book, "mid_price", 0.0)) <= 0:
        return False
    levels = getattr(order_book, "asks" if direction == "LONG" else "bids", None)
    return bool(levels)


def _replay_exit(position: Position, exit_candle: Candle) -> tuple[float, str]:
    if position.direction == "LONG" and exit_candle.low <= position.stop_price:
        return position.stop_price, "STOP"
    if position.direction == "SHORT" and exit_candle.high >= position.stop_price:
        return position.stop_price, "STOP"
    return exit_candle.close, "MANUAL"


def _update_open_positions(
    cfg: BotConfig,
    broker: PaperBroker,
    risk: RiskManager,
    journal: JsonlJournal,
    candles_by_symbol: dict[str, list[Candle]],
    client: Any | None = None,
    include_open_candle: bool = False,
) -> tuple[int, set[str], dict[str, int]]:
    closed = 0
    closed_symbols: set[str] = set()
    stopped_symbols: dict[str, int] = {}
    for symbol, position in list(broker.positions.items()):
        candles = candles_by_symbol.get(symbol, [])
        if not candles:
            continue
        latest = candles[-1]
        if latest.open_time < position.opened_at or (
            latest.open_time == position.opened_at and not include_open_candle
        ):
            continue
        stop_hit = (
            latest.low <= position.stop_price
            if position.direction == "LONG"
            else latest.high >= position.stop_price
        )
        if stop_hit:
            trade = broker.close_position(
                symbol,
                price=position.stop_price,
                reason="STOP",
                timestamp=latest.open_time,
                order_book=_safe_order_book(client, symbol),
            )
            _mark_trade_result(risk, trade)
            journal.write_event("closed_trade", asdict(trade))
            closed += 1
            closed_symbols.add(symbol)
            stopped_symbols[symbol] = latest.open_time
            continue
        position.highest_price = max(position.highest_price, latest.high)
        position.lowest_price = min(position.lowest_price, latest.low)
        partial_closed = _apply_profit_management(cfg, broker, risk, journal, symbol, position, latest)
        closed += partial_closed
        if symbol not in broker.positions:
            closed_symbols.add(symbol)
            continue
        exit_price, exit_reason = _live_exit(cfg, position, candles)
        if exit_price is None or exit_reason is None:
            continue
        trade = broker.close_position(
            symbol,
            price=exit_price,
            reason=exit_reason,
            timestamp=latest.open_time,
            order_book=_safe_order_book(client, symbol),
        )
        _mark_trade_result(risk, trade)
        journal.write_event("closed_trade", asdict(trade))
        closed += 1
        closed_symbols.add(symbol)
        if exit_reason == "STOP":
            stopped_symbols[symbol] = latest.open_time
    return closed, closed_symbols, stopped_symbols


def _apply_profit_management(
    cfg: BotConfig,
    broker: PaperBroker,
    risk: RiskManager,
    journal: JsonlJournal,
    symbol: str,
    position: Position,
    latest: Candle,
) -> int:
    initial_stop = position.initial_stop_price or position.stop_price
    entry_basis = _position_entry_basis(position)
    initial_r = abs(entry_basis - initial_stop)
    if initial_r <= 0:
        return 0
    closed = 0
    favorable_move = (
        position.highest_price - entry_basis
        if position.direction == "LONG"
        else entry_basis - position.lowest_price
    )
    breakeven_activation_r = max(0.0, float(getattr(cfg, "breakeven_activation_r", 0.0)))
    if not position.breakeven_stop_set and breakeven_activation_r > 0 and favorable_move >= initial_r * breakeven_activation_r:
        breakeven_price, estimated_cost = _cost_adjusted_breakeven_price(broker, position, latest.open_time)
        if position.direction == "LONG":
            position.stop_price = max(position.stop_price, breakeven_price)
        else:
            position.stop_price = min(position.stop_price, breakeven_price)
        position.breakeven_stop_set = True
        journal.write_event(
            "position_update",
            {
                "symbol": symbol,
                "reason": "breakeven_stop",
                "stop_price": position.stop_price,
                "trigger_r": breakeven_activation_r,
                "estimated_round_trip_cost": estimated_cost,
            },
        )
    take_profit_r = max(0.0, float(getattr(cfg, "partial_take_profit_r", 0.0)))
    take_profit_pct = max(0.0, min(1.0, float(getattr(cfg, "partial_take_profit_pct", 0.0))))
    if position.partial_take_profit_done or take_profit_r <= 0 or take_profit_pct <= 0:
        return closed
    target_price = (
        entry_basis + initial_r * take_profit_r
        if position.direction == "LONG"
        else entry_basis - initial_r * take_profit_r
    )
    target_hit = latest.high >= target_price if position.direction == "LONG" else latest.low <= target_price
    if not target_hit:
        return closed
    close_quantity = position.quantity * take_profit_pct
    trade = broker.close_position(
        symbol,
        price=target_price,
        reason="TAKE_PROFIT",
        timestamp=latest.open_time,
        quantity=close_quantity,
    )
    _mark_trade_result(risk, trade)
    remaining = broker.positions.get(symbol)
    if remaining is not None:
        remaining.partial_take_profit_done = True
    journal.write_event("closed_trade", asdict(trade))
    return closed + 1


def _position_entry_basis(position: Position) -> float:
    reference_entry = float(position.reference_entry_price or 0.0)
    return reference_entry if reference_entry > 0 else position.entry_price


def _mark_trade_result(risk: RiskManager, trade: Any) -> None:
    risk.mark_realized_pnl(
        trade.net_pnl,
        position_key=f"{trade.symbol}:{trade.opened_at}",
        position_closed=bool(getattr(trade, "position_closed", True)),
    )


def _cost_adjusted_breakeven_price(
    broker: PaperBroker,
    position: Position,
    timestamp: int,
) -> tuple[float, float]:
    quantity = max(0.0, float(position.quantity))
    entry_basis = _position_entry_basis(position)
    if quantity <= 0 or entry_basis <= 0:
        return entry_basis, 0.0
    entry_cost = max(0.0, position.entry_fee) + max(0.0, position.entry_slippage_cost) + max(0.0, position.entry_spread_cost)
    side = "SELL" if position.direction == "LONG" else "BUY"
    price = entry_basis
    estimated_cost = entry_cost
    for _ in range(4):
        exit_fill = broker.cost_model.estimate_fill(
            symbol=position.symbol,
            side=side,
            quantity=quantity,
            reference_price=max(price, entry_basis * 0.01),
            order_type=str(getattr(broker.cfg, "exit_order_type", "MARKET")).upper(),
            order_book=None,
        )
        funding_cost = broker.cost_model.estimate_funding_cost(
            direction=position.direction,
            quantity=quantity,
            mark_price=max(price, entry_basis * 0.01),
            funding_rate=position.funding_rate,
            opened_at=position.opened_at,
            closed_at=timestamp,
        )
        estimated_cost = entry_cost + exit_fill.fee + exit_fill.spread_cost + exit_fill.slippage_cost + max(0.0, funding_cost)
        offset = estimated_cost / quantity
        price = entry_basis + offset if position.direction == "LONG" else max(entry_basis - offset, entry_basis * 0.01)
    return price, estimated_cost


def _safe_order_book(client: Any | None, symbol: str) -> Any:
    if client is None:
        return None
    order_book_fn = getattr(client, "order_book", None)
    if order_book_fn is None:
        return None
    try:
        return order_book_fn(symbol, limit=20)
    except Exception:
        return None


def _day_bucket(open_time_ms: int) -> int:
    return int(open_time_ms) // 86_400_000


def _current_day_bucket() -> int:
    return int(time.time() * 1000) // 86_400_000


def _restore_loop_account_state(
    account_state_path: str | Path | None,
    broker: PaperBroker,
    risk: RiskManager,
    stopout_counts: dict[tuple[str, int], int],
    applied_operator_command_ids: set[str] | None = None,
    cooldown_until_by_symbol: dict[str, int] | None = None,
) -> None:
    if account_state_path is None:
        return
    if not Path(account_state_path).exists():
        return
    snapshot = load_account_snapshot(account_state_path)
    cash = snapshot.get("cash")
    if not isinstance(cash, (int, float)) or isinstance(cash, bool):
        raise ValueError("account snapshot cash must be a finite number")
    broker.cash = float(cash)
    broker.positions.update(_positions_from_snapshot(snapshot.get("positions", [])))
    risk_state = snapshot.get("risk_state")
    if not isinstance(risk_state, dict):
        return
    if applied_operator_command_ids is not None:
        stored_ids = risk_state.get("applied_operator_command_ids", [])
        if not isinstance(stored_ids, list) or any(not isinstance(value, str) for value in stored_ids):
            raise ValueError("risk_state applied_operator_command_ids must be a list of strings")
        applied_operator_command_ids.update(stored_ids)
    stored_cooldowns = risk_state.get("cooldown_until_by_symbol", {})
    if not isinstance(stored_cooldowns, dict) or any(
        not isinstance(symbol, str) or not isinstance(value, int) or isinstance(value, bool)
        for symbol, value in stored_cooldowns.items()
    ):
        raise ValueError("risk_state cooldown_until_by_symbol must map symbols to timestamps")
    if cooldown_until_by_symbol is not None:
        cooldown_until_by_symbol.update({str(symbol): int(value) for symbol, value in stored_cooldowns.items()})
    stored_position_pnl = risk_state.get("position_realized_pnl", {})
    if not isinstance(stored_position_pnl, dict) or any(
        not isinstance(key, str) or not isinstance(value, (int, float)) or isinstance(value, bool)
        for key, value in stored_position_pnl.items()
    ):
        raise ValueError("risk_state position_realized_pnl must map position keys to numbers")
    risk.position_realized_pnl = {str(key): float(value) for key, value in stored_position_pnl.items()}
    current_day = _current_day_bucket()
    if int(risk_state.get("day_bucket", -1)) != current_day:
        return
    risk.day_bucket = current_day
    start_equity = risk_state.get("start_of_day_equity")
    risk.start_of_day_equity = float(start_equity) if isinstance(start_equity, (int, float)) and start_equity > 0 else broker.cash
    realized = risk_state.get("realized_pnl_today")
    if isinstance(realized, (int, float)):
        risk.realized_pnl_today = float(realized)
    consecutive = risk_state.get("consecutive_losses")
    if isinstance(consecutive, int):
        risk.consecutive_losses = max(0, consecutive)
    entries_today = risk_state.get("entries_today")
    if isinstance(entries_today, int):
        risk.entries_today = max(0, entries_today)
    for row in risk_state.get("symbol_stopouts", []):
        if not isinstance(row, dict):
            continue
        symbol = row.get("symbol")
        day_bucket = row.get("day_bucket")
        count = row.get("count")
        if isinstance(symbol, str) and day_bucket == current_day and isinstance(count, int) and count > 0:
            stopout_counts[(symbol, day_bucket)] = count


def _apply_operator_commands(
    cfg: BotConfig,
    broker: PaperBroker,
    risk: RiskManager,
    journal: JsonlJournal,
    command_path: str | Path | None,
    applied_command_ids: set[str],
    mark_prices: dict[str, float] | None = None,
) -> int:
    del cfg
    if command_path is None:
        return 0
    closed = 0
    current_marks = mark_prices or {}
    for command in read_operator_commands(command_path):
        command_id = str(command["id"])
        if command_id in applied_command_ids:
            continue
        symbol = str(command["symbol"])
        position = broker.positions.get(symbol)
        if position is None:
            journal.write_event(
                "operator_command_reject",
                {"id": command_id, "symbol": symbol, "reason": "position_not_open"},
            )
            applied_command_ids.add(command_id)
            continue
        mark_price = command.get("mark_price")
        exit_price = float(mark_price if mark_price is not None else current_marks.get(symbol, 0.0))
        if exit_price <= 0:
            journal.write_event(
                "operator_command_reject",
                {"id": command_id, "symbol": symbol, "reason": "mark_price_unavailable"},
            )
            applied_command_ids.add(command_id)
            continue
        closed_at = max(int(time.time() * 1000), int(command["requested_at"]))
        trade = broker.close_position(symbol, exit_price, "MANUAL", closed_at)
        _mark_trade_result(risk, trade)
        journal.write_event("closed_trade", asdict(trade))
        journal.write_event(
            "operator_command_applied",
            {"id": command_id, "symbol": symbol, "closed_at": closed_at},
        )
        applied_command_ids.add(command_id)
        closed += 1
    return closed


def _positions_from_snapshot(rows: Any) -> dict[str, Position]:
    if not isinstance(rows, list):
        raise ValueError("snapshot positions must be a list")
    positions: dict[str, Position] = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"snapshot position {index} must be an object")
        try:
            symbol = str(row["symbol"]).strip().upper()
            direction = str(row["direction"]).upper()
            quantity = float(row["quantity"])
            entry_price = float(row["entry_price"])
            stop_price = float(row["stop_price"])
            opened_at = int(row["opened_at"])
            if not symbol or direction not in {"LONG", "SHORT"}:
                raise ValueError("invalid symbol or direction")
            if quantity <= 0 or entry_price <= 0 or stop_price <= 0 or opened_at < 0:
                raise ValueError("invalid quantity, price, stop, or timestamp")
            mark_price = float(row.get("mark_price", entry_price))
            position = Position(
                symbol=symbol,
                direction=direction,
                quantity=quantity,
                entry_price=entry_price,
                stop_price=stop_price,
                opened_at=opened_at,
                grade=row.get("grade", "B"),
                entry_mode=row.get("entry_mode", "DIRECT_BREAKOUT"),
                highest_price=float(row.get("highest_price", max(entry_price, mark_price))),
                lowest_price=float(row.get("lowest_price", min(entry_price, mark_price))),
                reference_entry_price=float(row.get("reference_entry_price", row.get("entry_price", 0.0))),
                entry_fee=float(row.get("entry_fee", 0.0)),
                entry_reference_basis_cost=float(row.get("entry_reference_basis_cost", 0.0)),
                entry_slippage_cost=float(row.get("entry_slippage_cost", 0.0)),
                entry_spread_cost=float(row.get("entry_spread_cost", 0.0)),
                funding_rate=float(row.get("funding_rate", 0.0)),
                entry_order_type=str(row.get("entry_order_type", "MARKET")),
                entry_liquidity=str(row.get("entry_liquidity", "TAKER")),
                initial_quantity=float(row.get("initial_quantity", row.get("quantity", 0.0))),
                initial_stop_price=float(row.get("initial_stop_price", row.get("stop_price", 0.0))),
                partial_take_profit_done=bool(row.get("partial_take_profit_done", False)),
                breakeven_stop_set=bool(row.get("breakeven_stop_set", False)),
            )
            numeric_values = [
                position.quantity,
                position.entry_price,
                position.stop_price,
                position.highest_price,
                position.lowest_price,
                position.reference_entry_price,
                position.entry_fee,
                position.entry_reference_basis_cost,
                position.entry_slippage_cost,
                position.entry_spread_cost,
                position.funding_rate,
                position.initial_quantity,
                position.initial_stop_price,
            ]
            if any(not math.isfinite(value) for value in numeric_values):
                raise ValueError("position contains a non-finite number")
            if position.highest_price <= 0 or position.lowest_price <= 0 or position.highest_price < position.lowest_price:
                raise ValueError("invalid position price extrema")
            if position.grade not in {"A", "B", "C", "IGNORE"}:
                raise ValueError("invalid position grade")
            if position.entry_mode not in {
                "DIRECT_BREAKOUT", "BREAK_RETEST", "RANGE_REVERSION",
                "MEDIUM_TERM_PULLBACK", "SECOND_ENTRY_TREND",
            }:
                raise ValueError("invalid position entry mode")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"invalid snapshot position at index {index}: {exc}") from exc
        positions[position.symbol] = position
    return positions


def _live_exit(cfg: BotConfig, position: Position, candles: list[Candle]) -> tuple[float | None, str | None]:
    latest = candles[-1]
    if latest.open_time <= position.opened_at:
        return None, None
    if position.direction == "LONG" and latest.low <= position.stop_price:
        return position.stop_price, "STOP"
    if position.direction == "SHORT" and latest.high >= position.stop_price:
        return position.stop_price, "STOP"

    initial_stop = position.initial_stop_price or position.stop_price
    entry_basis = _position_entry_basis(position)
    initial_r = abs(entry_basis - initial_stop)
    if initial_r > 0 and cfg.trailing_activation_r > 0 and cfg.trailing_atr_multiplier > 0:
        current_atr = atr(candles, cfg.atr_lookback)
        if position.direction == "LONG":
            favorable_move = position.highest_price - entry_basis
            if favorable_move >= initial_r * cfg.trailing_activation_r:
                trailing_stop = max(position.stop_price, position.highest_price - current_atr * cfg.trailing_atr_multiplier)
                if latest.low <= trailing_stop:
                    return trailing_stop, "TRAILING"
        else:
            favorable_move = entry_basis - position.lowest_price
            if favorable_move >= initial_r * cfg.trailing_activation_r:
                trailing_stop = min(position.stop_price, position.lowest_price + current_atr * cfg.trailing_atr_multiplier)
                if latest.high >= trailing_stop:
                    return trailing_stop, "TRAILING"

    elapsed_minutes = (latest.open_time - position.opened_at) / 60_000
    if cfg.timeout_no_progress_minutes > 0 and elapsed_minutes >= cfg.timeout_no_progress_minutes and initial_r > 0:
        if position.direction == "LONG":
            favorable_move = position.highest_price - entry_basis
        else:
            favorable_move = entry_basis - position.lowest_price
        if favorable_move < initial_r * 0.25:
            return latest.close, "TIMEOUT"
    if elapsed_minutes >= cfg.timeout_max_minutes:
        return latest.close, "TIMEOUT"
    return None, None


def _save_loop_account_state(
    cfg: BotConfig,
    broker: PaperBroker,
    risk: RiskManager,
    candles_by_symbol: dict[str, list[Candle]],
    account_state_path: str | Path | None,
    stopout_counts: dict[tuple[str, int], int] | None = None,
    applied_operator_command_ids: set[str] | None = None,
    cooldown_until_by_symbol: dict[str, int] | None = None,
) -> None:
    if account_state_path is None:
        return
    mark_prices = {
        symbol: candles[-1].close
        for symbol, candles in candles_by_symbol.items()
        if candles
    }
    snapshot = build_account_snapshot(
        cfg,
        cash=broker.cash,
        positions=broker.positions,
        mark_prices=mark_prices,
        realized_pnl=risk.realized_pnl_today,
        risk_state=_risk_state_snapshot(
            risk,
            stopout_counts or {},
            applied_operator_command_ids or set(),
            cooldown_until_by_symbol or {},
        ),
    )
    save_account_snapshot(account_state_path, snapshot)


def _risk_state_snapshot(
    risk: RiskManager,
    stopout_counts: dict[tuple[str, int], int],
    applied_operator_command_ids: set[str] | None = None,
    cooldown_until_by_symbol: dict[str, int] | None = None,
) -> dict[str, Any]:
    day_bucket = risk.day_bucket if risk.day_bucket is not None else _current_day_bucket()
    return {
        "day_bucket": day_bucket,
        "start_of_day_equity": risk.start_of_day_equity,
        "realized_pnl_today": round(risk.realized_pnl_today, 8),
        "consecutive_losses": risk.consecutive_losses,
        "entries_today": risk.entries_today,
        "applied_operator_command_ids": sorted(applied_operator_command_ids or set()),
        "cooldown_until_by_symbol": dict(sorted((cooldown_until_by_symbol or {}).items())),
        "position_realized_pnl": dict(sorted(risk.position_realized_pnl.items())),
        "symbol_stopouts": [
            {"symbol": symbol, "day_bucket": day_bucket, "count": count}
            for (symbol, day_bucket), count in sorted(stopout_counts.items())
            if count > 0
        ],
    }


def _latest_day_bucket(candles_by_symbol: dict[str, list[Candle]]) -> int | None:
    latest_times = [candles[-1].open_time for candles in candles_by_symbol.values() if candles]
    if not latest_times:
        return None
    return _day_bucket(max(latest_times))


def _drop_old_stopout_counts(stopout_counts: dict[tuple[str, int], int], day_bucket: int) -> None:
    for key in list(stopout_counts):
        if key[1] != day_bucket:
            del stopout_counts[key]


def _latest_mark_prices(candles_by_symbol: dict[str, list[Candle]]) -> dict[str, float]:
    return {
        symbol: candles[-1].close
        for symbol, candles in candles_by_symbol.items()
        if candles
    }
