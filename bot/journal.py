from __future__ import annotations

import gzip
import json
import re
from pathlib import Path
from typing import Any, Callable, Iterator


class JsonlJournal:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write_event(self, event_type: str, data: dict[str, Any]) -> None:
        row = {"type": event_type, "data": data}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    def segment_paths(self) -> list[Path]:
        pattern = re.compile(rf"^{re.escape(self.path.name)}\.(\d{{8}}T\d{{6}}Z)(?:\.gz)?$")
        by_timestamp: dict[str, Path] = {}
        for path in self.path.parent.glob(f"{self.path.name}.*"):
            match = pattern.match(path.name)
            if not path.is_file() or match is None:
                continue
            timestamp = match.group(1)
            existing = by_timestamp.get(timestamp)
            if existing is None or path.suffix == ".gz":
                by_timestamp[timestamp] = path
        historical = [by_timestamp[timestamp] for timestamp in sorted(by_timestamp)]
        direct_gzip = Path(f"{self.path}.gz")
        if direct_gzip.exists():
            return historical + [direct_gzip]
        return historical + ([self.path] if self.path.exists() else [])

    def read_events(self) -> Iterator[dict[str, Any]]:
        for path in self.segment_paths():
            yield from self.read_path(path)

    @staticmethod
    def read_path(path: str | Path) -> Iterator[dict[str, Any]]:
        segment = Path(path)
        opener = gzip.open if segment.suffix == ".gz" else open
        with opener(segment, "rt", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    yield row

    @staticmethod
    def consume_plain_path(path: str | Path, consumer: Callable[[dict[str, Any]], None], offset: int = 0) -> int:
        segment = Path(path)
        with segment.open("rb") as handle:
            handle.seek(max(0, int(offset)))
            completed_offset = handle.tell()
            for raw_line in handle:
                has_newline = raw_line.endswith(b"\n")
                if not raw_line.strip():
                    completed_offset = handle.tell()
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    if has_newline:
                        completed_offset = handle.tell()
                    continue
                if isinstance(row, dict):
                    consumer(row)
                    completed_offset = handle.tell()
            return completed_offset
