import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bot.env_loader import (
    load_binance_credentials,
    load_env_file,
    load_usdt_cny_rate,
    load_usdt_cny_rate_cache_seconds,
    load_usdt_cny_rate_source_url,
    load_usdt_cny_rate_timeout_seconds,
)


class EnvLoaderTests(unittest.TestCase):
    def test_load_env_file_reads_key_value_pairs_without_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "\n".join(
                    [
                        "# local secrets",
                        "BINANCE_API_KEY=abc123",
                        "BINANCE_API_SECRET=secret456",
                        "BINANCE_READ_ONLY=true",
                    ]
                ),
                encoding="utf-8",
            )

            values = load_env_file(path)

        self.assertEqual(values["BINANCE_API_KEY"], "abc123")
        self.assertEqual(values["BINANCE_API_SECRET"], "secret456")
        self.assertEqual(values["BINANCE_READ_ONLY"], "true")

    def test_load_binance_credentials_uses_environment_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "\n".join(
                    [
                        "BINANCE_API_KEY=file-key",
                        "BINANCE_API_SECRET=file-secret",
                        "BINANCE_BASE_URL=https://file.example",
                        "BINANCE_SPOT_BASE_URL=https://spot.example",
                        "BINANCE_REQUEST_TIMEOUT=9",
                    ]
                ),
                encoding="utf-8",
            )

            with patch.dict(
                os.environ,
                {
                    "BINANCE_API_KEY": "env-key",
                    "BINANCE_API_SECRET": "env-secret",
                },
                clear=False,
            ):
                creds = load_binance_credentials(path)

        self.assertEqual(creds.api_key, "env-key")
        self.assertEqual(creds.api_secret, "env-secret")
        self.assertEqual(creds.base_url, "https://file.example")
        self.assertEqual(creds.spot_base_url, "https://spot.example")
        self.assertEqual(creds.request_timeout_seconds, 9)

    def test_load_binance_credentials_requires_key_and_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("BINANCE_API_KEY=\nBINANCE_API_SECRET=\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "BINANCE_API_KEY and BINANCE_API_SECRET"):
                load_binance_credentials(path)

    def test_load_usdt_cny_rate_uses_env_file_and_environment_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("USDT_CNY_RATE=7.20\n", encoding="utf-8")

            self.assertEqual(load_usdt_cny_rate(path), "7.20")
            with patch.dict(os.environ, {"USDT_CNY_RATE": "7.35"}, clear=False):
                self.assertEqual(load_usdt_cny_rate(path), "7.35")

    def test_load_usdt_cny_rate_realtime_settings_use_env_file_and_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "\n".join(
                    [
                        "USDT_CNY_RATE_URL=https://example.test/latest/USD",
                        "USDT_CNY_RATE_CACHE_SECONDS=120",
                        "USDT_CNY_RATE_TIMEOUT_SECONDS=4",
                    ]
                ),
                encoding="utf-8",
            )

            self.assertEqual(load_usdt_cny_rate_source_url(path), "https://example.test/latest/USD")
            self.assertEqual(load_usdt_cny_rate_cache_seconds(path), 120)
            self.assertEqual(load_usdt_cny_rate_timeout_seconds(path), 4)
            with patch.dict(
                os.environ,
                {
                    "USDT_CNY_RATE_URL": "https://override.test/latest/USD",
                    "USDT_CNY_RATE_CACHE_SECONDS": "180",
                    "USDT_CNY_RATE_TIMEOUT_SECONDS": "6",
                },
                clear=False,
            ):
                self.assertEqual(load_usdt_cny_rate_source_url(path), "https://override.test/latest/USD")
                self.assertEqual(load_usdt_cny_rate_cache_seconds(path), 180)
                self.assertEqual(load_usdt_cny_rate_timeout_seconds(path), 6)


if __name__ == "__main__":
    unittest.main()
