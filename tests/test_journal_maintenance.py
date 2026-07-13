from __future__ import annotations

import gzip
import os
import tempfile
import unittest
from pathlib import Path

from scripts.journal_maintenance import compress_segment, maintain_tree, maintenance_lock, rotate_journal


class JournalMaintenanceTests(unittest.TestCase):
    def test_rotate_journal_atomically_replaces_oversized_active_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            journal = Path(temp_dir) / "paper" / "events.jsonl"
            journal.parent.mkdir(parents=True)
            journal.write_text("first\nsecond\n", encoding="utf-8")

            rotated = rotate_journal(journal, max_bytes=5, now=1_700_000_000, dry_run=False)

            self.assertEqual(journal.parent / "events.jsonl.20231114T221320Z", rotated)
            self.assertEqual("first\nsecond\n", rotated.read_text(encoding="utf-8"))
            self.assertTrue(journal.exists())
            self.assertEqual(0, journal.stat().st_size)

    def test_rotate_journal_leaves_file_at_threshold_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            journal = Path(temp_dir) / "events.jsonl"
            journal.write_bytes(b"12345")

            rotated = rotate_journal(journal, max_bytes=5, now=1_700_000_000, dry_run=False)

            self.assertIsNone(rotated)
            self.assertEqual(b"12345", journal.read_bytes())

    def test_compress_segment_uses_atomic_temp_file_and_removes_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            segment = Path(temp_dir) / "events.jsonl.20231114T221320Z"
            segment.write_text("historical event\n", encoding="utf-8")
            os.utime(segment, (1_699_999_000, 1_699_999_000))

            compressed = compress_segment(segment, min_age_seconds=600, now=1_700_000_000, dry_run=False)

            self.assertEqual(Path(f"{segment}.gz"), compressed)
            self.assertFalse(segment.exists())
            self.assertFalse(Path(f"{segment}.gz.tmp").exists())
            with gzip.open(compressed, "rt", encoding="utf-8") as handle:
                self.assertEqual("historical event\n", handle.read())

    def test_dry_run_reports_actions_without_modifying_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            journal = root / "paper" / "events.jsonl"
            journal.parent.mkdir(parents=True)
            journal.write_bytes(b"123456")

            actions = maintain_tree(root, max_bytes=5, min_age_seconds=600, now=1_700_000_000, dry_run=True)

            self.assertEqual(["rotate"], [action["action"] for action in actions])
            self.assertEqual(b"123456", journal.read_bytes())
            self.assertFalse((journal.parent / "events.jsonl.20231114T221320Z").exists())

    def test_maintain_tree_compresses_rotated_segments_and_optional_archive(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segment = root / "experiments" / "trend" / "events.jsonl.20231114T220000Z"
            archive = root / "archive" / "legacy.jsonl"
            segment.parent.mkdir(parents=True)
            archive.parent.mkdir(parents=True)
            segment.write_text("segment\n", encoding="utf-8")
            archive.write_text("archive\n", encoding="utf-8")
            old = 1_699_999_000
            os.utime(segment, (old, old))
            os.utime(archive, (old, old))

            actions = maintain_tree(
                root,
                max_bytes=128 * 1024 * 1024,
                min_age_seconds=600,
                now=1_700_000_000,
                dry_run=False,
                compress_archive=True,
            )

            self.assertEqual(["compress", "compress_archive"], sorted(action["action"] for action in actions))
            self.assertTrue(Path(f"{segment}.gz").exists())
            self.assertTrue(Path(f"{archive}.gz").exists())

    def test_maintain_tree_ignores_non_event_jsonl_stores(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            metrics = root / "free" / "metrics-history.jsonl"
            metrics.parent.mkdir(parents=True)
            metrics.write_bytes(b"123456")

            actions = maintain_tree(root, max_bytes=5, min_age_seconds=600, now=1_700_000_000)

            self.assertEqual([], actions)
            self.assertEqual(b"123456", metrics.read_bytes())

    def test_maintenance_lock_rejects_a_concurrent_holder(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with maintenance_lock(root):
                with self.assertRaises(RuntimeError):
                    with maintenance_lock(root):
                        pass


if __name__ == "__main__":
    unittest.main()
