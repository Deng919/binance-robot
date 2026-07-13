import unittest
from dataclasses import replace

from bot.config import BotConfig
from bot.models import Candle, MarketSnapshot, SymbolFilter
from bot.replay_capture import build_replay_payload


class ReplayCaptureTests(unittest.TestCase):
    def test_hard_trend_profile_captures_4h_history(self):
        cfg = replace(BotConfig.default(), direct_breakout_trend_filter_mode="hard")

        payload = build_replay_payload(
            cfg,
            ReplayCaptureFakeClient(),
            symbols=["DOGEUSDT"],
            interval="5m",
            limit=3,
            include_metrics=False,
        )

        self.assertIn("DOGEUSDT", payload["trend_candles"])

    def test_build_replay_payload_includes_time_aligned_metrics_history(self):
        cfg = replace(BotConfig.default(), candidate_limit=2, symbols_exclude=[])
        client = ReplayCaptureFakeClient()

        payload = build_replay_payload(
            cfg,
            client,
            symbols=["DOGEUSDT"],
            interval="5m",
            limit=3,
            include_metrics=True,
        )

        self.assertEqual(payload["interval"], "5m")
        self.assertEqual(payload["symbols"], ["DOGEUSDT"])
        self.assertEqual(payload["candles"]["DOGEUSDT"][0][0], 1000)
        self.assertEqual(payload["metrics_history"]["DOGEUSDT"][1]["timestamp"], 1300)
        self.assertEqual(payload["metrics_history"]["DOGEUSDT"][1]["taker_buy_sell_ratio"], 1.7)
        self.assertEqual(payload["ticker_history"]["DOGEUSDT"][1]["timestamp"], 1300)
        self.assertEqual(payload["ticker_history"]["DOGEUSDT"][1]["last_price"], 1.1)
        self.assertAlmostEqual(payload["ticker_history"]["DOGEUSDT"][1]["quote_volume_24h"], 254.0)


class ReplayCaptureFakeClient:
    def exchange_filters(self):
        return {"DOGEUSDT": SymbolFilter("DOGEUSDT", 1, 1, 5)}

    def tickers_24h(self):
        return [MarketSnapshot("DOGEUSDT", 0.2, 50_000_000, 0.12)]

    def klines(self, symbol, interval, limit):
        self.requested_kline = (symbol, interval, limit)
        return [
            Candle(1000, 1.0, 1.1, 0.9, 1.0, 100),
            Candle(1300, 1.0, 1.2, 0.9, 1.1, 140),
            Candle(1600, 1.1, 1.3, 1.0, 1.2, 180),
        ]

    def historical_candidate_metrics(self, symbol, period, limit, start_time=None, end_time=None):
        return [
            {"timestamp": 1000, "oi_change": 0.0, "taker_buy_sell_ratio": 1.1},
            {"timestamp": 1300, "oi_change": 0.1, "taker_buy_sell_ratio": 1.7},
            {"timestamp": 1600, "oi_change": 0.05, "taker_buy_sell_ratio": 1.4},
        ]


if __name__ == "__main__":
    unittest.main()
