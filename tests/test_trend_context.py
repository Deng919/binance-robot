import unittest
from dataclasses import replace

from bot.config import BotConfig
from bot.models import Candle
from bot.trend_context import TrendContextLoader, analyze_completed_trend


FOUR_HOURS_MS = 4 * 60 * 60 * 1000


def trend_candles(direction: int, count: int = 49) -> list[Candle]:
    rows = []
    for index in range(count):
        close = 100.0 + direction * index
        rows.append(Candle(index * FOUR_HOURS_MS, close - direction * 0.2, close + 1, close - 1, close, 100))
    return rows


class FakeTrendClient:
    def __init__(self, candles):
        self.candles = candles
        self.calls = 0
        self.fail = False

    def klines(self, symbol, interval, limit):
        self.calls += 1
        if self.fail:
            raise TimeoutError("4h unavailable")
        return list(self.candles)


class TrendContextTests(unittest.TestCase):
    def test_signed_trend_score_is_mirrored_for_up_and_down(self):
        up = analyze_completed_trend("UPUSDT", trend_candles(1, 48))
        down = analyze_completed_trend("DOWNUSDT", trend_candles(-1, 48))

        self.assertEqual((up.direction, up.strength, up.signed_score), ("UP", 100, 100))
        self.assertEqual((down.direction, down.strength, down.signed_score), ("DOWN", 100, -100))

    def test_loader_excludes_unfinished_candle_and_requires_48_completed(self):
        now_ms = 48 * FOUR_HOURS_MS
        client = FakeTrendClient(trend_candles(1, 49))
        loader = TrendContextLoader(BotConfig.default(), client, now_ms_fn=lambda: now_ms)

        loaded = loader.load(["DOGEUSDT"])

        self.assertEqual(loaded["DOGEUSDT"].completed_candles, 48)
        insufficient = TrendContextLoader(
            BotConfig.default(), FakeTrendClient(trend_candles(1, 47)), now_ms_fn=lambda: now_ms,
        )
        self.assertEqual(insufficient.load(["DOGEUSDT"]), {})

    def test_loader_reuses_fresh_cache_refreshes_and_bounds_stale_fallback(self):
        cfg = replace(BotConfig.default(), medium_term_cache_seconds=900, medium_term_max_stale_seconds=18000)
        clock = {"now": 48 * FOUR_HOURS_MS}
        client = FakeTrendClient(trend_candles(1, 48))
        loader = TrendContextLoader(cfg, client, now_ms_fn=lambda: clock["now"])

        first = loader.load(["DOGEUSDT"])["DOGEUSDT"]
        second = loader.load(["DOGEUSDT"])["DOGEUSDT"]
        self.assertEqual(client.calls, 1)
        self.assertFalse(first.stale)
        self.assertEqual(second.source, "cache")

        clock["now"] += 901_000
        client.fail = True
        stale = loader.load(["DOGEUSDT"])["DOGEUSDT"]
        self.assertTrue(stale.stale)
        self.assertEqual(stale.source, "stale_cache")

        clock["now"] += 18_001_000
        self.assertEqual(loader.load(["DOGEUSDT"]), {})


if __name__ == "__main__":
    unittest.main()
