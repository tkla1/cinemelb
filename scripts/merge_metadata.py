#!/usr/bin/env python3
"""Merge committed ratings/poster seeds into restored CI metadata caches.

CI restore replaces ``data/ratings.json`` and ``data/posters.json`` with the
cached copies, which can contain fresh unresolved misses. This helper overlays
the validated committed seeds, preferring an entry with more resolved evidence
(or a newer timestamp on a tie), while keeping extra cache-only keys. Stdlib
only.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
_EPOCH = datetime.min.replace(tzinfo=timezone.utc)
_CONFIDENCE = {"high": 2, "medium": 1, "low": 0}


def _load(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        blob = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(blob, dict):
        return {}
    return {str(k): v for k, v in blob.items() if isinstance(v, dict)}


def _stamp(entry: dict[str, Any]) -> datetime:
    raw = entry.get("fetched_at")
    if not isinstance(raw, str) or not raw:
        return _EPOCH
    value = raw.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return _EPOCH
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def rating_rank(entry: dict[str, Any]) -> tuple[Any, ...]:
    scores = sum(entry.get(k) is not None for k in ("imdb", "rt", "mc"))
    has_id = bool(entry.get("imdb_id"))
    clean = not bool(entry.get("needs_review"))
    confidence = _CONFIDENCE.get(str(entry.get("confidence") or "").lower(), -1)
    return (scores > 0, has_id, clean, confidence, scores)


def poster_rank(entry: dict[str, Any]) -> tuple[Any, ...]:
    ok = entry.get("status") == "ok" and bool(entry.get("url"))
    confidence = _CONFIDENCE.get(str(entry.get("confidence") or "").lower(), -1)
    by_id = entry.get("match_method") == "ratings-id"
    version = entry.get("resolver_version")
    version = version if isinstance(version, int) else 0
    return (ok, confidence, by_id, version)


def _prefer(
    seed_entry: dict[str, Any],
    cache_entry: dict[str, Any],
    rank: Callable[[dict[str, Any]], tuple[Any, ...]],
) -> bool:
    seed_key = (rank(seed_entry), _stamp(seed_entry))
    cache_key = (rank(cache_entry), _stamp(cache_entry))
    return seed_key >= cache_key


def merge_entries(
    seed: dict[str, dict[str, Any]],
    cache: dict[str, dict[str, Any]],
    rank: Callable[[dict[str, Any]], tuple[Any, ...]],
) -> dict[str, dict[str, Any]]:
    """Return the union of seed and cache, choosing the stronger entry per key."""
    merged = dict(cache)
    for key, seed_entry in seed.items():
        current = merged.get(key)
        if current is None or _prefer(seed_entry, current, rank):
            merged[key] = seed_entry
    return merged


def merge_ratings(
    seed: dict[str, dict[str, Any]], cache: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    return merge_entries(seed, cache, rating_rank)


def merge_posters(
    seed: dict[str, dict[str, Any]], cache: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    return merge_entries(seed, cache, poster_rank)


def _write(path: Path, data: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def merge_file(
    seed_path: Path,
    cache_path: Path,
    rank: Callable[[dict[str, Any]], tuple[Any, ...]],
) -> tuple[int, int]:
    if not seed_path.exists():
        raise FileNotFoundError(f"metadata seed missing: {seed_path}")
    seed = _load(seed_path)
    cache = _load(cache_path)
    merged = merge_entries(seed, cache, rank)
    _write(cache_path, merged)
    return len(seed), len(merged)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ratings-seed", default=str(ROOT / "data" / "ratings.seed.json")
    )
    parser.add_argument("--ratings", default=str(ROOT / "data" / "ratings.json"))
    parser.add_argument(
        "--posters-seed", default=str(ROOT / "data" / "posters.seed.json")
    )
    parser.add_argument("--posters", default=str(ROOT / "data" / "posters.json"))
    args = parser.parse_args(argv)

    ratings_count, ratings_total = merge_file(
        Path(args.ratings_seed), Path(args.ratings), rating_rank
    )
    posters_count, posters_total = merge_file(
        Path(args.posters_seed), Path(args.posters), poster_rank
    )
    print(
        f"metadata: ratings {ratings_total} entries (seed {ratings_count}) · "
        f"posters {posters_total} entries (seed {posters_count})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
