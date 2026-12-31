"""Bundle contract: version 3 and the published-alias map."""

import tempfile
import unittest
from datetime import date, datetime, time, timezone
from pathlib import Path

from cinemelb.export import _validate, build_bundle
from cinemelb.models import Cinema, Film, Screening
from cinemelb.store import Store


class TestBundleAliases(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
        self.tmp.close()
        self.store = Store(self.tmp.name)
        self.store.upsert_cinemas([
            Cinema(id="nova", name="Cinema Nova", suburb="Carlton",
                   latitude=-37.7981, longitude=144.9679, metro=True),
        ])
        # The listing publishes "BFF26 Parky"; ingestion cleans it and keeps
        # the published string in aka.
        self.store.upsert_films([
            Film(key="parky", title="BFF26 Parky", aka=["BFF26 Parky"]),
            Film(key="dune", title="Dune: Part Three"),
        ])
        screening = Screening(
            id="s1", cinema_id="nova", film_key="parky",
            film_title="BFF26 Parky",
            starts_at=datetime(2026, 11, 26, 8, 30, tzinfo=timezone.utc),
            local_date=date(2026, 11, 26), local_time=time(19, 30), source="t",
        )
        self.store.replace_screenings("nova", [screening])

    def tearDown(self):
        self.store.close()
        Path(self.tmp.name).unlink(missing_ok=True)

    def test_bundle_v4_ships_aliases(self):
        bundle = build_bundle(self.store, buzz={"chart": [], "new": []})
        self.assertEqual(bundle["version"], 9)
        self.assertIsInstance(film_directors := next(
            row for row in bundle["films"] if row[0] == "parky")[15], list)
        self.assertTrue(all(isinstance(d, str) for d in film_directors))
        self.assertEqual(bundle["aliases"], {"parky": ["BFF26 Parky"]})
        film = next(row for row in bundle["films"] if row[0] == "parky")
        self.assertEqual(film[1], "Parky")

    def test_year_and_retro_come_from_catalog_or_film(self):
        self.store.upsert_films([
            Film(key="old", title="Old Film", year=1985),
            Film(key="new", title="New Film", year=2024),
            Film(key="tagged", title="Tagged Film", year=2024,
                 genres=["Retrospective"]),
        ])
        self.store.replace_screenings("nova", [
            Screening(
                id=f"s-{key}", cinema_id="nova", film_key=key,
                film_title=title,
                starts_at=datetime(2026, 12, 28, 8, 30, tzinfo=timezone.utc),
                local_date=date(2026, 12, 28), local_time=time(19, 30),
                source="t",
            )
            for key, title in (
                ("parky", "BFF26 Parky"),
                ("old", "Old Film"),
                ("new", "New Film"),
                ("tagged", "Tagged Film"),
                ("dune", "Dune: Part Three"),
            )
        ])
        bundle = build_bundle(
            self.store,
            catalog={
                "parky": {"genres": ["Drama"], "directors": [],
                          "year": 1999, "retro": True},
                "new": {"genres": [], "directors": [],
                        "year": 2004, "retro": True},
            },
        )
        rows = {row[0]: row for row in bundle["films"]}
        self.assertEqual(rows["parky"][2], 1999)
        self.assertIs(rows["parky"][16], True)
        self.assertEqual(rows["old"][2], 1985)
        self.assertIs(rows["old"][16], True)
        # The catalog's canonical IMDb year outranks the venue's listing year.
        self.assertEqual(rows["new"][2], 2004)
        self.assertIs(rows["new"][16], True)
        self.assertIs(rows["tagged"][16], True)
        self.assertIs(rows["dune"][16], False)
        broken = dict(bundle)
        broken["films"] = [list(row) for row in bundle["films"]]
        broken["films"][0][16] = "yes"
        with self.assertRaises(SystemExit):
            _validate(broken)

    def test_alias_equal_to_title_is_dropped(self):
        self.store.upsert_films([Film(key="dune", title="Dune: Part Three",
                                      aka=["Dune: Part Three"])])
        bundle = build_bundle(self.store)
        self.assertNotIn("dune", bundle["aliases"])

    def test_dangling_alias_fails_validation(self):
        bundle = build_bundle(self.store)
        broken = dict(bundle)
        broken["aliases"] = {"not-a-film": ["BFF26 Nowhere"]}
        with self.assertRaises(SystemExit):
            _validate(broken)

    def test_empty_alias_value_fails_validation(self):
        bundle = build_bundle(self.store)
        broken = dict(bundle)
        broken["aliases"] = {"parky": [""]}
        with self.assertRaises(SystemExit):
            _validate(broken)

    def test_chain_and_independent_tags_are_derived(self):
        self.store.upsert_cinemas([
            Cinema(id="palace", name="Palace Como", chain="Palace"),
            Cinema(id="metro", name="Metro Boronia", chain="Metro",
                   tags=["independent"]),
            Cinema(id="nova", name="Cinema Nova", chain=""),
            Cinema(id="imax", name="IMAX Melbourne", chain="IMAX"),
        ])
        bundle = build_bundle(self.store)
        tags = {row[0]: row[5] for row in bundle["cinemas"]}
        self.assertNotIn("independent", tags["Palace Como"])
        self.assertNotIn("independent", tags["IMAX Melbourne"])
        self.assertIn("independent", tags["Metro Boronia"])
        self.assertIn("independent", tags["Cinema Nova"])
        # A hand-written tag and the derived one must not duplicate.
        self.assertEqual(tags["Metro Boronia"].count("independent"), 1)

    def test_rating_links_are_sanitised(self):
        bundle = build_bundle(
            self.store,
            ratings={
                "parky": {
                    "rt": 90,
                    "rt_url": "javascript:alert(1)",
                    "mc": 70,
                    "mc_url": "data:text/html,<script>alert(1)</script>",
                }
            },
        )
        film = next(row for row in bundle["films"] if row[0] == "parky")
        self.assertEqual(film[13], "")
        self.assertEqual(film[14], "")

    def test_hidden_review_and_low_confidence_rows_export_nothing(self):
        self.store.upsert_films([
            Film(key="venue-film", title="Venue Film",
                 poster_url="https://www.cinemanova.com.au/media/venue.jpg"),
        ])
        self.store.replace_screenings("nova", [
            Screening(
                id=f"hidden-{key}", cinema_id="nova", film_key=key,
                film_title=title,
                starts_at=datetime(2026, 11, 26, 8, 30, tzinfo=timezone.utc),
                local_date=date(2026, 11, 26), local_time=time(19, 30),
                source="t",
            )
            for key, title in (
                ("parky", "BFF26 Parky"),
                ("dune", "Dune: Part Three"),
                ("venue-film", "Venue Film"),
            )
        ])
        bundle = build_bundle(
            self.store,
            ratings={
                "parky": {
                    "imdb_id": "tt0415160", "imdb": 6.2, "rt": 15,
                    "mc": 55, "rt_url": "https://www.rottentomatoes.com/m/old",
                    "mc_url": "https://www.metacritic.com/movie/old",
                    "confidence": "low", "needs_review": True,
                },
                "dune": {
                    "imdb_id": "tt9999999", "imdb": 8.0, "rt": 90,
                    "mc": 80, "rt_url": "https://www.rottentomatoes.com/m/x",
                    "mc_url": "https://www.metacritic.com/movie/x",
                    "confidence": "low", "needs_review": False,
                },
                "venue-film": {
                    "imdb_id": "tt0415160", "imdb": 6.0,
                    "rt_url": "https://www.rottentomatoes.com/m/old",
                    "confidence": "low", "needs_review": True,
                },
            },
            posters={
                "parky": {
                    "url": "https://img/old.jpg",
                    "imdb_id": "tt0415160", "match_method": "ratings-id",
                },
                "dune": {
                    "url": "https://img/dune-old.jpg",
                    "imdb_id": "tt9999999", "match_method": "ratings-id",
                },
                "venue-film": {
                    "url": "https://img/old.jpg",
                    "imdb_id": "tt0415160", "match_method": "ratings-id",
                },
            },
        )
        rows = {row[0]: row for row in bundle["films"]}
        for key in ("parky", "dune"):
            row = rows[key]
            self.assertEqual(row[6], "")
            self.assertEqual(row[9], "")
            self.assertIsNone(row[10])
            self.assertIsNone(row[11])
            self.assertIsNone(row[12])
            self.assertEqual(row[13], "")
            self.assertEqual(row[14], "")
        self.assertEqual(
            rows["venue-film"][6],
            "https://www.cinemanova.com.au/media/venue.jpg",
        )

    def test_mismatched_resolver_cover_is_rejected(self):
        bundle = build_bundle(
            self.store,
            ratings={"parky": {
                "imdb_id": "tt37118301", "imdb": 7.6, "confidence": "high",
                "needs_review": False,
            }},
            posters={"parky": {
                "url": "https://img/old.jpg",
                "imdb_id": "tt0415160",
                "match_method": "ratings-id",
            }},
        )
        row = next(row for row in bundle["films"] if row[0] == "parky")
        self.assertEqual(row[6], "")
        self.assertEqual(row[9], "tt37118301")
        self.assertEqual(row[10], 7.6)

    def test_missing_independent_tag_fails_validation(self):
        bundle = build_bundle(self.store)
        broken = dict(bundle)
        broken["cinemas"] = [list(row) for row in bundle["cinemas"]]
        broken["cinemas"][0][5] = [
            t for t in broken["cinemas"][0][5] if t != "independent"
        ]
        with self.assertRaises(SystemExit):
            _validate(broken)

    def test_trending_and_new_are_shipped(self):
        bundle = build_bundle(
            self.store,
            buzz={"chart": ["parky"], "new": ["parky"]},
        )
        # One venue cannot rank: the badge needs breadth. The new list still
        # records the Flicks weekly opening.
        self.assertEqual(bundle["trending"], {})
        self.assertEqual(bundle["new"], ["parky"])

    def test_dangling_trending_key_fails_validation(self):
        bundle = build_bundle(self.store)
        broken = dict(bundle)
        broken["trending"] = {"not-a-film": 1}
        with self.assertRaises(SystemExit):
            _validate(broken)

    def test_trending_ranks_must_start_at_one(self):
        bundle = build_bundle(self.store)
        broken = dict(bundle)
        broken["trending"] = {"parky": 2}
        with self.assertRaises(SystemExit):
            _validate(broken)

    def test_trending_map_allows_up_to_fifteen_ranks(self):
        self.store.upsert_films([Film(key=f"f{i}", title=f"Film {i}")
                                 for i in range(16)])
        rows = [
            Screening(
                id=f"rank-{i}", cinema_id="nova", film_key=f"f{i}",
                film_title=f"Film {i}",
                starts_at=datetime(2027, 1, 2, 8, 30, tzinfo=timezone.utc),
                local_date=date(2027, 1, 2), local_time=time(19, 30),
                source="t",
            )
            for i in range(16)
        ]
        self.store.replace_screenings("nova", rows)
        bundle = build_bundle(self.store)
        full = dict(bundle)
        full["trending"] = {f"f{i}": i + 1 for i in range(15)}
        _validate(full)
        too_many = dict(bundle)
        too_many["trending"] = {f"f{i}": i + 1 for i in range(16)}
        with self.assertRaises(SystemExit):
            _validate(too_many)

    def test_dangling_new_key_fails_validation(self):
        bundle = build_bundle(self.store)
        broken = dict(bundle)
        broken["new"] = ["not-a-film"]
        with self.assertRaises(SystemExit):
            _validate(broken)

    def test_bundle_carries_usage_snapshot_and_rejects_bad_one(self):
        usage = {
            "source": "github",
            "repo": "tkla1/cinemelb",
            "repo_url": "https://github.com/tkla1/cinemelb",
            "fetched_at": "2026-12-28T23:57:06Z",
            "window_days": 14,
            "traffic": {
                "views": {"count": 3, "uniques": 2, "daily": []},
                "clones": {"count": 5, "uniques": 4, "daily": []},
            },
            "repo_stats": {
                "stars": 1, "forks": 0, "watchers": 2, "open_issues": 0,
                "commits_30d": 7, "commits_14d": 4, "active_days_14d": 2,
                "pushed_at": "2026-12-28T00:13:58Z",
            },
        }
        bundle = build_bundle(self.store, usage=usage)
        self.assertEqual(bundle["usage"], usage)
        broken = dict(bundle)
        broken["usage"] = dict(usage, repo_url="https://example.com/tkla1/cinemelb")
        with self.assertRaises(SystemExit):
            _validate(broken)
        broken["usage"] = dict(usage, traffic={"views": {"count": -1, "uniques": 0,
                                                         "daily": []}, "clones": {}})
        with self.assertRaises(SystemExit):
            _validate(broken)


if __name__ == "__main__":
    unittest.main()
