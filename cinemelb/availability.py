"""Ticket availability for popular films and every IMAX session.

Only a small set of popular films is polled between full scrapes, plus every
IMAX session because there are few of them and they sell out fastest.
Providers publish different things: Village's public session index, Hoyts
ticket seat maps and IMAX OCAPI seat-availability expose remaining, total and
front-zone seat counts. Hoyts seat maps and IMAX OCAPI seat layouts expose
wheelchair/companion seat types, so ordinary and accessible seats are kept
apart and a session with only accessible spaces left is never reported as
generally available. The collector records what each source actually supports
and leaves failed or unsupported sources unknown instead of guessing.

The cache (``data/availability.json``) is keyed by
``cinema_id|film_key|local_date|HH:MM`` and is safe to lose: missing or stale
entries simply produce no badge in the browser.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .models import MELBOURNE_TZ

CACHE_PATH = Path(__file__).resolve().parents[1] / "data" / "availability.json"
TTL_MINUTES = 90
POPULAR_DAYS = 3
POPULAR_LIMIT = 12

#: Bundle state codes (order is part of the bundle contract).
AVAILABLE, LIMITED, FRONT_ONLY, SOLD_OUT, ACCESSIBLE_ONLY = 0, 1, 2, 3, 4
STATE_CODES = {
    "available": AVAILABLE,
    "limited": LIMITED,
    "front_only": FRONT_ONLY,
    "sold_out": SOLD_OUT,
    "accessible_only": ACCESSIBLE_ONLY,
}

#: (remaining, total, front_remaining, accessible_remaining, source), with
#: (remaining, total, front_remaining, accessible_remaining,
#:  premium_remaining, source) for IMAX OCAPI observations.
Observation = (
    tuple[int | None, int | None, int | None, int | None, str]
    | tuple[int | None, int | None, int | None, int | None, int | None, str]
)


def _now_iso(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def session_key(cinema_id: str, film_key: str, local_date: str, local_time: str) -> str:
    """Stable key for one session; times are compared at minute precision."""
    return f"{cinema_id}|{film_key}|{local_date}|{local_time[:5]}"


def classify(remaining: int | None, total: int | None = None,
             front_remaining: int | None = None,
             accessible_remaining: int | None = None) -> str:
    """Turn seat counts into an availability state.

    ``remaining`` and ``total`` count ordinary seats when the provider exposes
    seat types; ``accessible_remaining`` counts open wheelchair/companion seats.
    ``front_remaining`` is the number of open ordinary seats in the front zone.
    Only the front zone having every remaining ordinary seat counts as
    ``front_only``; partial front availability is still ``limited``. If no
    ordinary seat remains but accessible seating does, the state is
    ``accessible_only`` rather than sold out or generally available.
    """
    if remaining is None or remaining < 0:
        return "unknown"
    if remaining == 0:
        if accessible_remaining is not None and accessible_remaining > 0:
            return "accessible_only"
        return "sold_out"
    if front_remaining is not None and total is not None and front_remaining == remaining:
        return "front_only"
    if remaining <= 12 or (total and total > 0 and remaining / total <= 0.08):
        return "limited"
    return "available"


def popular_films(rows: list[dict[str, Any]], today: date,
                  days: int = POPULAR_DAYS, limit: int = POPULAR_LIMIT) -> set[str]:
    """Pick up to ``limit`` films with the widest venue reach in the window."""
    end = today + timedelta(days=days - 1)
    venues: dict[str, set[str]] = {}
    sessions: dict[str, int] = {}
    for row in rows:
        try:
            day = date.fromisoformat(str(row.get("local_date") or ""))
        except ValueError:
            continue
        if not today <= day <= end:
            continue
        key = row.get("film_key")
        if not key:
            continue
        venues.setdefault(key, set()).add(str(row.get("cinema_id") or ""))
        sessions[key] = sessions.get(key, 0) + 1
    ranked = sorted(
        (k for k, v in venues.items() if len(v) >= 2),
        key=lambda k: (-len(venues[k]), -sessions.get(k, 0), k),
    )
    return set(ranked[:limit])


def prune(cache: dict[str, Any], now: datetime | None = None,
          ttl_minutes: int = TTL_MINUTES) -> dict[str, Any]:
    """Drop entries older than the TTL (and everything from a bad clock)."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    sessions = cache.get("sessions") if isinstance(cache, dict) else None
    if not isinstance(sessions, dict):
        sessions = {}
    kept: dict[str, Any] = {}
    for key, entry in sessions.items():
        if not isinstance(entry, dict):
            continue
        try:
            fetched = datetime.strptime(str(entry.get("fetched_at")), "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            )
        except ValueError:
            continue
        if now - fetched <= timedelta(minutes=ttl_minutes) and fetched <= now + timedelta(minutes=5):
            if entry.get("state") in STATE_CODES:
                kept[key] = entry
    return {
        "schema": 1,
        "generated_at": _now_iso(now),
        "ttl_minutes": ttl_minutes,
        "sessions": kept,
    }


def load_cache(path: Path | str | None = None) -> dict[str, Any]:
    source = Path(path) if path else CACHE_PATH
    try:
        doc = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema": 1, "sessions": {}}
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        return {"schema": 1, "sessions": {}}
    return doc


def save_cache(cache: dict[str, Any], path: Path | str | None = None) -> Path:
    target = Path(path) if path else CACHE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    return target


def _is_imax_session(row: dict[str, Any]) -> bool:
    return any("imax" in str(row.get(field) or "").lower()
               for field in ("format", "screen"))


def select_sessions(rows: list[dict[str, Any]], popular: set[str], today: date,
                    days: int = POPULAR_DAYS) -> dict[str, dict[str, Any]]:
    """Select popular sessions in the window plus every upcoming IMAX session.

    IMAX auditoriums have few daily sessions and sell out quickly, so all of
    them are polled regardless of film popularity or how far ahead they are.
    """
    end = today + timedelta(days=days - 1)
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        try:
            day = date.fromisoformat(str(row.get("local_date") or ""))
        except ValueError:
            continue
        if day < today:
            continue
        if not _is_imax_session(row) and (row.get("film_key") not in popular or day > end):
            continue
        key = session_key(str(row.get("cinema_id") or ""), str(row.get("film_key") or ""),
                          str(row.get("local_date") or ""), str(row.get("local_time") or ""))
        out[key] = row
    return out


def _village_observations(
    hits: list[dict[str, Any]], venue_id: str | None = None
) -> dict[str, tuple[int | None, str]]:
    """Map Village session keys -> (remaining seats, source)."""
    from .models import film_key
    from .adapters.village import _parse_showtime

    out: dict[str, tuple[int | None, str]] = {}
    for hit in hits:
        cinema = hit.get("cinema")
        if isinstance(cinema, dict):
            cinema_id = str(cinema.get("cinemaId") or "")
        else:
            cinema_id = str(cinema or hit.get("cinemaId") or "")
        if venue_id is not None:
            cinema_id = venue_id
        local = _parse_showtime(str(hit.get("showtime") or ""))
        movie = hit.get("movie") or {}
        title = str(movie.get("titleOverride") or movie.get("title") or "").strip()
        remaining = hit.get("seatsAvailable")
        if not cinema_id or not local or not title:
            continue
        try:
            remaining = int(remaining) if remaining is not None else None
        except (TypeError, ValueError):
            remaining = None
        key = session_key(cinema_id, film_key(title), local.date().isoformat(),
                          local.strftime("%H:%M"))
        out[key] = (remaining, "village")
    return out


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return bool(value)


def parse_hoyts_ticket(url: str) -> tuple[str, str] | None:
    """Extract ``(cinemaId, sessionId)`` from a Hoyts ticket-selection URL."""
    from urllib.parse import parse_qs, urlsplit

    parts = urlsplit(str(url or "").strip())
    host = (parts.hostname or "").lower()
    if not (host == "hoyts.com.au" or host.endswith(".hoyts.com.au")):
        return None
    params = parse_qs(parts.query)
    cinema = (params.get("cinemaId") or [""])[0].strip()
    session = (params.get("sessionId") or [""])[0].strip()
    if not cinema or not session:
        return None
    return cinema, session


def _hoyts_row_seats(row: Any) -> list[dict[str, Any]]:
    if not isinstance(row, dict):
        return []
    out: list[dict[str, Any]] = []
    for seat in row.get("seats") or []:
        if not isinstance(seat, dict):
            continue
        group = seat.get("group")
        if isinstance(group, list):
            items = group
        elif seat.get("typeId") == "gap":
            continue
        else:
            items = [seat]
        for item in items:
            if not isinstance(item, dict) or item.get("typeId") == "gap":
                continue
            out.append(item)
    return out


def _is_accessible_seat(seat: dict[str, Any]) -> bool:
    """True for wheelchair/companion spaces when the seat type is exposed."""
    kind = str(seat.get("typeId") or "").strip().lower()
    return kind in {"wheelchair", "accessible", "companion", "companion-seat"}


def parse_hoyts_seat_map(payload: Any) -> tuple[int | None, int | None, int | None, int | None]:
    """Return ``(available, total, front_available, accessible_available)``.

    Seats are nested in ``rows[].seats[]``; some entries are gaps and daybeds
    are wrapped in ``group[]``. The first two rows that carry real seats are
    the front zone. Ordinary seat counts exclude wheelchair/companion seats;
    ``accessible_available`` counts open spaces of those types.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        return None, None, None, None
    total = available = front = accessible = 0
    real_rows = 0
    for row in payload["rows"]:
        seats = _hoyts_row_seats(row)
        if not seats:
            continue
        in_front = real_rows < 2
        real_rows += 1
        for seat in seats:
            is_open = not _flag(seat.get("sold")) and not _flag(seat.get("unavailable"))
            if _is_accessible_seat(seat):
                if is_open:
                    accessible += 1
                continue
            total += 1
            if is_open:
                available += 1
                if in_front:
                    front += 1
    if total == 0 and accessible == 0:
        return None, None, None, None
    return available, total, front, accessible


_SEAT_TYPE_CODES = {
    "standard": "s",
    "recliner": "r",
    "premium": "p",
    "daybed": "b",
    "dbox": "d",
    "wheelchair": "w",
    "companion": "c",
}
SEAT_LAYOUT_CHARS = frozenset(".srpbdwcgs")
SEAT_STATUS_CHARS = frozenset(".012")


def _seat_code(type_id: Any) -> str:
    kind = str(type_id or "").strip().casefold()
    if kind in ("gap", ""):
        return "."
    if kind in _SEAT_TYPE_CODES:
        return _SEAT_TYPE_CODES[kind]
    if "premium" in kind:
        return "p"
    if "recliner" in kind:
        return "r"
    if "daybed" in kind:
        return "b"
    if "wheelchair" in kind:
        return "w"
    if "companion" in kind:
        return "c"
    return "g"


def valid_seat_layout(layout: Any) -> bool:
    """Check the compact layout shape stored on a cache entry or bundle."""
    if not isinstance(layout, dict) or not isinstance(layout.get("rows"), list):
        return False
    total = 0
    for row in layout["rows"]:
        if not isinstance(row, list) or len(row) != 2:
            return False
        label, cells = row
        if not isinstance(label, str) or not isinstance(cells, str) or not cells:
            return False
        if any(ch not in SEAT_LAYOUT_CHARS for ch in cells):
            return False
        total += len(cells)
    return total > 0


def valid_seat_map(layout: Any, status: Any) -> bool:
    """Check a compact seat layout and its flat row-major status string."""
    if not valid_seat_layout(layout) or not isinstance(status, str):
        return False
    total = sum(len(row[1]) for row in layout["rows"])
    return len(status) == total and all(ch in SEAT_STATUS_CHARS for ch in status)


def _valid_seat_map(layout: Any, status: Any) -> bool:
    return valid_seat_map(layout, status)


def hoyts_seat_layout(payload: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Return ``(compact layout, flat status string)`` for a Hoyts seat map.

    ``layout.rows`` holds ``[label, cells]``; cells use one letter per seat
    type (``s`` standard, ``r`` recliner, ``p`` premium, ``b`` daybed,
    ``d`` DBOX, ``w`` wheelchair space, ``c`` companion, ``g`` other, ``.``
    gap). The status string is row-major over the same cells: ``1`` available,
    ``0`` unavailable, ``2`` partly available group, ``.`` gap.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        return None, None
    parsed: list[tuple[str, str, str]] = []
    for row in payload["rows"]:
        raw_seats = row.get("seats") if isinstance(row, dict) else None
        if not isinstance(raw_seats, list):
            continue
        type_chars: list[str] = []
        status_chars: list[str] = []
        for seat in raw_seats:
            if not isinstance(seat, dict):
                continue
            group = seat.get("group")
            if isinstance(group, list) and group:
                items = [x for x in group if isinstance(x, dict)]
                if not items:
                    type_chars.append(".")
                    status_chars.append(".")
                    continue
                opened = [not _flag(x.get("sold")) and not _flag(x.get("unavailable"))
                          for x in items]
                code = _seat_code(items[0].get("typeId"))
                if code == ".":
                    code = "b"
                type_chars.append(code if len(items) == 1 else "b")
                status_chars.append("1" if all(opened) else ("2" if any(opened) else "0"))
                continue
            kind = str(seat.get("typeId") or "").strip().casefold()
            if kind == "gap":
                type_chars.append(".")
                status_chars.append(".")
                continue
            opened = not _flag(seat.get("sold")) and not _flag(seat.get("unavailable"))
            type_chars.append(_seat_code(kind))
            status_chars.append("1" if opened else "0")
        if not type_chars or all(ch == "." for ch in type_chars):
            continue
        while type_chars and type_chars[-1] == ".":
            type_chars.pop()
            status_chars.pop()
        label = str((row or {}).get("name") or "").strip()
        parsed.append((label, "".join(type_chars), "".join(status_chars)))
    if not parsed:
        return None, None
    width = max(len(cells) for _, cells, _ in parsed)
    rows: list[list[str]] = []
    statuses: list[str] = []
    for label, cells, states in parsed:
        pad = width - len(cells)
        rows.append([label, cells + "." * pad])
        statuses.append(states + "." * pad)
    return {"rows": rows}, "".join(statuses)


def imax_seat_layout_map(layout_payload: Any, availability_payload: Any
                         ) -> tuple[dict[str, Any] | None, str | None]:
    """Build a compact layout and status string for an IMAX OCAPI seat map."""
    if not isinstance(layout_payload, dict):
        return None, None
    layout = layout_payload.get("seatLayout")
    if not isinstance(layout, dict):
        return None, None
    if not isinstance(availability_payload, dict):
        return None, None
    seats = availability_payload.get("seatAvailabilities")
    if not isinstance(seats, list) or not seats:
        return None, None
    open_by_id: dict[str, bool] = {}
    for seat in seats:
        if isinstance(seat, dict):
            sid = str(seat.get("seatId") or "")
            if sid:
                open_by_id[sid] = str(seat.get("status") or "").strip().casefold() == "available"
    parsed: list[tuple[str, str, str]] = []
    for area in layout.get("areas") or []:
        if not isinstance(area, dict):
            continue
        area_category = _imax_area_category_number(area.get("areaCategoryId"))
        for row in area.get("rows") or []:
            if not isinstance(row, dict):
                continue
            row_seats = [s for s in row.get("seats") or [] if isinstance(s, dict)]
            if not row_seats:
                continue
            columns: list[tuple[int, dict[str, Any]]] = []
            for index, seat in enumerate(row_seats):
                pos = seat.get("position") if isinstance(seat.get("position"), dict) else {}
                col = pos.get("columnNumber")
                if not isinstance(col, int) or isinstance(col, bool) or col < 1:
                    col = index + 1
                columns.append((col, seat))
            width = max(col for col, _ in columns)
            type_chars = ["."] * width
            status_chars = ["."] * width
            for col, seat in columns:
                kind = str(seat.get("type") or "").strip().casefold()
                if kind == "wheelchair":
                    code = "w"
                elif kind == "companion":
                    code = "c"
                elif area_category == PREMIUM_AREA_CATEGORY:
                    code = "p"
                else:
                    code = "s"
                sid = str(seat.get("id") or "")
                type_chars[col - 1] = code
                status_chars[col - 1] = "1" if open_by_id.get(sid) else "0"
            while type_chars and type_chars[-1] == ".":
                type_chars.pop()
                status_chars.pop()
            if not type_chars:
                continue
            label = str(row.get("label") or "").strip()
            parsed.append((label, "".join(type_chars), "".join(status_chars)))
    if not parsed:
        return None, None
    width = max(len(cells) for _, cells, _ in parsed)
    rows: list[list[str]] = []
    statuses: list[str] = []
    for label, cells, states in parsed:
        pad = width - len(cells)
        rows.append([label, cells + "." * pad])
        statuses.append(states + "." * pad)
    return {"rows": rows}, "".join(statuses)


def _nonneg_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def parse_imax_seat_layout(payload: Any) -> frozenset[str]:
    """Return the seat ids an OCAPI seat layout marks Wheelchair or Companion."""
    if not isinstance(payload, dict):
        return frozenset()
    layout = payload.get("seatLayout")
    if not isinstance(layout, dict):
        return frozenset()
    out: set[str] = set()
    for area in layout.get("areas") or []:
        if not isinstance(area, dict):
            continue
        for row in area.get("rows") or []:
            if not isinstance(row, dict):
                continue
            for seat in row.get("seats") or []:
                if not isinstance(seat, dict):
                    continue
                seat_type = str(seat.get("type") or "").strip().casefold()
                seat_id = str(seat.get("id") or "")
                if seat_id and seat_type in ("wheelchair", "companion"):
                    out.add(seat_id)
    return frozenset(out)


PREMIUM_AREA_CATEGORY = 2  # OCAPI areaCategoryId 0000000002 (IMAX-0000000002)


def _imax_area_category_number(value: Any) -> int | None:
    text = str(value or "").strip().rsplit("-", 1)[-1]
    return int(text) if text.isdigit() else None


def parse_imax_premium_remaining(payload: Any) -> int | None:
    """Return available seats in OCAPI's Premium category, or ``None`` when absent.

    ``areaCategorySummaries`` publishes each area's total and available seats,
    separately from the seat-level ``seatAvailabilities`` list. Premium is
    area category ``0000000002`` (optionally prefixed with ``IMAX-``).
    """
    if not isinstance(payload, dict):
        return None
    areas = payload.get("areaCategorySummaries")
    if not isinstance(areas, list):
        return None
    for area in areas:
        if not isinstance(area, dict):
            continue
        if _imax_area_category_number(area.get("areaCategoryId")) != PREMIUM_AREA_CATEGORY:
            continue
        if payload.get("isSoldOut") is True:
            return 0
        return _nonneg_int(area.get("availableCount"))
    return None


def parse_imax_seat_map(payload: Any, accessible_ids: set[str] | frozenset[str] | None = None
                        ) -> tuple[int | None, int | None, int | None, int | None, int | None]:
    """Return ``(available, total, front_available, accessible_available, premium_available)``.

    ``seatId`` is ``<screen>_<row>_<seat>``; rows 1 and 2 are the front zone.
    ``House`` and other non-``Available`` statuses count as unavailable seats.
    When the seat layout is known, Wheelchair/Companion seats are excluded from
    ordinary ``available``/``total`` and counted separately as accessible.
    Future showtimes may omit the seat-level map and only provide ``summary``
    counts; then front and accessible availability are unknown. Premium seats
    come from ``areaCategorySummaries`` when the provider publishes them.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("seatAvailabilities"), list):
        return None, None, None, None, None
    premium = parse_imax_premium_remaining(payload)
    accessible_set = frozenset(accessible_ids or ())
    seen = valid = available = front = accessible = 0
    for seat in payload["seatAvailabilities"]:
        if not isinstance(seat, dict):
            continue
        seen += 1
        seat_id = str(seat.get("seatId") or "")
        is_available = str(seat.get("status") or "").strip().casefold() == "available"
        if accessible_ids is not None and seat_id in accessible_set:
            if is_available:
                accessible += 1
            continue
        valid += 1
        if is_available:
            available += 1
            parts = seat_id.split("_")
            if len(parts) >= 2 and parts[1] in ("1", "2"):
                front += 1
    if seen > 0:
        return available, valid, front, (accessible if accessible_ids is not None else None), premium
    summary = payload.get("summary")
    if isinstance(summary, dict):
        remaining = _nonneg_int(summary.get("availableCount"))
        total = _nonneg_int(summary.get("totalCount"))
        if payload.get("isSoldOut") is True:
            remaining = 0
        if remaining is not None:
            return remaining, total, None, None, premium
    return None, None, None, None, None


def imax_showtime_catalog(http: Any, day: str, token: str, base: str,
                          site_id: str | None = None
                          ) -> dict[tuple[str, str, str, str], tuple[str, str | None]]:
    """Map showtime target to ``(showtime_id, seat_layout_id)`` for one day."""
    from .adapters.imax import SITE_ID, _base_title, _fetch_day, _local, _text
    from .models import film_key

    site_id = site_id or SITE_ID
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    failures: list[str] = []
    payload = _fetch_day(http, base, day, site_id, headers, failures)
    if not isinstance(payload, dict):
        return {}
    related = payload.get("relatedData") or {}
    films = {row.get("id"): row for row in related.get("films") or [] if isinstance(row, dict)}
    screens = {row.get("id"): _text(row.get("name"))
               for row in related.get("screens") or [] if isinstance(row, dict)}
    index: dict[tuple[str, str, str, str], tuple[str, str | None]] = {}
    for showtime in payload.get("showtimes") or []:
        if not isinstance(showtime, dict):
            continue
        showtime_id = showtime.get("id")
        schedule = showtime.get("schedule") or {}
        start = _local(str(schedule.get("startsAt") or ""))
        film = films.get(showtime.get("filmId")) or {}
        title = _text(film.get("title"))
        if not showtime_id or not start or not title:
            continue
        screen = screens.get(showtime.get("screenId"), "")
        layout_id = str(showtime.get("seatLayoutId") or "").strip() or None
        index[(film_key(_base_title(title)), start.date().isoformat(),
               start.strftime("%H:%M"), screen)] = (str(showtime_id), layout_id)
    return index


def imax_showtime_index(http: Any, day: str, token: str, base: str,
                        site_id: str | None = None) -> dict[tuple[str, str, str, str], str]:
    """Map ``(film_key, local_date, HH:MM, screen)`` to an IMAX showtime id."""
    return {key: value[0] for key, value in imax_showtime_catalog(
        http, day, token, base, site_id).items()}


def build_cache(rows: list[dict[str, Any]], cinemas: list[dict[str, Any]],
                today: date, *, previous: dict[str, Any] | None = None,
                village_hits: dict[str, list[dict[str, Any]]] | None = None,
                observations: dict[str, Observation | tuple[int | None, int | None, int | None, str]] | None = None,
                maps: dict[str, tuple[dict[str, Any], str]] | None = None,
                now: datetime | None = None, ttl_minutes: int = TTL_MINUTES,
                days: int = POPULAR_DAYS, limit: int = POPULAR_LIMIT) -> dict[str, Any]:
    """Merge fresh observations with still-fresh cached entries.

    ``village_hits`` maps a Village cinema_id to its Algolia hits.
    ``observations`` maps session keys to ``(remaining, total, front_remaining,
    accessible_remaining, source)`` for providers with seat maps (the old
    4-tuple without accessible counts is accepted too). A provider missing
    from those maps (fetch failed) keeps its previous fresh entries.
    ``maps`` maps session keys to ``(layout, seat_status)`` from the same
    provider fetch; only entries with a fresh observation keep their map.
    """
    stamp = _now_iso(now)
    now_dt = now or datetime.now(timezone.utc)
    popular = popular_films(rows, today, days=days, limit=limit)
    selected = select_sessions(rows, popular, today, days=days)
    fresh_prev = prune(previous or {}, now_dt, ttl_minutes)["sessions"]
    sessions: dict[str, Any] = {
        key: entry for key, entry in fresh_prev.items() if key in selected
    }

    # The full scrape already knows which sessions the venue marked full.
    for key, row in selected.items():
        entry = sessions.get(key)
        if row.get("sold_out"):
            sessions[key] = {
                "state": "sold_out", "remaining": 0, "total": None,
                "source": "schedule", "fetched_at": stamp,
            }
        elif entry is None:
            sessions[key] = {
                "state": "unknown", "remaining": None, "total": None,
                "source": "schedule", "fetched_at": stamp,
            }

    by_village: dict[str, str] = {}
    for cinema in cinemas:
        if cinema.get("chain") != "Village":
            continue
        cid = (cinema.get("source_ids") or {}).get("village")
        if cid and any(k.startswith(f"{cinema['id']}|") for k in selected):
            by_village[str(cid)] = str(cinema["id"])
    for cid, hits in (village_hits or {}).items():
        if cid not in by_village or not isinstance(hits, list):
            continue
        venue_id = by_village[cid]
        for key, (remaining, source) in _village_observations(hits, venue_id).items():
            if key not in selected:
                continue
            state = classify(remaining)
            if key in sessions and sessions[key].get("state") == "sold_out" and state == "unknown":
                continue
            sessions[key] = {
                "state": state, "remaining": remaining, "total": None,
                "source": source, "fetched_at": stamp,
            }

    for key, observation in (observations or {}).items():
        if key not in selected or not isinstance(observation, (list, tuple)) or len(observation) < 4:
            continue
        premium_remaining: Any = None
        if len(observation) >= 6:
            remaining, total, front_remaining, accessible_remaining, premium_remaining, source = observation[:6]
        elif len(observation) >= 5:
            remaining, total, front_remaining, accessible_remaining, source = observation[:5]
        else:
            remaining, total, front_remaining, source = observation[:4]
            accessible_remaining = None
        remaining = int(remaining) if isinstance(remaining, int) and not isinstance(remaining, bool) else None
        total = int(total) if isinstance(total, int) and not isinstance(total, bool) and total >= 0 else None
        front = (int(front_remaining) if isinstance(front_remaining, int)
                 and not isinstance(front_remaining, bool) and front_remaining >= 0 else None)
        accessible = (int(accessible_remaining) if isinstance(accessible_remaining, int)
                      and not isinstance(accessible_remaining, bool) and accessible_remaining >= 0 else None)
        premium = (int(premium_remaining) if isinstance(premium_remaining, int)
                   and not isinstance(premium_remaining, bool) and premium_remaining >= 0 else None)
        state = classify(remaining, total, front, accessible)
        if state == "unknown":
            continue
        entry = {
            "state": state, "remaining": remaining, "total": total,
            "source": str(source or "unknown"), "fetched_at": stamp,
        }
        if accessible is not None:
            entry["accessible_remaining"] = accessible
        if premium is not None:
            entry["premium_remaining"] = premium
        sessions[key] = entry

    for key, pair in (maps or {}).items():
        if key not in selected or key not in sessions or key not in (observations or {}):
            continue
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        layout, status = pair[0], pair[1]
        if not _valid_seat_map(layout, status):
            continue
        sessions[key]["layout"] = layout
        sessions[key]["seat_status"] = status

    return prune({"schema": 1, "generated_at": stamp, "ttl_minutes": ttl_minutes,
                  "sessions": sessions}, now_dt, ttl_minutes)


def fetch_village(rows: list[dict[str, Any]], cinemas: list[dict[str, Any]],
                  today: date, days: int = POPULAR_DAYS) -> dict[str, list[dict[str, Any]]]:
    """Best-effort Village hit fetch for venues with selected sessions."""
    from .adapters.village import _cinema_hits
    from .http import Http

    popular = popular_films(rows, today, days=days)
    selected = select_sessions(rows, popular, today, days=days)
    out: dict[str, list[dict[str, Any]]] = {}
    http = Http()
    for cinema in cinemas:
        if cinema.get("chain") != "Village":
            continue
        cid = (cinema.get("source_ids") or {}).get("village")
        if not cid or not any(k.startswith(f"{cinema['id']}|") for k in selected):
            continue
        try:
            out[str(cid)] = _cinema_hits(http, str(cid))
        except Exception:                                        # noqa: BLE001
            continue
    return out


HOYTS_SEATS_URL = (
    "https://apim-aea.hoyts.com.au/ticketing-au-live/api/v1/ticket/seats/"
    "{cinema}/{session}/"
)


def fetch_hoyts(rows: list[dict[str, Any]], cinemas: list[dict[str, Any]],
                today: date, days: int = POPULAR_DAYS
                ) -> tuple[dict[str, Observation], dict[str, tuple[dict[str, Any], str]]]:
    """Best-effort Hoyts seat-map fetch for selected sessions with ticket links."""
    from .http import Http

    popular = popular_films(rows, today, days=days)
    selected = select_sessions(rows, popular, today, days=days)
    hoyts_ids = {str(cinema.get("id") or "") for cinema in cinemas
                 if cinema.get("chain") == "Hoyts"}
    out: dict[str, Observation] = {}
    maps: dict[str, tuple[dict[str, Any], str]] = {}
    if not selected or not hoyts_ids:
        return out, maps
    http = Http()
    for key, row in selected.items():
        if str(row.get("cinema_id") or "") not in hoyts_ids:
            continue
        parsed = parse_hoyts_ticket(str(row.get("ticket_url") or ""))
        if not parsed:
            continue
        cinema_id, session_id = parsed
        try:
            payload = http.get_json(
                HOYTS_SEATS_URL.format(cinema=cinema_id, session=session_id), fresh=True
            )
        except Exception:                                        # noqa: BLE001
            continue
        remaining, total, front, accessible = parse_hoyts_seat_map(payload)
        if remaining is None or total is None:
            continue
        out[key] = (remaining, total, front, accessible, "hoyts")
        layout, status = hoyts_seat_layout(payload)
        if layout is not None and status is not None:
            maps[key] = (layout, status)
    return out, maps


def fetch_imax(rows: list[dict[str, Any]], cinemas: list[dict[str, Any]],
               today: date, days: int = POPULAR_DAYS
               ) -> tuple[dict[str, Observation], dict[str, tuple[dict[str, Any], str]]]:
    """Best-effort IMAX OCAPI seat-availability fetch for selected sessions."""
    from .adapters.imax import CONNECT, SITE_ID, ImaxAdapter
    from .http import FetchError, Http

    popular = popular_films(rows, today, days=days)
    selected = select_sessions(rows, popular, today, days=days)
    site_for: dict[str, str] = {}
    for cinema in cinemas:
        if cinema.get("chain") != "IMAX":
            continue
        cid = str(cinema.get("id") or "")
        if not cid or not any(key.startswith(f"{cid}|") for key in selected):
            continue
        site_for[cid] = str((cinema.get("source_ids") or {}).get("imax") or SITE_ID)
    out: dict[str, Observation] = {}
    maps: dict[str, tuple[dict[str, Any], str]] = {}
    if not selected or not site_for:
        return out, maps

    grouped: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for key, row in selected.items():
        cid = str(row.get("cinema_id") or "")
        day = str(row.get("local_date") or "")
        if cid in site_for and day:
            grouped.setdefault(day, []).append((key, row))
    if not grouped:
        return out, maps

    import time

    # The IMAX OCAPI host allows about 50 requests per rolling minute.
    # Pace this local client (one hourly refresh makes ~150 calls) and handle
    # 429 here with a long backoff instead of Http's short generic retries.
    http = Http(max_retries=0)
    http.delay = max(http.delay, 1.5)
    adapter = ImaxAdapter()
    base = f"{CONNECT}/ocapi/v1"
    try:
        token = adapter._token(http)
    except Exception:                                            # noqa: BLE001
        return out, maps

    def auth_headers() -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    def refresh_token() -> bool:
        nonlocal token
        try:
            token = adapter._token(http, force=True)
            return True
        except Exception:                                        # noqa: BLE001
            return False

    def retryable(exc: FetchError) -> bool:
        status = getattr(exc, "status", None)
        return status is None or status in (401, 403, 408, 425, 429) or status >= 500

    def pause(exc: Exception | None, attempt: int) -> None:
        status = getattr(exc, "status", None)
        time.sleep(20 * (attempt + 1) if status == 429 else 0.6 * (attempt + 1))

    def fetch_json(path: str) -> Any:
        for attempt in range(3):
            try:
                return http.get_json(path, headers=auth_headers(), fresh=True)
            except FetchError as exc:
                if exc.status in (401, 403) and attempt < 2 and refresh_token():
                    continue
                if not retryable(exc) or attempt == 2:
                    return None
                pause(exc, attempt)
            except Exception as exc:                             # noqa: BLE001
                if attempt == 2:
                    return None
                pause(exc, attempt)
        return None

    layout_payloads: dict[str, dict[str, Any] | None] = {}

    def layout_payload(layout_id: str | None) -> dict[str, Any] | None:
        if not layout_id:
            return None
        if layout_id not in layout_payloads:
            raw = fetch_json(f"{base}/seat-layouts/{layout_id}")
            layout_payloads[layout_id] = raw if isinstance(raw, dict) else None
        return layout_payloads[layout_id]

    def accessible_seats(layout_id: str | None) -> frozenset[str] | None:
        data = layout_payload(layout_id)
        if data is None:
            return None
        return parse_imax_seat_layout(data) or None

    for day in sorted(grouped):
        for site_id in sorted(set(site_for.values())):
            day_rows = [
                (key, row) for key, row in grouped[day]
                if site_for.get(str(row.get("cinema_id") or "")) == site_id
            ]
            if not day_rows:
                continue
            index: dict[Any, tuple[str, str | None]] | None = None
            for attempt in range(3):
                failure: Exception | None = None
                try:
                    index = imax_showtime_catalog(http, day, token, base, site_id)
                    break
                except FetchError as exc:
                    if exc.status in (401, 403) and refresh_token():
                        continue
                    failure = exc
                    if not retryable(exc) or attempt == 2:
                        break
                except Exception as exc:                         # noqa: BLE001
                    failure = exc
                    if attempt == 2:
                        break
                pause(failure, attempt)
            if not index:
                continue
            for key, row in day_rows:
                target = (
                    str(row.get("film_key") or ""),
                    day,
                    str(row.get("local_time") or "")[:5],
                    str(row.get("screen") or ""),
                )
                showtime = index.get(target)
                if not showtime:
                    continue
                showtime_id, layout_id = showtime
                payload = fetch_json(f"{base}/showtimes/{showtime_id}/seat-availability")
                remaining, total, front, accessible, premium = parse_imax_seat_map(
                    payload, accessible_seats(layout_id)
                )
                if remaining is None or total is None:
                    continue
                out[key] = (remaining, total, front, accessible, premium, "imax")
                layout, status = imax_seat_layout_map(layout_payload(layout_id), payload)
                if layout is not None and status is not None:
                    maps[key] = (layout, status)
    return out, maps


def bundle_rows(cache: dict[str, Any], rows: list[dict[str, Any]],
                cinema_index: dict[str, int], film_index: dict[str, int],
                date_index: dict[str, int]) -> tuple[list[Any], list[int]]:
    """Return (availability row table, per-screening slot index or -1)."""
    sessions = cache.get("sessions") if isinstance(cache, dict) else {}
    if not isinstance(sessions, dict):
        sessions = {}
    table: list[list[Any]] = []
    slots: list[int] = []
    seen: dict[tuple[str, str, str, str], int] = {}
    for row in rows:
        cid = str(row.get("cinema_id") or "")
        fkey = str(row.get("film_key") or "")
        local_date = str(row.get("local_date") or "")
        local_time = str(row.get("local_time") or "")
        key = session_key(cid, fkey, local_date, local_time)
        entry = sessions.get(key)
        slot = -1
        if isinstance(entry, dict):
            state = entry.get("state")
            code = STATE_CODES.get(state) if isinstance(state, str) else None
            if code is not None and cid in cinema_index and fkey in film_index and local_date in date_index:
                rem = (entry.get("accessible_remaining")
                       if state == "accessible_only" else entry.get("remaining"))
                remaining = int(rem) if isinstance(rem, int) and rem >= 0 else None
                slot = seen.get((key,))
                if slot is None:
                    row = [code, remaining]
                    premium = entry.get("premium_remaining")
                    if (isinstance(premium, int) and not isinstance(premium, bool)
                            and premium >= 0):
                        row.append(premium)
                    table.append(row)
                    slot = len(table) - 1
                    seen[(key,)] = slot
        slots.append(slot)
    return table, slots


def bundle_seat_maps(cache: dict[str, Any], rows: list[dict[str, Any]],
                     cinema_index: dict[str, int], film_index: dict[str, int],
                     date_index: dict[str, int], screen_index: dict[str, int],
                     ) -> dict[str, Any]:
    """Return deduplicated seat layouts and screening-keyed map references.

    A reference key is ``cinema,film,date,minute,screen`` (all bundle indices
    except the minute); this survives the browser dropping past-midnight rows
    on the first day, unlike a screening array position.
    """
    sessions = cache.get("sessions") if isinstance(cache, dict) else {}
    if not isinstance(sessions, dict):
        sessions = {}
    layouts: list[Any] = []
    layout_ids: dict[str, int] = {}
    refs: dict[str, list[Any]] = {}
    for row in rows:
        cid = str(row.get("cinema_id") or "")
        fkey = str(row.get("film_key") or "")
        local_date = str(row.get("local_date") or "")
        local_time = str(row.get("local_time") or "")
        entry = sessions.get(session_key(cid, fkey, local_date, local_time))
        if not isinstance(entry, dict):
            continue
        layout = entry.get("layout")
        status = entry.get("seat_status")
        if not _valid_seat_map(layout, status):
            continue
        ci = cinema_index.get(cid)
        fi = film_index.get(fkey)
        di = date_index.get(local_date)
        si = screen_index.get(str(row.get("screen") or ""))
        try:
            hour, minute = local_time.split(":")[:2]
            when = int(hour) * 60 + int(minute)
        except (TypeError, ValueError):
            continue
        if ci is None or fi is None or di is None or si is None:
            continue
        identity = json.dumps(layout, sort_keys=True, separators=(",", ":"))
        layout_idx = layout_ids.get(identity)
        if layout_idx is None:
            layout_idx = len(layouts)
            layout_ids[identity] = layout_idx
            layouts.append(layout)
        refs[f"{ci},{fi},{di},{when},{si}"] = [layout_idx, status]
    return {"layouts": layouts, "sessions": refs}


def refresh_cache(store: Any, cache_path: Path | str | None = None,
                  now: datetime | None = None, *, fetch: bool = True) -> dict[str, Any]:
    """CLI helper: read store + cache, optionally fetch providers, write cache."""
    now_dt = now or datetime.now(timezone.utc)
    today = now_dt.astimezone(MELBOURNE_TZ).date()
    rows = store.screenings()
    cinemas = store.cinemas()
    previous = load_cache(cache_path)
    hits: dict[str, list[dict[str, Any]]] = {}
    observations: dict[str, Observation] = {}
    maps: dict[str, tuple[dict[str, Any], str]] = {}
    if fetch:
        try:
            hits = fetch_village(rows, cinemas, today)
        except Exception:                                        # noqa: BLE001
            hits = {}
        for fetcher in (fetch_hoyts, fetch_imax):
            try:
                fetched, fetched_maps = fetcher(rows, cinemas, today)
                observations.update(fetched)
                maps.update(fetched_maps)
            except Exception:                                    # noqa: BLE001
                continue
    cache = build_cache(rows, cinemas, today, previous=previous, village_hits=hits,
                        observations=observations, maps=maps, now=now_dt)
    save_cache(cache, cache_path)
    return cache
