from __future__ import annotations

import json
import socketserver
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter, deque
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from bot.account_state import build_account_snapshot, empty_account_snapshot, load_account_snapshot, save_account_snapshot
from bot.binance_signed import BinanceSignedClient, estimate_account_value_usdt, summarize_account_info, summarize_spot_account_info
from bot.config import BotConfig, load_config
from bot.env_loader import (
    load_binance_credentials,
    load_usdt_cny_rate,
    load_usdt_cny_rate_cache_seconds,
    load_usdt_cny_rate_source_url,
    load_usdt_cny_rate_timeout_seconds,
)
from bot.exchange_rate import resolve_usdt_cny_rate
from bot.experiments import build_experiment_report
from bot.journal import JsonlJournal
from bot.models import ClosedTrade, Position
from bot.paper_broker import PaperBroker
from bot.report import build_report


PROFILE_CONFIGS = {
    "default": None,
    "20usdt": "config.paper-20usdt.yaml",
    "20usdt_aggressive": "config.paper-20usdt-aggressive.yaml",
}

PROFILE_LABELS = {
    "default": "默认",
    "20usdt": "20U 保守",
    "20usdt_aggressive": "20U 激进",
}

_JOURNAL_SEGMENT_CACHE: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
_JOURNAL_ACTIVE_CACHE: dict[tuple[str, int], dict[str, Any]] = {}
_JOURNAL_PLAIN_SEGMENT_CACHE: dict[tuple[str, int, str], dict[str, Any]] = {}
_JOURNAL_SEGMENT_CACHE_LOCK = threading.Lock()


class LocalThreadingHTTPServer(ThreadingHTTPServer):
    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


def _empty_journal_summary(recent_limit: int) -> dict[str, Any]:
    return {
        "counts": Counter(),
        "trades": [],
        "top_signals": [],
        "signal_reject_reasons": Counter(),
        "risk_reject_reasons": Counter(),
        "entry_modes": Counter(),
        "market_state": None,
        "position_updates": {},
        "recent_events": deque(maxlen=max(0, int(recent_limit))),
    }


def _apply_journal_event(summary: dict[str, Any], event: dict[str, Any]) -> None:
    event_type = str(event.get("type", "unknown"))
    data = event.get("data", {})
    data = data if isinstance(data, dict) else {}
    summary["counts"][event_type] += 1
    if summary["recent_events"].maxlen:
        summary["recent_events"].append(event)
    if event_type == "market_state":
        summary["market_state"] = data
    elif event_type == "closed_trade":
        try:
            summary["trades"].append(ClosedTrade(**data))
        except TypeError:
            pass
        symbol = data.get("symbol")
        if symbol:
            summary["position_updates"][str(symbol)] = None
    elif event_type == "open_position":
        symbol = data.get("symbol")
        if symbol:
            summary["position_updates"][str(symbol)] = data
    elif event_type == "signal":
        summary["entry_modes"][str(data.get("entry_mode") or "UNKNOWN")] += 1
        summary["top_signals"].append(data)
        summary["top_signals"].sort(key=lambda row: row.get("score", {}).get("total", 0), reverse=True)
        del summary["top_signals"][10:]
    elif event_type == "signal_reject":
        summary["signal_reject_reasons"][str(data.get("reason") or "unknown")] += 1
    elif event_type == "risk_reject":
        summary["risk_reject_reasons"][str(data.get("reason") or "unknown")] += 1


def _summarize_journal_events(events: Any, recent_limit: int) -> dict[str, Any]:
    summary = _empty_journal_summary(recent_limit)
    for event in events:
        _apply_journal_event(summary, event)
    return summary


def _merge_journal_summary(target: dict[str, Any], source: dict[str, Any]) -> None:
    target["counts"].update(source["counts"])
    target["trades"].extend(source["trades"])
    target["top_signals"].extend(source["top_signals"])
    target["top_signals"].sort(key=lambda row: row.get("score", {}).get("total", 0), reverse=True)
    del target["top_signals"][10:]
    target["signal_reject_reasons"].update(source["signal_reject_reasons"])
    target["risk_reject_reasons"].update(source["risk_reject_reasons"])
    target["entry_modes"].update(source["entry_modes"])
    if source["market_state"] is not None:
        target["market_state"] = source["market_state"]
    target["position_updates"].update(source["position_updates"])
    target["recent_events"].extend(source["recent_events"])


def build_journal_snapshot(path: str | Path, recent_limit: int = 80) -> dict[str, Any]:
    journal_path = Path(path)
    journal = JsonlJournal(journal_path)
    segment_paths = journal.segment_paths()
    limit = max(0, int(recent_limit))
    cache_key = (str(journal_path.resolve()), limit)
    total = _empty_journal_summary(limit)

    with _JOURNAL_SEGMENT_CACHE_LOCK:
        segment_cache = _JOURNAL_SEGMENT_CACHE.setdefault(cache_key, {})
        for segment_path in segment_paths:
            if segment_path == journal_path:
                stat = segment_path.stat()
                identity = (stat.st_dev, stat.st_ino)
                active = _JOURNAL_ACTIVE_CACHE.get(cache_key)
                if active is None or active["identity"] != identity or stat.st_size < active["offset"]:
                    active = {"identity": identity, "offset": 0, "summary": _empty_journal_summary(limit)}
                    _JOURNAL_ACTIVE_CACHE[cache_key] = active
                active["offset"] = journal.consume_plain_path(
                    segment_path,
                    lambda event: _apply_journal_event(active["summary"], event),
                    active["offset"],
                )
                summary = active["summary"]
            else:
                logical_name = segment_path.name.removesuffix(".gz")
                if segment_path.suffix == ".gz":
                    summary = segment_cache.get(logical_name)
                    if summary is None:
                        summary = _summarize_journal_events(journal.read_path(segment_path), limit)
                        segment_cache[logical_name] = summary
                else:
                    plain_key = (cache_key[0], limit, logical_name)
                    stat = segment_path.stat()
                    identity = (stat.st_dev, stat.st_ino)
                    plain = _JOURNAL_PLAIN_SEGMENT_CACHE.get(plain_key)
                    if plain is None or plain["identity"] != identity or stat.st_size < plain["offset"]:
                        plain = {"identity": identity, "offset": 0, "summary": _empty_journal_summary(limit)}
                        _JOURNAL_PLAIN_SEGMENT_CACHE[plain_key] = plain
                    plain["offset"] = journal.consume_plain_path(
                        segment_path,
                        lambda event: _apply_journal_event(plain["summary"], event),
                        plain["offset"],
                    )
                    summary = plain["summary"]
            _merge_journal_summary(total, summary)

    positions = {
        symbol: position for symbol, position in total["position_updates"].items() if position is not None
    }

    diagnostics = {
        "signal_reject_reasons": dict(total["signal_reject_reasons"]),
        "risk_reject_reasons": dict(total["risk_reject_reasons"]),
        "entry_modes": dict(total["entry_modes"]),
    }
    return {
        "path": str(journal_path),
        "exists": bool(segment_paths),
        "event_counts": dict(total["counts"]),
        "diagnostics": diagnostics,
        "market_state": total["market_state"] or {},
        "report": build_report(total["trades"]),
        "open_positions": list(positions.values()),
        "top_signals": total["top_signals"],
        "recent_events": list(total["recent_events"]),
    }


def close_persisted_position(
    cfg: BotConfig,
    account_state_path: str | Path,
    journal_path: str | Path,
    symbol: str,
    mark_price: float | None = None,
) -> dict[str, Any]:
    if not symbol:
        raise ValueError("symbol is required")
    state = load_account_snapshot(account_state_path)
    positions = list(state.get("positions", []))
    selected = next((row for row in positions if row.get("symbol") == symbol), None)
    if selected is None:
        raise ValueError(f"no persisted paper position for symbol: {symbol}")

    exit_source_price = float(mark_price or selected.get("mark_price") or selected["entry_price"])
    broker = PaperBroker(cfg)
    broker.cash = float(state.get("cash", 0.0))
    broker.positions = {str(selected["symbol"]): _position_from_snapshot(selected)}
    trade = broker.close_position(
        str(selected["symbol"]),
        price=exit_source_price,
        reason="MANUAL",
        timestamp=int(time.time()),
    )

    remaining_positions = {
        str(row["symbol"]): _position_from_snapshot(row)
        for row in positions
        if row.get("symbol") != symbol
    }
    mark_prices = {
        str(row["symbol"]): float(row.get("mark_price") or row.get("entry_price") or 0)
        for row in positions
        if row.get("symbol") != symbol
    }
    realized = float(state.get("realized_pnl", 0.0)) + trade.net_pnl
    updated = build_account_snapshot(cfg, broker.cash, remaining_positions, mark_prices, realized_pnl=realized)
    save_account_snapshot(account_state_path, updated)

    journal = Path(journal_path)
    journal.parent.mkdir(parents=True, exist_ok=True)
    with journal.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"type": "closed_trade", "data": asdict(trade)}, ensure_ascii=False, sort_keys=True) + "\n")
    return {"closed_trade": asdict(trade), "account": updated}


class PaperLoopController:
    def __init__(
        self,
        root: str | Path,
        python_executable: str | None = None,
        popen_factory: Callable[..., subprocess.Popen[Any]] | None = None,
        live_account_loader: Callable[[], dict[str, Any]] | None = None,
        live_account_ttl_seconds: int = 15,
        live_account_background_refresh: bool = True,
        live_account_initial_wait_seconds: float = 0.25,
    ):
        self.root = Path(root)
        self.python_executable = python_executable or sys.executable
        self.popen_factory = popen_factory or subprocess.Popen
        self.live_account_loader = live_account_loader or (lambda: build_live_account_snapshot(self.root / ".env"))
        self.live_account_ttl_seconds = max(1, int(live_account_ttl_seconds))
        self.live_account_background_refresh = live_account_background_refresh
        self.live_account_initial_wait_seconds = max(0.0, float(live_account_initial_wait_seconds))
        self.live_account_cache: dict[str, Any] | None = None
        self.live_account_cache_at = 0.0
        self.live_account_refreshing = False
        self.live_account_lock = threading.Lock()
        self.process: Any | None = None
        self.current_run: dict[str, Any] | None = None

    def start(self, profile: str, iterations: int, direction: str) -> dict[str, Any]:
        self._refresh_process()
        if self.process is not None:
            raise RuntimeError("paper loop is already running")
        if profile not in PROFILE_CONFIGS:
            raise ValueError(f"unknown profile: {profile}")
        if direction not in {"LONG", "SHORT", "AUTO"}:
            raise ValueError(f"unknown direction: {direction}")
        iterations = max(1, min(int(iterations), 24 * 60))

        run_id = time.strftime("%Y%m%d-%H%M%S")
        data_dir = self.root / "data" / "paper"
        data_dir.mkdir(parents=True, exist_ok=True)
        safe_profile = profile.replace("_", "-")
        journal = data_dir / f"ui-{safe_profile}-{run_id}.jsonl"
        stdout_path = data_dir / f"ui-{safe_profile}-{run_id}.stdout.log"
        stderr_path = data_dir / f"ui-{safe_profile}-{run_id}.stderr.log"
        account_state_path = data_dir / f"ui-{safe_profile}-{run_id}.account-state.json"

        command = [
            self.python_executable,
            "-m",
            "bot.cli",
            "paper-loop",
            "--iterations",
            str(iterations),
            "--journal",
            str(journal),
            "--direction",
            direction,
            "--account-state",
            str(account_state_path),
        ]
        config_path = PROFILE_CONFIGS[profile]
        if config_path is not None:
            command.extend(["--config", config_path])

        with stdout_path.open("a", encoding="utf-8") as stdout, stderr_path.open("a", encoding="utf-8") as stderr:
            self.process = self.popen_factory(command, cwd=str(self.root), stdout=stdout, stderr=stderr, text=True)
        self.current_run = {
            "run_id": run_id,
            "profile": profile,
            "profile_label": PROFILE_LABELS[profile],
            "iterations": iterations,
            "direction": direction,
            "journal": str(journal),
            "stdout": str(stdout_path),
            "stderr": str(stderr_path),
            "account_state": str(account_state_path),
            "pid": self.process.pid,
            "command": command,
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        return self.state()

    def stop(self) -> dict[str, Any]:
        self._refresh_process()
        if self.process is not None:
            self.process.terminate()
        return self.state()

    def close_position(self, symbol: str, mark_price: float | None = None) -> dict[str, Any]:
        self._refresh_process()
        if self.process is not None:
            raise RuntimeError("stop the running paper loop before manual close")
        run = self.current_run or {}
        profile = str(run.get("profile", "default"))
        cfg = _profile_config(profile)
        account_state_path = Path(run.get("account_state") or self.root / "data" / "paper" / "account-state.json")
        journal_path = Path(run.get("journal") or self.root / "data" / "paper" / "events.jsonl")
        return close_persisted_position(cfg, account_state_path, journal_path, symbol, mark_price)

    def state(self) -> dict[str, Any]:
        self._refresh_process()
        run = self.current_run or {}
        journal = run.get("journal")
        account_state_path = run.get("account_state") or str(self.root / "data" / "paper" / "account-state.json")
        snapshot = build_journal_snapshot(journal) if journal else build_journal_snapshot(self.root / "data" / "paper" / "events.jsonl")
        return {
            "running": self.process is not None,
            "run": run,
            "profiles": [{"id": key, "label": PROFILE_LABELS[key]} for key in PROFILE_CONFIGS],
            "snapshot": snapshot,
            "account": load_account_snapshot(account_state_path),
            "experiments": build_experiment_snapshot(self.root / "data" / "paper" / "experiments"),
            "live_account": self._live_account_state(),
            "stdout_tail": _read_tail(run.get("stdout")),
            "stderr_tail": _read_tail(run.get("stderr")),
        }

    def _refresh_process(self) -> None:
        if self.process is not None and self.process.poll() is not None:
            self.process = None

    def _live_account_state(self) -> dict[str, Any]:
        now = time.monotonic()
        with self.live_account_lock:
            cached = self.live_account_cache
            cache_age = now - self.live_account_cache_at
            if cached is not None and cache_age < self.live_account_ttl_seconds:
                return cached
            if cached is not None and self.live_account_background_refresh:
                self._start_live_account_refresh_locked()
                return _stale_live_account_state(cached, "")
            if cached is None and self.live_account_background_refresh:
                self._start_live_account_refresh_locked()
        if cached is None and self.live_account_background_refresh:
            warmed = self._wait_for_live_account_cache()
            if warmed is not None:
                return warmed
            return {
                "enabled": False,
                "ok": False,
                "stale": False,
                "account": empty_live_account_summary(),
                "error": "只读账户加载中",
                "last_error": "",
                "updated_at": int(time.time()),
            }
        try:
            state = self.live_account_loader()
        except Exception as exc:
            with self.live_account_lock:
                cached = self.live_account_cache
            if cached is not None:
                return _stale_live_account_state(cached, str(exc))
            state = {
                "enabled": False,
                "ok": False,
                "stale": False,
                "account": empty_live_account_summary(),
                "error": str(exc),
                "last_error": str(exc),
            }
        state.setdefault("stale", False)
        state.setdefault("updated_at", int(time.time()))
        with self.live_account_lock:
            self.live_account_cache = state
            self.live_account_cache_at = now
        return state

    def _start_live_account_refresh_locked(self) -> None:
        if self.live_account_refreshing:
            return
        self.live_account_refreshing = True
        thread = threading.Thread(target=self._refresh_live_account_cache, daemon=True)
        thread.start()

    def _refresh_live_account_cache(self) -> None:
        try:
            state = self.live_account_loader()
            state.setdefault("stale", False)
            state.setdefault("updated_at", int(time.time()))
            with self.live_account_lock:
                self.live_account_cache = state
                self.live_account_cache_at = time.monotonic()
                self.live_account_refreshing = False
        except Exception as exc:
            with self.live_account_lock:
                if self.live_account_cache is not None:
                    self.live_account_cache["last_error"] = str(exc)
                self.live_account_refreshing = False

    def _wait_for_live_account_cache(self) -> dict[str, Any] | None:
        deadline = time.monotonic() + self.live_account_initial_wait_seconds
        while time.monotonic() < deadline:
            with self.live_account_lock:
                if self.live_account_cache is not None:
                    return self.live_account_cache
            time.sleep(0.01)
        with self.live_account_lock:
            return self.live_account_cache


def build_live_account_snapshot(env_path: str | Path = ".env") -> dict[str, Any]:
    credentials = load_binance_credentials(env_path)
    usdt_cny_quote = resolve_usdt_cny_rate(
        fallback_rate=load_usdt_cny_rate(env_path),
        source_url=load_usdt_cny_rate_source_url(env_path),
        timeout_seconds=load_usdt_cny_rate_timeout_seconds(env_path),
        cache_seconds=load_usdt_cny_rate_cache_seconds(env_path),
    )
    client = BinanceSignedClient(credentials)
    errors: dict[str, str] = {}
    futures = empty_futures_account_summary()
    spot = empty_spot_account_summary()
    valuation = empty_account_valuation_summary()
    futures_ok = False
    spot_ok = False
    try:
        futures = summarize_account_info(client.account_information())
        futures_ok = True
    except Exception as exc:
        errors["futures"] = str(exc)
    try:
        spot = summarize_spot_account_info(client.spot_account_information())
        spot_ok = True
    except Exception as exc:
        errors["spot"] = str(exc)
    ok = futures_ok or spot_ok
    if ok:
        prices: dict[str, Any] = {}
        try:
            prices = client.spot_ticker_prices() if spot.get("assets") else {}
        except Exception as exc:
            errors["valuation"] = str(exc)
        valuation = estimate_account_value_usdt(futures, spot, prices, usdt_cny_rate=usdt_cny_quote["rate"])
        valuation.update(_exchange_rate_metadata(usdt_cny_quote))
    return {
        "enabled": True,
        "ok": ok,
        "stale": False,
        "partial": ok and bool(errors),
        "account": _combined_live_account_summary(futures, spot, valuation),
        "errors": errors,
        "error": "; ".join(f"{key}: {value}" for key, value in errors.items()) if errors else "",
        "last_error": "",
        "updated_at": int(time.time()),
    }


def build_experiment_snapshot(root: str | Path = "data/paper/experiments") -> dict[str, Any]:
    try:
        return build_experiment_report(root)
    except Exception as exc:
        return {
            "root": str(root),
            "strategies": [],
            "best": None,
            "error": str(exc),
        }


def empty_live_account_summary() -> dict[str, Any]:
    return _combined_live_account_summary(empty_futures_account_summary(), empty_spot_account_summary(), empty_account_valuation_summary())


def empty_futures_account_summary() -> dict[str, Any]:
    return {
        "account_type": "futures",
        "total_wallet_balance": "0",
        "total_unrealized_profit": "0",
        "available_balance": "0",
        "assets": [],
        "positions": [],
    }


def empty_spot_account_summary() -> dict[str, Any]:
    return {
        "account_type": "spot",
        "total_usdt_balance": "0",
        "available_usdt_balance": "0",
        "asset_count": 0,
        "trade_asset_count": 0,
        "earn_asset_count": 0,
        "assets": [],
        "trade_assets": [],
        "earn_assets": [],
    }


def empty_account_valuation_summary() -> dict[str, Any]:
    return {
        "valuation_currency": "USDT",
        "estimated_futures_usdt": "0",
        "estimated_spot_usdt": "0",
        "estimated_total_usdt": "0",
        "usdt_cny_rate": "0",
        "usdt_cny_rate_source": "unavailable",
        "usdt_cny_rate_source_label": "",
        "usdt_cny_rate_source_name": "",
        "usdt_cny_rate_source_url": "",
        "usdt_cny_rate_updated_at": 0,
        "usdt_cny_rate_next_update_at": 0,
        "usdt_cny_rate_error": "",
        "usdt_cny_rate_cached": False,
        "estimated_total_cny": "0",
        "priced_assets": [],
        "unpriced_assets": [],
        "unpriced_asset_count": 0,
    }


def _exchange_rate_metadata(quote: dict[str, Any]) -> dict[str, Any]:
    return {
        "usdt_cny_rate_source": str(quote.get("source", "")),
        "usdt_cny_rate_source_label": str(quote.get("source_label", "")),
        "usdt_cny_rate_source_name": str(quote.get("source_name", "")),
        "usdt_cny_rate_source_url": str(quote.get("source_url", "")),
        "usdt_cny_rate_updated_at": int(quote.get("updated_at") or 0),
        "usdt_cny_rate_next_update_at": int(quote.get("next_update_at") or 0),
        "usdt_cny_rate_error": str(quote.get("error", "")),
        "usdt_cny_rate_cached": bool(quote.get("cached", False)),
    }


def _combined_live_account_summary(
    futures: dict[str, Any],
    spot: dict[str, Any],
    valuation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    spot_assets = list(spot.get("assets", []))
    futures_assets = list(futures.get("assets", []))
    account = {
        "account_type": "futures+spot",
        "futures": futures,
        "spot": spot,
        "all_assets": spot_assets + futures_assets,
        "asset_count": len(spot_assets) + len(futures_assets),
        "spot_asset_count": len(spot_assets),
        "futures_asset_count": len(futures_assets),
        "total_wallet_balance": futures.get("total_wallet_balance", "0"),
        "total_unrealized_profit": futures.get("total_unrealized_profit", "0"),
        "available_balance": futures.get("available_balance", "0"),
        "assets": futures.get("assets", []),
        "positions": futures.get("positions", []),
    }
    account.update(valuation or empty_account_valuation_summary())
    return account


def _stale_live_account_state(cached: dict[str, Any], error: str) -> dict[str, Any]:
    state = dict(cached)
    state["ok"] = True
    state["stale"] = True
    if error:
        state["error"] = error
        state["last_error"] = error
    return state


def run_ui_server(host: str = "127.0.0.1", port: int = 8765, root: str | Path | None = None) -> None:
    workspace = Path(root) if root is not None else Path.cwd()
    controller = PaperLoopController(workspace)

    class Handler(DashboardHandler):
        pass

    Handler.controller = controller
    server = LocalThreadingHTTPServer((host, port), Handler)
    try:
        print(f"UI running at http://{host}:{port}")
    except Exception:
        pass
    server.serve_forever()


class DashboardHandler(BaseHTTPRequestHandler):
    controller: PaperLoopController

    def do_GET(self) -> None:
        if self.path == "/" or self.path.startswith("/?"):
            self._send_html(DASHBOARD_HTML)
            return
        if self.path == "/api/state":
            self._send_json(self.controller.state())
            return
        self.send_error(404)

    def do_POST(self) -> None:
        if self.path == "/api/start":
            try:
                payload = self._read_json()
                state = self.controller.start(
                    profile=str(payload.get("profile", "20usdt_aggressive")),
                    iterations=int(payload.get("iterations", 60)),
                    direction=str(payload.get("direction", "AUTO")),
                )
                self._send_json(state)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
            return
        if self.path == "/api/stop":
            self._send_json(self.controller.stop())
            return
        if self.path == "/api/close-position":
            try:
                payload = self._read_json()
                result = self.controller.close_position(
                    str(payload.get("symbol", "")),
                    float(payload["mark_price"]) if payload.get("mark_price") is not None else None,
                )
                self._send_json({"result": result, "state": self.controller.state()})
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
            return
        self.send_error(404)

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _open_positions(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    positions: dict[str, dict[str, Any]] = {}
    for event in events:
        event_type = event.get("type")
        data = event.get("data", {})
        symbol = data.get("symbol")
        if not symbol:
            continue
        if event_type == "open_position":
            positions[symbol] = data
        elif event_type == "closed_trade":
            positions.pop(symbol, None)
    return list(positions.values())


def _reason_counts(events: list[dict[str, Any]], event_type: str) -> dict[str, int]:
    counter: Counter[str] = Counter()
    for event in events:
        if event.get("type") != event_type:
            continue
        reason = str(event.get("data", {}).get("reason") or "unknown")
        counter[reason] += 1
    return dict(counter)


def _entry_mode_counts(events: list[dict[str, Any]]) -> dict[str, int]:
    counter: Counter[str] = Counter()
    for event in events:
        if event.get("type") != "signal":
            continue
        entry_mode = str(event.get("data", {}).get("entry_mode") or "UNKNOWN")
        counter[entry_mode] += 1
    return dict(counter)


def _profile_config(profile: str) -> BotConfig:
    path = PROFILE_CONFIGS.get(profile)
    return load_config(path)


def _position_from_snapshot(row: dict[str, Any]) -> Position:
    mark = float(row.get("mark_price") or row.get("entry_price") or 0)
    return Position(
        symbol=str(row["symbol"]),
        direction=row["direction"],
        quantity=float(row["quantity"]),
        entry_price=float(row["entry_price"]),
        stop_price=float(row["stop_price"]),
        opened_at=int(row.get("opened_at", 0)),
        grade=row.get("grade", "B"),
        entry_mode=row.get("entry_mode", "DIRECT_BREAKOUT"),
        highest_price=max(float(row["entry_price"]), mark),
        lowest_price=min(float(row["entry_price"]), mark),
        reference_entry_price=float(row.get("reference_entry_price") or row.get("entry_price") or 0),
        entry_fee=float(row.get("entry_fee") or 0.0),
        entry_reference_basis_cost=float(row.get("entry_reference_basis_cost") or 0.0),
        entry_slippage_cost=float(row.get("entry_slippage_cost") or 0.0),
        entry_spread_cost=float(row.get("entry_spread_cost") or 0.0),
        funding_rate=float(row.get("funding_rate") or 0.0),
        entry_order_type=str(row.get("entry_order_type") or "MARKET"),
        entry_liquidity=str(row.get("entry_liquidity") or "TAKER"),
        initial_quantity=float(row.get("initial_quantity") or row.get("quantity") or 0.0),
        initial_stop_price=float(row.get("initial_stop_price") or row.get("stop_price") or 0.0),
        partial_take_profit_done=bool(row.get("partial_take_profit_done") or False),
        breakeven_stop_set=bool(row.get("breakeven_stop_set") or False),
    )


def _read_tail(path: str | Path | None, max_chars: int = 4000) -> str:
    if not path:
        return ""
    file_path = Path(path)
    if not file_path.exists():
        return ""
    text = file_path.read_text(encoding="utf-8", errors="replace")
    return text[-max_chars:]


_LEGACY_DASHBOARD_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>量化交易面板</title>
  <style>
    :root { --bg:#f5f7fb; --panel:#fff; --line:#d8dee9; --text:#111827; --muted:#667085; --accent:#2563eb; --good:#047857; --bad:#b91c1c; --warn:#b45309; }
    * { box-sizing: border-box; }
    html,body { width:100%; overflow-x:hidden; }
    body { margin:0; background:var(--bg); color:var(--text); font:14px/1.45 "Segoe UI", "Microsoft YaHei", Arial, sans-serif; }
    header { width:100%; height:64px; display:flex; align-items:center; justify-content:space-between; gap:12px; padding:0 24px; background:var(--panel); border-bottom:1px solid var(--line); }
    header div { display:flex; align-items:center; flex:0 0 auto; }
    h1 { min-width:0; margin:0; font-size:18px; }
    main { width:100%; padding:18px 24px 24px; max-width:1440px; margin:0 auto; display:flex; flex-direction:column; }
    .dot { width:10px; height:10px; border-radius:50%; background:#94a3b8; display:inline-block; margin-right:8px; }
    .dot.running { background:var(--good); }
    .layout { display:grid; grid-template-columns:340px minmax(0,1fr); gap:16px; }
    #appSummary { order:1; }
    .layout { order:2; }
    #paperOverview { order:3; margin-top:16px; }
    #accountOverview { order:4; }
    .panel,.metric { min-width:0; background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:16px; }
    .summary { margin-bottom:16px; padding:20px; }
    .summary-main { display:grid; grid-template-columns:minmax(0,1.4fr) minmax(320px,1fr); gap:18px; align-items:stretch; }
    .eyebrow { color:var(--muted); font-size:12px; font-weight:650; }
    .summary h2 { margin:6px 0 8px; font-size:28px; line-height:1.15; }
    .summary p { margin:0; max-width:760px; color:var(--muted); font-size:15px; }
    .summary-cards { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; }
    .summary-card { min-width:0; border:1px solid #eef2f7; border-radius:8px; padding:14px; background:#f8fafc; }
    .summary-card span { display:block; margin-bottom:8px; color:var(--muted); font-size:12px; }
    .summary-card strong { display:block; overflow-wrap:anywhere; font-size:18px; }
    .quick-start h2 { margin-top:0; }
    .help-text { margin:10px 0 0; color:var(--muted); font-size:12px; }
    .metrics { display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:10px; margin-bottom:16px; }
    .metric span { display:block; color:var(--muted); font-size:12px; margin-bottom:6px; }
    .metric strong { font-size:22px; }
    .live-account { margin-bottom:16px; }
    .live-head { display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:12px; }
    .live-head h2 { margin:0; }
    .live-summary { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin-bottom:12px; }
    .live-summary span { display:block; color:var(--muted); font-size:12px; margin-bottom:4px; }
    .live-summary strong { display:block; font-size:18px; overflow-wrap:anywhere; }
    .table-title { margin:14px 0 8px; font-size:14px; }
    label { display:block; margin:12px 0 6px; color:var(--muted); font-size:12px; }
    select,input { width:100%; height:38px; border:1px solid var(--line); border-radius:6px; padding:0 10px; background:#fff; color:var(--text); font:inherit; }
    button { height:34px; border:0; border-radius:6px; color:#fff; background:var(--accent); font-weight:650; cursor:pointer; padding:0 10px; }
    button.danger { background:var(--bad); }
    button:disabled { opacity:.45; cursor:default; }
    .buttons { display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-top:16px; }
    .grid2 { display:grid; grid-template-columns:1fr 1fr; gap:16px; }
    .table-wrap { overflow-x:auto; }
    table { width:100%; border-collapse:collapse; }
    th,td { padding:8px 6px; border-bottom:1px solid #eef2f7; text-align:left; vertical-align:top; }
    th { color:var(--muted); font-size:12px; }
    .pill { display:inline-flex; align-items:center; height:22px; padding:0 8px; border-radius:999px; background:#e8eefc; color:#1747a6; font-size:12px; font-weight:650; }
    .pill.good { background:#dff4ea; color:var(--good); }
    .pill.warn { background:#fff4dc; color:var(--warn); }
    .small { color:var(--muted); font-size:12px; }
    .mono { font-family:Consolas, monospace; font-size:12px; }
    .events { max-height:420px; overflow:auto; }
    .event-row { display:grid; grid-template-columns:120px minmax(0,1fr); gap:10px; padding:8px 0; border-bottom:1px solid #eef2f7; }
    pre { min-height:80px; max-height:220px; overflow:auto; margin:0; padding:10px; background:#0f172a; color:#dbeafe; border-radius:6px; font-size:12px; white-space:pre-wrap; }
    @media (max-width:980px){ .summary-main,.layout,.grid2{grid-template-columns:1fr;} .metrics{grid-template-columns:repeat(2,minmax(0,1fr));} .live-summary{grid-template-columns:repeat(2,minmax(0,1fr));} main{padding:14px;} }
    @media (max-width:640px){ header{padding:0 14px;} #statusText{display:none;} .dot{margin-right:0;} .summary{padding:16px;} .summary h2{font-size:22px;} .summary-cards{grid-template-columns:1fr;} .metrics,.live-summary{grid-template-columns:1fr;} .event-row{grid-template-columns:1fr;} .buttons{grid-template-columns:1fr;} }
  </style>
</head>
<body>
  <header><h1>量化交易面板</h1><div><span id="statusDot" class="dot"></span><span id="statusText">加载中</span></div></header>
  <main>
    <section id="appSummary" class="panel summary">
      <div class="summary-main">
        <div>
          <span class="eyebrow">一眼看懂</span>
          <h2 id="summaryHealth">正在读取状态</h2>
          <p id="summaryReason">主要原因：等待本地模拟和只读账户数据返回。</p>
        </div>
        <div class="summary-cards">
          <div class="summary-card"><span>市场</span><strong id="summaryMarket">--</strong></div>
          <div class="summary-card"><span>账户</span><strong id="summaryAccount">--</strong></div>
          <div class="summary-card"><span>模拟</span><strong id="summaryPaper">--</strong></div>
        </div>
      </div>
    </section>
    <section id="paperOverview" class="metrics" aria-label="模拟账户概览">
      <div class="metric"><span>模拟资金</span><strong id="mCash">0</strong></div>
      <div class="metric"><span>模拟权益</span><strong id="mEquity">0</strong></div>
      <div class="metric"><span>浮动盈亏</span><strong id="mUnrealized">0</strong></div>
      <div class="metric"><span>已用保证金</span><strong id="mMargin">0</strong></div>
      <div class="metric"><span>已平仓</span><strong id="mClosed">0</strong></div>
      <div class="metric"><span>胜率</span><strong id="mWin">0%</strong></div>
      <div class="metric"><span>净收益</span><strong id="mNetPnl">0</strong></div>
      <div class="metric"><span>总成本</span><strong id="mTotalCost">0</strong></div>
      <div class="metric"><span>手续费</span><strong id="mFees">0</strong></div>
      <div class="metric"><span>滑点</span><strong id="mSlippageCost">0</strong></div>
      <div class="metric"><span>点差</span><strong id="mSpreadCost">0</strong></div>
      <div class="metric"><span>资金费</span><strong id="mFundingCost">0</strong></div>
      <div class="metric"><span>市场状态</span><strong id="mMarketRegime">--</strong></div>
      <div class="metric"><span>信号拒绝</span><strong id="mSignalRejectTop">--</strong></div>
      <div class="metric"><span>风控拒绝</span><strong id="mRiskRejectTop">--</strong></div>
    </section>
    <section id="accountOverview" class="panel live-account">
      <div class="live-head"><h2>实盘账户</h2><span id="liveAccountStatus" class="pill">只读</span></div>
      <div class="live-summary">
        <div><span>总资产估算(USDT)</span><strong id="mEstimatedTotal">--</strong></div>
        <div><span>人民币估算(CNY)</span><strong id="mEstimatedCny">--</strong></div>
        <div><span>非零资产总数</span><strong id="mAllAssetCount">--</strong></div>
        <div><span>现货资产数</span><strong id="mSpotAssetCount">--</strong></div>
        <div><span>理财/赚币资产</span><strong id="mEarnAssetCount">--</strong></div>
        <div><span>可用现货 USDT</span><strong id="mSpotUsdt">--</strong></div>
        <div><span>合约钱包 USDT</span><strong id="mLiveWallet">--</strong></div>
        <div><span>实盘合约持仓</span><strong id="mLivePositionCount">--</strong></div>
      </div>
      <h3 class="table-title">普通现货资产</h3>
      <div class="table-wrap"><table><thead><tr><th>资产</th><th>可用</th><th>锁定</th><th>合计</th></tr></thead><tbody id="spotAssets"></tbody></table></div>
      <h3 class="table-title">理财/赚币资产（LD 开头）</h3>
      <div class="table-wrap"><table><thead><tr><th>资产</th><th>可用</th><th>锁定</th><th>合计</th></tr></thead><tbody id="earnAssets"></tbody></table></div>
      <h3 class="table-title">合约资产与持仓</h3>
      <div class="grid2">
        <div class="table-wrap"><table><thead><tr><th>合约资产</th><th>钱包</th><th>浮盈亏</th><th>保证金</th></tr></thead><tbody id="liveAssets"></tbody></table></div>
        <div class="table-wrap"><table><thead><tr><th>合约标的</th><th>数量</th><th>开仓价</th><th>浮盈亏</th><th>杠杆</th></tr></thead><tbody id="livePositions"></tbody></table></div>
      </div>
      <div class="small" id="liveAccountNote"></div>
      <div class="small" id="liveAccountError"></div>
    </section>
    <section class="layout">
      <aside id="quickStart" class="panel quick-start">
        <h2>控制台：开始模拟</h2>
        <label>策略档位</label><select id="profile"><option value="20usdt_aggressive">20U 激进</option><option value="20usdt">20U 保守</option><option value="default">默认</option></select>
        <label>方向</label><select id="direction"><option value="AUTO">自动 (AUTO)</option><option value="LONG">做多 (LONG)</option><option value="SHORT">做空 (SHORT)</option></select>
        <label>轮数</label><input id="iterations" type="number" min="1" max="1440" value="60" />
        <div class="buttons"><button id="startBtn">启动</button><button id="stopBtn" class="danger">停止</button></div>
        <p class="help-text">仅模拟交易。实盘账户只读，不会真实下单。</p>
        <div class="small" id="journalPath"></div>
      </aside>
      <section>
        <div class="panel" style="margin-bottom:16px">
          <h2>为什么没开仓</h2>
          <div class="grid2">
            <div>
              <h3 class="table-title">运行状态</h3>
              <div id="strategyStatus" class="small">--</div>
              <h3 class="table-title">入场模式</h3>
              <div id="entryModes" class="small">--</div>
            </div>
            <div>
              <h3 class="table-title">信号拒绝原因</h3>
              <div id="rejectReasons" class="small">--</div>
              <h3 class="table-title">风控拒绝原因</h3>
              <div id="riskRejectReasons" class="small">--</div>
            </div>
          </div>
        </div>
        <div class="grid2">
          <div class="panel"><h2>模拟持仓</h2><div class="table-wrap"><table><thead><tr><th>标的</th><th>数量</th><th>入场价</th><th>标记价</th><th>浮盈亏</th><th>风险</th><th></th></tr></thead><tbody id="positions"></tbody></table></div></div>
          <div class="panel"><h2>优先信号</h2><div class="table-wrap"><table><thead><tr><th>标的</th><th>分数</th><th>等级</th><th>入场模式</th></tr></thead><tbody id="signals"></tbody></table></div></div>
        </div>
        <div id="strategyComparison" class="panel" style="margin-top:16px">
          <div class="panel-head"><h2>策略对比</h2><span id="experimentBest" class="pill">等待数据</span></div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>排名</th><th>策略</th><th>净收益</th><th>胜率</th><th>交易</th><th>最大回撤</th><th>成本</th><th>权益/持仓</th></tr></thead>
              <tbody id="experimentRows"></tbody>
            </table>
          </div>
        </div>
        <div id="advancedDetails" class="grid2" style="margin-top:16px">
          <div class="panel"><h2>近期事件</h2><div id="events" class="events"></div></div>
          <div class="panel"><h2>输出</h2><pre id="stdout"></pre><h2>错误</h2><pre id="stderr"></pre></div>
        </div>
      </section>
    </section>
  </main>
  <script>
    const $ = id => document.getElementById(id);
    const unavailable = "--";
    const fmt = (v,d=4) => { const n=Number(v||0); return Number.isFinite(n) ? n.toFixed(d).replace(/\.?0+$/,"") : ""; };
    async function api(path, options={}) { const r=await fetch(path,{headers:{"Content-Type":"application/json"},...options}); const d=await r.json(); if(!r.ok) throw new Error(d.error||"请求失败"); return d; }
    function esc(t){ return String(t).replace(/[&<>"']/g, m => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[m])); }
    function count(snapshot,key){ return (snapshot.event_counts && snapshot.event_counts[key]) || 0; }
    function topEntry(counts){ return Object.entries(counts||{}).sort((a,b)=>b[1]-a[1])[0] || null; }
    function friendlyReason(reason){
      const map = {
        entry_mode_none: "没有出现合格入场形态",
        market_regime_not_aligned: "方向和市场环境不一致",
        cost_too_high: "手续费/滑点相对止损太高",
        depth_insufficient: "盘口深度不够",
        spread_too_wide: "买卖价差太大",
        position_size_zero: "仓位太小或风控不允许",
        risk_circuit_or_position_limit: "达到持仓或亏损限制",
        symbol_cooldown: "该币种止损后冷却中",
        symbol_daily_stopout_limit: "该币种今天止损次数已满"
      };
      return map[reason] || reason || "--";
    }
    function topReason(counts){ const row=topEntry(counts); return row ? `${friendlyReason(row[0])} ${row[1]}` : "--"; }
    function formatCounts(counts){ const rows=Object.entries(counts||{}).sort((a,b)=>b[1]-a[1]); return rows.length ? rows.map(([k,v])=>`${esc(friendlyReason(k))}: ${v}`).join("<br>") : "--"; }
    function explainState(running, account, snapshot, diagnostics, marketState, live){
      const positions = (account.positions||[]).length;
      const market = marketState.market_regime || "--";
      const candidates = marketState.candidate_count || count(snapshot,"candidate");
      const opened = marketState.opened_count || count(snapshot,"open_position");
      const signalReject = topEntry(diagnostics.signal_reject_reasons);
      const riskReject = topEntry(diagnostics.risk_reject_reasons);
      const liveOk = !!(live && (live.ok || live.stale));
      const liveAccount = (live && live.account) || {};
      const estimatedTotal = liveAccount.estimated_total_usdt;
      const estimatedCny = liveAccount.estimated_total_cny;
      let health = running ? "模拟盘正在运行" : "模拟盘已停止";
      if (positions > 0) health = `当前有 ${positions} 个模拟持仓`;
      let reason = "主要原因：等待下一轮扫描。";
      if (riskReject) reason = `主要原因：${friendlyReason(riskReject[0])}（${riskReject[1]} 次）。`;
      else if (signalReject) reason = `主要原因：${friendlyReason(signalReject[0])}（${signalReject[1]} 次）。`;
      else if (!running && candidates === 0) reason = "主要原因：还没有运行模拟盘，点“启动”后才会扫描。";
      else if (opened > 0) reason = "主要原因：已经有符合条件的信号被执行。";
      else if (candidates > 0) reason = "主要原因：扫到了候选币，但还没有达到入场条件。";
      return {
        health,
        reason,
        market: `${market} / 候选 ${candidates}`,
        account: liveOk && estimatedTotal ? `${fmt(estimatedTotal)} USDT / ${fmt(estimatedCny,2)} CNY` : (liveOk ? "只读正常" : "只读不可用"),
        paper: `${positions} 持仓 / 已平 ${count(snapshot,"closed_trade")}`
      };
    }
    function renderLiveAccount(live){
      live = live || {};
      const account = live.account || {};
      const futures = account.futures || account || {};
      const spot = account.spot || {};
      const spotAssets = spot.assets || [];
      const earnAssets = spot.earn_assets || spotAssets.filter(a => String(a.asset || "").toUpperCase().startsWith("LD"));
      const tradeAssets = spot.trade_assets || spotAssets.filter(a => !String(a.asset || "").toUpperCase().startsWith("LD"));
      const allAssets = account.all_assets || [...(spot.assets || []), ...(futures.assets || [])];
      const ok = !!live.ok;
      const stale = !!live.stale;
      const readable = ok || stale;
      const unpricedCount = Number(account.unpriced_asset_count || 0);
      $("liveAccountStatus").textContent = ok ? (stale ? "只读数据过期" : "只读连接正常") : "只读不可用";
      $("liveAccountStatus").className = "pill " + (ok && !stale ? "good" : "warn");
      $("mEstimatedTotal").textContent = readable ? fmt(account.estimated_total_usdt) : unavailable;
      $("mEstimatedCny").textContent = readable ? fmt(account.estimated_total_cny,2) : unavailable;
      $("mAllAssetCount").textContent = readable ? allAssets.length : unavailable;
      $("mSpotAssetCount").textContent = readable ? spotAssets.length : unavailable;
      $("mEarnAssetCount").textContent = readable ? earnAssets.length : unavailable;
      $("mLiveWallet").textContent = readable ? fmt(futures.total_wallet_balance) : unavailable;
      $("mLivePositionCount").textContent = readable ? (futures.positions || []).length : unavailable;
      $("mSpotUsdt").textContent = readable ? fmt(spot.available_usdt_balance) : unavailable;
      $("liveAccountNote").textContent = readable && account.usdt_cny_rate ? `人民币按 1 USDT ≈ ${fmt(account.usdt_cny_rate,4)} CNY 估算` : "";
      $("liveAccountError").textContent = [live.error || live.last_error || "", readable && unpricedCount > 0 ? `未估值资产 ${unpricedCount} 个` : ""].filter(Boolean).join("；");
      $("liveAssets").innerHTML = readable && (futures.assets || []).length ? (futures.assets || []).map(a => `<tr><td>${esc(a.asset)}</td><td>${fmt(a.wallet_balance)}</td><td>${fmt(a.unrealized_profit)}</td><td>${fmt(a.margin_balance)}</td></tr>`).join("") : `<tr><td colspan="4" class="small">${readable ? "无非零合约资产" : "合约数据不可用"}</td></tr>`;
      $("livePositions").innerHTML = readable && (futures.positions || []).length ? (futures.positions || []).map(p => `<tr><td>${esc(p.symbol)}</td><td>${fmt(p.position_amt,8)}</td><td>${fmt(p.entry_price,8)}</td><td>${fmt(p.unrealized_profit)}</td><td>${esc(p.leverage)}</td></tr>`).join("") : `<tr><td colspan="5" class="small">${readable ? "无合约持仓" : "合约数据不可用"}</td></tr>`;
      $("spotAssets").innerHTML = readable && tradeAssets.length ? tradeAssets.map(a => `<tr><td>${esc(a.asset)}</td><td>${fmt(a.free_balance,8)}</td><td>${fmt(a.locked_balance,8)}</td><td>${fmt(a.total_balance,8)}</td></tr>`).join("") : `<tr><td colspan="4" class="small">${readable ? "无普通现货资产" : "现货数据不可用"}</td></tr>`;
      $("earnAssets").innerHTML = readable && earnAssets.length ? earnAssets.map(a => `<tr><td>${esc(a.asset)}</td><td>${fmt(a.free_balance,8)}</td><td>${fmt(a.locked_balance,8)}</td><td>${fmt(a.total_balance,8)}</td></tr>`).join("") : `<tr><td colspan="4" class="small">${readable ? "无理财/赚币资产" : "理财数据不可用"}</td></tr>`;
    }
    function renderExperiments(experiments){
      experiments = experiments || {};
      const rows = experiments.strategies || [];
      const best = experiments.best || null;
      $("experimentBest").textContent = best ? `领先：${best.label || best.name}` : "等待实验数据";
      $("experimentBest").className = "pill " + (best ? "good" : "warn");
      $("experimentRows").innerHTML = rows.length ? rows.map(row => {
        const report = row.report || {};
        const account = row.account || {};
        const eventCounts = row.event_counts || {};
        const trades = report.trade_count || eventCounts.closed_trade || 0;
        const positions = (account.positions || []).length;
        return `<tr><td>${row.rank || "--"}</td><td>${esc(row.label || row.name)}<br><span class="small">${esc(row.name)}</span></td><td>${fmt(report.total_net_pnl)}</td><td>${fmt((report.win_rate||0)*100,1)}%</td><td>${trades}</td><td>${fmt(report.max_drawdown)}</td><td>${fmt(report.total_cost)}</td><td>${fmt(account.equity)} / ${positions}</td></tr>`;
      }).join("") : `<tr><td colspan="8" class="small">${experiments.error ? esc(experiments.error) : "还没有策略实验数据"}</td></tr>`;
    }
    function render(state){
      const running=state.running, account=state.account||{}, snapshot=state.snapshot||{}, report=snapshot.report||{};
      const diagnostics=snapshot.diagnostics||{}, marketState=snapshot.market_state||{};
      $("statusDot").className = "dot" + (running ? " running" : "");
      $("statusText").textContent = running ? "运行中" : "已停止";
      $("startBtn").disabled = running; $("stopBtn").disabled = !running;
      $("mCash").textContent=fmt(account.cash); $("mEquity").textContent=fmt(account.equity); $("mUnrealized").textContent=fmt(account.unrealized_pnl); $("mMargin").textContent=fmt(account.used_margin);
      $("mClosed").textContent=count(snapshot,"closed_trade"); $("mWin").textContent=fmt((report.win_rate||0)*100,1)+"%";
      $("mNetPnl").textContent=fmt(report.total_net_pnl);
      $("mTotalCost").textContent=fmt(report.total_cost);
      $("mFees").textContent=fmt(report.fees);
      $("mSlippageCost").textContent=fmt(report.slippage_cost);
      $("mSpreadCost").textContent=fmt(report.spread_cost);
      $("mFundingCost").textContent=fmt(report.funding_cost);
      $("mMarketRegime").textContent=marketState.market_regime||"--";
      $("mSignalRejectTop").textContent=topReason(diagnostics.signal_reject_reasons);
      $("mRiskRejectTop").textContent=topReason(diagnostics.risk_reject_reasons);
      const simpleState=explainState(running, account, snapshot, diagnostics, marketState, state.live_account);
      $("summaryHealth").textContent=simpleState.health;
      $("summaryReason").textContent=simpleState.reason;
      $("summaryMarket").textContent=simpleState.market;
      $("summaryAccount").textContent=simpleState.account;
      $("summaryPaper").textContent=simpleState.paper;
      $("strategyStatus").innerHTML = `市场：${esc(marketState.market_regime||"--")}<br>候选：${marketState.candidate_count||0}，信号：${marketState.signal_count||count(snapshot,"signal")}，开仓：${marketState.opened_count||count(snapshot,"open_position")}`;
      $("entryModes").innerHTML = formatCounts(diagnostics.entry_modes);
      $("rejectReasons").innerHTML = formatCounts(diagnostics.signal_reject_reasons);
      $("riskRejectReasons").innerHTML = formatCounts(diagnostics.risk_reject_reasons);
      renderExperiments(state.experiments);
      renderLiveAccount(state.live_account);
      $("journalPath").textContent = state.run && state.run.journal ? state.run.journal : "";
      $("stdout").textContent=state.stdout_tail||""; $("stderr").textContent=state.stderr_tail||"";
      $("positions").innerHTML=(account.positions||[]).map(p=>`<tr><td>${p.symbol}<br><span class="small">${p.direction}</span></td><td>${fmt(p.quantity,8)}</td><td>${fmt(p.entry_price,8)}</td><td>${fmt(p.mark_price,8)}</td><td>${fmt(p.unrealized_pnl,4)}</td><td>${fmt((p.stop_distance_pct||0)*100,2)}%</td><td><button class="danger" onclick="closePosition('${p.symbol}', ${p.mark_price})">平仓</button></td></tr>`).join("") || `<tr><td colspan="7" class="small">无模拟持仓</td></tr>`;
      $("signals").innerHTML=(snapshot.top_signals||[]).slice(0,8).map(s=>{ const g=s.score&&s.score.grade||""; return `<tr><td>${s.symbol}</td><td>${s.score&&s.score.total||0}</td><td><span class="pill ${g==="A"?"good":g==="B"?"warn":""}">${g}</span></td><td>${s.entry_mode}</td></tr>`; }).join("") || `<tr><td colspan="4" class="small">无信号</td></tr>`;
      $("events").innerHTML=(snapshot.recent_events||[]).slice(-35).reverse().map(e=>`<div class="event-row"><div><span class="pill">${e.type}</span></div><div class="mono">${esc(JSON.stringify(e.data))}</div></div>`).join("") || `<div class="small">无事件</div>`;
    }
    async function refresh(){ try{ render(await api("/api/state")); } catch(e){ $("statusText").textContent=e.message; } }
    async function closePosition(symbol, markPrice){ render((await api("/api/close-position",{method:"POST",body:JSON.stringify({symbol,mark_price:markPrice})})).state); }
    $("startBtn").onclick=async()=>render(await api("/api/start",{method:"POST",body:JSON.stringify({profile:$("profile").value,direction:$("direction").value,iterations:Number($("iterations").value||60)})}));
    $("stopBtn").onclick=async()=>render(await api("/api/stop",{method:"POST",body:"{}"}));
    refresh(); setInterval(refresh,3000);
  </script>
</body>
</html>"""


DASHBOARD_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>量化交易面板</title>
  <style>
    :root {
      --bg:#f3f5f2; --panel:#ffffff; --soft:#f7f8f5; --line:#dfe4dc;
      --text:#18201c; --muted:#68746d; --accent:#2f6f5e; --accent-soft:#e5f0ec;
      --good:#087f5b; --bad:#b42318; --warn:#a15c07;
    }
    * { box-sizing:border-box; }
    html,body { width:100%; overflow-x:hidden; }
    body {
      margin:0; background:var(--bg); color:var(--text);
      font:14px/1.5 "Segoe UI", "Microsoft YaHei", Arial, sans-serif;
      font-variant-numeric:tabular-nums;
    }
    header {
      height:58px; display:flex; align-items:center; justify-content:space-between;
      gap:12px; padding:0 24px; border-bottom:1px solid var(--line);
      background:rgba(255,255,255,.86); backdrop-filter:blur(10px);
      position:sticky; top:0; z-index:5;
    }
    header h1 { margin:0; font-size:17px; font-weight:700; }
    header div { display:flex; align-items:center; gap:8px; color:var(--muted); }
    main { max-width:1360px; margin:0 auto; padding:18px 24px 28px; }
    h2,h3,p { margin-top:0; }
    .dot { width:9px; height:9px; border-radius:50%; background:#98a29e; display:inline-block; }
    .dot.running { background:var(--good); }
    .panel {
      min-width:0; background:var(--panel); border:1px solid var(--line);
      border-radius:8px; padding:16px;
    }
    .summary {
      display:flex; align-items:flex-start; justify-content:space-between; gap:16px;
      padding:18px 0 14px; border:0; background:transparent;
    }
    .eyebrow { color:var(--muted); font-size:12px; font-weight:650; }
    .summary h2 { margin:4px 0 6px; font-size:24px; line-height:1.2; text-wrap:balance; }
    .summary p { margin:0; max-width:760px; color:var(--muted); }
    .summary-cards { display:flex; gap:8px; flex-wrap:wrap; justify-content:flex-end; }
    .summary-card { min-width:108px; padding:8px 10px; border:1px solid var(--line); border-radius:6px; background:var(--soft); }
    .summary-card span { display:block; margin-bottom:2px; color:var(--muted); font-size:12px; }
    .summary-card strong { display:block; font-size:13px; overflow-wrap:anywhere; }
    .core-grid { display:grid; grid-template-columns:1.35fr repeat(3,minmax(0,1fr)); gap:12px; margin-bottom:14px; }
    .core-tile {
      min-width:0; padding:16px; border:1px solid var(--line); border-radius:8px; background:var(--panel);
    }
    .core-tile.primary { background:#edf5f1; border-color:#cfe1d9; }
    .core-tile span { display:block; color:var(--muted); font-size:12px; margin-bottom:8px; }
    .core-tile strong { display:block; font-size:28px; line-height:1.05; overflow-wrap:anywhere; }
    .core-tile small { display:block; margin-top:8px; color:var(--muted); overflow-wrap:anywhere; }
    .workspace-grid { display:grid; grid-template-columns:320px minmax(0,1fr) minmax(300px,.9fr); gap:14px; align-items:start; margin-bottom:14px; }
    .panel-head { display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:12px; }
    .panel-head h2 { margin:0; font-size:16px; }
    .quick-start h2 { margin:0; font-size:16px; }
    label { display:block; margin:12px 0 6px; color:var(--muted); font-size:12px; }
    select,input {
      width:100%; height:38px; border:1px solid var(--line); border-radius:6px;
      padding:0 10px; background:#fff; color:var(--text); font:inherit;
    }
    button {
      height:36px; border:0; border-radius:6px; color:#fff; background:var(--accent);
      font-weight:650; cursor:pointer; padding:0 12px; transition:transform .16s ease, opacity .16s ease, background .16s ease;
    }
    button:hover { background:#285f51; }
    button:active { transform:translateY(1px); }
    button:focus-visible, select:focus-visible, input:focus-visible { outline:2px solid #93c5b7; outline-offset:2px; }
    button.danger { background:var(--bad); }
    button:disabled { opacity:.45; cursor:default; transform:none; }
    .buttons { display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-top:16px; }
    .help-text,.small { color:var(--muted); font-size:12px; }
    .live-summary,.metrics { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; }
    .metrics { grid-template-columns:repeat(3,minmax(0,1fr)); }
    .metric,.metric-row {
      min-width:0; padding:10px 0; border-bottom:1px solid #edf0ea;
    }
    .metric span,.metric-row span { display:block; color:var(--muted); font-size:12px; margin-bottom:3px; }
    .metric strong,.metric-row strong { display:block; font-size:18px; overflow-wrap:anywhere; }
    .metric-row:last-child,.metric:last-child { border-bottom:0; }
    .diagnostics-grid,.grid2 { display:grid; grid-template-columns:1fr 1fr; gap:14px; }
    .table-title { margin:14px 0 8px; font-size:13px; }
    .table-wrap { overflow-x:auto; }
    table { width:100%; border-collapse:collapse; }
    th,td { padding:8px 6px; border-bottom:1px solid #edf0ea; text-align:left; vertical-align:top; }
    th { color:var(--muted); font-size:12px; font-weight:650; }
    .pill {
      display:inline-flex; align-items:center; min-height:22px; padding:0 8px; border-radius:999px;
      background:var(--accent-soft); color:#235445; font-size:12px; font-weight:650;
    }
    .pill.good { background:#dff3e9; color:var(--good); }
    .pill.warn { background:#fff2d8; color:var(--warn); }
    details.panel { padding:0; overflow:hidden; }
    details.panel > summary {
      list-style:none; cursor:pointer; padding:14px 16px; font-weight:700;
      display:flex; align-items:center; justify-content:space-between; gap:12px;
    }
    details.panel > summary::-webkit-details-marker { display:none; }
    details.panel > summary::after { content:"展开"; color:var(--muted); font-size:12px; font-weight:600; }
    details.panel[open] > summary::after { content:"收起"; }
    .details-body { padding:0 16px 16px; }
    .mono,pre { font-family:Consolas, "SFMono-Regular", monospace; }
    .events { max-height:360px; overflow:auto; }
    .event-row { display:grid; grid-template-columns:110px minmax(0,1fr); gap:10px; padding:8px 0; border-bottom:1px solid #edf0ea; }
    pre { min-height:70px; max-height:180px; overflow:auto; margin:0; padding:10px; background:#17201c; color:#dbe7df; border-radius:6px; font-size:12px; white-space:pre-wrap; }
    #advancedDetails { margin-top:14px; }
    @media (max-width:1100px){ .core-grid{grid-template-columns:repeat(2,minmax(0,1fr));} .workspace-grid{grid-template-columns:1fr;} .metrics{grid-template-columns:repeat(2,minmax(0,1fr));} }
    @media (max-width:640px){ header{padding:0 14px;} #statusText{display:none;} main{padding:14px;} .summary{display:block;} .summary-cards{justify-content:flex-start; margin-top:12px;} .core-grid,.workspace-grid,.metrics,.live-summary{grid-template-columns:1fr;} .diagnostics-grid,.grid2{grid-template-columns:1fr;} .event-row{grid-template-columns:1fr;} .buttons{grid-template-columns:1fr;} .core-tile strong{font-size:24px;} }
  </style>
</head>
<body>
  <header><h1>量化交易面板</h1><div><span id="statusDot" class="dot"></span><span id="statusText">加载中</span></div></header>
  <main>
    <section id="appSummary" class="summary">
      <div>
        <span class="eyebrow">一眼看懂</span>
        <h2 id="summaryHealth">正在读取状态</h2>
        <p id="summaryReason">主要原因：等待本地模拟和只读账户数据返回。</p>
      </div>
      <div class="summary-cards">
        <div class="summary-card"><span>市场</span><strong id="summaryMarket">--</strong></div>
        <div class="summary-card"><span>账户</span><strong id="summaryAccount">--</strong></div>
        <div class="summary-card"><span>模拟</span><strong id="summaryPaper">--</strong></div>
      </div>
    </section>

    <section id="coreOverview" class="core-grid" aria-label="核心概览">
      <div class="core-tile primary"><span>账号总额</span><strong id="mPrimaryCny">--</strong><small>折合 USDT <b id="mPrimaryUsdt">--</b></small></div>
      <div class="core-tile"><span>模拟净收益</span><strong id="mNetPnlHero">0</strong><small>成本 <b id="mTotalCostHero">0</b></small></div>
      <div class="core-tile"><span>当前持仓</span><strong id="mPositionHero">0</strong><small>已平仓 <b id="mClosedHero">0</b></small></div>
      <div class="core-tile"><span>运行状态</span><strong id="mRunState">--</strong><small id="mRunHint">--</small></div>
    </section>

    <section class="workspace-grid">
      <aside id="quickStart" class="panel quick-start">
        <div class="panel-head"><h2>控制台</h2><span class="pill">模拟盘</span></div>
        <label>策略档位</label><select id="profile"><option value="20usdt_aggressive">20U 激进</option><option value="20usdt">20U 保守</option><option value="default">默认</option></select>
        <label>方向</label><select id="direction"><option value="AUTO">自动 (AUTO)</option><option value="LONG">做多 (LONG)</option><option value="SHORT">做空 (SHORT)</option></select>
        <label>轮数</label><input id="iterations" type="number" min="1" max="1440" value="60" />
        <div class="buttons"><button id="startBtn">启动</button><button id="stopBtn" class="danger">停止</button></div>
        <p class="help-text">仅模拟交易。实盘账户只读，不会真实下单。</p>
        <div class="small" id="journalPath"></div>
      </aside>

      <section id="accountOverview" class="panel live-account">
        <div class="panel-head"><h2>真实账户（实盘账户）</h2><span id="liveAccountStatus" class="pill">只读</span></div>
        <div class="live-summary">
          <div class="metric-row"><span>总资产估算(USDT)</span><strong id="mEstimatedTotal">--</strong></div>
          <div class="metric-row"><span>人民币估算(CNY)</span><strong id="mEstimatedCny">--</strong></div>
          <div class="metric-row"><span>人民币汇率</span><strong id="mRateSource">--</strong></div>
          <div class="metric-row"><span>理财/赚币资产</span><strong id="mEarnAssetCount">--</strong></div>
          <div class="metric-row"><span>实盘合约持仓</span><strong id="mLivePositionCount">--</strong></div>
          <div class="metric-row"><span>非零资产总数</span><strong id="mAllAssetCount">--</strong></div>
          <div class="metric-row"><span>现货资产数</span><strong id="mSpotAssetCount">--</strong></div>
          <div class="metric-row"><span>可用现货 USDT</span><strong id="mSpotUsdt">--</strong></div>
          <div class="metric-row"><span>合约钱包 USDT</span><strong id="mLiveWallet">--</strong></div>
        </div>
        <div class="small" id="liveAccountNote"></div>
        <div class="small" id="liveAccountError"></div>
      </section>

      <section id="paperOverview" class="panel" aria-label="模拟账户概览">
        <div class="panel-head"><h2>模拟盘</h2><span class="pill" id="mMarketRegime">--</span></div>
        <div class="metrics">
          <div class="metric"><span>模拟资金</span><strong id="mCash">0</strong></div>
          <div class="metric"><span>模拟权益</span><strong id="mEquity">0</strong></div>
          <div class="metric"><span>浮动盈亏</span><strong id="mUnrealized">0</strong></div>
          <div class="metric"><span>已用保证金</span><strong id="mMargin">0</strong></div>
          <div class="metric"><span>已平仓</span><strong id="mClosed">0</strong></div>
          <div class="metric"><span>胜率</span><strong id="mWin">0%</strong></div>
          <div class="metric"><span>净收益</span><strong id="mNetPnl">0</strong></div>
          <div class="metric"><span>总成本</span><strong id="mTotalCost">0</strong></div>
          <div class="metric"><span>手续费</span><strong id="mFees">0</strong></div>
          <div class="metric"><span>滑点</span><strong id="mSlippageCost">0</strong></div>
          <div class="metric"><span>点差</span><strong id="mSpreadCost">0</strong></div>
          <div class="metric"><span>资金费</span><strong id="mFundingCost">0</strong></div>
          <div class="metric"><span>信号拒绝</span><strong id="mSignalRejectTop">--</strong></div>
          <div class="metric"><span>风控拒绝</span><strong id="mRiskRejectTop">--</strong></div>
        </div>
      </section>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>为什么没开仓</h2><span class="small">信号和风控诊断</span></div>
      <div class="diagnostics-grid">
        <div>
          <h3 class="table-title">运行状态</h3>
          <div id="strategyStatus" class="small">--</div>
          <h3 class="table-title">入场模式</h3>
          <div id="entryModes" class="small">--</div>
        </div>
        <div>
          <h3 class="table-title">信号拒绝原因</h3>
          <div id="rejectReasons" class="small">--</div>
          <h3 class="table-title">风控拒绝原因</h3>
          <div id="riskRejectReasons" class="small">--</div>
        </div>
      </div>
      <div class="grid2" style="margin-top:14px">
        <div><h3 class="table-title">模拟持仓</h3><div class="table-wrap"><table><thead><tr><th>标的</th><th>数量</th><th>入场价</th><th>标记价</th><th>浮盈亏</th><th>风险</th><th></th></tr></thead><tbody id="positions"></tbody></table></div></div>
        <div><h3 class="table-title">优先信号</h3><div class="table-wrap"><table><thead><tr><th>标的</th><th>分数</th><th>等级</th><th>入场模式</th></tr></thead><tbody id="signals"></tbody></table></div></div>
      </div>
    </section>

    <section id="strategyComparison" class="panel">
      <div class="panel-head"><h2>策略对比</h2><span id="experimentBest" class="pill">等待数据</span></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>排名</th><th>策略</th><th>净收益</th><th>胜率</th><th>交易</th><th>最大回撤</th><th>成本</th><th>权益/持仓</th></tr></thead>
          <tbody id="experimentRows"></tbody>
        </table>
      </div>
    </section>

    <details id="accountDetails" class="panel">
      <summary>资产明细</summary>
      <div class="details-body">
        <h3 class="table-title">普通现货资产</h3>
        <div class="table-wrap"><table><thead><tr><th>资产</th><th>可用</th><th>锁定</th><th>合计</th></tr></thead><tbody id="spotAssets"></tbody></table></div>
        <h3 class="table-title">理财/赚币资产（LD 开头）</h3>
        <div class="table-wrap"><table><thead><tr><th>资产</th><th>可用</th><th>锁定</th><th>合计</th></tr></thead><tbody id="earnAssets"></tbody></table></div>
        <h3 class="table-title">合约资产与持仓</h3>
        <div class="grid2">
          <div class="table-wrap"><table><thead><tr><th>合约资产</th><th>钱包</th><th>浮盈亏</th><th>保证金</th></tr></thead><tbody id="liveAssets"></tbody></table></div>
          <div class="table-wrap"><table><thead><tr><th>合约标的</th><th>数量</th><th>开仓价</th><th>浮盈亏</th><th>杠杆</th></tr></thead><tbody id="livePositions"></tbody></table></div>
        </div>
      </div>
    </details>

    <details id="advancedDetails" class="panel">
      <summary>高级信息：近期事件与输出</summary>
      <div class="details-body grid2">
        <div><h3 class="table-title">近期事件</h3><div id="events" class="events"></div></div>
        <div><h3 class="table-title">输出</h3><pre id="stdout"></pre><h3 class="table-title">错误</h3><pre id="stderr"></pre></div>
      </div>
    </details>
  </main>
  <script>
    const $ = id => document.getElementById(id);
    const unavailable = "--";
    const fmt = (v,d=4) => { const n=Number(v||0); return Number.isFinite(n) ? n.toFixed(d).replace(/\.?0+$/,"") : ""; };
    const setText = (id,v) => { const el=$(id); if(el) el.textContent=v; };
    async function api(path, options={}) { const r=await fetch(path,{headers:{"Content-Type":"application/json"},...options}); const d=await r.json(); if(!r.ok) throw new Error(d.error||"请求失败"); return d; }
    function esc(t){ return String(t).replace(/[&<>"']/g, m => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[m])); }
    function count(snapshot,key){ return (snapshot.event_counts && snapshot.event_counts[key]) || 0; }
    function topEntry(counts){ return Object.entries(counts||{}).sort((a,b)=>b[1]-a[1])[0] || null; }
    function friendlyReason(reason){
      const map = {
        entry_mode_none: "没有出现合格入场形态",
        market_regime_not_aligned: "方向和市场环境不一致",
        cost_too_high: "手续费/滑点相对止损太高",
        depth_insufficient: "盘口深度不够",
        spread_too_wide: "买卖价差太大",
        position_size_zero: "仓位太小或风控不允许",
        risk_circuit_or_position_limit: "达到持仓或亏损限制",
        symbol_cooldown: "该币种止损后冷却中",
        symbol_daily_stopout_limit: "该币种今天止损次数已满"
      };
      return map[reason] || reason || "--";
    }
    function topReason(counts){ const row=topEntry(counts); return row ? `${friendlyReason(row[0])} ${row[1]}` : "--"; }
    function formatCounts(counts){ const rows=Object.entries(counts||{}).sort((a,b)=>b[1]-a[1]); return rows.length ? rows.map(([k,v])=>`${esc(friendlyReason(k))}: ${v}`).join("<br>") : "--"; }
    function explainState(running, account, snapshot, diagnostics, marketState, live){
      const positions = (account.positions||[]).length;
      const market = marketState.market_regime || "--";
      const candidates = marketState.candidate_count || count(snapshot,"candidate");
      const opened = marketState.opened_count || count(snapshot,"open_position");
      const signalReject = topEntry(diagnostics.signal_reject_reasons);
      const riskReject = topEntry(diagnostics.risk_reject_reasons);
      const liveOk = !!(live && (live.ok || live.stale));
      const liveAccount = (live && live.account) || {};
      const estimatedTotal = liveAccount.estimated_total_usdt;
      const estimatedCny = liveAccount.estimated_total_cny;
      let health = running ? "模拟盘正在运行" : "模拟盘已停止";
      if (positions > 0) health = `当前有 ${positions} 个模拟持仓`;
      let reason = "主要原因：等待下一轮扫描。";
      if (riskReject) reason = `主要原因：${friendlyReason(riskReject[0])}（${riskReject[1]} 次）。`;
      else if (signalReject) reason = `主要原因：${friendlyReason(signalReject[0])}（${signalReject[1]} 次）。`;
      else if (!running && candidates === 0) reason = "主要原因：还没有运行模拟盘，点“启动”后才会扫描。";
      else if (opened > 0) reason = "主要原因：已经有符合条件的信号被执行。";
      else if (candidates > 0) reason = "主要原因：扫到了候选币，但还没有达到入场条件。";
      return {
        health,
        reason,
        market: `${market} / 候选 ${candidates}`,
        account: liveOk && estimatedTotal ? `${fmt(estimatedTotal)} USDT / ${fmt(estimatedCny,2)} CNY` : (liveOk ? "只读正常" : "只读不可用"),
        paper: `${positions} 持仓 / 已平 ${count(snapshot,"closed_trade")}`
      };
    }
    function renderLiveAccount(live){
      live = live || {};
      const account = live.account || {};
      const futures = account.futures || account || {};
      const spot = account.spot || {};
      const spotAssets = spot.assets || [];
      const earnAssets = spot.earn_assets || spotAssets.filter(a => String(a.asset || "").toUpperCase().startsWith("LD"));
      const tradeAssets = spot.trade_assets || spotAssets.filter(a => !String(a.asset || "").toUpperCase().startsWith("LD"));
      const allAssets = account.all_assets || [...(spot.assets || []), ...(futures.assets || [])];
      const ok = !!live.ok;
      const stale = !!live.stale;
      const readable = ok || stale;
      const unpricedCount = Number(account.unpriced_asset_count || 0);
      const rateSourceLabel = account.usdt_cny_rate_source_label || (account.usdt_cny_rate_source === "fallback" ? "备用汇率" : "实时汇率");
      const rateSourceName = account.usdt_cny_rate_source_name || "";
      const rateCached = account.usdt_cny_rate_cached ? "缓存" : "";
      const rateSource = [rateSourceLabel, rateCached, rateSourceName].filter(Boolean).join(" · ");
      $("liveAccountStatus").textContent = ok ? (stale ? "只读数据过期" : "只读连接正常") : "只读不可用";
      $("liveAccountStatus").className = "pill " + (ok && !stale ? "good" : "warn");
      $("mEstimatedTotal").textContent = readable ? fmt(account.estimated_total_usdt) : unavailable;
      $("mEstimatedCny").textContent = readable ? fmt(account.estimated_total_cny,2) : unavailable;
      $("mRateSource").textContent = readable && account.usdt_cny_rate ? `${fmt(account.usdt_cny_rate,4)} · ${rateSource || "汇率来源未知"}` : unavailable;
      $("mAllAssetCount").textContent = readable ? allAssets.length : unavailable;
      $("mSpotAssetCount").textContent = readable ? spotAssets.length : unavailable;
      $("mEarnAssetCount").textContent = readable ? earnAssets.length : unavailable;
      $("mLiveWallet").textContent = readable ? fmt(futures.total_wallet_balance) : unavailable;
      $("mLivePositionCount").textContent = readable ? (futures.positions || []).length : unavailable;
      $("mSpotUsdt").textContent = readable ? fmt(spot.available_usdt_balance) : unavailable;
      $("liveAccountNote").textContent = readable && account.usdt_cny_rate ? `人民币按 1 USDT ≈ ${fmt(account.usdt_cny_rate,4)} CNY 估算（${rateSource || "汇率来源未知"}）` : "";
      $("liveAccountError").textContent = [live.error || live.last_error || "", readable && unpricedCount > 0 ? `未估值资产 ${unpricedCount} 个` : ""].filter(Boolean).join("；");
      $("liveAssets").innerHTML = readable && (futures.assets || []).length ? (futures.assets || []).map(a => `<tr><td>${esc(a.asset)}</td><td>${fmt(a.wallet_balance)}</td><td>${fmt(a.unrealized_profit)}</td><td>${fmt(a.margin_balance)}</td></tr>`).join("") : `<tr><td colspan="4" class="small">${readable ? "无非零合约资产" : "合约数据不可用"}</td></tr>`;
      $("livePositions").innerHTML = readable && (futures.positions || []).length ? (futures.positions || []).map(p => `<tr><td>${esc(p.symbol)}</td><td>${fmt(p.position_amt,8)}</td><td>${fmt(p.entry_price,8)}</td><td>${fmt(p.unrealized_profit)}</td><td>${esc(p.leverage)}</td></tr>`).join("") : `<tr><td colspan="5" class="small">${readable ? "无合约持仓" : "合约数据不可用"}</td></tr>`;
      $("spotAssets").innerHTML = readable && tradeAssets.length ? tradeAssets.map(a => `<tr><td>${esc(a.asset)}</td><td>${fmt(a.free_balance,8)}</td><td>${fmt(a.locked_balance,8)}</td><td>${fmt(a.total_balance,8)}</td></tr>`).join("") : `<tr><td colspan="4" class="small">${readable ? "无普通现货资产" : "现货数据不可用"}</td></tr>`;
      $("earnAssets").innerHTML = readable && earnAssets.length ? earnAssets.map(a => `<tr><td>${esc(a.asset)}</td><td>${fmt(a.free_balance,8)}</td><td>${fmt(a.locked_balance,8)}</td><td>${fmt(a.total_balance,8)}</td></tr>`).join("") : `<tr><td colspan="4" class="small">${readable ? "无理财/赚币资产" : "理财数据不可用"}</td></tr>`;
    }
    function renderExperiments(experiments){
      experiments = experiments || {};
      const rows = experiments.strategies || [];
      const best = experiments.best || null;
      $("experimentBest").textContent = best ? `领先：${best.label || best.name}` : "等待实验数据";
      $("experimentBest").className = "pill " + (best ? "good" : "warn");
      $("experimentRows").innerHTML = rows.length ? rows.map(row => {
        const report = row.report || {};
        const account = row.account || {};
        const eventCounts = row.event_counts || {};
        const trades = report.trade_count || eventCounts.closed_trade || 0;
        const positions = (account.positions || []).length;
        return `<tr><td>${row.rank || "--"}</td><td>${esc(row.label || row.name)}<br><span class="small">${esc(row.name)}</span></td><td>${fmt(report.total_net_pnl)}</td><td>${fmt((report.win_rate||0)*100,1)}%</td><td>${trades}</td><td>${fmt(report.max_drawdown)}</td><td>${fmt(report.total_cost)}</td><td>${fmt(account.equity)} / ${positions}</td></tr>`;
      }).join("") : `<tr><td colspan="8" class="small">${experiments.error ? esc(experiments.error) : "还没有策略实验数据"}</td></tr>`;
    }
    function render(state){
      const running=state.running, account=state.account||{}, snapshot=state.snapshot||{}, report=snapshot.report||{};
      const diagnostics=snapshot.diagnostics||{}, marketState=snapshot.market_state||{};
      const liveAccount = state.live_account || {};
      const liveSummary = liveAccount.account || {};
      const liveReadable = !!(liveAccount.ok || liveAccount.stale);
      const positionCount = (account.positions||[]).length;
      $("statusDot").className = "dot" + (running ? " running" : "");
      $("statusText").textContent = running ? "运行中" : "已停止";
      $("startBtn").disabled = running; $("stopBtn").disabled = !running;
      $("mCash").textContent=fmt(account.cash); $("mEquity").textContent=fmt(account.equity); $("mUnrealized").textContent=fmt(account.unrealized_pnl); $("mMargin").textContent=fmt(account.used_margin);
      $("mClosed").textContent=count(snapshot,"closed_trade"); $("mWin").textContent=fmt((report.win_rate||0)*100,1)+"%";
      $("mNetPnl").textContent=fmt(report.total_net_pnl);
      $("mTotalCost").textContent=fmt(report.total_cost);
      $("mFees").textContent=fmt(report.fees);
      $("mSlippageCost").textContent=fmt(report.slippage_cost);
      $("mSpreadCost").textContent=fmt(report.spread_cost);
      $("mFundingCost").textContent=fmt(report.funding_cost);
      $("mMarketRegime").textContent=marketState.market_regime||"--";
      $("mSignalRejectTop").textContent=topReason(diagnostics.signal_reject_reasons);
      $("mRiskRejectTop").textContent=topReason(diagnostics.risk_reject_reasons);
      setText("mPrimaryCny", liveReadable ? fmt(liveSummary.estimated_total_cny,2) : unavailable);
      setText("mPrimaryUsdt", liveReadable ? fmt(liveSummary.estimated_total_usdt) : unavailable);
      setText("mNetPnlHero", fmt(report.total_net_pnl));
      setText("mTotalCostHero", fmt(report.total_cost));
      setText("mPositionHero", String(positionCount));
      setText("mClosedHero", String(count(snapshot,"closed_trade")));
      setText("mRunState", running ? "运行中" : "已停止");
      setText("mRunHint", `${marketState.market_regime||"--"} / 候选 ${marketState.candidate_count||count(snapshot,"candidate")}`);
      const simpleState=explainState(running, account, snapshot, diagnostics, marketState, state.live_account);
      $("summaryHealth").textContent=simpleState.health;
      $("summaryReason").textContent=simpleState.reason;
      $("summaryMarket").textContent=simpleState.market;
      $("summaryAccount").textContent=simpleState.account;
      $("summaryPaper").textContent=simpleState.paper;
      $("strategyStatus").innerHTML = `市场：${esc(marketState.market_regime||"--")}<br>候选：${marketState.candidate_count||0}，信号：${marketState.signal_count||count(snapshot,"signal")}，开仓：${marketState.opened_count||count(snapshot,"open_position")}`;
      $("entryModes").innerHTML = formatCounts(diagnostics.entry_modes);
      $("rejectReasons").innerHTML = formatCounts(diagnostics.signal_reject_reasons);
      $("riskRejectReasons").innerHTML = formatCounts(diagnostics.risk_reject_reasons);
      renderExperiments(state.experiments);
      renderLiveAccount(state.live_account);
      $("journalPath").textContent = state.run && state.run.journal ? state.run.journal : "";
      $("stdout").textContent=state.stdout_tail||""; $("stderr").textContent=state.stderr_tail||"";
      $("positions").innerHTML=(account.positions||[]).map(p=>`<tr><td>${p.symbol}<br><span class="small">${p.direction}</span></td><td>${fmt(p.quantity,8)}</td><td>${fmt(p.entry_price,8)}</td><td>${fmt(p.mark_price,8)}</td><td>${fmt(p.unrealized_pnl,4)}</td><td>${fmt((p.stop_distance_pct||0)*100,2)}%</td><td><button class="danger" onclick="closePosition('${p.symbol}', ${p.mark_price})">平仓</button></td></tr>`).join("") || `<tr><td colspan="7" class="small">无模拟持仓</td></tr>`;
      $("signals").innerHTML=(snapshot.top_signals||[]).slice(0,8).map(s=>{ const g=s.score&&s.score.grade||""; return `<tr><td>${s.symbol}</td><td>${s.score&&s.score.total||0}</td><td><span class="pill ${g==="A"?"good":g==="B"?"warn":""}">${g}</span></td><td>${s.entry_mode}</td></tr>`; }).join("") || `<tr><td colspan="4" class="small">无信号</td></tr>`;
      $("events").innerHTML=(snapshot.recent_events||[]).slice(-35).reverse().map(e=>`<div class="event-row"><div><span class="pill">${e.type}</span></div><div class="mono">${esc(JSON.stringify(e.data))}</div></div>`).join("") || `<div class="small">无事件</div>`;
    }
    async function refresh(){ try{ render(await api("/api/state")); } catch(e){ $("statusText").textContent=e.message; } }
    async function closePosition(symbol, markPrice){ render((await api("/api/close-position",{method:"POST",body:JSON.stringify({symbol,mark_price:markPrice})})).state); }
    $("startBtn").onclick=async()=>render(await api("/api/start",{method:"POST",body:JSON.stringify({profile:$("profile").value,direction:$("direction").value,iterations:Number($("iterations").value||60)})}));
    $("stopBtn").onclick=async()=>render(await api("/api/stop",{method:"POST",body:"{}"}));
    refresh(); setInterval(refresh,3000);
  </script>
</body>
</html>"""


if __name__ == "__main__":
    try:
        run_ui_server()
    except BaseException:
        crash_dir = Path.cwd() / "data" / "paper"
        crash_dir.mkdir(parents=True, exist_ok=True)
        (crash_dir / "ui-server-crash.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise
