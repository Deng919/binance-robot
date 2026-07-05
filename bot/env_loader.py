from __future__ import annotations

import os
from pathlib import Path

from bot.binance_signed import BinanceCredentials


DEFAULT_USDT_CNY_RATE = "7.20"
DEFAULT_USDT_CNY_RATE_URL = "https://open.er-api.com/v6/latest/USD"
DEFAULT_USDT_CNY_RATE_CACHE_SECONDS = "3600"
DEFAULT_USDT_CNY_RATE_TIMEOUT_SECONDS = "5"


def load_env_file(path: str | Path = ".env") -> dict[str, str]:
    env_path = Path(path)
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def load_binance_credentials(path: str | Path = ".env") -> BinanceCredentials:
    values = load_env_file(path)
    api_key = os.environ.get("BINANCE_API_KEY", values.get("BINANCE_API_KEY", "")).strip()
    api_secret = os.environ.get("BINANCE_API_SECRET", values.get("BINANCE_API_SECRET", "")).strip()
    base_url = os.environ.get("BINANCE_BASE_URL", values.get("BINANCE_BASE_URL", "https://fapi.binance.com")).strip()
    spot_base_url = os.environ.get("BINANCE_SPOT_BASE_URL", values.get("BINANCE_SPOT_BASE_URL", "https://api.binance.com")).strip()
    recv_window_raw = os.environ.get("BINANCE_RECV_WINDOW", values.get("BINANCE_RECV_WINDOW", "5000")).strip()
    timeout_raw = os.environ.get("BINANCE_REQUEST_TIMEOUT", values.get("BINANCE_REQUEST_TIMEOUT", "15")).strip()
    if not api_key or not api_secret:
        raise ValueError("BINANCE_API_KEY and BINANCE_API_SECRET must be set in .env or environment variables")
    return BinanceCredentials(
        api_key=api_key,
        api_secret=api_secret,
        base_url=base_url or "https://fapi.binance.com",
        recv_window=int(recv_window_raw or "5000"),
        spot_base_url=spot_base_url or "https://api.binance.com",
        request_timeout_seconds=int(timeout_raw or "15"),
    )


def load_usdt_cny_rate(path: str | Path = ".env") -> str:
    values = load_env_file(path)
    return os.environ.get("USDT_CNY_RATE", values.get("USDT_CNY_RATE", DEFAULT_USDT_CNY_RATE)).strip() or DEFAULT_USDT_CNY_RATE


def load_usdt_cny_rate_source_url(path: str | Path = ".env") -> str:
    values = load_env_file(path)
    return os.environ.get("USDT_CNY_RATE_URL", values.get("USDT_CNY_RATE_URL", DEFAULT_USDT_CNY_RATE_URL)).strip() or DEFAULT_USDT_CNY_RATE_URL


def load_usdt_cny_rate_cache_seconds(path: str | Path = ".env") -> int:
    values = load_env_file(path)
    raw = os.environ.get(
        "USDT_CNY_RATE_CACHE_SECONDS",
        values.get("USDT_CNY_RATE_CACHE_SECONDS", DEFAULT_USDT_CNY_RATE_CACHE_SECONDS),
    ).strip()
    return max(0, _to_int(raw, int(DEFAULT_USDT_CNY_RATE_CACHE_SECONDS)))


def load_usdt_cny_rate_timeout_seconds(path: str | Path = ".env") -> int:
    values = load_env_file(path)
    raw = os.environ.get(
        "USDT_CNY_RATE_TIMEOUT_SECONDS",
        values.get("USDT_CNY_RATE_TIMEOUT_SECONDS", DEFAULT_USDT_CNY_RATE_TIMEOUT_SECONDS),
    ).strip()
    return max(1, _to_int(raw, int(DEFAULT_USDT_CNY_RATE_TIMEOUT_SECONDS)))


def _to_int(value: str, default: int) -> int:
    try:
        return int(value)
    except ValueError:
        return default
