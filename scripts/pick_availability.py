#!/usr/bin/env python3
"""Keep the fresher availability cache after restoring both CI caches.

The scheduled refresh saves ``data/availability.json`` inside the refresh
state cache, while the hourly job saves it in the dedicated availability
cache. A deploy restores both; this helper chooses the copy with the newest
session observation (falling back to ``generated_at``) and writes it to the
cache path used by the exporter. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read_valid(path: Path | None) -> tuple[bytes, dict] | None:
    if path is None:
        return None
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("sessions"), dict):
        return None
    return raw, data


def freshness(data: dict) -> tuple[str, str, int]:
    """Rank a valid availability cache by its newest observation."""
    sessions = data.get("sessions") or {}
    fetched = [
        entry["fetched_at"]
        for entry in sessions.values()
        if isinstance(entry, dict) and isinstance(entry.get("fetched_at"), str)
    ]
    generated = data.get("generated_at") if isinstance(data.get("generated_at"), str) else ""
    if fetched:
        return max(fetched), generated, len(sessions)
    if generated:
        return "", generated, len(sessions)
    return "", "", len(sessions)


def pick(state_path: Path | None, cache_path: Path | None, out_path: Path | None = None) -> str:
    """Write the fresher valid cache to ``out_path``; return its source label."""
    state = _read_valid(state_path)
    cache = _read_valid(cache_path)
    if state is None and cache is None:
        print("availability: no valid cache to select")
        return "none"
    if state is not None and (cache is None or freshness(state[1]) >= freshness(cache[1])):
        winner, source = state, "state cache"
    else:
        winner, source = cache, "availability cache"
    target = out_path if out_path is not None else cache_path
    if target is not None:
        raw, data = winner
        if not target.exists() or target.read_bytes() != raw:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        print(
            f"availability: selected {source} "
            f"(freshness {freshness(data)[0] or 'none'}, {len(data.get('sessions', {}))} sessions)"
        )
    return source


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--state",
        default=str(ROOT / "data" / "availability-state.json"),
        help="copy saved before restoring the dedicated availability cache",
    )
    parser.add_argument(
        "--cache",
        default=str(ROOT / "data" / "availability.json"),
        help="availability cache restored from cinemelb-avail-v1 (also the default output)",
    )
    parser.add_argument("--out", help="optional output path; defaults to --cache")
    args = parser.parse_args(argv)
    pick(Path(args.state), Path(args.cache), Path(args.out) if args.out else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
