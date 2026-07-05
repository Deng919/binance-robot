from __future__ import annotations

import json
import sys
from urllib.request import urlopen


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    url = args[0] if args else "http://127.0.0.1:8766/api/state"
    try:
        with urlopen(url, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        print(f"unhealthy: {exc}")
        return 1

    state = "running" if payload.get("running") else "idle"
    live = payload.get("live_account", {})
    live_state = "ok" if live.get("ok") else "unavailable"
    print(f"healthy: ui={state}, live_account={live_state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
