"""Village adapter tests: the Algolia primary path and the Flicks fallback."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import urlsplit

from cinemelb.adapters.village import (
    FLICKS_DAYS,
    VillageAdapter,
    _flicks_format,
    _parse_flicks_page,
)
from cinemelb.models import MELBOURNE_TZ

DAY = date(2026, 12, 28)

ARTICLE_DUNE = """
<article class="timetable__article js--timesCard cinema-times__article">
  <div class="cinema-times__left"><div class="cinema-times__image">
    <a href="/movie/dune-part-two"><img src="https://img.example/dune.jpg?t=1"/></a>
  </div></div>
  <div class="cinema-times__content">
    <a href="/movie/dune-part-two/"><h3 class="cinema-times__movie-title">Dune &amp; Part Two</h3></a>
    <small class="cinema__movie-icons">
      <span class="cinema__movie-classification">M</span>
      <div class="cinema__director"><span>Denis Villeneuve</span></div>
    </small>
    <div class="cinema__times-desktop-only"><ul class="times-calendar-times x1">
      <li class="times-calendar-times__el">
        <a class="times-calendar-times__button ga-track" href="https://villagecinemas.com.au/tickets?sessionId=100&amp;cinemaId=303" rel="nofollow" target="_blank" data-action="Dune &amp; Part Two" data-eventjson="{&quot;event&quot;:&quot;showtime_click&quot;}"><span class="times-calendar-times__el__time">10:10 am</span></a>
        <button class="times-calendar__context-window-open"><svg></svg></button>
        <div class="times-calendar__context-window">
          <a class="ga-track" href="https://villagecinemas.com.au/tickets?sessionId=100&amp;cinemaId=303">10:10 am</a>
        </div>
      </li>
      <li class="times-calendar-times__el--with-label times-calendar-times__el">
        <a class="times-calendar-times__button ga-track" href="https://villagecinemas.com.au/tickets?sessionId=101&amp;cinemaId=303"><span class="times-calendar-times__el__time">7:05 pm</span><span class="times-calendar-times__el__label"><span onclick="alert('Gold Class')" title="Gold Class">Gold Class</span></span></a>
      </li>
    </ul>
    <ul class="times-calendar-times mobile">
      <li class="times-calendar-times__el">
        <a class="times-calendar-times__button" href="https://villagecinemas.com.au/tickets?sessionId=100&amp;cinemaId=303"><span class="times-calendar-times__el__time">10:10 am</span></a>
      </li>
    </ul></div>
  </div>
</article>
"""

ARTICLE_DRIVEIN = """
<article class="timetable__article js--timesCard cinema-times__article">
  <div class="cinema-times__content">
    <h3 class="cinema-times__movie-title">Night Drive</h3>
    <div class="cinema__times-desktop-only"><ul class="times-calendar-times x1">
      <li class="times-calendar-times__el--with-label">
        <a class="times-calendar-times__button" href="https://villagecinemas.com.au/tickets?sessionId=200&amp;cinemaId=004"><span class="times-calendar-times__el__time">9:30 pm</span><span class="times-calendar-times__el__label"><span title="Drive-In">Drive-In</span></span></a>
      </li>
    </ul></div>
  </div>
</article>
"""

ARTICLE_BLANK = """
<article class="timetable__article cinema-times__article">
  <h3 class="cinema-times__movie-title">  </h3>
</article>
"""

PAGE = ARTICLE_DUNE + ARTICLE_DRIVEIN + ARTICLE_BLANK


class FlicksParserTests(unittest.TestCase):
    def test_parses_movies_sessions_and_dedupes_mobile_copy(self):
        movies = _parse_flicks_page(PAGE, DAY)
        self.assertEqual([m["title"] for m in movies], ["Dune & Part Two", "Night Drive"])
        dune = movies[0]
        self.assertEqual(dune["rating"], "M")
        self.assertEqual(dune["directors"], ["Denis Villeneuve"])
        self.assertEqual(dune["poster_url"], "https://img.example/dune.jpg?t=1")
        # Two real sessions; the mobile duplicate and context-window copy are skipped.
        self.assertEqual(len(dune["sessions"]), 2)
        self.assertEqual(dune["sessions"][0]["local"], datetime(2026, 12, 28, 10, 10))
        self.assertEqual(dune["sessions"][0]["label"], "")
        self.assertEqual(dune["sessions"][1]["local"], datetime(2026, 12, 28, 19, 5))
        self.assertEqual(dune["sessions"][1]["label"], "Gold Class")
        self.assertEqual(
            dune["sessions"][0]["ticket_url"],
            "https://villagecinemas.com.au/tickets?sessionId=100&cinemaId=303",
        )
        drivein = movies[1]
        self.assertEqual(drivein["rating"], "")
        self.assertEqual(drivein["poster_url"], "")
        self.assertEqual(drivein["sessions"][0]["local"], datetime(2026, 12, 28, 21, 30))

    def test_format_mapping(self):
        self.assertEqual(_flicks_format("Gold Class"), ("Gold Class", []))
        self.assertEqual(_flicks_format("Vmax"), ("Vmax", []))
        self.assertEqual(_flicks_format("Vpremium"), ("Vpremium", []))
        self.assertEqual(_flicks_format("Drive-In"), ("Drive-in", []))
        self.assertEqual(_flicks_format(""), ("", []))
        self.assertEqual(_flicks_format("Standard"), ("", []))
        self.assertEqual(_flicks_format("Daybed Recliner Vmax"), ("Vmax", ["Daybed Recliner Vmax"]))
        self.assertEqual(_flicks_format("Recliner"), ("", ["Recliner"]))


class FakeHttp:
    """Serves either a healthy Village index or a blocked one + Flicks pages."""

    def __init__(self, *, index_hits=None, index_error=None, day_html=None, fail_days=()):
        self.index_hits = index_hits or []
        self.index_error = index_error
        self.day_html = day_html if day_html is not None else {}
        self.fail_days = set(fail_days)
        self.urls: list[str] = []
        self.headers_seen: list[dict] = []

    def get_json(self, url, **kw):
        if self.index_error is not None:
            raise self.index_error
        return {"hits": self.index_hits, "nbHits": len(self.index_hits)}

    def get(self, url, **kw):
        self.urls.append(url)
        self.headers_seen.append(dict(kw.get("headers") or {}))
        day = urlsplit(url).path.rstrip("/").split("/")[-1]
        if day in self.fail_days:
            raise RuntimeError("flicks day failed")
        return SimpleNamespace(text=self.day_html.get(day, ""))


def _today_days(n):
    today = datetime.now(MELBOURNE_TZ).date()
    return [(today + timedelta(days=i)).isoformat() for i in range(n)]


class VillageFallbackTests(unittest.TestCase):
    def setUp(self):
        self.adapter = VillageAdapter()
        self.cinema = {
            "id": "village-crown",
            "flicks_slug": "village-cinemas-crown",
            "source_ids": {"village": "303"},
        }

    def test_primary_index_is_used_when_reachable(self):
        hit = {
            "showtime": "2026-12-28T10:10:00.000000+11:00",
            "sessionId": 1,
            "seatsAvailable": 10,
            "movie": {"title": "Dune & Part Two", "classification": {"description": "M"}},
        }
        http = FakeHttp(index_hits=[hit])
        out = self.adapter.fetch(self.cinema, http)
        self.assertEqual(out.error, "")
        self.assertEqual(len(out.screenings), 1)
        self.assertEqual(out.screenings[0].format, "")
        self.assertTrue(out.screenings[0].ticket_url.startswith("https://villagecinemas.com.au/order/seats"))
        self.assertEqual(http.urls, [])

    def test_fallback_reads_flicks_when_index_is_blocked(self):
        days = _today_days(FLICKS_DAYS)
        today = datetime.now(MELBOURNE_TZ).date()
        http = FakeHttp(
            index_error=RuntimeError("villagecinemas.com.au -> 403"),
            day_html={days[0]: PAGE},
        )
        out = self.adapter.fetch(self.cinema, http)
        self.assertEqual(out.error, "")
        self.assertIn("Flicks fallback", out.note)
        self.assertFalse(out.partial)
        self.assertEqual(len(http.urls), FLICKS_DAYS)
        self.assertIn(f"/cinema/sessions/village-cinemas-crown/{days[0]}/", http.urls[0])
        self.assertTrue(all(h.get("is-ajax-call") == "yes" for h in http.headers_seen))
        self.assertEqual([f.title for f in out.films], ["Dune & Part Two", "Night Drive"])
        self.assertEqual(len(out.screenings), 3)
        first = out.screenings[0]
        self.assertEqual(first.source, "village")
        self.assertEqual(first.cinema_id, "village-crown")
        self.assertEqual(first.film_key, "dune-and-part-two")
        self.assertEqual(
            first.starts_at,
            datetime(today.year, today.month, today.day, 10, 10, tzinfo=MELBOURNE_TZ).astimezone(first.starts_at.tzinfo),
        )
        self.assertEqual(first.ticket_url, "https://villagecinemas.com.au/tickets?sessionId=100&cinemaId=303")
        formats = sorted({s.format for s in out.screenings})
        self.assertEqual(formats, ["", "Drive-in", "Gold Class"])

    def test_partial_fallback_flags_failed_days(self):
        days = _today_days(FLICKS_DAYS)
        http = FakeHttp(
            index_error=RuntimeError("blocked"),
            day_html={days[0]: PAGE},
            fail_days={days[3]},
        )
        out = self.adapter.fetch(self.cinema, http)
        self.assertEqual(out.error, "")
        self.assertTrue(out.partial)
        self.assertIn("Flicks day page(s) failed", out.note)
        self.assertEqual(len(out.screenings), 3)

    def test_missing_slug_reports_index_error_only(self):
        cinema = {"id": "village-x", "source_ids": {"village": "999"}}
        http = FakeHttp(index_error=RuntimeError("villagecinemas.com.au -> 403"))
        out = self.adapter.fetch(cinema, http)
        self.assertIn("session query failed", out.error)
        self.assertNotIn("flicks", out.error.lower())
        self.assertEqual(http.urls, [])

    def test_both_paths_failing_reports_both(self):
        http = FakeHttp(index_error=RuntimeError("villagecinemas.com.au -> 403"), fail_days=_today_days(FLICKS_DAYS))
        out = self.adapter.fetch(self.cinema, http)
        self.assertIn("session query failed", out.error)
        self.assertIn("flicks fallback failed", out.error)
        self.assertEqual(out.screenings, [])


if __name__ == "__main__":
    unittest.main()
