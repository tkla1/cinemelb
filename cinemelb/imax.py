"""Load and validate the curated Melbourne IMAX venue guide."""

from __future__ import annotations

import json
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "data" / "imax.json"

FIELDS = (
    "cinema_id", "venue", "chain", "suburb", "opened",
    "screen_width_m", "screen_height_m", "seats",
    "projection", "laser", "film_70mm", "sound", "seating",
    "notes", "confidence", "sources",
)
CONFIDENCE = {"official", "reported", "announced"}


def load_imax(path: Path | str | None = None,
              cinema_ids: set[str] | None = None) -> list[dict]:
    """Return validated venue rows, optionally restricted to known cinemas."""
    source = Path(path) if path else DEFAULT_PATH
    if not source.exists():
        return []
    try:
        doc = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"cannot read IMAX metadata {source}: {exc}") from exc
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        raise SystemExit("IMAX metadata must be a schema 1 object")
    venues = doc.get("venues")
    if not isinstance(venues, list):
        raise SystemExit("IMAX metadata has no venues list")
    seen: set[str] = set()
    out: list[dict] = []
    for i, row in enumerate(venues):
        if not isinstance(row, dict):
            raise SystemExit(f"IMAX venue {i} is not an object")
        missing = [name for name in FIELDS if name not in row]
        if missing:
            raise SystemExit(f"IMAX venue {i} missing fields: {', '.join(missing)}")
        cid = row["cinema_id"]
        if not isinstance(cid, str) or not cid or cid in seen:
            raise SystemExit(f"IMAX venue {i} has a missing or duplicate cinema_id")
        if cinema_ids is not None and cid not in cinema_ids:
            continue
        if row["confidence"] not in CONFIDENCE:
            raise SystemExit(f"IMAX venue {cid} has unknown confidence {row['confidence']!r}")
        for field in ("screen_width_m", "screen_height_m"):
            value = row[field]
            if value is not None and (not isinstance(value, (int, float)) or value <= 0):
                raise SystemExit(f"IMAX venue {cid} has invalid {field}")
        if row["seats"] is not None and (not isinstance(row["seats"], int) or row["seats"] <= 0):
            raise SystemExit(f"IMAX venue {cid} has invalid seats")
        for field in ("laser", "film_70mm"):
            if row[field] is not None and not isinstance(row[field], bool):
                raise SystemExit(f"IMAX venue {cid} has non-boolean {field}")
        sources = row["sources"]
        if not isinstance(sources, list) or not sources:
            raise SystemExit(f"IMAX venue {cid} has no sources")
        for item in sources:
            if not isinstance(item, dict) or not str(item.get("url", "")).startswith("https://"):
                raise SystemExit(f"IMAX venue {cid} has a non-https source")
        seen.add(cid)
        out.append({name: row[name] for name in FIELDS})
    return out
