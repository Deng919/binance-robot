import unittest

from bot.exchange_rate import resolve_usdt_cny_rate


class ExchangeRateTests(unittest.TestCase):
    def test_resolve_usdt_cny_rate_uses_realtime_rate_when_available(self):
        calls = []

        def fake_fetch(url, timeout_seconds):
            calls.append((url, timeout_seconds))
            return {
                "result": "success",
                "provider": "ExchangeRate-API",
                "time_last_update_unix": 111,
                "time_next_update_unix": 222,
                "rates": {"CNY": 7.2681},
            }

        quote = resolve_usdt_cny_rate(
            fallback_rate="7.20",
            source_url="https://open.er-api.com/v6/latest/USD",
            timeout_seconds=3,
            cache_seconds=0,
            fetch_json=fake_fetch,
            now=lambda: 999,
        )

        self.assertEqual(quote["rate"], "7.2681")
        self.assertEqual(quote["source"], "realtime")
        self.assertEqual(quote["source_label"], "实时汇率")
        self.assertEqual(quote["source_name"], "ExchangeRate-API")
        self.assertEqual(quote["updated_at"], 111)
        self.assertEqual(quote["next_update_at"], 222)
        self.assertEqual(quote["error"], "")
        self.assertEqual(calls, [("https://open.er-api.com/v6/latest/USD", 3)])

    def test_resolve_usdt_cny_rate_falls_back_to_env_rate_on_fetch_error(self):
        def fail_fetch(url, timeout_seconds):
            raise TimeoutError("timed out")

        quote = resolve_usdt_cny_rate(
            fallback_rate="7.35",
            source_url="https://open.er-api.com/v6/latest/USD",
            cache_seconds=0,
            fetch_json=fail_fetch,
            now=lambda: 1234,
        )

        self.assertEqual(quote["rate"], "7.35")
        self.assertEqual(quote["source"], "fallback")
        self.assertEqual(quote["source_label"], "备用汇率")
        self.assertEqual(quote["updated_at"], 1234)
        self.assertIn("timed out", quote["error"])

    def test_resolve_usdt_cny_rate_reuses_cached_realtime_quote(self):
        calls = {"count": 0}
        cache = {}

        def fake_fetch(url, timeout_seconds):
            calls["count"] += 1
            return {"result": "success", "rates": {"CNY": "7.25"}}

        first = resolve_usdt_cny_rate(
            fallback_rate="7.20",
            source_url="https://open.er-api.com/v6/latest/USD",
            cache_seconds=3600,
            fetch_json=fake_fetch,
            cache=cache,
            now=lambda: 100,
        )
        second = resolve_usdt_cny_rate(
            fallback_rate="7.20",
            source_url="https://open.er-api.com/v6/latest/USD",
            cache_seconds=3600,
            fetch_json=fake_fetch,
            cache=cache,
            now=lambda: 200,
        )

        self.assertEqual(first["rate"], "7.25")
        self.assertEqual(second["rate"], "7.25")
        self.assertEqual(second["cached"], True)
        self.assertEqual(calls["count"], 1)


if __name__ == "__main__":
    unittest.main()
