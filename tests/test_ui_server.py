import gzip
import json
import http.server
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import bot.ui_server as ui_server
from bot.binance_signed import BinanceCredentials
from bot.journal import JsonlJournal
from bot.models import ClosedTrade
from bot.account_state import build_account_snapshot, save_account_snapshot
from bot.models import Position
from bot.operator_commands import operator_commands_path
from bot.ui_server import (
    DASHBOARD_HTML,
    PaperLoopController,
    _position_from_snapshot,
    build_journal_snapshot,
    close_persisted_position,
)


class FakeProcess:
    def __init__(self, pid=1234):
        self.pid = pid
        self.terminated = False

    def poll(self):
        return None if not self.terminated else 0

    def terminate(self):
        self.terminated = True


class UiServerTests(unittest.TestCase):
    def test_default_account_uses_shared_operator_command_path(self):
        self.assertEqual(
            operator_commands_path(Path("data/paper/account-state.json")),
            Path("data/paper/operator-commands.jsonl"),
        )

    def test_position_from_snapshot_restores_entry_reference_basis_cost(self):
        position = _position_from_snapshot(
            {
                "symbol": "BUSUSDT",
                "direction": "LONG",
                "quantity": 24.0,
                "entry_price": 0.2589,
                "stop_price": 0.25,
                "opened_at": 1,
                "entry_reference_basis_cost": 0.0648,
            }
        )

        self.assertAlmostEqual(position.entry_reference_basis_cost, 0.0648)

    def test_local_http_server_does_not_reverse_dns_on_bind(self):
        server_cls = getattr(ui_server, "LocalThreadingHTTPServer", None)
        self.assertIsNotNone(server_cls)

        calls = []
        original_getfqdn = http.server.socket.getfqdn

        def fail_getfqdn(host):
            calls.append(host)
            raise AssertionError("reverse DNS lookup should not run while binding local UI")

        http.server.socket.getfqdn = fail_getfqdn
        try:
            server = server_cls(("127.0.0.1", 0), ui_server.DashboardHandler)
            try:
                self.assertEqual(server.server_name, "127.0.0.1")
                self.assertEqual(calls, [])
            finally:
                server.server_close()
        finally:
            http.server.socket.getfqdn = original_getfqdn

    def test_journal_snapshot_counts_events_and_reports_closed_trades(self):
        trade = ClosedTrade("BICOUSDT", "LONG", 0.04, 0.05, 100, 1.0, 0.01, 0.99, "MANUAL", "A", "DIRECT_BREAKOUT")
        rows = [
            {"type": "candidate", "data": {"symbol": "BICOUSDT"}},
            {"type": "market_state", "data": {"market_regime": "RANGE", "candidate_count": 12, "signal_count": 8, "opened_count": 0}},
            {"type": "signal", "data": {"symbol": "BICOUSDT", "score": {"total": 73, "grade": "A"}}},
            {"type": "signal_reject", "data": {"symbol": "BICOUSDT", "reason": "entry_mode_none", "market_regime": "RANGE"}},
            {"type": "risk_reject", "data": {"symbol": "BICOUSDT", "reason": "cost_too_high"}},
            {"type": "open_position", "data": {"symbol": "BICOUSDT", "quantity": 100}},
            {"type": "closed_trade", "data": trade.__dict__},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "events.jsonl"
            journal.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")

            snapshot = build_journal_snapshot(journal)

        self.assertEqual(snapshot["event_counts"]["candidate"], 1)
        self.assertEqual(snapshot["event_counts"]["closed_trade"], 1)
        self.assertEqual(snapshot["report"]["trade_count"], 1)
        self.assertEqual(snapshot["report"]["total_net_pnl"], 0.99)
        self.assertEqual(snapshot["diagnostics"]["signal_reject_reasons"]["entry_mode_none"], 1)
        self.assertEqual(snapshot["diagnostics"]["risk_reject_reasons"]["cost_too_high"], 1)
        self.assertEqual(snapshot["diagnostics"]["entry_modes"]["UNKNOWN"], 1)
        self.assertEqual(snapshot["market_state"]["market_regime"], "RANGE")

    def test_journal_snapshot_keeps_remaining_position_after_partial_close(self):
        rows = [
            {"type": "open_position", "data": {"symbol": "DOGEUSDT", "quantity": 10.0}},
            {"type": "closed_trade", "data": {
                "symbol": "DOGEUSDT", "direction": "LONG", "entry_price": 1.0, "exit_price": 1.1,
                "quantity": 4.0, "gross_pnl": 0.4, "fees": 0.0, "net_pnl": 0.4,
                "exit_reason": "TAKE_PROFIT", "grade": "A", "entry_mode": "DIRECT_BREAKOUT",
                "position_closed": False,
            }},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "events.jsonl"
            journal.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")

            snapshot = build_journal_snapshot(journal)

        self.assertEqual(snapshot["open_positions"][0]["quantity"], 6.0)

    def test_journal_snapshot_honors_zero_recent_limit(self):
        rows = [
            {"type": "candidate", "data": {"symbol": "ONEUSDT"}},
            {"type": "candidate", "data": {"symbol": "TWOUSDT"}},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "events.jsonl"
            journal.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")

            snapshot = build_journal_snapshot(journal, recent_limit=0)

        self.assertEqual(snapshot["event_counts"]["candidate"], 2)
        self.assertEqual(snapshot["recent_events"], [])

    def test_journal_snapshot_combines_gzip_segment_and_current_journal(self):
        trade = ClosedTrade("BICOUSDT", "LONG", 0.04, 0.05, 100, 1.0, 0.01, 0.99, "MANUAL", "A", "DIRECT_BREAKOUT")
        historical = [
            {"type": "market_state", "data": {"market_regime": "RANGE"}},
            {"type": "closed_trade", "data": trade.__dict__},
        ]
        current = {"type": "signal", "data": {"symbol": "BICOUSDT", "entry_mode": "DIRECT_BREAKOUT", "score": {"total": 73, "grade": "A"}}}
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "events.jsonl"
            with gzip.open(journal.with_name("events.jsonl.20260713T010000Z.gz"), "wt", encoding="utf-8") as handle:
                handle.write("\n".join(json.dumps(row) for row in historical) + "\n")
            journal.write_text(json.dumps(current) + "\n", encoding="utf-8")

            snapshot = build_journal_snapshot(journal)

        self.assertEqual(snapshot["event_counts"], {"market_state": 1, "closed_trade": 1, "signal": 1})
        self.assertEqual(snapshot["report"]["trade_count"], 1)
        self.assertEqual(snapshot["market_state"]["market_regime"], "RANGE")
        self.assertEqual(snapshot["diagnostics"]["entry_modes"]["DIRECT_BREAKOUT"], 1)

    def test_journal_snapshot_caches_immutable_gzip_segments(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "events.jsonl"
            segment = journal.with_name("events.jsonl.20260713T010000Z.gz")
            with gzip.open(segment, "wt", encoding="utf-8") as handle:
                handle.write(json.dumps({"type": "candidate", "data": {"symbol": "OLD"}}) + "\n")
            journal.write_text(json.dumps({"type": "candidate", "data": {"symbol": "NOW"}}) + "\n", encoding="utf-8")

            offsets = []
            original_consume = JsonlJournal.consume_plain_path

            def recording_consume(path, consumer, offset=0):
                offsets.append(offset)
                return original_consume(path, consumer, offset)

            with (
                patch("bot.journal.gzip.open", wraps=gzip.open) as gzip_open,
                patch.object(JsonlJournal, "consume_plain_path", side_effect=recording_consume),
            ):
                first = build_journal_snapshot(journal)
                with journal.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps({"type": "signal", "data": {"symbol": "NEW"}}) + "\n")
                second = build_journal_snapshot(journal)

        self.assertEqual(1, gzip_open.call_count)
        self.assertEqual(0, offsets[0])
        self.assertGreater(offsets[1], 0)
        self.assertEqual(2, first["event_counts"]["candidate"])
        self.assertEqual({"candidate": 2, "signal": 1}, second["event_counts"])

    def test_journal_snapshot_tracks_replaced_and_appended_plain_segment(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "events.jsonl"
            segment = journal.with_name("events.jsonl.20260713T010000Z")
            segment.touch()
            self.assertEqual({}, build_journal_snapshot(journal)["event_counts"])

            replacement = segment.with_name("replacement")
            replacement.write_text(json.dumps({"type": "candidate", "data": {"symbol": "OLD"}}) + "\n", encoding="utf-8")
            replacement.replace(segment)
            replaced = build_journal_snapshot(journal)
            with segment.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"type": "signal", "data": {"symbol": "LATE"}}) + "\n")
            appended = build_journal_snapshot(journal)

        self.assertEqual({"candidate": 1}, replaced["event_counts"])
        self.assertEqual({"candidate": 1, "signal": 1}, appended["event_counts"])

    def test_controller_starts_aggressive_profile_command(self):
        launched = {}

        def fake_popen(command, cwd, stdout, stderr, text):
            launched["command"] = command
            launched["cwd"] = cwd
            return FakeProcess()

        with tempfile.TemporaryDirectory() as tmp:
            controller = PaperLoopController(Path(tmp), python_executable="python", popen_factory=fake_popen)
            state = controller.start(profile="20usdt_aggressive", iterations=7, direction="LONG")

        command = launched["command"]
        self.assertEqual(state["running"], True)
        self.assertIn("config.paper-20usdt-aggressive.yaml", command)
        self.assertIn("--account-state", command)
        self.assertIn("--iterations", command)
        self.assertIn("7", command)

    def test_controller_state_includes_cached_live_account_summary(self):
        calls = {"count": 0}

        def fake_live_account_loader():
            calls["count"] += 1
            return {
                "enabled": True,
                "ok": True,
                "account": {
                    "total_wallet_balance": "25.0",
                    "available_balance": "20.0",
                    "total_unrealized_profit": "0.5",
                    "assets": [{"asset": "USDT", "wallet_balance": "25.0"}],
                    "positions": [{"symbol": "DOGEUSDT", "position_amt": "10"}],
                },
                "error": "",
            }

        with tempfile.TemporaryDirectory() as tmp:
            controller = PaperLoopController(Path(tmp), live_account_loader=fake_live_account_loader, live_account_ttl_seconds=60)
            first = controller.state()
            second = controller.state()

        self.assertEqual(first["live_account"]["account"]["total_wallet_balance"], "25.0")
        self.assertEqual(second["live_account"]["account"]["available_balance"], "20.0")
        self.assertEqual(calls["count"], 1)

    def test_controller_state_reports_live_account_error_without_breaking_ui_state(self):
        def failing_live_account_loader():
            raise ValueError("missing read-only credentials")

        with tempfile.TemporaryDirectory() as tmp:
            controller = PaperLoopController(
                Path(tmp),
                live_account_loader=failing_live_account_loader,
                live_account_ttl_seconds=60,
                live_account_background_refresh=False,
            )
            state = controller.state()

        self.assertFalse(state["live_account"]["ok"])
        self.assertIn("missing read-only credentials", state["live_account"]["error"])
        self.assertIn("snapshot", state)

    def test_controller_state_does_not_block_on_initial_live_account_refresh(self):
        release = threading.Event()

        def slow_live_account_loader():
            release.wait(timeout=5)
            return {"enabled": True, "ok": True, "account": {"estimated_total_usdt": "20"}, "error": ""}

        with tempfile.TemporaryDirectory() as tmp:
            controller = PaperLoopController(
                Path(tmp),
                live_account_loader=slow_live_account_loader,
                live_account_background_refresh=True,
                live_account_initial_wait_seconds=0.01,
            )
            started = time.monotonic()
            state = controller.state()
            elapsed = time.monotonic() - started
            release.set()

        self.assertLess(elapsed, 0.5)
        self.assertFalse(state["live_account"]["ok"])
        self.assertIn("加载", state["live_account"]["error"])
        self.assertIn("experiments", state)

    def test_controller_state_includes_experiment_comparison(self):
        trade = ClosedTrade("DOGEUSDT", "LONG", 1.0, 1.3, 1.0, 0.3, 0.0, 0.3, "MANUAL", "A", "DIRECT_BREAKOUT")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal = root / "data" / "paper" / "experiments" / "trend_breakout" / "events.jsonl"
            journal.parent.mkdir(parents=True, exist_ok=True)
            journal.write_text(json.dumps({"type": "closed_trade", "data": trade.__dict__}) + "\n", encoding="utf-8")
            controller = PaperLoopController(
                root,
                live_account_loader=lambda: {"ok": False, "account": {}, "error": ""},
                live_account_background_refresh=False,
            )

            state = controller.state()

        self.assertIn("experiments", state)
        self.assertEqual(state["experiments"]["best"]["name"], "trend_breakout")
        self.assertEqual(state["experiments"]["strategies"][0]["report"]["total_net_pnl"], 0.3)

    def test_controller_state_keeps_stale_live_account_after_refresh_error(self):
        calls = {"count": 0}

        def flaky_live_account_loader():
            calls["count"] += 1
            if calls["count"] == 1:
                return {
                    "enabled": True,
                    "ok": True,
                    "stale": False,
                    "account": {
                        "futures": {"total_wallet_balance": "25.0", "available_balance": "20.0", "total_unrealized_profit": "0.5", "positions": []},
                        "spot": {"total_usdt_balance": "5.0", "available_usdt_balance": "5.0", "assets": []},
                    },
                    "error": "",
                }
            raise TimeoutError("binance handshake timed out")

        with tempfile.TemporaryDirectory() as tmp:
            controller = PaperLoopController(
                Path(tmp),
                live_account_loader=flaky_live_account_loader,
                live_account_ttl_seconds=1,
                live_account_background_refresh=False,
            )
            first = controller.state()
            controller.live_account_cache_at = 0
            second = controller.state()

        self.assertTrue(first["live_account"]["ok"])
        self.assertTrue(second["live_account"]["ok"])
        self.assertTrue(second["live_account"]["stale"])
        self.assertEqual(second["live_account"]["account"]["futures"]["total_wallet_balance"], "25.0")
        self.assertIn("binance handshake timed out", second["live_account"]["error"])

    def test_live_account_snapshot_uses_realtime_exchange_rate_metadata(self):
        class FakeLiveClient:
            def __init__(self, credentials):
                self.credentials = credentials

            def account_information(self):
                return {
                    "totalWalletBalance": "10",
                    "totalUnrealizedProfit": "0",
                    "availableBalance": "10",
                    "assets": [],
                    "positions": [],
                }

            def spot_account_information(self):
                return {"balances": [{"asset": "USDT", "free": "5", "locked": "0"}]}

            def spot_ticker_prices(self):
                return {}

        quote = {
            "rate": "7.30",
            "source": "realtime",
            "source_label": "实时汇率",
            "source_name": "ExchangeRate-API",
            "updated_at": 111,
            "next_update_at": 222,
            "error": "",
            "cached": False,
        }
        credentials = BinanceCredentials(api_key="k", api_secret="s")
        with patch("bot.ui_server.load_binance_credentials", return_value=credentials), patch(
            "bot.ui_server.BinanceSignedClient", FakeLiveClient
        ), patch("bot.ui_server.resolve_usdt_cny_rate", return_value=quote):
            snapshot = ui_server.build_live_account_snapshot(".env")

        self.assertEqual(snapshot["account"]["estimated_total_usdt"], "15")
        self.assertEqual(snapshot["account"]["estimated_total_cny"], "109.5")
        self.assertEqual(snapshot["account"]["usdt_cny_rate"], "7.3")
        self.assertEqual(snapshot["account"]["usdt_cny_rate_source"], "realtime")
        self.assertEqual(snapshot["account"]["usdt_cny_rate_source_label"], "实时汇率")
        self.assertEqual(snapshot["account"]["usdt_cny_rate_source_name"], "ExchangeRate-API")
        self.assertEqual(snapshot["account"]["usdt_cny_rate_updated_at"], 111)

    def test_close_persisted_position_queues_command_without_writing_account_or_journal(self):
        position = Position(
            "BICOUSDT",
            "LONG",
            100.0,
            0.04,
            0.038,
            1,
            "A",
            "DIRECT_BREAKOUT",
            0.04,
            0.04,
            reference_entry_price=0.0399,
            entry_fee=0.002,
            entry_slippage_cost=0.001,
            entry_spread_cost=0.0005,
            funding_rate=0.0001,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            account_path = root / "account-state.json"
            journal_path = root / "events.jsonl"
            snapshot = build_account_snapshot(
                controller_config(),
                cash=19.998,
                positions={"BICOUSDT": position},
                mark_prices={"BICOUSDT": 0.05},
                realized_pnl=0.0,
            )
            save_account_snapshot(account_path, snapshot)
            original_account = account_path.read_text(encoding="utf-8")

            with patch("bot.operator_commands.time.time", return_value=1234.567):
                result = close_persisted_position(controller_config(), account_path, journal_path, "BICOUSDT", 0.05)

            commands = [
                json.loads(line)
                for line in operator_commands_path(account_path).read_text(encoding="utf-8").splitlines()
            ]
            account_after = account_path.read_text(encoding="utf-8")
            journal_exists = journal_path.exists()

        self.assertEqual(result["status"], "queued")
        self.assertEqual(result["command"]["symbol"], "BICOUSDT")
        self.assertEqual(commands[0]["requested_at"], 1_234_567)
        self.assertEqual(account_after, original_account)
        self.assertFalse(journal_exists)

    def test_dashboard_css_stacks_metrics_on_phone_width(self):
        self.assertIn("@media (max-width:640px)", DASHBOARD_HTML)
        self.assertIn(".core-grid,.workspace-grid,.metrics,.live-summary{grid-template-columns:1fr;}", DASHBOARD_HTML)
        self.assertIn("#statusText{display:none;}", DASHBOARD_HTML)

    def test_dashboard_html_contains_live_account_widgets(self):
        self.assertIn("实盘账户", DASHBOARD_HTML)
        self.assertIn('id="mAllAssetCount"', DASHBOARD_HTML)
        self.assertIn('id="mSpotAssetCount"', DASHBOARD_HTML)
        self.assertIn('id="mEarnAssetCount"', DASHBOARD_HTML)
        self.assertIn('id="mLiveWallet"', DASHBOARD_HTML)
        self.assertIn('id="livePositions"', DASHBOARD_HTML)
        self.assertIn('id="mSpotUsdt"', DASHBOARD_HTML)
        self.assertIn('id="spotAssets"', DASHBOARD_HTML)
        self.assertIn('id="earnAssets"', DASHBOARD_HTML)
        self.assertIn('const unavailable = "--";', DASHBOARD_HTML)

    def test_dashboard_labels_clarify_zero_account_balances(self):
        for label in ["总资产估算(USDT)", "人民币估算(CNY)", "可用现货 USDT", "合约钱包 USDT", "实盘合约持仓", "理财/赚币资产", "普通现货资产"]:
            self.assertIn(label, DASHBOARD_HTML)
        for script_name in ["spot.earn_assets", "spot.trade_assets", "mEarnAssetCount", "mEstimatedTotal", "mEstimatedCny", "estimated_total_usdt", "estimated_total_cny", "usdt_cny_rate", "mRateSource", "usdt_cny_rate_source_label"]:
            self.assertIn(script_name, DASHBOARD_HTML)

    def test_dashboard_html_contains_cost_metrics(self):
        for element_id in [
            'id="mNetPnl"',
            'id="mTotalCost"',
            'id="mFees"',
            'id="mSlippageCost"',
            'id="mSpreadCost"',
            'id="mFundingCost"',
        ]:
            self.assertIn(element_id, DASHBOARD_HTML)
        for report_field in [
            "report.total_net_pnl",
            "report.total_cost",
            "report.fees",
            "report.slippage_cost",
            "report.spread_cost",
            "report.funding_cost",
        ]:
            self.assertIn(report_field, DASHBOARD_HTML)

    def test_dashboard_html_contains_diagnostics_widgets(self):
        for element_id in [
            'id="mMarketRegime"',
            'id="mSignalRejectTop"',
            'id="mRiskRejectTop"',
            'id="rejectReasons"',
            'id="riskRejectReasons"',
            'id="strategyStatus"',
        ]:
            self.assertIn(element_id, DASHBOARD_HTML)
        for script_name in ["snapshot.diagnostics", "snapshot.market_state"]:
            self.assertIn(script_name, DASHBOARD_HTML)

    def test_dashboard_html_contains_strategy_comparison_widgets(self):
        for element_id in [
            'id="strategyComparison"',
            'id="experimentBest"',
            'id="experimentRows"',
        ]:
            self.assertIn(element_id, DASHBOARD_HTML)
        for script_name in ["renderExperiments", "state.experiments"]:
            self.assertIn(script_name, DASHBOARD_HTML)

    def test_dashboard_html_has_simple_overview_flow(self):
        for element_id in [
            'id="appSummary"',
            'id="coreOverview"',
            'id="summaryHealth"',
            'id="summaryReason"',
            'id="quickStart"',
            'id="paperOverview"',
            'id="accountOverview"',
            'id="advancedDetails"',
        ]:
            self.assertIn(element_id, DASHBOARD_HTML)
        for script_name in ["explainState", "friendlyReason", "主要原因", "mPrimaryCny", "mNetPnlHero", "mPositionHero"]:
            self.assertIn(script_name, DASHBOARD_HTML)

    def test_dashboard_prioritizes_core_workbench_over_raw_tables(self):
        for label in ["账号总额", "折合 USDT", "模拟净收益", "当前持仓", "运行状态", "真实账户", "模拟盘"]:
            self.assertIn(label, DASHBOARD_HTML)
        for element_id in [
            'id="mPrimaryCny"',
            'id="mPrimaryUsdt"',
            'id="mNetPnlHero"',
            'id="mPositionHero"',
            'id="mRunState"',
            'id="accountDetails"',
            'id="advancedDetails"',
        ]:
            self.assertIn(element_id, DASHBOARD_HTML)
        self.assertLess(DASHBOARD_HTML.index('id="coreOverview"'), DASHBOARD_HTML.index('id="quickStart"'))
        self.assertLess(DASHBOARD_HTML.index('id="quickStart"'), DASHBOARD_HTML.index('id="accountDetails"'))
        self.assertLess(DASHBOARD_HTML.index('id="accountDetails"'), DASHBOARD_HTML.index('id="advancedDetails"'))

    def test_dashboard_uses_chinese_visible_labels(self):
        for label in ["量化交易面板", "模拟资金", "实盘账户", "非零资产总数", "普通现货资产", "理财/赚币资产", "控制台", "启动", "停止", "近期事件", "无模拟持仓"]:
            self.assertIn(label, DASHBOARD_HTML)
        for stale_label in ["只读连接正常", "只读数据过期", "只读不可用"]:
            self.assertIn(stale_label, DASHBOARD_HTML)
        self.assertLess(DASHBOARD_HTML.index("普通现货资产"), DASHBOARD_HTML.index("合约资产"))


def controller_config():
    from bot.config import BotConfig

    return BotConfig.default()


if __name__ == "__main__":
    unittest.main()
