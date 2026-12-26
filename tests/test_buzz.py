"""Popularity signals: the Flicks parse, the blend, and the new window."""

import unittest
from datetime import date, timedelta

from cinemelb import buzz

TODAY = date(2026, 12, 5)

PAGE = """
<h2>The Flicks 10</h2>
<div class="slide" data-slide-index="0">
  <a href="/movie/alpha/">Alpha</a>
</div>
<div class="slide" data-slide-index="1">
  <a href="/movie/beta/">Beta</a>
</div>
<h2>All movies</h2>
<ul>
  <li><a href="/movie/beta/">Beta</a></li>
  <li><a href="/movie/gamma-2026/">Gamma</a></li>
</ul>
"""


def film(key, title, release=""):
    return {"key": key, "title": title, "release_date": release}


def screening(key, cinema, day):
    return {"film_key": key, "cinema_id": cinema, "local_date": day}


class TestParse(unittest.TestCase):
    def test_sections_split_into_chart_and_new(self):
        parsed = buzz.parse_page(PAGE)
        self.assertEqual(parsed["chart"], ["alpha", "beta"])
        self.assertEqual(parsed["new"], ["beta", "gamma-2026"])

    def test_a_full_listing_is_not_a_new_collection(self):
        many = "".join(f'<a href="/movie/f{i}/">f{i}</a>'
                       for i in range(buzz.COLLECTION_MAX + 1))
        parsed = buzz.parse_page(f"<h2>All movies</h2>{many}")
        self.assertEqual(parsed["new"], [])

    def test_page_without_sections_is_empty(self):
        self.assertEqual(buzz.parse_page("<p>maintenance</p>"),
                         {"chart": [], "new": []})


class TestMatching(unittest.TestCase):
    def test_exact_title_match(self):
        index = buzz._by_title([film("a", "Behemoth!")])
        self.assertEqual(buzz.match_slug("behemoth", index), "a")

    def test_trailing_year_is_ignored(self):
        index = buzz._by_title([film("a", "Look Back")])
        self.assertEqual(buzz.match_slug("look-back-2026", index), "a")

    def test_studio_prefix_falls_back_to_whole_word(self):
        index = buzz._by_title([film("a", "Disney's Hexed")])
        self.assertEqual(buzz.match_slug("hexed", index), "a")

    def test_unrelated_slug_matches_nothing(self):
        index = buzz._by_title([film("a", "Behemoth!")])
        self.assertIsNone(buzz.match_slug("zootopia-2", index))


class TestTrending(unittest.TestCase):
    def setUp(self):
        self.films = [film("wide", "Wide"), film("mid", "Mid"),
                      film("event", "Event"), film("chart", "Chart")]
        rows = []
        for cinema in range(6):
            rows.append(screening("wide", f"c{cinema}", TODAY))
        for cinema in range(4):
            rows.append(screening("mid", f"c{cinema}", TODAY))
        # One-off event at a single venue: must not rank.
        rows.append(screening("event", "c0", TODAY))
        for cinema in range(3):
            rows.append(screening("chart", f"c{cinema}", TODAY))
        self.rows = rows

    def test_breadth_outranks_narrower_films(self):
        ranks = buzz.trending(self.rows, self.films, {}, today=TODAY, limit=5)
        self.assertEqual(ranks["wide"], 1)
        self.assertEqual(ranks["mid"], 2)

    def test_single_venue_event_never_ranks(self):
        ranks = buzz.trending(self.rows, self.films, {}, today=TODAY, limit=5)
        self.assertNotIn("event", ranks)

    def test_chart_position_lifts_a_narrow_film(self):
        without = buzz.trending(self.rows, self.films, {}, today=TODAY, limit=5)
        charted = buzz.trending(self.rows, self.films,
                               {"chart": ["chart"]}, today=TODAY, limit=5)
        self.assertGreater(without["chart"], charted["chart"])

    def test_sessions_outside_the_window_do_not_count(self):
        rows = [screening("mid", f"c{i}", TODAY + timedelta(days=30))
                for i in range(5)]
        ranks = buzz.trending(rows, self.films, {}, today=TODAY)
        self.assertEqual(ranks, {})

    def test_ranks_are_a_gapless_prefix(self):
        ranks = buzz.trending(self.rows, self.films, {}, today=TODAY)
        self.assertEqual(sorted(ranks.values()), list(range(1, len(ranks) + 1)))

    def test_limit_fifteen_ranks_and_collect_forwards_it(self):
        films = [film(f"f{i}", f"Film {i}") for i in range(16)]
        rows = [screening(f"f{i}", f"c{c}", TODAY)
                for i in range(16) for c in range(3)]
        ranks = buzz.trending(rows, films, {}, today=TODAY, limit=15)
        self.assertEqual(len(ranks), 15)
        self.assertEqual(sorted(ranks.values()), list(range(1, 16)))
        out = buzz.collect(films, rows, {}, today=TODAY, limit=15)
        self.assertEqual(len(out["trending"]), 15)
        self.assertEqual(sorted(out["trending"].values()), list(range(1, 16)))


class TestNew(unittest.TestCase):
    def test_flicks_collection_marks_new(self):
        keys = buzz.new_keys([film("a", "Alpha")],
                             {"new": ["alpha-2026"]}, today=TODAY)
        self.assertEqual(keys, {"a"})

    def test_release_date_within_the_window_is_new(self):
        films = [film("a", "A", TODAY.isoformat()),
                 film("b", "B", (TODAY - timedelta(days=40)).isoformat())]
        self.assertEqual(buzz.new_keys(films, {}, today=TODAY), {"a"})

    def test_a_chain_date_never_overrides_flicks(self):
        """A booking date is not a release: revivals carry this week's date.

        On 2026-12-05 chain dates marked "Home Alone (1990)" new, while the
        curated Flicks collection excluded it. Flicks wins whenever it answers.
        """
        films = [film("alpha", "Alpha"),
                 film("revival", "Home Alone (1990)", TODAY.isoformat())]
        keys = buzz.new_keys(films, {"new": ["alpha"]}, today=TODAY)
        self.assertEqual(keys, {"alpha"})

    def test_pre_sale_beyond_the_window_is_not_new(self):
        films = [film("a", "A", (TODAY + timedelta(days=60)).isoformat())]
        self.assertEqual(buzz.new_keys(films, {}, today=TODAY), set())

    def test_collect_reports_both_signals(self):
        out = buzz.collect([film("a", "Alpha")],
                           [screening("a", f"c{i}", TODAY) for i in range(3)],
                           {"chart": ["alpha"], "new": ["alpha"]},
                           today=TODAY)
        self.assertEqual(out["trending"], {"a": 1})
        self.assertEqual(out["new"], ["a"])
        self.assertEqual(out["chart"], ["alpha"])


if __name__ == "__main__":
    unittest.main()
