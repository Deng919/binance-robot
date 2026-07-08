import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from bot.config import BotConfig
from bot.medium_term import analyze_medium_term_candidate, build_medium_term_entry_signal, rank_medium_term_candidates
from bot.models import Candidate, Candle, MarketSnapshot, SymbolFilter
from bot.runner import run_medium_term_replay_file


class MediumTermTests(unittest.TestCase):
    def test_rank_medium_term_candidates_prefers_clean_uptrend(self):
        cfg = BotConfig.default()
        filters = {
            "ALPHAUSDT": SymbolFilter("ALPHAUSDT", 1, 1, 5),
            "BETAUSDT": SymbolFilter("BETAUSDT", 1, 1, 5),
        }
        tickers = [
            MarketSnapshot("ALPHAUSDT", 190.0, 90_000_000, 0.12),
            MarketSnapshot("BETAUSDT", 55.0, 90_000_000, -0.08),
        ]
        candles_by_symbol = {
            "ALPHAUSDT": _candles_from_closes([100 + i for i in range(90)]),
            "BETAUSDT": _candles_from_closes([145 - i for i in range(90)]),
        }

        rows = rank_medium_term_candidates(cfg, filters, tickers, candles_by_symbol)

        self.assertEqual([row.symbol for row in rows], ["ALPHAUSDT", "BETAUSDT"])
        self.assertEqual(rows[0].action, "FAVORABLE")
        self.assertGreater(rows[0].total_score, rows[1].total_score)
        self.assertEqual(rows[1].action, "AVOID")

    def test_high_drawdown_uptrend_is_watch_not_favorable(self):
        cfg = BotConfig.default()
        filters = {"ALPHAUSDT": SymbolFilter("ALPHAUSDT", 1, 1, 5)}
        tickers = [MarketSnapshot("ALPHAUSDT", 142.0, 90_000_000, 0.04)]
        closes = [100 + i * 2 for i in range(70)] + [238, 220, 210, 190, 170, 155, 145, 142]
        candles_by_symbol = {"ALPHAUSDT": _candles_from_closes(closes)}

        rows = rank_medium_term_candidates(cfg, filters, tickers, candles_by_symbol)

        self.assertEqual(rows[0].action, "WATCH")
        self.assertLess(rows[0].risk_score, 55)
        self.assertGreater(rows[0].metrics["drawdown_from_high"], 0.35)

    def test_run_medium_term_replay_file_returns_json_rows(self):
        replay_data = _medium_replay_payload()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "medium-replay.json"
            path.write_text(json.dumps(replay_data), encoding="utf-8")

            rows = run_medium_term_replay_file(BotConfig.default(), path)

        self.assertEqual(rows[0]["symbol"], "ALPHAUSDT")
        self.assertEqual(rows[0]["action"], "FAVORABLE")
        self.assertIn("medium_change", rows[0]["metrics"])

    def test_medium_term_entry_signal_accepts_pullback_reclaim(self):
        cfg = replace(
            BotConfig.default(),
            enable_medium_term_entry=True,
            min_entry_score=60,
            b_grade_score=60,
            a_grade_score=75,
            atr_stop_multiplier=2.0,
        )
        snapshot = MarketSnapshot("ALPHAUSDT", 142.0, 90_000_000, 0.04)
        candles = _candles_from_closes(
            [100 + i * 0.6 for i in range(78)]
            + [145.0, 142.0, 138.0, 134.0, 130.0, 126.0, 142.0]
        )
        analysis = analyze_medium_term_candidate(snapshot, candles)
        candidate = Candidate("ALPHAUSDT", 142.0, 90_000_000, 0.01, 0.03, 1.2, 0.02)

        signal = build_medium_term_entry_signal(cfg, candidate, analysis, candles)

        self.assertEqual(signal.entry_mode, "MEDIUM_TERM_PULLBACK")
        self.assertEqual(signal.direction, "LONG")
        self.assertGreaterEqual(signal.score.total, cfg.min_entry_score)
        self.assertLess(signal.stop_price, signal.entry_price)
        self.assertEqual(signal.entry_price, candles[-1].close)
        self.assertIn("medium_term_trend", signal.score.factors)

    def test_medium_term_entry_signal_waits_when_no_pullback_reclaim(self):
        cfg = replace(BotConfig.default(), enable_medium_term_entry=True)
        snapshot = MarketSnapshot("ALPHAUSDT", 160.0, 90_000_000, 0.10)
        candles = _candles_from_closes([100 + i for i in range(90)])
        analysis = analyze_medium_term_candidate(snapshot, candles)
        candidate = Candidate("ALPHAUSDT", 160.0, 90_000_000, 0.01, 0.03, 1.2, 0.02)

        signal = build_medium_term_entry_signal(cfg, candidate, analysis, candles)

        self.assertEqual(signal.entry_mode, "NONE")


def _medium_replay_payload():
    return {
        "tickers": [
            {
                "symbol": "ALPHAUSDT",
                "last_price": 190.0,
                "quote_volume_24h": 90_000_000,
                "price_change_pct_24h": 0.12,
            },
            {
                "symbol": "BETAUSDT",
                "last_price": 55.0,
                "quote_volume_24h": 90_000_000,
                "price_change_pct_24h": -0.08,
            },
        ],
        "filters": {
            "ALPHAUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5},
            "BETAUSDT": {"min_qty": 1, "step_size": 1, "min_notional": 5},
        },
        "candles": {
            "ALPHAUSDT": [[c.open_time, c.open, c.high, c.low, c.close, c.volume] for c in _candles_from_closes([100 + i for i in range(90)])],
            "BETAUSDT": [[c.open_time, c.open, c.high, c.low, c.close, c.volume] for c in _candles_from_closes([145 - i for i in range(90)])],
        },
    }


def _candles_from_closes(closes):
    return [
        Candle(
            open_time=index,
            open=close,
            high=close * 1.01,
            low=close * 0.99,
            close=close,
            volume=1000 + index,
        )
        for index, close in enumerate(closes)
    ]


if __name__ == "__main__":
    unittest.main()
