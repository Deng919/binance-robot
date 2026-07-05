from __future__ import annotations

import argparse
import json
from pathlib import Path

from bot.backtest import parse_direction_list, parse_int_list, run_parameter_scan_file, run_walk_forward_file
from bot.binance_signed import BinanceSignedClient, summarize_account_info, summarize_spot_account_info
from bot.binance_public import BinancePublicClient
from bot.config import load_config
from bot.cost_model import CostModel, build_cost_model_from_config
from bot.env_loader import load_binance_credentials
from bot.journal import JsonlJournal
from bot.models import ClosedTrade
from bot.replay_capture import build_replay_payload, parse_symbol_list, write_replay_payload
from bot.report import build_report
from bot.runner import (
    run_dry_scan,
    run_medium_term_replay_file,
    run_medium_term_scan,
    run_paper_strategy_loop,
    run_replay_file,
    run_replay_strategy_file,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="altcoin-paper-bot")
    sub = parser.add_subparsers(dest="command", required=True)

    dry = sub.add_parser("dry-run")
    dry.add_argument("--config", default=None)
    dry.add_argument("--journal", default="data/paper/events.jsonl")
    dry.add_argument("--iterations", type=int, default=1)

    paper_loop = sub.add_parser("paper-loop")
    paper_loop.add_argument("--config", default=None)
    paper_loop.add_argument("--journal", default="data/paper/paper-loop-events.jsonl")
    paper_loop.add_argument("--iterations", type=int, default=1)
    paper_loop.add_argument("--direction", choices=["LONG", "SHORT", "AUTO"], default="AUTO")
    paper_loop.add_argument("--account-state", default=None)

    replay = sub.add_parser("replay")
    replay.add_argument("--config", default=None)
    replay.add_argument("--input", required=True)
    replay.add_argument("--journal", default="data/paper/replay-events.jsonl")

    replay_strategy = sub.add_parser("replay-strategy")
    replay_strategy.add_argument("--config", default=None)
    replay_strategy.add_argument("--input", required=True)
    replay_strategy.add_argument("--journal", default="data/paper/replay-strategy-events.jsonl")
    replay_strategy.add_argument("--direction", choices=["LONG", "SHORT", "AUTO"], default="LONG")

    parameter_scan = sub.add_parser("parameter-scan")
    parameter_scan.add_argument("--config", default=None)
    parameter_scan.add_argument("--input", required=True)
    parameter_scan.add_argument("--min-entry-scores", default="55,65,75")
    parameter_scan.add_argument("--directions", default="AUTO,LONG,SHORT")

    walk_forward = sub.add_parser("walk-forward")
    walk_forward.add_argument("--config", default=None)
    walk_forward.add_argument("--input", required=True)
    walk_forward.add_argument("--min-entry-scores", default="55,65,75")
    walk_forward.add_argument("--directions", default="AUTO,LONG,SHORT")
    walk_forward.add_argument("--train-window", type=int, default=120)
    walk_forward.add_argument("--test-window", type=int, default=60)
    walk_forward.add_argument("--step", type=int, default=None)
    walk_forward.add_argument("--min-oos-trades", type=int, default=30)

    capture_replay = sub.add_parser("capture-replay")
    capture_replay.add_argument("--config", default=None)
    capture_replay.add_argument("--output", required=True)
    capture_replay.add_argument("--symbols", default=None)
    capture_replay.add_argument("--interval", default=None)
    capture_replay.add_argument("--limit", type=int, default=None)
    capture_replay.add_argument("--no-metrics", action="store_true")

    report = sub.add_parser("report")
    report.add_argument("--journal", required=True)

    medium = sub.add_parser("medium-term")
    medium.add_argument("--config", default=None)
    medium.add_argument("--input", default=None)

    account = sub.add_parser("account")
    account.add_argument("--env", default=".env")

    ui = sub.add_parser("ui")
    ui.add_argument("--host", default="127.0.0.1")
    ui.add_argument("--port", type=int, default=8765)

    args = parser.parse_args(argv)
    if args.command == "dry-run":
        cfg = load_config(args.config)
        if args.iterations == 0:
            print(f"dry-run skipped; mode={cfg.mode}")
            return 0
        count = run_dry_scan(cfg, BinancePublicClient(), JsonlJournal(args.journal), args.iterations)
        print(f"dry-run wrote {count} candidate events to {args.journal}")
        return 0
    if args.command == "paper-loop":
        cfg = load_config(args.config)
        cost_model = _build_runtime_cost_model(cfg)
        summary = run_paper_strategy_loop(
            cfg,
            BinancePublicClient(),
            JsonlJournal(args.journal),
            iterations=args.iterations,
            direction=args.direction,
            account_state_path=args.account_state,
            cost_model=cost_model,
        )
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
        return 0
    if args.command == "replay":
        cfg = load_config(args.config)
        count = run_replay_file(cfg, args.input, JsonlJournal(args.journal))
        print(f"replay wrote {count} candidate events to {args.journal}")
        return 0
    if args.command == "replay-strategy":
        cfg = load_config(args.config)
        count = run_replay_strategy_file(cfg, args.input, JsonlJournal(args.journal), direction=args.direction)
        print(f"replay-strategy wrote {count} closed trade events to {args.journal}")
        return 0
    if args.command == "parameter-scan":
        cfg = load_config(args.config)
        rows = run_parameter_scan_file(
            cfg,
            args.input,
            min_entry_scores=parse_int_list(args.min_entry_scores),
            directions=parse_direction_list(args.directions),
        )
        print(json.dumps(rows, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.command == "walk-forward":
        cfg = load_config(args.config)
        result = run_walk_forward_file(
            cfg,
            args.input,
            min_entry_scores=parse_int_list(args.min_entry_scores),
            directions=parse_direction_list(args.directions),
            train_window=args.train_window,
            test_window=args.test_window,
            step=args.step,
            min_oos_trades=args.min_oos_trades,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.command == "capture-replay":
        cfg = load_config(args.config)
        payload = build_replay_payload(
            cfg,
            BinancePublicClient(),
            symbols=parse_symbol_list(args.symbols),
            interval=args.interval,
            limit=args.limit,
            include_metrics=not args.no_metrics,
        )
        write_replay_payload(args.output, payload)
        print(f"capture-replay wrote {len(payload.get('symbols', []))} symbols to {args.output}")
        return 0
    if args.command == "report":
        journal = JsonlJournal(Path(args.journal))
        trades: list[ClosedTrade] = []
        for event in journal.read_events() or []:
            if event.get("type") == "closed_trade":
                trades.append(ClosedTrade(**event["data"]))
        print(json.dumps(build_report(trades), ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.command == "medium-term":
        cfg = load_config(args.config)
        rows = (
            run_medium_term_replay_file(cfg, args.input)
            if args.input
            else run_medium_term_scan(cfg, BinancePublicClient())
        )
        print(json.dumps(rows, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.command == "account":
        credentials = load_binance_credentials(args.env)
        account_client = BinanceSignedClient(credentials)
        futures = summarize_account_info(account_client.account_information())
        spot = summarize_spot_account_info(account_client.spot_account_information())
        payload = {
            "mode": "read_only",
            "account": {
                "account_type": "futures+spot",
                "futures": futures,
                "spot": spot,
                "total_wallet_balance": futures["total_wallet_balance"],
                "total_unrealized_profit": futures["total_unrealized_profit"],
                "available_balance": futures["available_balance"],
                "assets": futures["assets"],
                "positions": futures["positions"],
            },
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.command == "ui":
        from bot.ui_server import run_ui_server

        run_ui_server(host=args.host, port=args.port)
        return 0
    return 2


def _build_runtime_cost_model(cfg: object) -> CostModel:
    provider = None
    if bool(getattr(cfg, "enable_live_costs", False)):
        try:
            signed_client = BinanceSignedClient(load_binance_credentials(".env"))
            provider = signed_client.futures_commission_rate
        except Exception:
            provider = None
    return build_cost_model_from_config(cfg, fee_rates_provider=provider)


if __name__ == "__main__":
    raise SystemExit(main())
