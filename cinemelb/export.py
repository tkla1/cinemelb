"""Export the database as a static SPA bundle.

The web app is one HTML page plus one JSON file. Rather than re-implement the
query engine over HTTP, the whole dataset ships once and the browser answers
every question in memory. That only works because the payload is compressed
hard, and this module is where the compression happens.

Three decisions carry most of the size:

* **Index tables, not objects.** A screening row is nine integers into shared
  tables instead of nine repeated strings. Measured over the full dataset this
  is ~170 KB gzipped against ~263 KB for the equivalent object form.
* **Canonical attribute sets.** Sources spell the same badge a dozen ways
  ("CC", "Closed Captioning", "Closed Captioning Available"), so spellings are
  collapsed to a shared vocabulary first. That shrinks the table and gives the
  UI one thing to render.
* **A synopsis cap.** Full synopses are the single largest lever: they cost
  ~63 KB gzipped on their own. Truncating at a word boundary keeps the useful
  first sentence or two.

Rows are sorted by date then minute so the browser can slice a day cheaply.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .models import MELBOURNE_TZ
from .geo import known_places
from .buzz import collect as buzz_collect
from .sanitize import safe_href
from .store import Store

#: The static shell shipped alongside the bundle.
WEB_DIR = Path(__file__).resolve().parent / "web"

#: Default synopsis length. 0 keeps the full text.
SYNOPSIS_CAP = 200

#: Brands the UI's "Cinema chains" filter counts as a chain. Palace is a
#: national arthouse chain and IMAX is a single-brand large-format venue; the
#: rest (including the suburban Metro and United brands) read as independent.
CHAIN_BRANDS = frozenset({"Hoyts", "Village", "Reading", "Palace", "IMAX"})

#: Compound attributes arrive comma-separated ("Limited, NFT").
_ATTR_SPLIT = re.compile(r"\s*[,;]\s*")

#: Spellings that mean the same badge. Keys are lowercased and stripped.
_ATTR_CANON: dict[str, str] = {
    # closed captions
    "cc": "CC",
    "closed caption": "CC",
    "closed captions": "CC",
    "closed captioning": "CC",
    "closed captioning available": "CC",
    "captions": "CC",
    "captioned": "CC",
    "ccap": "CC",
    # open captions: burned in, no device needed. Distinct from CC, and
    # genuinely more useful to a viewer, so it keeps its own label.
    "ocaptions": "Open Captions",
    "open caption": "Open Captions",
    "open captions": "Open Captions",
    "open captioning": "Open Captions",
    "screening with open captions": "Open Captions",
    # audio description
    "ad": "AD",
    "audio description": "AD",
    "audio described": "AD",
    "audio description session": "AD",
    "audio description available": "AD",
    # hearing assistance
    "hi": "HI",
    "hoh": "HI",
    "hearing impaired": "HI",
    "hearing loop": "HI",
    # no free tickets: a booking-policy note, not a feature
    "nft": "NFT",
    "no free tickets": "NFT",
    "no free ticket": "NFT",
    "no free list": "NFT",
    # subtitles
    "subtitled": "Subtitled",
    "subtitles": "Subtitled",
    # both at once
    "ccad": "CC/AD",
    "captions and audio description": "CC/AD",
    "cc/ad": "CC/AD",
}

#: Rendering order, so identical sets always serialise identically.
_ATTR_ORDER = ["CC", "AD", "Open Captions", "HI", "Subtitled", "NFT"]


def _canonical_attrs(raw: Any) -> list[str]:
    """Collapse one row's attribute spellings to the shared vocabulary."""
    if not raw:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = [raw]
    out: list[str] = []
    for item in raw:
        for part in _ATTR_SPLIT.split(str(item)):
            part = " ".join(part.split())
            if not part:
                continue
            badge = _ATTR_CANON.get(part.lower(), part)
            # "CC/AD" means both, so it expands to two badges rather than
            # asking the UI to know about a combined spelling.
            for single in badge.split("/"):
                if single and single not in out:
                    out.append(single)
    out.sort(key=lambda b: (_ATTR_ORDER.index(b) if b in _ATTR_ORDER else len(_ATTR_ORDER), b))
    return out


def _cinema_tags(cinema: dict[str, Any]) -> list[str]:
    """Venue tags plus the derived chain/independent split the filter needs.

    ``chain`` is empty for most independents and non-empty for both the big
    brands and suburban mini-chains, so the UI cannot tell them apart from
    that field alone.  The split is derived here rather than in the browser:
    one list of brands, one place to change it, and the bundle stays data.
    """
    tags: list[str] = []
    for item in cinema.get("tags") or []:
        text = " ".join(str(item).split())
        if text and text != "independent" and text not in tags:
            tags.append(text)
    chain = str(cinema.get("chain") or "").strip()
    if chain not in CHAIN_BRANDS:
        tags.append("independent")
    return tags


def _truncate(text: str, cap: int) -> str:
    """Cut to a word boundary at or under ``cap``, marking the cut."""
    text = " ".join(str(text or "").split())
    if not cap or len(text) <= cap:
        return text
    cut = text[:cap].rsplit(" ", 1)[0] or text[:cap]
    return cut.rstrip(" ,;:—–-") + "…"


def _minute_of_day(value: str) -> int:
    """Parse "HH:MM" (or "H:MM:SS") into minutes past midnight."""
    hh, _, mm = str(value).partition(":")
    return int(hh) * 60 + int(mm or 0)


def _hashed(name: str, content: bytes) -> str:
    """Content-addressed filename, so assets can be cached immutably."""
    stem, _, ext = name.rpartition(".")
    digest = hashlib.sha256(content).hexdigest()[:8]
    return f"{stem}.{digest}.{ext}"


def build_bundle(
    store: Store,
    *,
    days: int | None = None,
    synopsis_cap: int = SYNOPSIS_CAP,
    include_urls: bool = True,
    ratings: dict[str, dict] | None = None,
    posters: dict[str, dict] | None = None,
    buzz: dict[str, Any] | None = None,
    imax: list[dict[str, Any]] | None = None,
    availability: dict[str, Any] | None = None,
    usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialise the store into the index-table bundle the SPA consumes.

    ``days`` limits the export to the next N days from today (None = full
    coverage, which is what "all times for a film" needs).

    ``ratings`` is an optional map of film key -> score dict (see
    :mod:`cinemelb.ratings`). Anything missing stays null and the UI omits it.

    ``posters`` is an optional map of film key -> cover entry (see
    :mod:`cinemelb.posters`). It overrides the venue's own poster URL; when a
    film has no resolved cover, a known placeholder URL is dropped rather than
    shipped as the film's face.

    ``buzz`` is the cached Flicks chart/new-week data (see :mod:`cinemelb.buzz`).
    It is optional so a build never depends on the network: without it the
    trending ranks fall back to Melbourne demand alone and "new" to chain
    release dates.

    ``usage`` is the committed GitHub activity snapshot (scripts/usage_snapshot.py);
    absent is valid and the stats page then omits its project section.
    """
    from .posters import poster_for
    today = datetime.now(MELBOURNE_TZ).date()
    cutoff = (today + timedelta(days=days - 1)).isoformat() if days else None

    cinemas = store.cinemas()
    cinema_ids = {c["id"] for c in cinemas}

    rows: list[dict[str, Any]] = []
    for r in store.screenings():
        if not r.get("local_time") or r["cinema_id"] not in cinema_ids:
            continue
        if cutoff and r["local_date"] > cutoff:
            continue
        rows.append(r)

    if not rows:
        raise SystemExit("no screenings to export — run `cinemelb refresh` first")

    # Only films that actually appear in the exported window. A film whose run
    # has ended should not be searchable, and its row would be dead weight.
    used_films = {r["film_key"] for r in rows}
    films = [f for f in store.films() if f["key"] in used_films]

    dates = sorted({r["local_date"] for r in rows})
    date_index = {d: i for i, d in enumerate(dates)}

    formats = sorted({r.get("format") or "" for r in rows})
    format_index = {f: i for i, f in enumerate(formats)}

    screens = sorted({r.get("screen") or "" for r in rows})
    screen_index = {s: i for i, s in enumerate(screens)}

    attr_sets: list[list[str]] = []
    attr_index: dict[str, int] = {}
    row_attrs: list[list[str]] = []
    for r in rows:
        badges = _canonical_attrs(r.get("attributes"))
        row_attrs.append(badges)
        key = "|".join(badges)
        if key not in attr_index:
            attr_index[key] = len(attr_sets)
            attr_sets.append(badges)

    urls: list[str] = []
    url_index: dict[str, int] = {}
    if include_urls:
        for r in rows:
            # The bundle is the trust boundary between scraped data and the
            # browser: only http(s) links enter it, so no renderer can be the
            # single point of failure for a javascript: URL.
            url = safe_href(r.get("ticket_url"))
            if url and url not in url_index:
                url_index[url] = len(urls)
                urls.append(url)

    rating_map = ratings or {}
    poster_map = posters or {}

    cinema_rows = [
        [
            c["name"],
            c.get("chain") or "",
            c.get("suburb") or "",
            c.get("address") or "",
            safe_href(c.get("website")),
            _cinema_tags(c),
            round(float(c["latitude"]), 5) if c.get("latitude") is not None else None,
            round(float(c["longitude"]), 5) if c.get("longitude") is not None else None,
            c.get("phone") or "",
            safe_href(c.get("booking_url")),
        ]
        for c in cinemas
    ]

    def rating_of(f: dict[str, Any]) -> dict[str, Any]:
        raw = rating_map.get(f["key"]) or {}
        if not raw:
            return {}
        if raw.get("needs_review") or raw.get("confidence") == "low":
            return {}
        return raw

    film_rows = []
    for f in films:
        raw_entry = rating_map.get(f["key"]) or {}
        hidden = bool(raw_entry) and (
            bool(raw_entry.get("needs_review"))
            or raw_entry.get("confidence") == "low"
        )
        entry = rating_of(f)
        verified_imdb_id = "" if hidden else str(
            entry.get("imdb_id") or f.get("imdb_id") or ""
        )
        poster_url = poster_for(
            f, poster_map,
            verified_imdb_id=verified_imdb_id,
            allow_resolver=not hidden,
        )[0]
        imdb = entry.get("imdb")
        rt = entry.get("rt")
        mc = entry.get("mc")
        # Metacritic reports 0 for "no reviews yet" through its backend; a
        # critic score of literally zero does not exist, and IMDb has no zero
        # either. Treat both as missing rather than rendering a bogus "MC 0".
        if imdb == 0:
            imdb = None
        if mc == 0:
            mc = None
        film_rows.append([
            f["key"],
            f.get("title") or "",
            f.get("year"),
            f.get("rating") or "",
            f.get("runtime_minutes"),
            f.get("genres") or [],
            safe_href(poster_url),
            _truncate(f.get("synopsis") or "", synopsis_cap),
            safe_href(f.get("trailer_url")),
            entry.get("imdb_id") or f.get("imdb_id") or "",
            imdb,
            rt,
            mc,
            safe_href(entry.get("rt_url")) or "",
            safe_href(entry.get("mc_url")) or "",
        ])

    film_index = {f["key"]: i for i, f in enumerate(films)}
    cinema_index = {c["id"]: i for i, c in enumerate(cinemas)}

    # Popularity badges, precomputed so the browser ships no ranking logic:
    # "trending" is a small key->rank map, "new" a key list. Both are derived
    # from evidence the static build already holds plus the Flicks cache, and
    # a missing cache degrades to pure Melbourne demand.
    badges = buzz_collect(films, rows, buzz or {}, limit=15)

    # Published strings that differ from the cleaned title (programme prefixes,
    # venue spellings). Search matches them, so "BFF26" still finds the film it
    # was listed under, while the catalogue keeps one row per film.
    aliases: dict[str, list[str]] = {}
    for f in films:
        title_key = " ".join(str(f.get("title") or "").split()).casefold()
        values: list[str] = []
        for item in f.get("aka") or []:
            text = " ".join(str(item).split())
            if text and text.casefold() != title_key and text not in values:
                values.append(text)
        if values:
            aliases[f["key"]] = values

    from .availability import (
        bundle_rows as _avail_bundle_rows,
        bundle_seat_maps as _bundle_seat_maps,
    )
    from .seating import bundle_seating as _bundle_seating
    from .imax import load_imax

    imax_rows = load_imax(cinema_ids=cinema_ids) if imax is None else list(imax)
    for venue in imax_rows:
        if venue.get("cinema_id") not in cinema_index:
            raise SystemExit(f"IMAX metadata references unknown cinema {venue.get('cinema_id')!r}")
    avail_cache = availability or {}
    avail_table, avail_slots = _avail_bundle_rows(
        avail_cache, rows, cinema_index, film_index, date_index
    )
    seat_maps = _bundle_seat_maps(
        avail_cache, rows, cinema_index, film_index, date_index, screen_index
    )
    seating = _bundle_seating(
        rows, row_attrs, formats, format_index, cinema_index, seat_maps
    )

    screening_rows: list[list[int]] = []
    for i, r in enumerate(rows):
        screening_rows.append([
            date_index[r["local_date"]],
            film_index[r["film_key"]],
            _minute_of_day(r["local_time"]),
            cinema_index[r["cinema_id"]],
            format_index[r.get("format") or ""],
            attr_index["|".join(_canonical_attrs(r.get("attributes")))],
            1 if r.get("sold_out") else 0,
            url_index.get(safe_href(r.get("ticket_url")), -1),
            screen_index[r.get("screen") or ""],
            avail_slots[i],
        ])

    # Date first, then minute: a day's slice is contiguous and time-ordered.
    screening_rows.sort(key=lambda row: (row[0], row[2], row[3]))

    # Gazetteer for the SPA's "near" box. The hard-coded landmarks are the
    # places people type ("fed square", "brunswick"), and the registry's own
    # suburbs cover anywhere a cinema sits. Anything else is looked up live.
    places: dict[str, tuple[float, float]] = dict(known_places())
    for c in cinemas:
        suburb = (c.get("suburb") or "").strip().lower()
        if suburb and c.get("latitude") is not None and suburb not in places:
            places[suburb] = (float(c["latitude"]), float(c["longitude"]))
    place_rows = [
        [name, round(lat, 5), round(lon, 5)]
        for name, (lat, lon) in sorted(places.items())
    ]

    bundle: dict[str, Any] = {
        "version": 7,
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "counts": {
            "cinemas": len(cinemas),
            "films": len(films),
            "screenings": len(screening_rows),
            "dates": len(dates),
            "urls": len(urls),
            "rated": sum(1 for row in film_rows if row[10] is not None),
            "posters": sum(1 for row in film_rows if row[6]),
        },
        "cinemas": cinema_rows,
        "films": film_rows,
        "aliases": aliases,
        # Popularity badges: rank 1..15 keyed by film key (pills show top five),
        # and the week's openings. Both are small and precomputed; see cinemelb/buzz.py.
        "trending": badges["trending"],
        "new": badges["new"],
        "screenings": screening_rows,
        "imax": imax_rows,
        "availability": {
            "generated_at": str(avail_cache.get("generated_at") or "") if avail_table else "",
            "rows": avail_table,
        },
        "seat_maps": seat_maps,
        "seating": seating,
        "dates": dates,
        "formats": formats,
        "attrs": attr_sets,
        "screens": screens,
        "urls": urls,
        "places": place_rows,
        "usage": usage,
    }
    _validate(bundle)
    return bundle


def _validate(bundle: dict[str, Any]) -> None:
    """Fail loudly on a dangling index rather than shipping a broken deploy."""
    if bundle.get("version") != 7:
        raise SystemExit(f"unexpected bundle version {bundle.get('version')!r}")
    usage = bundle.get("usage")
    if usage is not None:
        if not isinstance(usage, dict) or usage.get("source") != "github":
            raise SystemExit("bundle usage snapshot is not a GitHub snapshot")
        if not isinstance(usage.get("repo"), str) or not usage["repo"]:
            raise SystemExit("bundle usage snapshot has no repository")
        if not str(usage.get("repo_url") or "").startswith("https://github.com/"):
            raise SystemExit("bundle usage snapshot has a bad repository URL")
        if not isinstance(usage.get("window_days"), int) or usage["window_days"] <= 0:
            raise SystemExit("bundle usage snapshot has a bad window")
        traffic = usage.get("traffic")
        if not isinstance(traffic, dict):
            raise SystemExit("bundle usage snapshot has no traffic block")
        for kind in ("views", "clones"):
            block = traffic.get(kind)
            if not isinstance(block, dict):
                raise SystemExit(f"bundle usage snapshot has no {kind} block")
            for field in ("count", "uniques"):
                value = block.get(field)
                if not isinstance(value, int) or value < 0:
                    raise SystemExit(f"bundle usage {kind}.{field} is invalid")
            daily = block.get("daily")
            if not isinstance(daily, list) or any(
                not (isinstance(row, list) and len(row) == 3
                     and isinstance(row[0], str)
                     and isinstance(row[1], int) and row[1] >= 0
                     and isinstance(row[2], int) and row[2] >= 0)
                for row in daily
            ):
                raise SystemExit(f"bundle usage {kind}.daily is invalid")
        stats = usage.get("repo_stats")
        if not isinstance(stats, dict):
            raise SystemExit("bundle usage snapshot has no repo_stats block")
        for field in ("stars", "forks", "watchers", "open_issues", "commits_30d"):
            value = stats.get(field)
            if not isinstance(value, int) or value < 0:
                raise SystemExit(f"bundle usage repo_stats.{field} is invalid")
    if not bundle.get("places"):
        raise SystemExit("bundle has no places table — the SPA cannot geocode")
    for name, lat, lon in bundle["places"]:
        if not name or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise SystemExit(f"bad place row: {name!r} {lat!r} {lon!r}")

    for i, row in enumerate(bundle["cinemas"]):
        if len(row) != 10:
            raise SystemExit(f"cinema row {i} has {len(row)} fields, expected 10")
        tags = row[5]
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise SystemExit(f"cinema row {i} tags are not a string list")
        if tags.count("independent") > 1:
            raise SystemExit(f"cinema row {i} repeats the independent tag")
        # The type filter depends on this tag, and a missing one reads as a
        # chain.  Validate the derivation rather than trusting the caller.
        should_be_independent = row[1] not in CHAIN_BRANDS
        if bool(tags.count("independent")) != should_be_independent:
            raise SystemExit(
                f"cinema row {i} ({row[0]!r}) has the wrong chain/independent tag"
            )

    for i, row in enumerate(bundle["films"]):
        if len(row) != 15:
            raise SystemExit(f"film row {i} has {len(row)} fields, expected 15")
        imdb, rt, mc = row[10], row[11], row[12]
        if imdb is not None and not 0 <= imdb <= 10:
            raise SystemExit(f"film row {i} imdb rating {imdb!r} outside 0..10")
        if rt is not None and not 0 <= rt <= 100:
            raise SystemExit(f"film row {i} RT score {rt!r} outside 0..100")
        if mc is not None and not 0 <= mc <= 100:
            raise SystemExit(f"film row {i} Meta score {mc!r} outside 0..100")

    film_keys = {row[0] for row in bundle["films"]}
    aliases = bundle.get("aliases")
    if not isinstance(aliases, dict):
        raise SystemExit("bundle has no aliases map")
    for key, values in aliases.items():
        if key not in film_keys:
            raise SystemExit(f"alias key {key!r} is not an exported film")
        if not isinstance(values, list) or not values:
            raise SystemExit(f"alias list for {key!r} is empty or not a list")
        for value in values:
            if not isinstance(value, str) or not value.strip():
                raise SystemExit(f"alias for {key!r} is not a non-empty string")
            if len(value) > 160:
                raise SystemExit(f"alias for {key!r} is longer than 160 characters")

    trending = bundle.get("trending")
    if not isinstance(trending, dict) or len(trending) > 15:
        raise SystemExit("bundle trending map is missing or longer than fifteen")
    if sorted(trending.values()) != list(range(1, len(trending) + 1)):
        raise SystemExit(f"trending ranks are not 1..N: {sorted(trending.values())}")
    for key in trending:
        if key not in film_keys:
            raise SystemExit(f"trending key {key!r} is not an exported film")

    newest = bundle.get("new")
    if not isinstance(newest, list) or len(set(newest)) != len(newest):
        raise SystemExit("bundle new list is missing or has duplicates")
    for key in newest:
        if key not in film_keys:
            raise SystemExit(f"new key {key!r} is not an exported film")

    limits = {
        0: len(bundle["dates"]),
        1: len(bundle["films"]),
        3: len(bundle["cinemas"]),
        4: len(bundle["formats"]),
        5: len(bundle["attrs"]),
        8: len(bundle["screens"]),
    }
    n_urls = len(bundle["urls"])
    avail = bundle.get("availability")
    if not isinstance(avail, dict) or not isinstance(avail.get("rows"), list):
        raise SystemExit("bundle availability table is missing")
    avail_rows = avail["rows"]
    for i, entry in enumerate(avail_rows):
        if (not isinstance(entry, list) or len(entry) not in (2, 3) or entry[0] not in (0, 1, 2, 3, 4)
                or (entry[1] is not None and (not isinstance(entry[1], int) or isinstance(entry[1], bool) or entry[1] < 0))
                or (len(entry) == 3 and (not isinstance(entry[2], int) or isinstance(entry[2], bool) or entry[2] < 0))):
            raise SystemExit(f"availability row {i} is invalid: {entry!r}")

    from .availability import valid_seat_layout, valid_seat_map
    seat_maps = bundle.get("seat_maps")
    if not isinstance(seat_maps, dict):
        raise SystemExit("bundle seat_maps table is missing")
    map_layouts = seat_maps.get("layouts")
    map_sessions = seat_maps.get("sessions")
    if not isinstance(map_layouts, list) or not isinstance(map_sessions, dict):
        raise SystemExit("bundle seat_maps layouts/sessions are invalid")
    for i, layout in enumerate(map_layouts):
        if not valid_seat_layout(layout):
            raise SystemExit(f"seat map layout {i} is invalid")
    map_limits = {
        "cinema": len(bundle["cinemas"]),
        "film": len(bundle["films"]),
        "date": len(bundle["dates"]),
        "screen": len(bundle["screens"]),
    }
    for key, ref in map_sessions.items():
        try:
            parts = [int(part) for part in str(key).split(",")]
        except ValueError:
            parts = []
        if len(parts) != 5:
            raise SystemExit(f"seat map session key {key!r} is invalid")
        ci, fi, di, minute, si = parts
        if (not 0 <= ci < map_limits["cinema"]
                or not 0 <= fi < map_limits["film"]
                or not 0 <= di < map_limits["date"]
                or not 0 <= minute < 24 * 60
                or not 0 <= si < map_limits["screen"]):
            raise SystemExit(f"seat map session key {key!r} is out of range")
        if (not isinstance(ref, list) or len(ref) != 2
                or not isinstance(ref[0], int) or isinstance(ref[0], bool)
                or not 0 <= ref[0] < len(map_layouts)
                or not isinstance(ref[1], str)
                or not valid_seat_map(map_layouts[ref[0]], ref[1])):
            raise SystemExit(f"seat map session {key!r} is invalid")

    from .seating import valid_seating
    if not valid_seating(bundle.get("seating"), len(bundle["cinemas"])):
        raise SystemExit("bundle seating table is missing or invalid")

    for i, row in enumerate(bundle["screenings"]):
        if len(row) != 10:
            raise SystemExit(f"screening row {i} has {len(row)} fields, expected 10")
        if not -1 <= row[9] < len(avail_rows):
            raise SystemExit(f"screening row {i} availability slot {row[9]} out of range")
        for pos, limit in limits.items():
            if not 0 <= row[pos] < limit:
                raise SystemExit(
                    f"screening row {i} field {pos} = {row[pos]} out of range 0..{limit - 1}"
                )
        if not -1 <= row[7] < n_urls:
            raise SystemExit(f"screening row {i} url index {row[7]} out of range")
        if not 0 <= row[2] < 24 * 60:
            raise SystemExit(f"screening row {i} minute {row[2]} out of range")
        if row[6] not in (0, 1):
            raise SystemExit(f"screening row {i} sold flag {row[6]} is not 0/1")

    imax_rows = bundle.get("imax")
    if not isinstance(imax_rows, list):
        raise SystemExit("bundle IMAX list is missing")
    seen_imax: set[str] = set()
    for venue in imax_rows:
        if not isinstance(venue, dict):
            raise SystemExit(f"IMAX venue entry is not an object: {venue!r}")
        cid = venue.get("cinema_id")
        if not isinstance(cid, str) or not cid or cid in seen_imax:
            raise SystemExit(f"IMAX venue {cid!r} is missing or duplicated")
        seen_imax.add(cid)


#: Marker written into every site this tool builds.  Its presence is the only
#: authority to replace an existing directory: ``export`` must never be able to
#: delete a hand-maintained folder because someone typed ``--out`` next to it.
SITE_MARKER = ".cinemelb-site"


def _guard_out(out: Path, *, force: bool) -> Path:
    """Return the resolved output path, or refuse with a reason."""
    if out.parent == out:                      # C:\ or /
        raise SystemExit(f"refusing a filesystem root: {out}")
    cwd = Path.cwd().resolve()
    if out == cwd or out in cwd.parents:
        raise SystemExit(f"refusing to write the site over {out}")
    if out.exists() and not force and not (out / SITE_MARKER).exists():
        raise SystemExit(
            f"refusing to replace {out}: it is not a cinemelb site "
            f"(no {SITE_MARKER}); pass --force if you are sure"
        )
    return out


def write_site(bundle: dict[str, Any], out_dir: Path | str, *,
               force: bool = False) -> Path:
    """Write the deployable static site into ``out_dir``.

    The site is built in a sibling ``.building`` directory and only then moved
    into place, so a failed export cannot leave a half-written site - and an
    existing directory is removed only after the replacement is complete.
    """
    out = _guard_out(Path(out_dir).resolve(), force=force)
    build = out.with_name(out.name + ".building")
    if build.exists():
        shutil.rmtree(build)
    (build / "assets").mkdir(parents=True)
    (build / "data").mkdir(parents=True)

    css = (WEB_DIR / "app.css").read_bytes()
    js = (WEB_DIR / "app.js").read_bytes()
    css_name = _hashed("app.css", css)
    js_name = _hashed("app.js", js)
    (build / "assets" / css_name).write_bytes(css)
    (build / "assets" / js_name).write_bytes(js)

    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace("./assets/app.css", f"./assets/{css_name}")
    html = html.replace("./assets/app.js", f"./assets/{js_name}")
    (build / "index.html").write_text(html, encoding="utf-8")

    headers = WEB_DIR / "_headers"
    if headers.exists():
        shutil.copyfile(headers, build / "_headers")

    payload = json.dumps(bundle, separators=(",", ":"), ensure_ascii=False)
    (build / "data" / "bundle.json").write_text(payload, encoding="utf-8")

    (build / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n", encoding="utf-8"
    )
    (build / SITE_MARKER).write_text(
        json.dumps({"site": "cinemelb", "version": 1}) + "\n", encoding="utf-8"
    )

    if out.exists():
        shutil.rmtree(out)
    build.rename(out)
    return out
