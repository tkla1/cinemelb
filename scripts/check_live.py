#!/usr/bin/env python3
"""Verify the deployed bundle is the bundle the build produced.

Fetches ``data/bundle.json`` from the live site (cache-busted per attempt),
polls for up to --timeout seconds, and compares both the ``generated`` stamp
and the sha256 of the response with the local file. Also checks that every
active registry venue has a cinema row in the deployed bundle.

Stdlib only: the deploy job runs this with the runner's system ``python3``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_URL = "https://cinemelb.pages.dev/data/bundle.json"


def fetch(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "cinemelb-check-live/1", "Cache-Control": "no-cache"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def active_venues(registry_path: Path) -> list[tuple[str, str]]:
    rows = json.loads(registry_path.read_text(encoding="utf-8"))
    return [
        (str(r.get("name") or ""), str(r.get("suburb") or ""))
        for r in rows if r.get("active", True)
    ]


def check(local_path: Path, url: str, registry_path: Path, *,
          timeout: float = 120.0, interval: float = 3.0,
          token: str = "check", fetch_fn=fetch) -> tuple[bool, str]:
    raw = local_path.read_bytes()
    local = json.loads(raw.decode("utf-8"))
    want_hash = hashlib.sha256(raw).hexdigest()
    want_generated = local.get("generated")
    expected = set(active_venues(registry_path))
    deadline = time.monotonic() + timeout
    attempt = 0
    last = "no attempt"
    while True:
        attempt += 1
        sep = "&" if "?" in url else "?"
        target = f"{url}{sep}run={token}&t={attempt}"
        try:
            body = fetch_fn(target)
            got_hash = hashlib.sha256(body).hexdigest()
            got = json.loads(body.decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
            last = f"fetch/parse failed: {type(exc).__name__}: {exc}"
        else:
            if got_hash == want_hash and got.get("generated") == want_generated:
                rows = got.get("cinemas") or []
                have = {(str(row[0]), str(row[2])) for row in rows if len(row) >= 3}
                missing = sorted(expected - have)
                if missing:
                    names = ", ".join(f"{n} ({s})" for n, s in missing[:5])
                    return False, f"deployed bundle lacks active venues: {names}"
                return True, (f"live bundle matches generated={want_generated} "
                              f"sha256={got_hash[:12]} after {attempt} attempt(s)")
            last = (f"mismatch: live generated={got.get('generated')!r} "
                    f"sha256={got_hash[:12]} want generated={want_generated!r} "
                    f"sha256={want_hash[:12]}")
        if time.monotonic() >= deadline:
            return False, last
        time.sleep(max(0.05, interval))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", nargs="?", default=str(ROOT / "dist" / "data" / "bundle.json"))
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--registry", default=str(ROOT / "data" / "cinemas.json"))
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--interval", type=float, default=3.0)
    parser.add_argument("--token", default="check")
    args = parser.parse_args(argv)
    ok, detail = check(Path(args.bundle), args.url, Path(args.registry),
                       timeout=args.timeout, interval=args.interval, token=args.token)
    print(("OK   " if ok else "FAIL ") + detail)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
