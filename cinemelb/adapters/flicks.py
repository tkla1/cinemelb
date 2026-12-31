"""Flicks public-timetable fallback shared by adapters whose own feed is blocked.

Flicks publishes one page per venue per date at
``https://www.flicks.com.au/cinema/sessions/<flicks_slug>/<date>/`` with the
same sessions, formats and ticket links as the cinema itself.  GitHub Actions
runners are sometimes refused by the venues' feeds (Village's WAF, FoMo's
Imunify360 protection, Sun's wp-cinema pages returning no bookable sessions),
while Flicks answers them directly, so those adapters fall back to it.
"""

from __future__ import annotations

import html as htmllib
import re
from datetime import date, datetime, timedelta

from ..http import Http
from ..models import MELBOURNE_TZ, Film, film_key, make_screening
from .base import Adapter, AdapterOutput

FLICKS_BASE = "https://www.flicks.com.au"
#: Flicks publishes sessions one date at a time; walk this many days from
#: today (Melbourne), covering the feeds' usual horizon.
FLICKS_DAYS = 14

_ARTICLE_RE = re.compile(
    r'<article\b[^>]*class="[^"]*timetable__article[^"]*"[^>]*>(.*?)</article>', re.S
)
_TITLE_RE = re.compile(
    r'<h3\b[^>]*class="[^"]*cinema-times__movie-title[^"]*"[^>]*>(.*?)</h3>', re.S
)
_RATING_RE = re.compile(
    r'<span\b[^>]*class="[^"]*cinema__movie-classification[^"]*"[^>]*>(.*?)</span>',
    re.S,
)
_DIRECTOR_RE = re.compile(
    r'<div\b[^>]*class="[^"]*cinema__director[^"]*"[^>]*>(.*?)</div>', re.S
)
_POSTER_RE = re.compile(
    r'<div\b[^>]*class="[^"]*cinema-times__image[^"]*"[^>]*>.*?<img\b[^>]*src="([^"]+)"',
    re.S,
)
_SESSION_RE = re.compile(
    r'<a\b(?=[^>]*class="[^"]*times-calendar-times__button[^"]*")([^>]*)>(.*?)</a>',
    re.S,
)
_HREF_RE = re.compile(r'href="([^"]+)"')
_TIME_RE = re.compile(
    r'<span\b[^>]*class="[^"]*times-calendar-times__el__time[^"]*"[^>]*>(.*?)</span>',
    re.S,
)
_LABEL_RE = re.compile(
    r'<span\b[^>]*class="[^"]*times-calendar-times__el__label[^"]*"[^>]*>(.*?)</span>',
    re.S,
)
_TAG_RE = re.compile(r"<[^>]+>")

_FLICKS_FORMATS = {
    "imax": "IMAX",
    "vmax": "Vmax",
    "gold class": "Gold Class",
    "vpremium": "Vpremium",
    "vjunior": "Vjunior",
    "europa": "Europa",
    "drive in": "Drive-in",
    "4dx": "4DX",
}


def _flicks_text(raw: str) -> str:
    """Visible text of an HTML fragment, whitespace-normalised."""
    return " ".join(htmllib.unescape(_TAG_RE.sub(" ", raw)).split())


def _flicks_local(day: date, value: str) -> datetime | None:
    """Read a Flicks clock time ('10:10 am') onto ``day`` as naive wall-clock."""
    clock = " ".join(value.strip().lower().replace(".", "").split())
    try:
        parsed = datetime.strptime(clock, "%I:%M %p")
    except ValueError:
        return None
    return datetime(day.year, day.month, day.day, parsed.hour, parsed.minute)


def _flicks_format(label: str) -> tuple[str, list[str]]:
    """Map a Flicks experience label to (format, extra attributes)."""
    text = " ".join(label.strip().split())
    if not text:
        return "", []
    key = " ".join(text.lower().replace("-", " ").split())
    if key in ("standard", "general", "digital"):
        return "", []
    if key == "3d":
        return "3D", []
    if key in _FLICKS_FORMATS:
        return _FLICKS_FORMATS[key], []
    words = key.split()
    for token in ("imax", "vmax", "vpremium", "vjunior", "4dx", "europa"):
        if token in words:
            return _FLICKS_FORMATS[token], [text]
    return "", [text]


def _parse_flicks_page(html_text: str, day: date) -> list[dict]:
    """Parse one Flicks date page into movie + session dicts.

    Each returned item is ``{"title", "rating", "poster_url", "directors",
    "sessions": [{"local", "label", "ticket_url"}]}``.  The page repeats each
    session once inside a context-window block whose anchor lacks the
    ``times-calendar-times__button`` class, so only the real buttons are read.
    """
    movies: list[dict] = []
    for article in _ARTICLE_RE.findall(html_text):
        title_match = _TITLE_RE.search(article)
        title = _flicks_text(title_match.group(1)) if title_match else ""
        if not title:
            continue
        rating = _RATING_RE.search(article)
        director = _DIRECTOR_RE.search(article)
        poster = _POSTER_RE.search(article)
        sessions: list[dict] = []
        seen: set[tuple[str, datetime]] = set()
        for tag, body in _SESSION_RE.findall(article):
            href = _HREF_RE.search(tag)
            time_match = _TIME_RE.search(body)
            if not href or not time_match:
                continue
            local = _flicks_local(day, _flicks_text(time_match.group(1)))
            if not local:
                continue
            ticket_url = htmllib.unescape(href.group(1))
            # Desktop and mobile timetables repeat every session; keep one.
            if (ticket_url, local) in seen:
                continue
            seen.add((ticket_url, local))
            label_match = _LABEL_RE.search(body)
            label = _flicks_text(label_match.group(1)) if label_match else ""
            sessions.append(
                {
                    "local": local,
                    "label": label,
                    "ticket_url": ticket_url,
                }
            )
        movies.append(
            {
                "title": title,
                "rating": _flicks_text(rating.group(1)) if rating else "",
                "poster_url": htmllib.unescape(poster.group(1)) if poster else "",
                "directors": (
                    [_flicks_text(director.group(1))] if director else []
                ),
                "sessions": sessions,
            }
        )
    return movies


def _flicks_film(key: str, movie: dict) -> Film:
    return Film(
        key=key,
        title=movie["title"],
        rating=movie["rating"],
        poster_url=movie["poster_url"],
        directors=movie["directors"],
    )


def _flicks_day(http: Http, slug: str, day: date) -> str:
    url = f"{FLICKS_BASE}/cinema/sessions/{slug}/{day.isoformat()}/"
    return http.get(
        url, headers={"Accept": "text/html", "is-ajax-call": "yes"}
    ).text


def collect_flicks(
    slug: str, venue_id: str, source: str, http: Http, out: AdapterOutput | None = None
) -> AdapterOutput:
    """Read a venue's upcoming days from Flicks into ``out``.

    Raises ``RuntimeError`` when every day page failed and nothing was
    delivered; a partial run sets ``out.partial`` and ``out.note``.
    """
    if out is None:
        out = AdapterOutput()
    today = datetime.now(MELBOURNE_TZ).date()
    # Flicks publishes a finite day window; callers use this to avoid treating
    # dates outside the fallback's horizon as vanished from the venue.
    out.covered_through = today + timedelta(days=FLICKS_DAYS - 1)
    films: dict[str, Film] = {}
    failures: list[str] = []
    for offset in range(FLICKS_DAYS):
        day = today + timedelta(days=offset)
        try:
            page = _flicks_day(http, slug, day)
        except Exception as exc:                             # noqa: BLE001
            failures.append(f"{day.isoformat()}: {exc}")
            continue
        for movie in _parse_flicks_page(page, day):
            key = film_key(movie["title"])
            films.setdefault(key, _flicks_film(key, movie))
            for session in movie["sessions"]:
                fmt, attributes = _flicks_format(session["label"])
                out.screenings.append(
                    make_screening(
                        cinema_id=venue_id,
                        film_title=movie["title"],
                        local_naive=session["local"],
                        source=source,
                        fmt=fmt,
                        attributes=attributes,
                        ticket_url=session["ticket_url"],
                        film_key_override=key,
                    )
                )
    out.films.extend(films.values())
    if failures:
        if not out.screenings:
            # Every day page failed: nothing was delivered, so this is a
            # failed venue rather than a partial one.
            raise RuntimeError(
                f"{len(failures)} Flicks day page(s) failed: {failures[0]}"
            )
        out.partial = True
        out.note = f"{len(failures)} Flicks day page(s) failed: {failures[0]}"
    elif not out.screenings:
        out.note = "no upcoming sessions on Flicks"
    return out


class FlicksAdapter(Adapter):
    """Venue whose own site is not parsed and whose timetable lives on Flicks."""

    name = "flicks"

    def fetch(self, cinema: dict, http: Http) -> AdapterOutput:
        slug = str(cinema.get("flicks_slug") or "").strip()
        if not slug:
            return AdapterOutput(error="missing flicks_slug")
        return collect_flicks(slug, str(cinema.get("id", "")), self.name, http)
