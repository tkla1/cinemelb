"""Seating tracks derived from session formats, attributes and seat maps.

A cinema's features come from what the site actually publishes: format
labels (Gold Class, LUX, ...), session attributes (Recliner, Daybed, ...)
and the exact seat types present in a live seat map. A cinema with no such
data is listed with no features rather than guessed at.
"""

from __future__ import annotations

import re
from typing import Any

# Order is stable: bundle rows store indices into this list.
SEAT_FEATURES: tuple[tuple[str, str, str], ...] = (
    ("gold-class", "Gold Class", "premium"),
    ("lux", "LUX", "premium"),
    ("premium", "Premium seating", "premium"),
    ("titan-luxe", "Titan Luxe", "premium"),
    ("vpremium", "Vpremium", "premium"),
    ("recliner", "Recliner seats", "seating"),
    ("daybed", "Daybed seating", "seating"),
    ("lounge", "Lounge seating", "seating"),
    ("deluxe", "Deluxe seating", "seating"),
    ("boutique-recliner", "Boutique recliners", "seating"),
    ("standard", "Standard seats", "seating"),
    ("dbox", "DBOX motion seats", "special"),
    ("4dx", "4DX motion seats", "special"),
    ("wheelchair", "Wheelchair & mobility", "access"),
    ("companion", "Companion seats", "access"),
)

_FEATURE_INDEX = {key: idx for idx, (key, _label, _kind) in enumerate(SEAT_FEATURES)}

# Format labels are canonical strings from the bundle; compare case-insensitively.
_FORMAT_FEATURES = {
    "gold class": ("gold-class",),
    "lux": ("lux",),
    "premium": ("premium",),
    "titan luxe": ("titan-luxe",),
    "vpremium": ("vpremium",),
    "4dx": ("4dx",),
    "dbox": ("dbox",),
}

_ATTR_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bboutique\b.*\b(?:rcln|recliner)\b|\b(?:rcln|recliner)\b.*\bboutique\b"), "boutique-recliner"),
    (re.compile(r"\b(?:recliner|rcln)\b"), "recliner"),
    (re.compile(r"\bdaybed\b"), "daybed"),
    (re.compile(r"\blounge\b"), "lounge"),
    (re.compile(r"\bdeluxe\b"), "deluxe"),
    (re.compile(r"\b(?:mobility\s+friendly|wheelchair)\b"), "wheelchair"),
    (re.compile(r"\bcompanion\b"), "companion"),
    (re.compile(r"\bdbox\b"), "dbox"),
    (re.compile(r"\b4dx\b"), "4dx"),
    (re.compile(r"\bgold\s+class\b"), "gold-class"),
    (re.compile(r"\blux\b"), "lux"),
)

_MAP_CODE_FEATURES = {
    "s": "standard",
    "r": "recliner",
    "p": "premium",
    "b": "daybed",
    "d": "dbox",
    "w": "wheelchair",
    "c": "companion",
}


def _features_for_format(value: Any) -> tuple[str, ...]:
    if not isinstance(value, str) or not value.strip():
        return ()
    return _FORMAT_FEATURES.get(" ".join(value.lower().split()), ())


def _features_for_attr(value: Any) -> set[str]:
    if not isinstance(value, str) or not value.strip():
        return set()
    text = " ".join(value.lower().split())
    out: set[str] = set()
    for pattern, key in _ATTR_RULES:
        if pattern.search(text):
            out.add(key)
    # A boutique recliner is more specific than the generic recliner rule.
    if "boutique-recliner" in out:
        out.discard("recliner")
    return out


def bundle_seating(
    rows: list[dict[str, Any]],
    row_attrs: list[list[str]],
    formats: list[str],
    format_index: dict[str, int],
    cinema_index: dict[str, int],
    seat_maps: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the compact cinema seating payload for the bundle.

    Every cinema gets a row, even with no published seating data. Features
    are derived from its screenings' format and canonical attributes, plus
    seat types found in any seat maps exported for its sessions.
    """
    found: list[set[str]] = [set() for _ in cinema_index]

    for row, attrs in zip(rows, row_attrs):
        cinema_id = row.get("cinema_id")
        if not isinstance(cinema_id, str):
            continue
        ci = cinema_index.get(cinema_id)
        if ci is None:
            continue
        fmt_idx = format_index.get(row.get("format") or "")
        if fmt_idx is not None and 0 <= fmt_idx < len(formats):
            found[ci].update(_features_for_format(formats[fmt_idx]))
        for attr in attrs or ():
            found[ci].update(_features_for_attr(attr))

    maps = seat_maps if isinstance(seat_maps, dict) else {}
    layouts = maps.get("layouts") if isinstance(maps.get("layouts"), list) else []
    sessions = maps.get("sessions") if isinstance(maps.get("sessions"), dict) else {}
    for key, ref in sessions.items():
        try:
            ci = int(str(key).split(",", 1)[0])
        except (TypeError, ValueError):
            continue
        if ci < 0 or ci >= len(found):
            continue
        if not isinstance(ref, list) or len(ref) != 2:
            continue
        layout_idx = ref[0]
        if not isinstance(layout_idx, int) or isinstance(layout_idx, bool):
            continue
        if layout_idx < 0 or layout_idx >= len(layouts):
            continue
        layout = layouts[layout_idx]
        map_rows = layout.get("rows") if isinstance(layout, dict) else None
        if not isinstance(map_rows, list):
            continue
        for pair in map_rows:
            if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[1], str):
                continue
            for code in pair[1]:
                feature = _MAP_CODE_FEATURES.get(code)
                if feature:
                    found[ci].add(feature)

    ordered = [
        [idx for idx, (key, _label, _kind) in enumerate(SEAT_FEATURES) if key in keys]
        for keys in found
    ]
    return {
        "features": [[key, label, kind] for key, label, kind in SEAT_FEATURES],
        "cinemas": ordered,
    }


def valid_seating(seating: Any, n_cinemas: int) -> bool:
    """Check the bundle's seating table for dangling indices and bad shapes."""
    if not isinstance(seating, dict):
        return False
    features = seating.get("features")
    rows = seating.get("cinemas")
    if not isinstance(features, list) or not isinstance(rows, list):
        return False
    if len(rows) != n_cinemas:
        return False
    seen_keys: set[str] = set()
    kinds = {"premium", "seating", "special", "access"}
    for item in features:
        if not isinstance(item, list) or len(item) != 3:
            return False
        key, label, kind = item
        if (not isinstance(key, str) or not key or key in seen_keys
                or not isinstance(label, str) or not label.strip()
                or kind not in kinds):
            return False
        seen_keys.add(key)
    for row in rows:
        if not isinstance(row, list):
            return False
        if any(not isinstance(i, int) or isinstance(i, bool) or i < 0 or i >= len(features) for i in row):
            return False
        if len(set(row)) != len(row):
            return False
    return True
