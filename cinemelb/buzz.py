"""Popularity signals from Flicks' Melbourne page.

The "Trending" badge needs evidence of current demand, not all-time fame. Two
signals are combined:

* **Local demand** — how many venues show a film in the next seven days and how
  often it screens there. This is measured from the scrape itself and needs no
  network.
* **The Flicks 10** — Flicks' editorially ordered top ten for the Melbourne
  inner region, parsed from its server-rendered now-playing page. The page also
  carries a "new this week" collection (``?collection=7``), which is the honest
  weekly-opening signal that a release date cannot supply: the database keeps
  no history, and most independent titles publish no release date at all.

Both are optional. When Flicks is unreachable the ranking degrades to local
demand alone, and the "new" flag falls back to chain release dates within a
week either side of today (a fallback of last resort: a chain date is when a
booking item opens, so it also dates revivals and anniversary screenings).

The page is fetched once per refresh and cached in ``data/buzz.json``; it is
robots-allowed (``/now-playing/`` is not in any disallow rule) and carries the
``use=reference`` content signal.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .config import DATA_DIR
from .models import MELBOURNE_TZ, normalise_title

FLICKS_URL = "https://www.flicks.com.au/now-playing/melbourne-city-inner/"
CACHE_PATH = DATA_DIR / "buzz.json"
CACHE_TTL = timedelta(hours=6)

#: A chart is ten slides; a collection page lists the week's openings. If the
#: second list is a full listing (Flicks changed its query handling), treat it
#: as no signal rather than tagging a hundred films "new".
COLLECTION_MAX = 40

_H2 = re.compile(r"<h2[^>]*>(.*?)</h2>", re.S | re.I)
_SLUG = re.compile(r'href="/(?:movie|tv)/([a-z0-9-]+)/"')
_TAGS = re.compile(r"<[^>]+>")


def parse_page(html: str) -> dict[str, list[str]]:
    """Split the page into its chart and new-this-week slug lists.

    Section headings are the only reliable boundary: the slides themselves have
    no rank markup, so document order is the ranking.
    """
    chart: list[str] = []
    collection: list[str] = []
    parts = _H2.split(html)
    for i in range(1, len(parts) - 1, 2):
        heading = _TAGS.sub("", parts[i]).strip().lower()
        body = parts[i + 1]
        slugs: list[str] = []
        for slug in _SLUG.findall(body):
            if slug not in slugs:
                slugs.append(slug)
        if "flicks 10" in heading or "top 10" in heading:
            chart = slugs
        elif "all movies" in heading and 0 < len(slugs) <= COLLECTION_MAX:
            collection = slugs
    return {"chart": chart, "new": collection}


def _read(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def _fresh(data: dict[str, Any]) -> bool:
    try:
        stamp = datetime.fromisoformat(str(data.get("fetched_at")))
    except ValueError:
        return False
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - stamp < CACHE_TTL


def load(
    *,
    path: Path | None = None,
    refresh: bool = False,
    http: Any | None = None,
) -> dict[str, Any]:
    """Chart and new-this-week slugs, from cache or a single page fetch.

    Never raises: a network failure returns the stale cache when one exists,
    otherwise empty lists, so an export or a query still works offline.
    """
    path = Path(path or CACHE_PATH)
    cached = _read(path)
    if cached and not refresh and _fresh(cached):
        return cached

    try:
        if http is None:
            from .http import Http

            http = Http()
        html = http.get(FLICKS_URL + "?collection=7").text
        parsed = parse_page(html)
        if not parsed["chart"] and not parsed["new"]:
            raise ValueError("no chart sections on the Flicks page")
        data = {
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": FLICKS_URL + "?collection=7",
            **parsed,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
        return data
    except Exception:                                       # noqa: BLE001
        return cached or {"chart": [], "new": []}


_YEAR = re.compile(r"\s+(?:19|20)\d\d$")


def _no_year(text: str) -> str:
    return _YEAR.sub("", text)


def _by_title(films: Iterable[dict[str, Any]]) -> dict[str, list[str]]:
    index: dict[str, list[str]] = defaultdict(list)
    for film in films:
        title = normalise_title(str(film.get("title") or ""))
        if not title:
            continue
        index[title].append(film["key"])
        bare = _no_year(title)
        if bare != title:
            index[bare].append(film["key"])
    return index


def match_slug(
    slug: str,
    index: dict[str, list[str]],
    weight: dict[str, int] | None = None,
) -> str | None:
    """Map a Flicks slug to a catalogue key.

    Exact normalised-title matches win. Flicks drops studio prefixes and the
    trailing year ("Disney's Hexed" is ``hexed``, "Look Back" is
    ``look-back-2026``), so a whole-word prefix/suffix match is the fallback.
    When two catalogue rows fit — a film and its event-screening twin — the one
    with more sessions is the general release.
    """
    want = _no_year(normalise_title(slug.replace("-", " ")))
    if not want:
        return None
    keys = list(index.get(want) or [])
    if not keys and len(want) >= 4:
        for norm, candidates in index.items():
            if norm.startswith(want + " ") or norm.endswith(" " + want):
                keys.extend(candidates)
    if not keys:
        return None
    weight = weight or {}
    return max(keys, key=lambda key: (weight.get(key, 0), key))


def _demand(
    screenings: Iterable[dict[str, Any]], *, today: date, days: int
) -> tuple[dict[str, set[str]], Counter]:
    end = today + timedelta(days=days - 1)
    venues: dict[str, set[str]] = defaultdict(set)
    sessions: Counter = Counter()
    for row in screenings:
        day = row["local_date"]
        if isinstance(day, str):
            try:
                day = date.fromisoformat(day)
            except ValueError:
                continue
        if not today <= day <= end:
            continue
        venues[row["film_key"]].add(row["cinema_id"])
        sessions[row["film_key"]] += 1
    return venues, sessions


def trending(
    screenings: Iterable[dict[str, Any]],
    films: Iterable[dict[str, Any]],
    buzz: dict[str, Any] | None,
    *,
    today: date,
    days: int = 7,
    limit: int = 5,
    min_venues: int = 3,
) -> dict[str, int]:
    """Film key -> rank 1..limit.

    ``0.75 * local + 0.25 * chart``: local demand is 80% venue breadth and 20%
    session density over the next ``days``; the chart term is 1.0 at #1 and 0.1
    at #10. A film must screen at ``min_venues`` cinemas to qualify, so a
    one-off event cannot rank ahead of a wide release.
    """
    venues, sessions = _demand(screenings, today=today, days=days)
    if not venues:
        return {}
    films = list(films)
    max_venues = max(len(v) for v in venues.values()) or 1
    max_sessions = max(sessions.values()) or 1

    index = _by_title(films)
    chart = (buzz or {}).get("chart") or []
    chart_rank = {}
    for position, slug in enumerate(chart, 1):
        key = match_slug(slug, index, sessions)
        if key and key not in chart_rank:
            chart_rank[key] = position

    scores: dict[str, float] = {}
    for key, shown_at in venues.items():
        if len(shown_at) < min_venues:
            continue
        local = 0.8 * len(shown_at) / max_venues + 0.2 * sessions[key] / max_sessions
        rank = chart_rank.get(key)
        scores[key] = 0.75 * local + (0.25 * (11 - rank) / 10 if rank else 0.0)

    order = sorted(
        scores,
        key=lambda key: (-scores[key], -len(venues[key]), -sessions[key], key),
    )
    return {key: position for position, key in enumerate(order[:limit], 1)}


def new_keys(
    films: Iterable[dict[str, Any]],
    buzz: dict[str, Any] | None,
    *,
    today: date,
    window_days: int = 7,
) -> set[str]:
    """Film keys for this week's openings.

    Flicks' weekly collection is the signal. A chain's ``releaseDate`` is not a
    film's release: it is the date that booking item opens, so a Christmas
    revival or an anniversary screening carries this week's date too. On
    2026-12-05 that marked "Home Alone (1990)" and "The Polar Express 3D" as
    new, while Flicks — which curates the collection by hand — excluded both.
    Chain dates are therefore only a fallback for when the page yields no
    collection at all, and the badge would otherwise vanish.
    """
    films = list(films)
    index = _by_title(films)
    keys: set[str] = set()
    for slug in (buzz or {}).get("new") or []:
        key = match_slug(slug, index)
        if key:
            keys.add(key)
    if keys:
        return keys

    start = today - timedelta(days=window_days)
    end = today + timedelta(days=window_days)
    for film in films:
        raw = str(film.get("release_date") or "")[:10]
        try:
            released = date.fromisoformat(raw)
        except ValueError:
            continue
        if start <= released <= end:
            keys.add(film["key"])
    return keys


def collect(
    films: Iterable[dict[str, Any]],
    screenings: Iterable[dict[str, Any]],
    buzz: dict[str, Any] | None,
    *,
    today: date | None = None,
    days: int = 7,
    limit: int = 5,
) -> dict[str, Any]:
    """The build-time bundle of both signals, for export and the CLI."""
    today = today or datetime.now(MELBOURNE_TZ).date()
    films = list(films)
    screenings = list(screenings)
    ranks = trending(screenings, films, buzz, today=today, days=days, limit=limit)
    newest = new_keys(films, buzz, today=today)
    return {
        "trending": ranks,
        "new": sorted(newest),
        "chart": [film for film in (buzz or {}).get("chart") or []],
        "flicks_new": [film for film in (buzz or {}).get("new") or []],
    }
