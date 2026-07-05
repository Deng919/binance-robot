from dataclasses import replace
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

    def test_build_candidates_calculates_metrics_sorts_and_applies_limit(self):
        cfg = replace(BotConfig.default(), candidate_limit=3)
        filters = {
            symbol: SymbolFilter(symbol, 1, 1, 5)
            for symbol in ["ALPHAUSDT", "BETAUSDT", "GAMMAUSDT", "OMEGAUSDT", "SHORTUSDT"]
        }
        tickers = [
            MarketSnapshot("GAMMAUSDT", 1.0, 70_000_000, 0.0),
            MarketSnapshot("SHORTUSDT", 1.0, 80_000_000, 0.0),
            MarketSnapshot("OMEGAUSDT", 1.0, 90_000_000, 0.0),
            MarketSnapshot("BETAUSDT", 1.0, 60_000_000, 0.0),
            MarketSnapshot("ALPHAUSDT", 1.0, 50_000_000, 0.0),
        ]
        candles = {
            "ALPHAUSDT": _candles_with_tail([100.0, 110.0, 120.0, 125.0], latest_volume=40.0),
            "BETAUSDT": _candles_with_tail([100.0, 105.0, 100.0, 110.0], latest_volume=50.0),
            "GAMMAUSDT": _candles_with_tail([100.0, 104.0, 100.0, 110.0], latest_volume=20.0),
            "OMEGAUSDT": _candles_with_tail([100.0, 104.0, 100.0, 110.0], latest_volume=20.0),
            "SHORTUSDT": _candles_with_tail([100.0, 105.0, 100.0, 110.0], latest_volume=50.0)[:-1],
        }

        candidates = build_candidates(cfg, filters, tickers, candles)

        self.assertEqual([candidate.symbol for candidate in candidates], ["ALPHAUSDT", "BETAUSDT", "OMEGAUSDT"])
        alpha = candidates[0]
        self.assertAlmostEqual(alpha.change_5m, (125.0 - 120.0) / 120.0)
        self.assertAlmostEqual(alpha.change_15m, 0.25)
        self.assertAlmostEqual(alpha.volume_ratio_5m, 4.0)
        self.assertAlmostEqual(alpha.volatility_15m, 0.25)

    def test_build_candidates_returns_empty_when_candidate_limit_is_not_positive(self):
        cfg = replace(BotConfig.default(), candidate_limit=-1)
        filters = {
            "DOGEUSDT": SymbolFilter("DOGEUSDT", 1, 1, 5),
            "SOLUSDT": SymbolFilter("SOLUSDT", 1, 1, 5),
        }
        tickers = [
            MarketSnapshot("DOGEUSDT", 0.2, 50_000_000, 0.10),
            MarketSnapshot("SOLUSDT", 100.0, 60_000_000, 0.10),
        ]
        candles = {
            "DOGEUSDT": _candles_with_tail([100.0, 105.0, 100.0, 110.0], latest_volume=20.0),
            "SOLUSDT": _candles_with_tail([100.0, 105.0, 100.0, 110.0], latest_volume=20.0),
        }

        candidates = build_candidates(cfg, filters, tickers, candles)

        self.assertEqual(candidates, [])

    def test_market_regime_detects_risk_and_strength(self):
        btc_up = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 105, 100, 105, 1)]
        eth_up = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 104, 100, 104, 1)]
        self.assertEqual(classify_market_regime(btc_up, eth_up, alt_up_count=8, alt_down_count=2), "STRONG")

        btc_dump = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 100, 92, 93, 1)]
        eth_flat = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 101, 99, 100, 1)]
        self.assertEqual(classify_market_regime(btc_dump, eth_flat, alt_up_count=1, alt_down_count=9), "DOWNSIDE_RISK")

    def test_market_regime_treats_zero_alt_breadth_as_range(self):
        btc_flat = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 101, 99, 100, 1)]
        eth_flat = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 101, 99, 100, 1)]
        self.assertEqual(classify_market_regime(btc_flat, eth_flat, alt_up_count=0, alt_down_count=0), "RANGE")

    def test_market_regime_requires_enough_alt_samples_for_upside_squeeze(self):
        btc_flat = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 101, 99, 100, 1)]
        eth_flat = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 101, 99, 100, 1)]
        self.assertEqual(classify_market_regime(btc_flat, eth_flat, alt_up_count=1, alt_down_count=0), "RANGE")

    def test_market_regime_marks_high_volatility_downside_as_risk(self):
        btc_volatile_down = [
            Candle(0, 100, 101, 99, 100, 1),
            Candle(1, 100, 112, 98, 99, 1),
        ]
        eth_flat = [Candle(0, 100, 101, 99, 100, 1), Candle(1, 100, 101, 99, 100, 1)]

        self.assertEqual(
            classify_market_regime(btc_volatile_down, eth_flat, alt_up_count=4, alt_down_count=6),
            "DOWNSIDE_RISK",
        )

def _candles_with_tail(closes: list[float], latest_volume: float) -> list[Candle]:
    candles = [Candle(i, 100.0, 101.0, 99.0, 100.0, 10.0) for i in range(57)]
    for offset, close in enumerate(closes, start=57):
        candles.append(Candle(offset, close, close + 1.0, close - 1.0, close, latest_volume if offset == 60 else 10.0))
    return candles


if __name__ == "__main__":
    unittest.main()
