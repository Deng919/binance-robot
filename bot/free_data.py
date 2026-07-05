from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from urllib.request import urlopen

from bot.config import BotConfig
from bot.cost_model import OrderBook


BINANCE_VISION_BASE_URL = "https://data.binance.vision"


def binance_vision_url(
    market: str,
    frequency: str,
    data_type: str,
    symbol: str,
    date: str,
    interval: str | None = None,
) -> str:
    selected_market = _normalise_market(market)
    selected_frequency = _normalise_frequency(frequency)
    selected_data_type = _normalise_data_type(data_type)
    selected_symbol = symbol.upper()
    if _data_type_uses_interval(selected_data_type):
        if not interval:
            raise ValueError(f"interval is required for {selected_data_type}")
        filename = f"{selected_symbol}-{interval}-{date}.zip"
        return (
            f"{BINANCE_VISION_BASE_URL}/data/futures/{selected_market}/{selected_frequency}/"
            f"{selected_data_type}/{selected_symbol}/{interval}/{filename}"
        )
    filename = f"{selected_symbol}-{selected_data_type}-{date}.zip"
    return (
        f"{BINANCE_VISION_BASE_URL}/data/futures/{selected_market}/{selected_frequency}/"
        f"{selected_data_type}/{selected_symbol}/{filename}"
    )


def download_binance_vision_files(
    symbols: list[str],
    data_type: str,
    interval: str | None,
    start_date: str,
    end_date: str,
    output_dir: str | Path,
    market: str = "um",
    frequency: str = "daily",
    fetcher: Callable[[str], bytes] | None = None,
) -> list[Path]:
    output_root = Path(output_dir)
    output_root.mkdir(parents=True, exist_ok=True)
    selected_symbols = [symbol.upper() for symbol in symbols]
    selected_dates = _date_values(start_date, end_date, frequency)
    fetch = fetcher or _download_bytes
    paths: list[Path] = []
    for symbol in selected_symbols:
        for selected_date in selected_dates:
            url = binance_vision_url(market, frequency, data_type, symbol, selected_date, interval=interval)
            path = output_root / Path(url).name
            path.write_bytes(fetch(url))
            paths.append(path)
    return paths


def capture_free_snapshot(
    cfg: BotConfig,
    client: Any,
    symbols: list[str],
    depth_limit: int = 20,
    timestamp: int | None = None,
) -> dict[str, Any]:
    captured_at = int(timestamp if timestamp is not None else time.time() * 1000)
    data: dict[str, Any] = {}
    for symbol in [item.upper() for item in symbols]:
        metrics = _safe_metrics(client, symbol)
        order_book = _safe_order_book(client, symbol, depth_limit)
        data[symbol] = {
            "metrics": metrics,
            "order_book": _order_book_payload(order_book) if order_book is not None else {},
        }
    return {
        "timestamp": captured_at,
        "source": "binance_public_free",
        "symbols": sorted(data),
        "data": data,
    }


def append_jsonl(path: str | Path, row: dict[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True))
        handle.write("\n")


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    source = Path(path)
    if not source.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in source.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def build_metrics_history_from_store(path: str | Path) -> dict[str, list[dict[str, Any]]]:
    history: dict[str, dict[int, dict[str, Any]]] = {}
    for row in read_jsonl(path):
        timestamp = _safe_int(row.get("timestamp"))
        if timestamp <= 0:
            continue
        data = row.get("data")
        if not isinstance(data, dict):
            continue
        for symbol, payload in data.items():
            if not isinstance(symbol, str) or not isinstance(payload, dict):
                continue
            metrics = payload.get("metrics")
            if not isinstance(metrics, dict):
                continue
            metric_row = {"timestamp": timestamp}
            metric_row.update({key: value for key, value in metrics.items() if _json_scalar(value)})
            history.setdefault(symbol, {})[timestamp] = metric_row
    return {
        symbol: [rows[timestamp] for timestamp in sorted(rows)]
        for symbol, rows in sorted(history.items())
    }


def merge_metrics_store_into_replay(replay: dict[str, Any], store_path: str | Path) -> dict[str, Any]:
    merged = dict(replay)
    history = _copy_metrics_history(replay.get("metrics_history"))
    for symbol, rows in build_metrics_history_from_store(store_path).items():
        existing = {int(row["timestamp"]): dict(row) for row in history.get(symbol, []) if "timestamp" in row}
        for row in rows:
            existing[int(row["timestamp"])] = dict(row)
        history[symbol] = [existing[timestamp] for timestamp in sorted(existing)]
    if history:
        merged["metrics_history"] = history
        merged["metrics"] = {
            symbol: {key: value for key, value in rows[-1].items() if key != "timestamp"}
            for symbol, rows in history.items()
            if rows
        }
    return merged


def write_json(path: str | Path, payload: dict[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def run_capture_free_loop(
    cfg: BotConfig,
    client: Any,
    symbols: list[str],
    store_path: str | Path,
    depth_limit: int = 20,
    interval_seconds: float = 300.0,
    iterations: int = 1,
    sleep_fn: Callable[[float], None] | None = None,
) -> int:
    sleep = sleep_fn or time.sleep
    written = 0
    run_forever = iterations < 0
    while run_forever or written < iterations:
        append_jsonl(store_path, capture_free_snapshot(cfg, client, symbols, depth_limit=depth_limit))
        written += 1
        if run_forever or written < iterations:
            sleep(max(0.0, float(interval_seconds)))
    return written


def parse_symbols_required(text: str) -> list[str]:
    symbols = [part.strip().upper() for part in text.split(",") if part.strip()]
    if not symbols:
        raise ValueError("at least one symbol is required")
    return symbols


def _download_bytes(url: str) -> bytes:
    with urlopen(url, timeout=30) as response:
        return response.read()


def _date_values(start_date: str, end_date: str, frequency: str) -> list[str]:
    selected_frequency = _normalise_frequency(frequency)
    if selected_frequency == "monthly":
        start = _parse_month(start_date)
        end = _parse_month(end_date)
        values: list[str] = []
        current = start
        while current <= end:
            values.append(f"{current.year:04d}-{current.month:02d}")
            current = date(current.year + (1 if current.month == 12 else 0), 1 if current.month == 12 else current.month + 1, 1)
        return values
    start_day = _parse_date(start_date)
    end_day = _parse_date(end_date)
    values = []
    current_day = start_day
    while current_day <= end_day:
        values.append(current_day.isoformat())
        current_day += timedelta(days=1)
    return values


def _parse_date(text: str) -> date:
    return datetime.strptime(text, "%Y-%m-%d").date()


def _parse_month(text: str) -> date:
    return datetime.strptime(text, "%Y-%m").date()


def _normalise_market(market: str) -> str:
    value = market.lower()
    if value not in {"um", "cm"}:
        raise ValueError("market must be um or cm")
    return value


def _normalise_frequency(frequency: str) -> str:
    value = frequency.lower()
    if value not in {"daily", "monthly"}:
        raise ValueError("frequency must be daily or monthly")
    return value


def _normalise_data_type(data_type: str) -> str:
    allowed = {"klines", "aggTrades", "trades", "premiumIndexKlines", "markPriceKlines", "indexPriceKlines"}
    if data_type not in allowed:
        raise ValueError(f"unsupported Binance Vision data type: {data_type}")
    return data_type


def _data_type_uses_interval(data_type: str) -> bool:
    return data_type in {"klines", "premiumIndexKlines", "markPriceKlines", "indexPriceKlines"}


def _safe_metrics(client: Any, symbol: str) -> dict[str, Any]:
    fn = getattr(client, "candidate_metrics", None)
    if fn is None:
        return {}
    try:
        metrics = fn(symbol)
    except Exception:
        return {}
    return metrics if isinstance(metrics, dict) else {}


def _safe_order_book(client: Any, symbol: str, depth_limit: int) -> OrderBook | None:
    fn = getattr(client, "order_book", None)
    if fn is None:
        return None
    try:
        book = fn(symbol, limit=depth_limit)
    except Exception:
        return None
    return book if isinstance(book, OrderBook) else None


def _order_book_payload(book: OrderBook) -> dict[str, Any]:
    return {
        "symbol": book.symbol,
        "bids": [[price, quantity] for price, quantity in book.bids],
        "asks": [[price, quantity] for price, quantity in book.asks],
        "mid_price": book.mid_price,
        "spread_pct": _order_book_spread_pct(book),
    }


def _order_book_spread_pct(book: OrderBook) -> float:
    if book.mid_price <= 0:
        return 0.0
    return max(0.0, book.best_ask - book.best_bid) / book.mid_price


def _copy_metrics_history(raw_history: Any) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(raw_history, dict):
        return {}
    history: dict[str, list[dict[str, Any]]] = {}
    for symbol, rows in raw_history.items():
        if isinstance(symbol, str) and isinstance(rows, list):
            history[symbol] = [dict(row) for row in rows if isinstance(row, dict)]
    return history


def _safe_int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _json_scalar(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool)) or value is None
