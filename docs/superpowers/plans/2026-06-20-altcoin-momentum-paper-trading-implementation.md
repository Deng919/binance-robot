# Altcoin Momentum Paper Trading Bot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local Binance USD-M altcoin futures paper-trading bot with multi-factor scoring, risk controls, simulated fills, journaling, and reports.

**Architecture:** A small Python package with focused modules: public market-data client, scanner, scoring, entry modes, risk, paper broker, journal, report, and CLI. V1 uses only public Binance endpoints and local simulation; no API keys, signed requests, or real orders.

**Tech Stack:** Python 3 standard library, `unittest`, `urllib.request`, JSONL/CSV files, simple YAML-subset config parser. Use `D:\CodexTools\python\Scripts\python.exe` for commands on this machine.

---

## Environment Notes

Current workspace: `C:\Users\xun\Desktop\新建文件夹`

Current workspace is not a git repository. Commit checkpoints below are written as conditional commands. They commit only if a `.git` directory exists; otherwise they print `skip commit: not a git repo`.

Python command:

```powershell
D:\CodexTools\python\Scripts\python.exe
```

Run all commands from:

```powershell
C:\Users\xun\Desktop\新建文件夹
```

## File Structure

Create:

- `bot/__init__.py`: package marker.
- `bot/config.py`: defaults, YAML-subset config loading, config dataclass.
- `bot/models.py`: dataclasses for filters, candles, candidates, signals, orders, positions, fills, trades.
- `bot/indicators.py`: percent change, ATR, median volume, candle shape helpers.
- `bot/binance_public.py`: Binance USD-M public REST client with injectable transport.
- `bot/scanner.py`: universe selection and candidate construction.
- `bot/market_regime.py`: BTC/ETH and broad altcoin regime classifier.
- `bot/narrative_basket.py`: temporary basket and leader detection from synchronized moves.
- `bot/crowding.py`: funding, long/short, taker flow, and liquidation risk penalties.
- `bot/entry_modes.py`: direct breakout, break-retest, prior high/low breakout checks.
- `bot/scoring.py`: long/short scores, A/B/C grading, factor breakdown.
- `bot/risk.py`: position sizing, circuit breakers, cooldowns.
- `bot/paper_broker.py`: simulated account, fills, fees, slippage, PnL.
- `bot/journal.py`: JSONL event/trade writing and reading.
- `bot/report.py`: performance metrics from journal records.
- `bot/strategy.py`: orchestrates candidate scoring, entries, exits.
- `bot/cli.py`: `dry-run`, `replay`, and `report` command entry points.
- `config.example.yaml`: documented default config.
- `tests/__init__.py`: test package marker.
- Test files under `tests/`.

---

### Task 1: Config Loader And Project Skeleton

**Files:**
- Create: `bot/__init__.py`
- Create: `bot/config.py`
- Create: `config.example.yaml`
- Test: `tests/test_config.py`

- [ ] **Step 1: Write the failing config tests**

Create `tests/test_config.py`:

```python
import tempfile
import unittest
from pathlib import Path

from bot.config import BotConfig, load_config


class ConfigTests(unittest.TestCase):
    def test_default_config_matches_aggressive_paper_profile(self):
        cfg = BotConfig.default()
        self.assertEqual(cfg.mode, "paper")
        self.assertEqual(cfg.initial_equity_usdt, 10000.0)
        self.assertEqual(cfg.symbols_exclude, ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(cfg.max_concurrent_positions, 3)
        self.assertEqual(cfg.a_grade_risk_pct, 0.01)
        self.assertEqual(cfg.b_grade_risk_pct, 0.006)
        self.assertEqual(cfg.daily_max_loss_pct, 0.08)
        self.assertEqual(cfg.max_leverage, 3.0)
        self.assertTrue(cfg.enable_market_regime_filter)
        self.assertTrue(cfg.enable_narrative_basket_factor)
        self.assertTrue(cfg.enable_crowding_filter)

    def test_load_config_overrides_defaults_with_yaml_subset(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(
                "\n".join(
                    [
                        "initial_equity_usdt: 2500",
                        "scan_interval_seconds: 30",
                        "symbols_exclude: [BTCUSDT, ETHUSDT, BNBUSDT]",
                        "enable_liquidation_stream_filter: false",
                        "max_leverage: 5",
                    ]
                ),
                encoding="utf-8",
            )
            cfg = load_config(path)

        self.assertEqual(cfg.initial_equity_usdt, 2500.0)
        self.assertEqual(cfg.scan_interval_seconds, 30)
        self.assertEqual(cfg.symbols_exclude, ["BTCUSDT", "ETHUSDT", "BNBUSDT"])
        self.assertFalse(cfg.enable_liquidation_stream_filter)
        self.assertEqual(cfg.max_leverage, 5.0)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_config -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'bot'` or import error for `bot.config`.

- [ ] **Step 3: Create package marker**

Create `bot/__init__.py`:

```python
"""Altcoin momentum paper trading bot."""
```

- [ ] **Step 4: Implement config loader**

Create `bot/config.py`:

```python
from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, get_args, get_origin


@dataclass(frozen=True)
class BotConfig:
    mode: str
    initial_equity_usdt: float
    scan_interval_seconds: int
    symbols_exclude: list[str]
    min_24h_quote_volume_usdt: float
    candidate_limit: int
    min_entry_score: int
    a_grade_score: int
    b_grade_score: int
    a_grade_risk_pct: float
    b_grade_risk_pct: float
    enable_open_interest_factor: bool
    enable_taker_flow_factor: bool
    enable_market_regime_filter: bool
    enable_narrative_basket_factor: bool
    enable_crowding_filter: bool
    enable_liquidation_stream_filter: bool
    entry_mode_direct_breakout: bool
    entry_mode_break_retest: bool
    entry_mode_prior_high_low: bool
    extreme_funding_rate_abs: float
    extreme_long_short_ratio: float
    max_concurrent_positions: int
    daily_max_loss_pct: float
    max_leverage: float
    max_slippage_pct: float
    taker_fee_pct: float
    atr_lookback: int
    atr_stop_multiplier: float
    trailing_activation_r: float
    trailing_atr_multiplier: float
    timeout_no_progress_minutes: int
    timeout_max_minutes: int
    cooldown_after_stop_minutes: int

    @classmethod
    def default(cls) -> "BotConfig":
        return cls(
            mode="paper",
            initial_equity_usdt=10000.0,
            scan_interval_seconds=60,
            symbols_exclude=["BTCUSDT", "ETHUSDT"],
            min_24h_quote_volume_usdt=25_000_000.0,
            candidate_limit=20,
            min_entry_score=70,
            a_grade_score=80,
            b_grade_score=70,
            a_grade_risk_pct=0.01,
            b_grade_risk_pct=0.006,
            enable_open_interest_factor=True,
            enable_taker_flow_factor=True,
            enable_market_regime_filter=True,
            enable_narrative_basket_factor=True,
            enable_crowding_filter=True,
            enable_liquidation_stream_filter=True,
            entry_mode_direct_breakout=True,
            entry_mode_break_retest=True,
            entry_mode_prior_high_low=True,
            extreme_funding_rate_abs=0.001,
            extreme_long_short_ratio=2.5,
            max_concurrent_positions=3,
            daily_max_loss_pct=0.08,
            max_leverage=3.0,
            max_slippage_pct=0.0025,
            taker_fee_pct=0.0005,
            atr_lookback=14,
            atr_stop_multiplier=1.5,
            trailing_activation_r=1.5,
            trailing_atr_multiplier=1.0,
            timeout_no_progress_minutes=30,
            timeout_max_minutes=90,
            cooldown_after_stop_minutes=60,
        )


def load_config(path: str | Path | None = None) -> BotConfig:
    defaults = BotConfig.default()
    if path is None:
        return defaults
    cfg_path = Path(path)
    if not cfg_path.exists():
        return defaults
    overrides = _parse_yaml_subset(cfg_path.read_text(encoding="utf-8"))
    values = {field.name: getattr(defaults, field.name) for field in fields(BotConfig)}
    annotations = {field.name: field.type for field in fields(BotConfig)}
    for key, raw_value in overrides.items():
        if key not in values:
            raise ValueError(f"unknown config key: {key}")
        values[key] = _coerce_value(raw_value, annotations[key])
    return BotConfig(**values)


def _parse_yaml_subset(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            raise ValueError(f"invalid config line {line_number}: {line}")
        key, value = stripped.split(":", 1)
        values[key.strip()] = value.strip()
    return values


def _coerce_value(raw: str, target_type: Any) -> Any:
    if target_type is bool:
        lowered = raw.lower()
        if lowered in {"true", "yes", "1"}:
            return True
        if lowered in {"false", "no", "0"}:
            return False
        raise ValueError(f"invalid bool value: {raw}")
    if target_type is int:
        return int(raw)
    if target_type is float:
        return float(raw)
    if target_type is str:
        return raw.strip('"').strip("'")
    if get_origin(target_type) is list and get_args(target_type) == (str,):
        if not raw.startswith("[") or not raw.endswith("]"):
            raise ValueError(f"invalid string list value: {raw}")
        inner = raw[1:-1].strip()
        if not inner:
            return []
        return [part.strip().strip('"').strip("'") for part in inner.split(",")]
    raise TypeError(f"unsupported config type: {target_type}")
```

- [ ] **Step 5: Create example config**

Create `config.example.yaml`:

```yaml
mode: paper
initial_equity_usdt: 10000
scan_interval_seconds: 60
symbols_exclude: [BTCUSDT, ETHUSDT]
min_24h_quote_volume_usdt: 25000000
candidate_limit: 20
min_entry_score: 70
a_grade_score: 80
b_grade_score: 70
a_grade_risk_pct: 0.01
b_grade_risk_pct: 0.006
enable_open_interest_factor: true
enable_taker_flow_factor: true
enable_market_regime_filter: true
enable_narrative_basket_factor: true
enable_crowding_filter: true
enable_liquidation_stream_filter: true
entry_mode_direct_breakout: true
entry_mode_break_retest: true
entry_mode_prior_high_low: true
extreme_funding_rate_abs: 0.001
extreme_long_short_ratio: 2.5
max_concurrent_positions: 3
daily_max_loss_pct: 0.08
max_leverage: 3
max_slippage_pct: 0.0025
taker_fee_pct: 0.0005
atr_lookback: 14
atr_stop_multiplier: 1.5
trailing_activation_r: 1.5
trailing_atr_multiplier: 1.0
timeout_no_progress_minutes: 30
timeout_max_minutes: 90
cooldown_after_stop_minutes: 60
```

- [ ] **Step 6: Run test to verify it passes**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_config -v
```

Expected: PASS all tests in `tests.test_config`.

- [ ] **Step 7: Conditional checkpoint**

Run:

```powershell
if (Test-Path .git) { git add bot config.example.yaml tests; git commit -m "feat: add bot config skeleton" } else { Write-Output "skip commit: not a git repo" }
```

Expected in current workspace: `skip commit: not a git repo`.

---

### Task 2: Domain Models And Indicator Helpers

**Files:**
- Create: `bot/models.py`
- Create: `bot/indicators.py`
- Test: `tests/test_models_indicators.py`

- [ ] **Step 1: Write failing tests for models and indicators**

Create `tests/test_models_indicators.py`:

```python
import unittest

from bot.indicators import atr, candle_direction_consistency, median_volume, percent_change
from bot.models import Candle, SymbolFilter


class ModelsIndicatorsTests(unittest.TestCase):
    def test_symbol_filter_rounds_quantity_down_to_step(self):
        filt = SymbolFilter(symbol="DOGEUSDT", min_qty=1.0, step_size=1.0, min_notional=5.0)
        self.assertEqual(filt.round_quantity(123.9), 123.0)
        self.assertTrue(filt.valid_notional(quantity=10.0, price=1.0))
        self.assertFalse(filt.valid_notional(quantity=2.0, price=1.0))

    def test_percent_change_handles_zero_start(self):
        self.assertEqual(percent_change(0.0, 10.0), 0.0)
        self.assertAlmostEqual(percent_change(100.0, 112.5), 0.125)

    def test_atr_uses_true_range_average(self):
        candles = [
            Candle(0, 10, 12, 9, 11, 100),
            Candle(1, 11, 13, 10, 12, 120),
            Candle(2, 12, 15, 11, 14, 160),
        ]
        self.assertAlmostEqual(atr(candles, lookback=3), 3.0)

    def test_volume_and_direction_helpers(self):
        candles = [
            Candle(0, 1, 2, 1, 2, 10),
            Candle(1, 2, 3, 2, 3, 20),
            Candle(2, 3, 4, 2, 2, 30),
        ]
        self.assertEqual(median_volume(candles), 20)
        self.assertAlmostEqual(candle_direction_consistency(candles), 1 / 3)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_models_indicators -v
```

Expected: FAIL with missing `bot.models` or missing `bot.indicators`.

- [ ] **Step 3: Implement models**

Create `bot/models.py`:

```python
from __future__ import annotations

from dataclasses import dataclass, field
from math import floor
from typing import Literal


Side = Literal["BUY", "SELL"]
Direction = Literal["LONG", "SHORT"]
SignalGrade = Literal["A", "B", "C", "IGNORE"]
EntryMode = Literal["DIRECT_BREAKOUT", "BREAK_RETEST", "PRIOR_HIGH_LOW", "NONE"]
ExitReason = Literal["STOP", "TRAILING", "TIMEOUT", "MANUAL"]


@dataclass(frozen=True)
class SymbolFilter:
    symbol: str
    min_qty: float
    step_size: float
    min_notional: float

    def round_quantity(self, quantity: float) -> float:
        if self.step_size <= 0:
            return quantity
        steps = floor(quantity / self.step_size)
        rounded = steps * self.step_size
        return round(rounded, 12)

    def valid_notional(self, quantity: float, price: float) -> bool:
        return quantity >= self.min_qty and quantity * price >= self.min_notional


@dataclass(frozen=True)
class Candle:
    open_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class MarketSnapshot:
    symbol: str
    last_price: float
    quote_volume_24h: float
    price_change_pct_24h: float


@dataclass(frozen=True)
class Candidate:
    symbol: str
    last_price: float
    quote_volume_24h: float
    change_5m: float
    change_15m: float
    volume_ratio_5m: float
    volatility_15m: float
    oi_change: float = 0.0
    taker_buy_sell_ratio: float = 1.0
    funding_rate: float = 0.0
    long_short_ratio: float = 1.0
    basket_name: str | None = None
    is_basket_leader: bool = False


@dataclass(frozen=True)
class ScoreBreakdown:
    total: int
    grade: SignalGrade
    factors: dict[str, float] = field(default_factory=dict)
    penalties: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class TradeSignal:
    symbol: str
    direction: Direction
    score: ScoreBreakdown
    entry_mode: EntryMode
    entry_price: float
    stop_price: float


@dataclass(frozen=True)
class Order:
    symbol: str
    side: Side
    quantity: float
    price: float
    reduce_only: bool = False


@dataclass
class Position:
    symbol: str
    direction: Direction
    quantity: float
    entry_price: float
    stop_price: float
    opened_at: int
    grade: SignalGrade
    entry_mode: EntryMode
    highest_price: float
    lowest_price: float


@dataclass(frozen=True)
class Fill:
    symbol: str
    side: Side
    quantity: float
    price: float
    fee: float
    slippage: float
    timestamp: int


@dataclass(frozen=True)
class ClosedTrade:
    symbol: str
    direction: Direction
    entry_price: float
    exit_price: float
    quantity: float
    gross_pnl: float
    fees: float
    net_pnl: float
    exit_reason: ExitReason
    grade: SignalGrade
    entry_mode: EntryMode
```

- [ ] **Step 4: Implement indicators**

Create `bot/indicators.py`:

```python
from __future__ import annotations

from statistics import median

from bot.models import Candle


def percent_change(start: float, end: float) -> float:
    if start == 0:
        return 0.0
    return (end - start) / start


def median_volume(candles: list[Candle]) -> float:
    if not candles:
        return 0.0
    return float(median(candle.volume for candle in candles))


def atr(candles: list[Candle], lookback: int) -> float:
    if not candles:
        return 0.0
    selected = candles[-lookback:]
    ranges: list[float] = []
    previous_close: float | None = None
    for candle in selected:
        high_low = candle.high - candle.low
        if previous_close is None:
            ranges.append(high_low)
        else:
            ranges.append(max(high_low, abs(candle.high - previous_close), abs(candle.low - previous_close)))
        previous_close = candle.close
    return sum(ranges) / len(ranges)


def candle_direction_consistency(candles: list[Candle]) -> float:
    if not candles:
        return 0.0
    up = sum(1 for candle in candles if candle.close > candle.open)
    down = sum(1 for candle in candles if candle.close < candle.open)
    return abs(up - down) / len(candles)


def upper_wick_ratio(candle: Candle) -> float:
    full_range = candle.high - candle.low
    if full_range <= 0:
        return 0.0
    return (candle.high - max(candle.open, candle.close)) / full_range


def lower_wick_ratio(candle: Candle) -> float:
    full_range = candle.high - candle.low
    if full_range <= 0:
        return 0.0
    return (min(candle.open, candle.close) - candle.low) / full_range
```

- [ ] **Step 5: Run test to verify it passes**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_models_indicators -v
```

Expected: PASS all tests in `tests.test_models_indicators`.

- [ ] **Step 6: Conditional checkpoint**

Run:

```powershell
if (Test-Path .git) { git add bot tests; git commit -m "feat: add trading models and indicators" } else { Write-Output "skip commit: not a git repo" }
```

Expected in current workspace: `skip commit: not a git repo`.

---

### Task 3: Binance Public Client

**Files:**
- Create: `bot/binance_public.py`
- Test: `tests/test_binance_public.py`

- [ ] **Step 1: Write failing client tests with fake transport**

Create `tests/test_binance_public.py`:

```python
import json
import unittest

from bot.binance_public import BinancePublicClient


class FakeTransport:
    def __init__(self):
        self.urls = []

    def get_json(self, url):
        self.urls.append(url)
        if url.endswith("/fapi/v1/exchangeInfo"):
            return {
                "symbols": [
                    {
                        "symbol": "DOGEUSDT",
                        "status": "TRADING",
                        "quoteAsset": "USDT",
                        "filters": [
                            {"filterType": "LOT_SIZE", "minQty": "1", "stepSize": "1"},
                            {"filterType": "MIN_NOTIONAL", "notional": "5"},
                        ],
                    }
                ]
            }
        if "/fapi/v1/klines" in url:
            return [[1, "1", "2", "0.5", "1.5", "100"]]
        if "/fapi/v1/ticker/24hr" in url:
            return [{"symbol": "DOGEUSDT", "lastPrice": "0.2", "quoteVolume": "50000000", "priceChangePercent": "12"}]
        if "/futures/data/takerlongshortRatio" in url:
            return [{"buySellRatio": "1.5", "buyVol": "150", "sellVol": "100", "timestamp": "1"}]
        raise AssertionError(f"unexpected url {url}")


class BinancePublicClientTests(unittest.TestCase):
    def test_exchange_info_parses_symbol_filter(self):
        client = BinancePublicClient(transport=FakeTransport())
        filters = client.exchange_filters()
        self.assertEqual(filters["DOGEUSDT"].min_qty, 1.0)
        self.assertEqual(filters["DOGEUSDT"].step_size, 1.0)
        self.assertEqual(filters["DOGEUSDT"].min_notional, 5.0)

    def test_klines_and_tickers_parse_numbers(self):
        client = BinancePublicClient(transport=FakeTransport())
        candles = client.klines("DOGEUSDT", "5m", 1)
        tickers = client.tickers_24h()
        self.assertEqual(candles[0].close, 1.5)
        self.assertEqual(tickers[0].symbol, "DOGEUSDT")
        self.assertEqual(tickers[0].quote_volume_24h, 50000000.0)

    def test_taker_ratio_uses_public_endpoint(self):
        transport = FakeTransport()
        client = BinancePublicClient(transport=transport)
        rows = client.taker_buy_sell_ratio("DOGEUSDT", "5m", 1)
        self.assertEqual(rows[-1]["buySellRatio"], "1.5")
        self.assertIn("/futures/data/takerlongshortRatio", transport.urls[-1])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_binance_public -v
```

Expected: FAIL with missing `bot.binance_public`.

- [ ] **Step 3: Implement public client**

Create `bot/binance_public.py`:

```python
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from bot.models import Candle, MarketSnapshot, SymbolFilter


class UrllibTransport:
    def get_json(self, url: str) -> Any:
        request = Request(url, headers={"User-Agent": "altcoin-paper-bot/0.1"})
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))


class BinancePublicClient:
    def __init__(self, base_url: str = "https://fapi.binance.com", transport: Any | None = None):
        self.base_url = base_url.rstrip("/")
        self.transport = transport or UrllibTransport()

    def exchange_filters(self) -> dict[str, SymbolFilter]:
        data = self.transport.get_json(f"{self.base_url}/fapi/v1/exchangeInfo")
        result: dict[str, SymbolFilter] = {}
        for symbol in data.get("symbols", []):
            if symbol.get("status") != "TRADING" or symbol.get("quoteAsset") != "USDT":
                continue
            filters = {item["filterType"]: item for item in symbol.get("filters", [])}
            lot = filters.get("LOT_SIZE", {})
            min_notional = filters.get("MIN_NOTIONAL", {})
            result[symbol["symbol"]] = SymbolFilter(
                symbol=symbol["symbol"],
                min_qty=float(lot.get("minQty", 0)),
                step_size=float(lot.get("stepSize", 0)),
                min_notional=float(min_notional.get("notional", min_notional.get("minNotional", 0))),
            )
        return result

    def tickers_24h(self) -> list[MarketSnapshot]:
        data = self.transport.get_json(f"{self.base_url}/fapi/v1/ticker/24hr")
        return [
            MarketSnapshot(
                symbol=row["symbol"],
                last_price=float(row["lastPrice"]),
                quote_volume_24h=float(row["quoteVolume"]),
                price_change_pct_24h=float(row["priceChangePercent"]) / 100.0,
            )
            for row in data
        ]

    def klines(self, symbol: str, interval: str, limit: int) -> list[Candle]:
        query = urlencode({"symbol": symbol, "interval": interval, "limit": limit})
        data = self.transport.get_json(f"{self.base_url}/fapi/v1/klines?{query}")
        return [
            Candle(
                open_time=int(row[0]),
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
            )
            for row in data
        ]

    def open_interest(self, symbol: str) -> dict[str, Any]:
        query = urlencode({"symbol": symbol})
        return self.transport.get_json(f"{self.base_url}/fapi/v1/openInterest?{query}")

    def premium_index(self, symbol: str) -> dict[str, Any]:
        query = urlencode({"symbol": symbol})
        return self.transport.get_json(f"{self.base_url}/fapi/v1/premiumIndex?{query}")

    def taker_buy_sell_ratio(self, symbol: str, period: str, limit: int) -> list[dict[str, Any]]:
        query = urlencode({"symbol": symbol, "period": period, "limit": limit})
        return self.transport.get_json(f"{self.base_url}/futures/data/takerlongshortRatio?{query}")

    def long_short_ratio(self, symbol: str, period: str, limit: int) -> list[dict[str, Any]]:
        query = urlencode({"symbol": symbol, "period": period, "limit": limit})
        return self.transport.get_json(f"{self.base_url}/futures/data/globalLongShortAccountRatio?{query}")
```

- [ ] **Step 4: Run test to verify it passes**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_binance_public -v
```

Expected: PASS all tests in `tests.test_binance_public`.

- [ ] **Step 5: Conditional checkpoint**

Run:

```powershell
if (Test-Path .git) { git add bot tests; git commit -m "feat: add binance public client" } else { Write-Output "skip commit: not a git repo" }
```

Expected in current workspace: `skip commit: not a git repo`.

---

### Task 4: Scanner And Market Regime

**Files:**
- Create: `bot/scanner.py`
- Create: `bot/market_regime.py`
- Test: `tests/test_scanner_regime.py`

- [ ] **Step 1: Write failing scanner and regime tests**

Create `tests/test_scanner_regime.py`:

```python
import unittest

from bot.config import BotConfig
from bot.market_regime import classify_market_regime
from bot.models import Candle, MarketSnapshot, SymbolFilter
from bot.scanner import build_candidates


class ScannerRegimeTests(unittest.TestCase):
    def test_build_candidates_excludes_btc_eth_and_low_volume(self):
        cfg = BotConfig.default()
        filters = {
            "DOGEUSDT": SymbolFilter("DOGEUSDT", 1, 1, 5),
            "BTCUSDT": SymbolFilter("BTCUSDT", 0.001, 0.001, 5),
            "LOWUSDT": SymbolFilter("LOWUSDT", 1, 1, 5),
        }
        tickers = [
            MarketSnapshot("DOGEUSDT", 0.2, 50_000_000, 0.10),
            MarketSnapshot("BTCUSDT", 60000, 1_000_000_000, 0.05),
            MarketSnapshot("LOWUSDT", 1.0, 1_000_000, 0.50),
        ]
        candles = {
            "DOGEUSDT": [Candle(i, 1 + i, 2 + i, i, 2 + i, 100 + i) for i in range(70)],
        }
        candidates = build_candidates(cfg, filters, tickers, candles)
        self.assertEqual([candidate.symbol for candidate in candidates], ["DOGEUSDT"])

    def test_market_regime_detects_risk_and_strength(self):
        btc_up = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 105, 100, 105, 1)]
        eth_up = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 104, 100, 104, 1)]
        self.assertEqual(classify_market_regime(btc_up, eth_up, alt_up_count=8, alt_down_count=2), "STRONG")

        btc_dump = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 100, 92, 93, 1)]
        eth_flat = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 101, 99, 100, 1)]
        self.assertEqual(classify_market_regime(btc_dump, eth_flat, alt_up_count=1, alt_down_count=9), "DOWNSIDE_RISK")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_scanner_regime -v
```

Expected: FAIL with missing modules.

- [ ] **Step 3: Implement scanner**

Create `bot/scanner.py`:

```python
from __future__ import annotations

from bot.config import BotConfig
from bot.indicators import median_volume, percent_change
from bot.models import Candidate, Candle, MarketSnapshot, SymbolFilter


def build_candidates(
    cfg: BotConfig,
    filters: dict[str, SymbolFilter],
    tickers: list[MarketSnapshot],
    candles_by_symbol: dict[str, list[Candle]],
) -> list[Candidate]:
    candidates: list[Candidate] = []
    excluded = set(cfg.symbols_exclude)
    for ticker in tickers:
        if ticker.symbol in excluded:
            continue
        if ticker.symbol not in filters:
            continue
        if ticker.quote_volume_24h < cfg.min_24h_quote_volume_usdt:
            continue
        candles = candles_by_symbol.get(ticker.symbol, [])
        if len(candles) < 61:
            continue
        latest = candles[-1]
        change_5m = percent_change(candles[-2].close, latest.close)
        change_15m = percent_change(candles[-4].close, latest.close) if len(candles) >= 4 else 0.0
        volumes = candles[-61:-1]
        base_volume = median_volume(volumes)
        volume_ratio = latest.volume / base_volume if base_volume > 0 else 0.0
        closes = [candle.close for candle in candles[-4:]]
        volatility = (max(closes) - min(closes)) / closes[0] if closes and closes[0] else 0.0
        candidates.append(
            Candidate(
                symbol=ticker.symbol,
                last_price=ticker.last_price,
                quote_volume_24h=ticker.quote_volume_24h,
                change_5m=change_5m,
                change_15m=change_15m,
                volume_ratio_5m=volume_ratio,
                volatility_15m=volatility,
            )
        )
    candidates.sort(key=lambda item: (abs(item.change_15m), item.volume_ratio_5m, item.quote_volume_24h), reverse=True)
    return candidates[: cfg.candidate_limit]
```

- [ ] **Step 4: Implement market regime**

Create `bot/market_regime.py`:

```python
from __future__ import annotations

from typing import Literal

from bot.indicators import percent_change
from bot.models import Candle


MarketRegime = Literal["STRONG", "WEAK", "RANGE", "DOWNSIDE_RISK", "UPSIDE_SQUEEZE"]


def classify_market_regime(
    btc_candles: list[Candle],
    eth_candles: list[Candle],
    alt_up_count: int,
    alt_down_count: int,
) -> MarketRegime:
    btc_change = _recent_change(btc_candles)
    eth_change = _recent_change(eth_candles)
    if btc_change <= -0.05 or eth_change <= -0.05 or alt_down_count >= alt_up_count * 3:
        return "DOWNSIDE_RISK"
    if btc_change >= 0.05 or eth_change >= 0.05 or alt_up_count >= alt_down_count * 3:
        return "UPSIDE_SQUEEZE"
    if btc_change > 0 and eth_change > 0 and alt_up_count > alt_down_count:
        return "STRONG"
    if btc_change < 0 and eth_change < 0 and alt_down_count > alt_up_count:
        return "WEAK"
    return "RANGE"


def _recent_change(candles: list[Candle]) -> float:
    if len(candles) < 2:
        return 0.0
    return percent_change(candles[0].close, candles[-1].close)
```

- [ ] **Step 5: Run test to verify it passes**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_scanner_regime -v
```

Expected: PASS all tests in `tests.test_scanner_regime`.

- [ ] **Step 6: Conditional checkpoint**

Run:

```powershell
if (Test-Path .git) { git add bot tests; git commit -m "feat: add scanner and market regime" } else { Write-Output "skip commit: not a git repo" }
```

Expected in current workspace: `skip commit: not a git repo`.

---

### Task 5: Entry Modes, Narrative Basket, Crowding, And Scoring

**Files:**
- Create: `bot/entry_modes.py`
- Create: `bot/narrative_basket.py`
- Create: `bot/crowding.py`
- Create: `bot/scoring.py`
- Test: `tests/test_scoring_stack.py`

- [ ] **Step 1: Write failing tests for scoring stack**

Create `tests/test_scoring_stack.py`:

```python
import unittest

from bot.config import BotConfig
from bot.crowding import crowding_penalty
from bot.entry_modes import direct_breakout_long
from bot.models import Candidate, Candle
from bot.narrative_basket import mark_basket_leaders
from bot.scoring import score_candidate


class ScoringStackTests(unittest.TestCase):
    def test_direct_breakout_requires_close_above_prior_high(self):
        candles = [Candle(i, 10, 11, 9, 10, 100) for i in range(20)]
        candles.append(Candle(21, 10, 13, 10, 12, 400))
        self.assertTrue(direct_breakout_long(candles, lookback=20))

        failed = candles[:-1] + [Candle(21, 10, 13, 10, 10.5, 400)]
        self.assertFalse(direct_breakout_long(failed, lookback=20))

    def test_basket_leaders_marks_only_strongest_names(self):
        candidates = [
            Candidate("AUSDT", 1, 50_000_000, 0.03, 0.10, 3.0, 0.1),
            Candidate("BUSDT", 1, 40_000_000, 0.02, 0.08, 2.0, 0.1),
            Candidate("CUSDT", 1, 30_000_000, 0.01, 0.03, 2.0, 0.1),
            Candidate("DUSDT", 1, 30_000_000, 0.01, 0.02, 2.0, 0.1),
        ]
        marked = mark_basket_leaders(candidates)
        self.assertTrue(marked[0].is_basket_leader)
        self.assertTrue(marked[1].is_basket_leader)
        self.assertFalse(marked[2].is_basket_leader)

    def test_crowding_penalty_detects_extreme_long_bias(self):
        cfg = BotConfig.default()
        candidate = Candidate("DOGEUSDT", 1, 50_000_000, 0.03, 0.10, 3.0, 0.1, funding_rate=0.002, long_short_ratio=3.0)
        penalty = crowding_penalty(cfg, candidate, direction="LONG")
        self.assertLess(penalty, 0)

    def test_score_candidate_produces_a_grade_for_clean_leader(self):
        cfg = BotConfig.default()
        candidate = Candidate(
            "DOGEUSDT",
            0.2,
            80_000_000,
            0.04,
            0.12,
            4.0,
            0.1,
            oi_change=0.03,
            taker_buy_sell_ratio=1.8,
            funding_rate=0.0001,
            long_short_ratio=1.2,
            is_basket_leader=True,
        )
        score = score_candidate(cfg, candidate, direction="LONG", market_regime="STRONG")
        self.assertEqual(score.grade, "A")
        self.assertGreaterEqual(score.total, 80)
        self.assertIn("price_momentum", score.factors)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_scoring_stack -v
```

Expected: FAIL with missing modules.

- [ ] **Step 3: Implement entry modes**

Create `bot/entry_modes.py`:

```python
from __future__ import annotations

from bot.models import Candle


def direct_breakout_long(candles: list[Candle], lookback: int = 20) -> bool:
    if len(candles) < lookback + 1:
        return False
    previous_high = max(candle.high for candle in candles[-lookback - 1 : -1])
    return candles[-1].close > previous_high


def direct_breakout_short(candles: list[Candle], lookback: int = 20) -> bool:
    if len(candles) < lookback + 1:
        return False
    previous_low = min(candle.low for candle in candles[-lookback - 1 : -1])
    return candles[-1].close < previous_low


def prior_high_breakout_long(candles: list[Candle], lookback: int = 48) -> bool:
    return direct_breakout_long(candles, lookback=lookback)


def prior_low_breakout_short(candles: list[Candle], lookback: int = 48) -> bool:
    return direct_breakout_short(candles, lookback=lookback)


def break_retest_long(candles: list[Candle], lookback: int = 20) -> bool:
    if len(candles) < lookback + 3:
        return False
    breakout_level = max(candle.high for candle in candles[-lookback - 3 : -3])
    broke = candles[-3].close > breakout_level
    retested = candles[-2].low <= breakout_level <= candles[-2].high
    reclaimed = candles[-1].close > breakout_level and candles[-1].close > candles[-1].open
    return broke and retested and reclaimed


def break_retest_short(candles: list[Candle], lookback: int = 20) -> bool:
    if len(candles) < lookback + 3:
        return False
    breakout_level = min(candle.low for candle in candles[-lookback - 3 : -3])
    broke = candles[-3].close < breakout_level
    retested = candles[-2].low <= breakout_level <= candles[-2].high
    rejected = candles[-1].close < breakout_level and candles[-1].close < candles[-1].open
    return broke and retested and rejected
```

- [ ] **Step 4: Implement narrative basket**

Create `bot/narrative_basket.py`:

```python
from __future__ import annotations

from dataclasses import replace

from bot.models import Candidate


def mark_basket_leaders(candidates: list[Candidate], min_basket_size: int = 4, leader_count: int = 2) -> list[Candidate]:
    if len(candidates) < min_basket_size:
        return candidates
    up = [candidate for candidate in candidates if candidate.change_15m > 0 and candidate.volume_ratio_5m >= 1.5]
    down = [candidate for candidate in candidates if candidate.change_15m < 0 and candidate.volume_ratio_5m >= 1.5]
    selected = up if len(up) >= min_basket_size else down if len(down) >= min_basket_size else []
    leaders = {
        candidate.symbol
        for candidate in sorted(selected, key=lambda item: (abs(item.change_15m), item.quote_volume_24h), reverse=True)[:leader_count]
    }
    basket_name = "SYNC_UP" if selected is up and selected else "SYNC_DOWN" if selected else None
    return [
        replace(candidate, basket_name=basket_name, is_basket_leader=candidate.symbol in leaders)
        for candidate in candidates
    ]
```

- [ ] **Step 5: Implement crowding**

Create `bot/crowding.py`:

```python
from __future__ import annotations

from bot.config import BotConfig
from bot.models import Candidate, Direction


def crowding_penalty(cfg: BotConfig, candidate: Candidate, direction: Direction) -> float:
    penalty = 0.0
    if direction == "LONG":
        if candidate.funding_rate >= cfg.extreme_funding_rate_abs:
            penalty -= 8
        if candidate.long_short_ratio >= cfg.extreme_long_short_ratio:
            penalty -= 8
        if candidate.taker_buy_sell_ratio < 1.0:
            penalty -= 4
    else:
        if candidate.funding_rate <= -cfg.extreme_funding_rate_abs:
            penalty -= 8
        if candidate.long_short_ratio <= 1.0 / cfg.extreme_long_short_ratio:
            penalty -= 8
        if candidate.taker_buy_sell_ratio > 1.0:
            penalty -= 4
    return penalty
```

- [ ] **Step 6: Implement scoring**

Create `bot/scoring.py`:

```python
from __future__ import annotations

from bot.config import BotConfig
from bot.crowding import crowding_penalty
from bot.models import Candidate, Direction, ScoreBreakdown, SignalGrade


def score_candidate(cfg: BotConfig, candidate: Candidate, direction: Direction, market_regime: str) -> ScoreBreakdown:
    sign = 1 if direction == "LONG" else -1
    factors: dict[str, float] = {}
    penalties: dict[str, float] = {}

    momentum = max(0.0, sign * candidate.change_15m)
    factors["price_momentum"] = min(25.0, momentum * 250.0)
    factors["volume_strength"] = min(15.0, max(0.0, candidate.volume_ratio_5m - 1.0) * 7.5)
    factors["breakout_quality"] = 10.0 if sign * candidate.change_5m > 0 else 0.0
    factors["open_interest"] = min(15.0, max(0.0, candidate.oi_change) * 500.0)
    taker_support = candidate.taker_buy_sell_ratio if direction == "LONG" else 1 / candidate.taker_buy_sell_ratio if candidate.taker_buy_sell_ratio else 0.0
    factors["taker_flow"] = min(10.0, max(0.0, taker_support - 1.0) * 10.0)
    factors["market_regime"] = _market_regime_points(direction, market_regime)
    factors["basket_leader"] = 10.0 if candidate.is_basket_leader else 0.0

    crowding = crowding_penalty(cfg, candidate, direction)
    if crowding < 0:
        penalties["crowding"] = crowding
    if abs(candidate.change_5m) > 0.08 and candidate.volume_ratio_5m < 2.0:
        penalties["thin_fast_move"] = -6.0

    total = int(round(sum(factors.values()) + sum(penalties.values())))
    total = max(0, min(100, total))
    return ScoreBreakdown(total=total, grade=_grade(cfg, total), factors=factors, penalties=penalties)


def _market_regime_points(direction: Direction, market_regime: str) -> float:
    if market_regime == "STRONG" and direction == "LONG":
        return 10.0
    if market_regime == "WEAK" and direction == "SHORT":
        return 10.0
    if market_regime == "RANGE":
        return 3.0
    if market_regime == "DOWNSIDE_RISK" and direction == "LONG":
        return -10.0
    if market_regime == "UPSIDE_SQUEEZE" and direction == "SHORT":
        return -10.0
    return 5.0


def _grade(cfg: BotConfig, total: int) -> SignalGrade:
    if total >= cfg.a_grade_score:
        return "A"
    if total >= cfg.b_grade_score:
        return "B"
    if total >= 60:
        return "C"
    return "IGNORE"
```

- [ ] **Step 7: Run test to verify it passes**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_scoring_stack -v
```

Expected: PASS all tests in `tests.test_scoring_stack`.

- [ ] **Step 8: Conditional checkpoint**

Run:

```powershell
if (Test-Path .git) { git add bot tests; git commit -m "feat: add scoring stack" } else { Write-Output "skip commit: not a git repo" }
```

Expected in current workspace: `skip commit: not a git repo`.

---

### Task 6: Risk Manager And Paper Broker

**Files:**
- Create: `bot/risk.py`
- Create: `bot/paper_broker.py`
- Test: `tests/test_risk_broker.py`

- [ ] **Step 1: Write failing risk and broker tests**

Create `tests/test_risk_broker.py`:

```python
import unittest

from bot.config import BotConfig
from bot.models import Position, SymbolFilter, TradeSignal, ScoreBreakdown
from bot.paper_broker import PaperBroker
from bot.risk import RiskManager


class RiskBrokerTests(unittest.TestCase):
    def test_position_size_respects_a_grade_risk_and_symbol_filter(self):
        cfg = BotConfig.default()
        risk = RiskManager(cfg)
        filt = SymbolFilter("DOGEUSDT", min_qty=1, step_size=1, min_notional=5)
        signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 0.2, 0.18)
        qty = risk.size_position(equity=10000, signal=signal, symbol_filter=filt)
        self.assertEqual(qty, 5000.0)

    def test_daily_loss_circuit_breaker_blocks_entries(self):
        cfg = BotConfig.default()
        risk = RiskManager(cfg)
        self.assertTrue(risk.can_open_new_position(equity=10000, open_positions=[]))
        risk.mark_realized_pnl(-801)
        self.assertFalse(risk.can_open_new_position(equity=9199, open_positions=[]))

    def test_paper_broker_opens_and_closes_with_fee(self):
        cfg = BotConfig.default()
        broker = PaperBroker(cfg)
        position = broker.open_position("DOGEUSDT", "LONG", quantity=1000, price=0.2, stop_price=0.18, grade="A", entry_mode="DIRECT_BREAKOUT", timestamp=1)
        trade = broker.close_position(position.symbol, price=0.22, reason="MANUAL", timestamp=2)
        self.assertGreater(trade.net_pnl, 0)
        self.assertGreater(trade.fees, 0)
        self.assertEqual(len(broker.positions), 0)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_risk_broker -v
```

Expected: FAIL with missing `bot.risk` or `bot.paper_broker`.

- [ ] **Step 3: Implement risk manager**

Create `bot/risk.py`:

```python
from __future__ import annotations

from bot.config import BotConfig
from bot.models import Position, SymbolFilter, TradeSignal


class RiskManager:
    def __init__(self, cfg: BotConfig):
        self.cfg = cfg
        self.start_of_day_equity: float | None = None
        self.realized_pnl_today = 0.0
        self.consecutive_losses = 0

    def can_open_new_position(self, equity: float, open_positions: list[Position]) -> bool:
        if self.start_of_day_equity is None:
            self.start_of_day_equity = equity
        if len(open_positions) >= self.cfg.max_concurrent_positions:
            return False
        if self.realized_pnl_today <= -self.start_of_day_equity * self.cfg.daily_max_loss_pct:
            return False
        if self.consecutive_losses >= 3:
            return False
        return True

    def size_position(self, equity: float, signal: TradeSignal, symbol_filter: SymbolFilter) -> float:
        risk_pct = self.cfg.a_grade_risk_pct if signal.score.grade == "A" else self.cfg.b_grade_risk_pct
        risk_budget = equity * risk_pct
        stop_distance = abs(signal.entry_price - signal.stop_price)
        if stop_distance <= 0:
            return 0.0
        raw_quantity = risk_budget / stop_distance
        max_notional_quantity = (equity * self.cfg.max_leverage) / signal.entry_price
        quantity = min(raw_quantity, max_notional_quantity)
        rounded = symbol_filter.round_quantity(quantity)
        if not symbol_filter.valid_notional(rounded, signal.entry_price):
            return 0.0
        if rounded * stop_distance > risk_budget * 1.000001:
            return 0.0
        return rounded

    def mark_realized_pnl(self, pnl: float) -> None:
        self.realized_pnl_today += pnl
        if pnl < 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0
```

- [ ] **Step 4: Implement paper broker**

Create `bot/paper_broker.py`:

```python
from __future__ import annotations

from bot.config import BotConfig
from bot.models import ClosedTrade, EntryMode, ExitReason, Position, SignalGrade


class PaperBroker:
    def __init__(self, cfg: BotConfig):
        self.cfg = cfg
        self.cash = cfg.initial_equity_usdt
        self.positions: dict[str, Position] = {}
        self.closed_trades: list[ClosedTrade] = []

    @property
    def equity(self) -> float:
        return self.cash

    def open_position(
        self,
        symbol: str,
        direction: str,
        quantity: float,
        price: float,
        stop_price: float,
        grade: SignalGrade,
        entry_mode: EntryMode,
        timestamp: int,
    ) -> Position:
        fill_price = self._entry_fill_price(direction, price)
        fee = fill_price * quantity * self.cfg.taker_fee_pct
        self.cash -= fee
        position = Position(
            symbol=symbol,
            direction=direction,  # type: ignore[arg-type]
            quantity=quantity,
            entry_price=fill_price,
            stop_price=stop_price,
            opened_at=timestamp,
            grade=grade,
            entry_mode=entry_mode,
            highest_price=fill_price,
            lowest_price=fill_price,
        )
        self.positions[symbol] = position
        return position

    def close_position(self, symbol: str, price: float, reason: ExitReason, timestamp: int) -> ClosedTrade:
        position = self.positions.pop(symbol)
        fill_price = self._exit_fill_price(position.direction, price)
        if position.direction == "LONG":
            gross = (fill_price - position.entry_price) * position.quantity
        else:
            gross = (position.entry_price - fill_price) * position.quantity
        exit_fee = fill_price * position.quantity * self.cfg.taker_fee_pct
        entry_fee = position.entry_price * position.quantity * self.cfg.taker_fee_pct
        net = gross - entry_fee - exit_fee
        self.cash += net
        trade = ClosedTrade(
            symbol=position.symbol,
            direction=position.direction,
            entry_price=position.entry_price,
            exit_price=fill_price,
            quantity=position.quantity,
            gross_pnl=gross,
            fees=entry_fee + exit_fee,
            net_pnl=net,
            exit_reason=reason,
            grade=position.grade,
            entry_mode=position.entry_mode,
        )
        self.closed_trades.append(trade)
        return trade

    def _entry_fill_price(self, direction: str, price: float) -> float:
        slip = min(self.cfg.max_slippage_pct, max(0.0005, self.cfg.max_slippage_pct / 5))
        return price * (1 + slip if direction == "LONG" else 1 - slip)

    def _exit_fill_price(self, direction: str, price: float) -> float:
        slip = min(self.cfg.max_slippage_pct, max(0.0005, self.cfg.max_slippage_pct / 5))
        return price * (1 - slip if direction == "LONG" else 1 + slip)
```

- [ ] **Step 5: Run test to verify it passes**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_risk_broker -v
```

Expected: PASS all tests in `tests.test_risk_broker`.

- [ ] **Step 6: Conditional checkpoint**

Run:

```powershell
if (Test-Path .git) { git add bot tests; git commit -m "feat: add risk manager and paper broker" } else { Write-Output "skip commit: not a git repo" }
```

Expected in current workspace: `skip commit: not a git repo`.

---

### Task 7: Journal, Report, And Strategy Loop

**Files:**
- Create: `bot/journal.py`
- Create: `bot/report.py`
- Create: `bot/strategy.py`
- Test: `tests/test_journal_report_strategy.py`

- [ ] **Step 1: Write failing tests for journal, report, and strategy**

Create `tests/test_journal_report_strategy.py`:

```python
import tempfile
import unittest
from pathlib import Path

from bot.config import BotConfig
from bot.journal import JsonlJournal
from bot.models import ClosedTrade, ScoreBreakdown, TradeSignal
from bot.report import build_report
from bot.strategy import should_enter_signal


class JournalReportStrategyTests(unittest.TestCase):
    def test_journal_round_trips_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")
            journal.write_event("signal", {"symbol": "DOGEUSDT", "score": 82})
            rows = list(journal.read_events())
        self.assertEqual(rows[0]["type"], "signal")
        self.assertEqual(rows[0]["data"]["symbol"], "DOGEUSDT")

    def test_report_summarizes_closed_trades(self):
        trade = ClosedTrade("DOGEUSDT", "LONG", 1.0, 1.2, 10, 2.0, 0.1, 1.9, "MANUAL", "A", "DIRECT_BREAKOUT")
        report = build_report([trade])
        self.assertEqual(report["trade_count"], 1)
        self.assertEqual(report["win_rate"], 1.0)
        self.assertEqual(report["total_net_pnl"], 1.9)

    def test_strategy_rejects_c_grade_and_accepts_a_grade(self):
        cfg = BotConfig.default()
        a_signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(85, "A"), "DIRECT_BREAKOUT", 1.0, 0.9)
        c_signal = TradeSignal("DOGEUSDT", "LONG", ScoreBreakdown(65, "C"), "DIRECT_BREAKOUT", 1.0, 0.9)
        self.assertTrue(should_enter_signal(cfg, a_signal))
        self.assertFalse(should_enter_signal(cfg, c_signal))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_journal_report_strategy -v
```

Expected: FAIL with missing modules.

- [ ] **Step 3: Implement journal**

Create `bot/journal.py`:

```python
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator


class JsonlJournal:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write_event(self, event_type: str, data: dict[str, Any]) -> None:
        row = {"type": event_type, "data": data}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    def read_events(self) -> Iterator[dict[str, Any]]:
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    yield json.loads(line)
```

- [ ] **Step 4: Implement report**

Create `bot/report.py`:

```python
from __future__ import annotations

from bot.models import ClosedTrade


def build_report(trades: list[ClosedTrade]) -> dict[str, float | int | dict[str, float]]:
    total = sum(trade.net_pnl for trade in trades)
    wins = [trade for trade in trades if trade.net_pnl > 0]
    losses = [trade for trade in trades if trade.net_pnl < 0]
    fees = sum(trade.fees for trade in trades)
    gross_win = sum(trade.net_pnl for trade in wins)
    gross_loss = abs(sum(trade.net_pnl for trade in losses))
    by_grade: dict[str, float] = {}
    for trade in trades:
        by_grade[trade.grade] = by_grade.get(trade.grade, 0.0) + trade.net_pnl
    return {
        "trade_count": len(trades),
        "total_net_pnl": round(total, 8),
        "fees": round(fees, 8),
        "win_rate": len(wins) / len(trades) if trades else 0.0,
        "profit_factor": gross_win / gross_loss if gross_loss else 0.0,
        "largest_win": max((trade.net_pnl for trade in trades), default=0.0),
        "largest_loss": min((trade.net_pnl for trade in trades), default=0.0),
        "by_grade": by_grade,
    }
```

- [ ] **Step 5: Implement strategy gate**

Create `bot/strategy.py`:

```python
from __future__ import annotations

from bot.config import BotConfig
from bot.models import TradeSignal


def should_enter_signal(cfg: BotConfig, signal: TradeSignal) -> bool:
    if signal.score.total < cfg.min_entry_score:
        return False
    if signal.score.grade not in {"A", "B"}:
        return False
    if signal.entry_mode == "NONE":
        return False
    return True
```

- [ ] **Step 6: Run test to verify it passes**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_journal_report_strategy -v
```

Expected: PASS all tests in `tests.test_journal_report_strategy`.

- [ ] **Step 7: Conditional checkpoint**

Run:

```powershell
if (Test-Path .git) { git add bot tests; git commit -m "feat: add journal report strategy gate" } else { Write-Output "skip commit: not a git repo" }
```

Expected in current workspace: `skip commit: not a git repo`.

---

### Task 8: CLI Shell For Dry Run And Report

**Files:**
- Create: `bot/cli.py`
- Test: `tests/test_cli.py`

- [ ] **Step 1: Write failing CLI tests**

Create `tests/test_cli.py`:

```python
import tempfile
import unittest
from pathlib import Path

from bot.cli import main


class CliTests(unittest.TestCase):
    def test_report_command_prints_report_from_empty_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "events.jsonl"
            code = main(["report", "--journal", str(journal)])
        self.assertEqual(code, 0)

    def test_dry_run_accepts_iterations_zero(self):
        code = main(["dry-run", "--iterations", "0"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_cli -v
```

Expected: FAIL with missing `bot.cli`.

- [ ] **Step 3: Implement CLI**

Create `bot/cli.py`:

```python
from __future__ import annotations

import argparse
import json
from pathlib import Path

from bot.config import load_config
from bot.journal import JsonlJournal
from bot.models import ClosedTrade
from bot.report import build_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="altcoin-paper-bot")
    sub = parser.add_subparsers(dest="command", required=True)

    dry = sub.add_parser("dry-run")
    dry.add_argument("--config", default=None)
    dry.add_argument("--iterations", type=int, default=1)

    report = sub.add_parser("report")
    report.add_argument("--journal", required=True)

    args = parser.parse_args(argv)
    if args.command == "dry-run":
        cfg = load_config(args.config)
        if args.iterations == 0:
            print(f"dry-run skipped; mode={cfg.mode}")
            return 0
        print(f"dry-run requested; iterations={args.iterations}; mode={cfg.mode}")
        return 0
    if args.command == "report":
        journal = JsonlJournal(Path(args.journal))
        trades: list[ClosedTrade] = []
        for event in journal.read_events() or []:
            if event.get("type") == "closed_trade":
                trades.append(ClosedTrade(**event["data"]))
        print(json.dumps(build_report(trades), ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run test to verify it passes**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_cli -v
```

Expected: PASS all tests in `tests.test_cli`.

- [ ] **Step 5: Run full unit suite**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v
```

Expected: PASS all tests.

- [ ] **Step 6: Conditional checkpoint**

Run:

```powershell
if (Test-Path .git) { git add bot tests; git commit -m "feat: add cli entry points" } else { Write-Output "skip commit: not a git repo" }
```

Expected in current workspace: `skip commit: not a git repo`.

---

### Task 9: Dry-Run Scanner And Replay Integration

**Files:**
- Create: `bot/runner.py`
- Modify: `bot/cli.py`
- Test: `tests/test_runner_integration.py`

- [ ] **Step 1: Write failing integration tests**

Create `tests/test_runner_integration.py`:

```python
import json
import tempfile
import unittest
from pathlib import Path

from bot.config import BotConfig
from bot.journal import JsonlJournal
from bot.models import Candle, MarketSnapshot, SymbolFilter
from bot.runner import run_dry_scan, run_replay_file


class FakeClient:
    def exchange_filters(self):
        return {
            "DOGEUSDT": SymbolFilter("DOGEUSDT", 1, 1, 5),
            "BTCUSDT": SymbolFilter("BTCUSDT", 0.001, 0.001, 5),
        }

    def tickers_24h(self):
        return [
            MarketSnapshot("DOGEUSDT", 0.2, 50_000_000, 0.10),
            MarketSnapshot("BTCUSDT", 60000, 1_000_000_000, 0.05),
        ]

    def klines(self, symbol, interval, limit):
        if symbol == "DOGEUSDT":
            return [Candle(i, 1 + i * 0.01, 1.1 + i * 0.01, 0.9 + i * 0.01, 1.05 + i * 0.01, 100 + i) for i in range(70)]
        return [Candle(i, 100, 101, 99, 100, 1) for i in range(70)]


class RunnerIntegrationTests(unittest.TestCase):
    def test_run_dry_scan_writes_candidate_events(self):
        cfg = BotConfig.default()
        with tempfile.TemporaryDirectory() as tmp:
            journal = JsonlJournal(Path(tmp) / "events.jsonl")
            count = run_dry_scan(cfg, FakeClient(), journal, iterations=1)
            rows = list(journal.read_events())
        self.assertGreaterEqual(count, 1)
        self.assertEqual(rows[0]["type"], "candidate")
        self.assertEqual(rows[0]["data"]["symbol"], "DOGEUSDT")

    def test_replay_file_is_deterministic(self):
        candles = [[i, 1 + i * 0.01, 1.1 + i * 0.01, 0.9 + i * 0.01, 1.05 + i * 0.01, 100 + i] for i in range(70)]
        replay_data = {
            "tickers": [{"symbol": "DOGEUSDT", "last_price": 0.2, "quote_volume_24h": 50_000_000, "price_change_pct_24h": 0.1}],
            "filters": {"DOGEUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5}},
            "candles": {"DOGEUSDT": candles},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "replay.json"
            path.write_text(json.dumps(replay_data), encoding="utf-8")
            journal1 = JsonlJournal(Path(tmp) / "events1.jsonl")
            journal2 = JsonlJournal(Path(tmp) / "events2.jsonl")
            count1 = run_replay_file(BotConfig.default(), path, journal1)
            count2 = run_replay_file(BotConfig.default(), path, journal2)
        self.assertEqual(count1, count2)
        self.assertEqual(count1, 1)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_runner_integration -v
```

Expected: FAIL with missing `bot.runner`.

- [ ] **Step 3: Implement runner**

Create `bot/runner.py`:

```python
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from bot.config import BotConfig
from bot.journal import JsonlJournal
from bot.models import Candle, MarketSnapshot, SymbolFilter
from bot.scanner import build_candidates


def run_dry_scan(cfg: BotConfig, client: Any, journal: JsonlJournal, iterations: int) -> int:
    total = 0
    for _ in range(iterations):
        filters = client.exchange_filters()
        tickers = client.tickers_24h()
        tradable_symbols = [
            ticker.symbol
            for ticker in tickers
            if ticker.symbol not in cfg.symbols_exclude and ticker.symbol in filters and ticker.quote_volume_24h >= cfg.min_24h_quote_volume_usdt
        ][: cfg.candidate_limit]
        candles_by_symbol = {symbol: client.klines(symbol, "5m", 70) for symbol in tradable_symbols}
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
    filters = {
        symbol: SymbolFilter(symbol=symbol, min_qty=float(values["min_qty"]), step_size=float(values["step_size"]), min_notional=float(values["min_notional"]))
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
        symbol: [Candle(int(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])) for row in rows]
        for symbol, rows in data["candles"].items()
    }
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
    return len(candidates)
```

- [ ] **Step 4: Modify CLI to call runner**

Replace `bot/cli.py` with:

```python
from __future__ import annotations

import argparse
import json
from pathlib import Path

from bot.binance_public import BinancePublicClient
from bot.config import load_config
from bot.journal import JsonlJournal
from bot.models import ClosedTrade
from bot.report import build_report
from bot.runner import run_dry_scan, run_replay_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="altcoin-paper-bot")
    sub = parser.add_subparsers(dest="command", required=True)

    dry = sub.add_parser("dry-run")
    dry.add_argument("--config", default=None)
    dry.add_argument("--journal", default="data/paper/events.jsonl")
    dry.add_argument("--iterations", type=int, default=1)

    replay = sub.add_parser("replay")
    replay.add_argument("--config", default=None)
    replay.add_argument("--input", required=True)
    replay.add_argument("--journal", default="data/paper/replay-events.jsonl")

    report = sub.add_parser("report")
    report.add_argument("--journal", required=True)

    args = parser.parse_args(argv)
    if args.command == "dry-run":
        cfg = load_config(args.config)
        if args.iterations == 0:
            print(f"dry-run skipped; mode={cfg.mode}")
            return 0
        count = run_dry_scan(cfg, BinancePublicClient(), JsonlJournal(args.journal), args.iterations)
        print(f"dry-run wrote {count} candidate events to {args.journal}")
        return 0
    if args.command == "replay":
        cfg = load_config(args.config)
        count = run_replay_file(cfg, args.input, JsonlJournal(args.journal))
        print(f"replay wrote {count} candidate events to {args.journal}")
        return 0
    if args.command == "report":
        journal = JsonlJournal(Path(args.journal))
        trades: list[ClosedTrade] = []
        for event in journal.read_events() or []:
            if event.get("type") == "closed_trade":
                trades.append(ClosedTrade(**event["data"]))
        print(json.dumps(build_report(trades), ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Run integration tests to verify they pass**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_runner_integration -v
```

Expected: PASS all tests in `tests.test_runner_integration`.

- [ ] **Step 6: Re-run CLI tests after modifying CLI**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_cli -v
```

Expected: PASS all tests in `tests.test_cli`.

- [ ] **Step 7: Run full unit suite**

Run:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v
```

Expected: PASS all tests.

- [ ] **Step 8: Conditional checkpoint**

Run:

```powershell
if (Test-Path .git) { git add bot tests; git commit -m "feat: add dry-run and replay runners" } else { Write-Output "skip commit: not a git repo" }
```

Expected in current workspace: `skip commit: not a git repo`.

---

## Final Verification

- [ ] Run all tests:

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest discover -s tests -v
```

Expected: all tests pass.

- [ ] Run dry-run no-op:

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli dry-run --iterations 0
```

Expected output contains:

```text
dry-run skipped; mode=paper
```

- [ ] Run empty report:

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli report --journal .\data\paper\events.jsonl
```

Expected JSON output contains:

```json
{
  "trade_count": 0
}
```

## Self-Review Notes

Spec coverage:

- Local paper mode: covered by config, risk, broker, CLI.
- Public Binance data: covered by `binance_public.py`.
- Altcoin universe excluding BTC/ETH: covered by scanner tests.
- Multi-factor scoring: covered by scoring stack.
- Entry modes: covered by entry mode module and tests.
- Narrative/basket leader: covered by `narrative_basket.py`.
- Crowding and liquidation boundary: covered by `crowding.py`; liquidation stream is intentionally a later live-paper data source and does not trigger trades.
- Risk controls: covered by `risk.py` and broker tests.
- Journal/report: covered by journal/report tests.
- No API keys or real orders: plan only creates public client and paper broker.
- Dry run with public market data: covered by Task 9.
- Deterministic replay from local historical candles: covered by Task 9.
