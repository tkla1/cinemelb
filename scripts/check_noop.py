#!/usr/bin/env python3
"""Decide whether a deploy would be a no-op.

Compares the live bundle with the local one as canonical JSON after removing
only the top-level ``generated`` stamp. Every other key is kept, including
availability's ``checked_at``, so a changed availability snapshot still
deploys. Exit 0 means identical (skip deploy); exit 1 means deploy (different
or the live fetch failed). Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_URL = "https://cinemelb.pages.dev/data/bundle.json"


def canonical_bundle(bundle: dict) -> str:
    copy = dict(bundle)
    copy.pop("generated", None)
    return json.dumps(copy, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fetch(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "cinemelb-check-noop/1", "Cache-Control": "no-cache"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def is_noop(local_path: Path, url: str, *, token: str = "noop",
            fetch_fn=fetch) -> tuple[bool, str]:
    local = json.loads(local_path.read_text(encoding="utf-8"))
    sep = "&" if "?" in url else "?"
    try:
        body = fetch_fn(f"{url}{sep}run={token}")
        live = json.loads(body.decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
        return False, f"live fetch failed: {type(exc).__name__}: {exc}"
    if canonical_bundle(live) == canonical_bundle(local):
        return True, "canonical bundle unchanged"
    return False, "canonical bundle differs"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", nargs="?", default=str(ROOT / "dist" / "data" / "bundle.json"))
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--token", default="noop")
    args = parser.parse_args(argv)
    noop, detail = is_noop(Path(args.bundle), args.url, token=args.token)
    print(f"noop={'true' if noop else 'false'} {detail}")
    return 0 if noop else 1


if __name__ == "__main__":
    sys.exit(main())
