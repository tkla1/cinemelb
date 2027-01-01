"""Flicks fallback tests for Sun and FoMo, whose own feeds block CI runners."""

from __future__ import annotations

import re
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from cinemelb.adapters.flicks import FLICKS_DAYS, FlicksAdapter
from cinemelb.adapters.generic_html import GenericHtmlAdapter
from cinemelb.adapters.sun import SunAdapter
from cinemelb.models import MELBOURNE_TZ

PAGE = """
<article class="timetable__article js--timesCard cinema-times__article">
  <div class="cinema-times__content">
    <h3 class="cinema-times__movie-title">Dune &amp; Part Two</h3>
    <span class="cinema__movie-classification">M</span>
    <div class="cinema__times-desktop-only"><ul class="times-calendar-times x1">
      <li class="times-calendar-times__el">
        <a class="times-calendar-times__button ga-track" href="https://www.movietkts.com.au/Sun-Theatre-Yarraville/S26DUNE/2026-12-30/10:10am/Grand"><span class="times-calendar-times__el__time">10:10 am</span></a>
      </li>
      <li class="times-calendar-times__el--with-label times-calendar-times__el">
        <a class="times-calendar-times__button ga-track" href="https://fomocinemas.com.au/movie-details/0001000679"><span class="times-calendar-times__el__time">7:05 pm</span><span class="times-calendar-times__el__label">Gold Class</span></a>
      </li>
    </ul></div>
  </div>
</article>
"""

SUN_BLOCKED = (
    "<html><body><div class='wpcinema_movie'>"
    "<h3 class='movietitle'><a href='/movie'>Dune</a></h3>"
    "<div style='clear:both;'></div></div></body></html>"
)

SUN_PAGE = (
    "<div class='wpcinema_movie'>"
    "<h3 class='movietitle'><a href='/movie'>Dune</a></h3>"
    "<span title='Click to book for 7:00pm session [in Grand]' "
    "class='wpcinema_session_available'><a href='https://www.movietkts.com.au/"
    "Sun-Theatre-Yarraville/S26DUNE/2026-12-30/7:00pm/Grand'>7:00pm</a></span>"
    "<div style='clear:both;'></div></div>"
)


class FakeHttp:
    """Sun/FoMo feed controlled by flags; Flicks serves PAGE when asked."""

    def __init__(
        self,
        *,
        sun_html: str = SUN_BLOCKED,
        sun_pages: list[str] | None = None,
        sun_error: bool = False,
        fomo_error: Exception | None = None,
        fomo_payload: dict | None = None,
        flicks_error: bool = False,
    ):
        self.sun_html = sun_html
        self.sun_pages = sun_pages
        self.sun_error = sun_error
        self.fomo_error = fomo_error
        self.fomo_payload = fomo_payload if fomo_payload is not None else {"data": []}
        self.flicks_error = flicks_error
        self.flicks_urls: list[str] = []

    def get(self, url, **kw):
        if "suntheatre.com.au" in url:
            if self.sun_error:
                raise RuntimeError("sun blocked")
            if self.sun_pages is not None:
                m = re.search(r"wp-cinema-day=(\d+)", url)
                return SimpleNamespace(text=self.sun_pages[int(m.group(1)) if m else 0])
            return SimpleNamespace(text=self.sun_html)
        if "flicks.com.au" in url:
            self.flicks_urls.append(url)
            if self.flicks_error:
                raise RuntimeError("flicks down")
            return SimpleNamespace(text=PAGE)
        raise AssertionError(f"unexpected url {url}")

    def get_json(self, url, **kw):
        if self.fomo_error is not None:
            raise self.fomo_error
        return self.fomo_payload


class FlicksAdapterTests(unittest.TestCase):
    cinema = {
        "id": "dromana-drive-in",
        "name": "Dromana 3 Drive-In",
        "flicks_slug": "dromana-drive-in",
    }

    def test_reads_flicks_sessions_for_venue(self):
        http = FakeHttp()
        out = FlicksAdapter().fetch(self.cinema, http)
        self.assertEqual(out.error, "")
        self.assertEqual(len(http.flicks_urls), FLICKS_DAYS)
        self.assertIn("/cinema/sessions/dromana-drive-in/", http.flicks_urls[0])
        self.assertEqual(len(out.screenings), FLICKS_DAYS * 2)
        self.assertEqual(out.screenings[0].source, "flicks")
        self.assertEqual(out.screenings[0].cinema_id, "dromana-drive-in")
        today = datetime.now(MELBOURNE_TZ).date()
        self.assertEqual(out.covered_through, today + timedelta(days=FLICKS_DAYS - 1))

    def test_missing_slug_is_an_error_without_requests(self):
        http = FakeHttp()
        out = FlicksAdapter().fetch(dict(self.cinema, flicks_slug=""), http)
        self.assertEqual(out.error, "missing flicks_slug")
        self.assertEqual(http.flicks_urls, [])


class SunFallbackTests(unittest.TestCase):
    cinema = {
        "id": "sun-theatre-yarraville",
        "name": "Sun Theatre",
        "website": "https://suntheatre.com.au",
        "flicks_slug": "sun-theatre-yarraville",
    }

    def test_empty_wpcinema_pages_fall_back_to_flicks(self):
        http = FakeHttp()
        out = SunAdapter().fetch(self.cinema, http)
        self.assertEqual(out.error, "")
        self.assertIn("no bookable sessions", out.note)
        self.assertIn("sessions from Flicks fallback", out.note)
        self.assertEqual(len(http.flicks_urls), FLICKS_DAYS)
        self.assertIn("/cinema/sessions/sun-theatre-yarraville/", http.flicks_urls[0])
        self.assertEqual(len(out.screenings), FLICKS_DAYS * 2)
        self.assertEqual(out.screenings[0].source, "sun")
        self.assertEqual(out.screenings[0].cinema_id, "sun-theatre-yarraville")
        self.assertTrue(out.screenings[0].ticket_url.startswith("https://www.movietkts.com.au/"))
        today = datetime.now(MELBOURNE_TZ).date()
        self.assertEqual(out.covered_through, today + timedelta(days=FLICKS_DAYS - 1))

    def test_primary_wpcinema_sets_seven_day_horizon(self):
        http = FakeHttp(sun_pages=[SUN_PAGE, "", "", "", "", "", ""])
        out = SunAdapter().fetch(self.cinema, http)
        self.assertEqual(out.error, "")
        self.assertEqual(len(out.screenings), 1)
        today = datetime.now(MELBOURNE_TZ).date()
        self.assertEqual(out.covered_through, today + timedelta(days=6))

    def test_unreadable_wpcinema_pages_fall_back_to_flicks(self):
        out = SunAdapter().fetch(self.cinema, FakeHttp(sun_error=True))
        self.assertEqual(out.error, "")
        self.assertIn("could not read any wp-cinema day page", out.note)
        self.assertEqual(len(out.screenings), FLICKS_DAYS * 2)

    def test_both_paths_failing_reports_both(self):
        out = SunAdapter().fetch(
            self.cinema, FakeHttp(sun_error=True, flicks_error=True)
        )
        self.assertIn("could not read any wp-cinema day page", out.error)
        self.assertIn("flicks fallback failed", out.error)
        self.assertEqual(out.screenings, [])

    def test_without_flicks_slug_keeps_empty_note(self):
        cinema = dict(self.cinema, flicks_slug="")
        http = FakeHttp()
        out = SunAdapter().fetch(cinema, http)
        self.assertEqual(out.error, "")
        self.assertEqual(out.screenings, [])
        self.assertEqual(out.note, "wp-cinema day pages contained no bookable sessions")
        self.assertEqual(http.flicks_urls, [])


class FomoFallbackTests(unittest.TestCase):
    cinema = {
        "id": "fomo-cinemas-east-brunswick",
        "name": "FoMo Cinemas",
        "website": "https://fomocinemas.com.au",
        "flicks_slug": "fomo-cinemas-east-brunswick",
    }

    def test_403_falls_back_to_flicks(self):
        http = FakeHttp(fomo_error=RuntimeError("https://api.fomocinemas.com.au -> 403"))
        out = GenericHtmlAdapter().fetch(self.cinema, http)
        self.assertEqual(out.error, "")
        self.assertIn("FoMo API unavailable", out.note)
        self.assertIn("sessions from Flicks fallback", out.note)
        self.assertIsNotNone(out.covered_through)
        self.assertIn("/cinema/sessions/fomo-cinemas-east-brunswick/", http.flicks_urls[0])
        self.assertEqual(len(out.screenings), FLICKS_DAYS * 2)
        self.assertEqual(out.screenings[0].source, "generic_html")
        self.assertEqual(out.screenings[0].cinema_id, "fomo-cinemas-east-brunswick")
        self.assertEqual(
            out.screenings[1].ticket_url,
            "https://fomocinemas.com.au/movie-details/0001000679",
        )

    def test_zero_rows_falls_back_to_flicks(self):
        http = FakeHttp(fomo_payload={"data": []})
        out = GenericHtmlAdapter().fetch(self.cinema, http)
        self.assertEqual(out.error, "")
        self.assertIn("FoMo API returned no sessions", out.note)
        self.assertEqual(len(out.screenings), FLICKS_DAYS * 2)

    def test_without_slug_reports_fomo_error(self):
        cinema = dict(self.cinema, flicks_slug="")
        http = FakeHttp(fomo_error=RuntimeError("403"))
        out = GenericHtmlAdapter().fetch(cinema, http)
        self.assertIn("fomo failed", out.error)
        self.assertIn("403", out.error)
        self.assertEqual(http.flicks_urls, [])

    def test_both_paths_failing_reports_both(self):
        http = FakeHttp(
            fomo_error=RuntimeError("403"), flicks_error=True
        )
        out = GenericHtmlAdapter().fetch(self.cinema, http)
        self.assertIn("fomo failed", out.error)
        self.assertIn("flicks fallback failed", out.error)
        self.assertEqual(out.screenings, [])


if __name__ == "__main__":
    unittest.main()
