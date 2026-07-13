from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


ROTATED_SEGMENT_RE = re.compile(r"\.jsonl\.\d{8}T\d{6}Z$")


@contextmanager
def maintenance_lock(root: str | Path):
    root_path = Path(root)
    root_path.mkdir(parents=True, exist_ok=True)
    lock_path = root_path / ".journal-maintenance.lock"
    with lock_path.open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(f"journal maintenance is already running for {root_path}") from exc
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _timestamped_path(journal: Path, now: float) -> Path:
    timestamp = datetime.fromtimestamp(now, timezone.utc)
    for offset in range(86_400):
        candidate = journal.with_name(f"{journal.name}.{(timestamp + timedelta(seconds=offset)).strftime('%Y%m%dT%H%M%SZ')}")
        if not candidate.exists() and not Path(f"{candidate}.gz").exists():
            return candidate
    raise FileExistsError(f"no available rotation timestamp for {journal}")


def rotate_journal(path: str | Path, max_bytes: int, now: float | None = None, dry_run: bool = False) -> Path | None:
    journal = Path(path)
    if not journal.is_file() or journal.stat().st_size <= max(0, int(max_bytes)):
        return None
    current_time = time.time() if now is None else float(now)
    rotated = _timestamped_path(journal, current_time)
    if dry_run:
        return rotated

    reservation = os.open(rotated, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.close(reservation)
    try:
        os.replace(journal, rotated)
    except BaseException:
        rotated.unlink(missing_ok=True)
        raise
    os.utime(rotated, (current_time, current_time))
    journal.touch(exist_ok=False)
    return rotated


def compress_segment(
    path: str | Path,
    min_age_seconds: float,
    now: float | None = None,
    dry_run: bool = False,
) -> Path | None:
    source = Path(path)
    if not source.is_file():
        return None
    current_time = time.time() if now is None else float(now)
    if current_time - source.stat().st_mtime < max(0.0, float(min_age_seconds)):
        return None

    destination = Path(f"{source}.gz")
    if destination.exists():
        raise FileExistsError(f"compressed destination already exists: {destination}")
    if dry_run:
        return destination

    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=source.parent)
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with source.open("rb") as input_handle, gzip.open(temporary, "wb") as output_handle:
            shutil.copyfileobj(input_handle, output_handle, length=1024 * 1024)
        os.replace(temporary, destination)
        source.unlink()
    finally:
        if temporary.exists():
            temporary.unlink()
    return destination


def _is_under(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def maintain_tree(
    root: str | Path,
    max_bytes: int,
    min_age_seconds: float,
    now: float | None = None,
    dry_run: bool = False,
    compress_archive: bool = False,
) -> list[dict[str, Any]]:
    with maintenance_lock(root):
        return _maintain_tree_unlocked(
            root,
            max_bytes=max_bytes,
            min_age_seconds=min_age_seconds,
            now=now,
            dry_run=dry_run,
            compress_archive=compress_archive,
        )


def _maintain_tree_unlocked(
    root: str | Path,
    max_bytes: int,
    min_age_seconds: float,
    now: float | None = None,
    dry_run: bool = False,
    compress_archive: bool = False,
) -> list[dict[str, Any]]:
    root_path = Path(root)
    current_time = time.time() if now is None else float(now)
    archive_root = root_path / "archive"
    actions: list[dict[str, Any]] = []

    active_journals = sorted(
        path for path in root_path.rglob("events.jsonl") if path.is_file() and not _is_under(path, archive_root)
    )
    for journal in active_journals:
        size = journal.stat().st_size
        rotated = rotate_journal(journal, max_bytes=max_bytes, now=current_time, dry_run=dry_run)
        if rotated is not None:
            actions.append({"action": "rotate", "source": str(journal), "target": str(rotated), "bytes": size})

    rotated_segments = sorted(
        path
        for path in root_path.rglob("*")
        if path.is_file() and ROTATED_SEGMENT_RE.search(path.name) and not _is_under(path, archive_root)
    )
    for segment in rotated_segments:
        size = segment.stat().st_size
        compressed = compress_segment(segment, min_age_seconds=min_age_seconds, now=current_time, dry_run=dry_run)
        if compressed is not None:
            actions.append({"action": "compress", "source": str(segment), "target": str(compressed), "bytes": size})

    if compress_archive and archive_root.exists():
        for archived in sorted(path for path in archive_root.rglob("*.jsonl") if path.is_file()):
            size = archived.stat().st_size
            compressed = compress_segment(archived, min_age_seconds=0, now=current_time, dry_run=dry_run)
            if compressed is not None:
                actions.append(
                    {"action": "compress_archive", "source": str(archived), "target": str(compressed), "bytes": size}
                )

    return actions


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rotate and compress JSONL trading journals.")
    parser.add_argument("--root", type=Path, required=True, help="Journal data root to maintain.")
    parser.add_argument("--max-bytes", type=int, default=128 * 1024 * 1024)
    parser.add_argument("--min-compress-age-seconds", type=float, default=600.0)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--compress-archive", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    actions = maintain_tree(
        args.root,
        max_bytes=args.max_bytes,
        min_age_seconds=args.min_compress_age_seconds,
        dry_run=args.dry_run,
        compress_archive=args.compress_archive,
    )
    for action in actions:
        print(json.dumps(action, ensure_ascii=False, sort_keys=True))
    print(json.dumps({"actions": len(actions), "dry_run": args.dry_run}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
