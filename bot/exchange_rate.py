from __future__ import annotations

import json
import threading
import time
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, MutableMapping
from urllib.parse import urlparse
from urllib.request import Request, urlopen


DEFAULT_USDT_CNY_RATE_URL = "https://open.er-api.com/v6/latest/USD"
DEFAULT_USDT_CNY_RATE_CACHE_SECONDS = 3600
DEFAULT_USDT_CNY_RATE_TIMEOUT_SECONDS = 5

_RATE_CACHE: dict[str, dict[str, Any]] = {}
_RATE_CACHE_LOCK = threading.Lock()


def resolve_usdt_cny_rate(
    fallback_rate: Any,
    source_url: str = DEFAULT_USDT_CNY_RATE_URL,
    timeout_seconds: int = DEFAULT_USDT_CNY_RATE_TIMEOUT_SECONDS,
    cache_seconds: int = DEFAULT_USDT_CNY_RATE_CACHE_SECONDS,
    fetch_json: Callable[[str, int], Any] | None = None,
    now: Callable[[], int] | None = None,
    cache: MutableMapping[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    now_fn = now or (lambda: int(time.time()))
    current_time = int(now_fn())
    selected_url = (source_url or DEFAULT_USDT_CNY_RATE_URL).strip()
    selected_cache = _RATE_CACHE if cache is None else cache
    cache_key = selected_url

    cached_quote = _read_cache(selected_cache, cache_key, current_time, cache_seconds)
    if cached_quote is not None:
        cached_quote["cached"] = True
        return cached_quote

    fetcher = fetch_json or _fetch_json
    try:
        data = fetcher(selected_url, max(1, int(timeout_seconds)))
        rate = _extract_cny_rate(data)
        if rate <= Decimal("0") or rate > Decimal("100"):
            raise ValueError(f"invalid CNY rate: {rate}")
        quote = {
            "rate": _format_decimal(rate),
            "source": "realtime",
            "source_label": "实时汇率",
            "source_name": _source_name(data, selected_url),
            "source_url": selected_url,
            "updated_at": _int_or_default(_dict_value(data, "time_last_update_unix"), current_time),
            "next_update_at": _int_or_default(_dict_value(data, "time_next_update_unix"), 0),
            "error": "",
            "cached": False,
        }
        _write_cache(selected_cache, cache_key, quote, current_time, cache_seconds)
        return dict(quote)
    except Exception as exc:
        return _fallback_quote(fallback_rate, selected_url, current_time, str(exc))


def _fetch_json(url: str, timeout_seconds: int) -> Any:
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "altcoin-paper-bot/0.1",
        },
    )
    with urlopen(request, timeout=timeout_seconds) as response:
        return json.loads(response.read().decode("utf-8"))


def _read_cache(
    cache: MutableMapping[str, dict[str, Any]],
    key: str,
    now: int,
    cache_seconds: int,
) -> dict[str, Any] | None:
    if int(cache_seconds) <= 0:
        return None
    with _RATE_CACHE_LOCK:
        row = cache.get(key)
        if not row or int(row.get("expires_at", 0)) <= now:
            return None
        quote = dict(row.get("quote", {}))
    return quote or None


def _write_cache(
    cache: MutableMapping[str, dict[str, Any]],
    key: str,
    quote: dict[str, Any],
    now: int,
    cache_seconds: int,
) -> None:
    if int(cache_seconds) <= 0:
        return
    expires_at = now + max(1, int(cache_seconds))
    next_update_at = int(quote.get("next_update_at") or 0)
    if next_update_at > now:
        expires_at = min(expires_at, next_update_at)
    with _RATE_CACHE_LOCK:
        cache[key] = {"quote": dict(quote), "expires_at": expires_at}


def _extract_cny_rate(data: Any) -> Decimal:
    if not isinstance(data, dict):
        raise ValueError("exchange-rate response is not a JSON object")

    rates = data.get("rates")
    if isinstance(rates, dict) and "CNY" in rates:
        return _to_decimal(rates["CNY"])

    if "rate" in data:
        return _to_decimal(data["rate"])

    for base_key in ("usd", "USD"):
        row = data.get(base_key)
        if isinstance(row, dict):
            for cny_key in ("cny", "CNY"):
                if cny_key in row:
                    return _to_decimal(row[cny_key])

    raise ValueError("CNY rate missing in exchange-rate response")


def _fallback_quote(fallback_rate: Any, source_url: str, now: int, error: str) -> dict[str, Any]:
    rate = _to_decimal(fallback_rate)
    return {
        "rate": _format_decimal(rate),
        "source": "fallback",
        "source_label": "备用汇率",
        "source_name": ".env",
        "source_url": source_url,
        "updated_at": now,
        "next_update_at": 0,
        "error": error,
        "cached": False,
    }


def _source_name(data: Any, source_url: str) -> str:
    if isinstance(data, dict):
        provider = data.get("provider")
        if provider:
            return str(provider).replace("https://www.", "").replace("https://", "").rstrip("/")
    host = urlparse(source_url).netloc
    return host or "external"


def _dict_value(data: Any, key: str) -> Any:
    return data.get(key) if isinstance(data, dict) else None


def _int_or_default(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0"))
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _format_decimal(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"
