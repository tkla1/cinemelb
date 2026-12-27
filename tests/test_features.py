"""Tests for IMAX metadata and popular-film ticket availability."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from cinemelb.availability import (
    ACCESSIBLE_ONLY, AVAILABLE, FRONT_ONLY, LIMITED, SOLD_OUT,
    build_cache, bundle_rows, bundle_seat_maps, classify, hoyts_seat_layout,
    imax_seat_layout_map, imax_showtime_catalog, imax_showtime_index,
    load_cache, parse_hoyts_seat_map, parse_hoyts_ticket, parse_imax_seat_layout,
    parse_imax_seat_map, popular_films, prune, save_cache, select_sessions,
    session_key, valid_seat_layout, valid_seat_map,
)
from cinemelb.imax import load_imax

ROOT = Path(__file__).resolve().parents[1]


class ImaxTests(unittest.TestCase):
    def test_curated_venues_are_valid_and_linked_to_registry(self):
        import json
        cinemas = json.loads((ROOT / "data" / "cinemas.json").read_text(encoding="utf-8"))
        ids = {c["id"] for c in cinemas}
        venues = load_imax(cinema_ids=ids)
        self.assertEqual(len(venues), 4)
        by_id = {venue["cinema_id"]: venue for venue in venues}
        self.assertEqual(
            set(by_id),
            {"imax-melbourne", "hoyts-chadstone", "hoyts-melbourne-central",
             "village-fountain-gate"},
        )
        self.assertEqual(by_id["imax-melbourne"]["screen_width_m"], 32.0)
        self.assertTrue(by_id["imax-melbourne"]["film_70mm"])
        self.assertTrue(by_id["hoyts-melbourne-central"]["laser"])
        self.assertFalse(by_id["hoyts-melbourne-central"]["film_70mm"])
        # Unknown specifications stay null, never guessed.
        self.assertIsNone(by_id["hoyts-chadstone"]["screen_width_m"])
        self.assertIsNone(by_id["village-fountain-gate"]["seats"])

    def test_unknown_cinema_is_filtered_out(self):
        self.assertEqual(load_imax(cinema_ids={"nope"}), [])

    def test_bad_metadata_is_rejected(self):
        import json
        import tempfile
        bad = {"schema": 1, "venues": [{"cinema_id": "x"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "imax.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(SystemExit):
                load_imax(path=path)


class AvailabilityTests(unittest.TestCase):
    today = date(2026, 12, 26)
    now = datetime(2026, 12, 26, 6, 0, tzinfo=timezone.utc)

    def rows(self):
        return [
            {"cinema_id": "village-rivoli", "film_key": "dune-part-three", "local_date": "2026-12-26",
             "local_time": "19:00:00", "sold_out": False},
            {"cinema_id": "imax-melbourne", "film_key": "dune-part-three", "local_date": "2026-12-26",
             "local_time": "20:00:00", "sold_out": True},
            {"cinema_id": "hoyts-chadstone", "film_key": "dune-part-three", "local_date": "2026-12-27",
             "local_time": "18:00:00", "sold_out": False},
            {"cinema_id": "village-rivoli", "film_key": "small-indie", "local_date": "2026-12-26",
             "local_time": "18:00:00", "sold_out": False},
        ]

    def cinemas(self):
        return [
            {"id": "village-rivoli", "chain": "Village", "source_ids": {"village": "023"}},
            {"id": "imax-melbourne", "chain": "IMAX", "source_ids": {}},
            {"id": "hoyts-chadstone", "chain": "Hoyts", "source_ids": {}},
        ]

    def test_classify_states(self):
        self.assertEqual(classify(0), "sold_out")
        self.assertEqual(classify(4), "limited")
        self.assertEqual(classify(40, total=100), "available")
        self.assertEqual(classify(8, total=100), "limited")
        self.assertEqual(classify(5, total=100, front_remaining=5), "front_only")
        self.assertEqual(classify(5, total=100, front_remaining=2), "limited")
        self.assertEqual(classify(0, total=100, accessible_remaining=2), "accessible_only")
        self.assertEqual(classify(0, total=100, accessible_remaining=0), "sold_out")
        self.assertEqual(classify(None), "unknown")
        self.assertEqual(classify(-1), "unknown")

    def test_only_popular_films_with_venue_reach_are_picked(self):
        self.assertEqual(popular_films(self.rows(), self.today), {"dune-part-three"})

    def test_select_sessions_includes_every_imax_session(self):
        rows = self.rows() + [
            {"cinema_id": "imax-melbourne", "film_key": "small-indie",
             "local_date": "2027-01-10", "local_time": "19:00:00",
             "format": "IMAX 70mm", "screen": "IMAX Melbourne Screen",
             "sold_out": False},
            {"cinema_id": "hoyts-melbourne-central", "film_key": "small-indie",
             "local_date": "2027-01-10", "local_time": "20:00:00",
             "format": "IMAX", "screen": "IMAX 11", "sold_out": False},
            {"cinema_id": "village-fountain-gate", "film_key": "small-indie",
             "local_date": "2027-01-10", "local_time": "18:00:00",
             "format": "Standard", "screen": "", "sold_out": False},
            {"cinema_id": "imax-melbourne", "film_key": "dune-part-three",
             "local_date": "2026-12-25", "local_time": "19:00:00",
             "format": "IMAX 70mm", "screen": "IMAX Melbourne Screen",
             "sold_out": False},
        ]
        selected = select_sessions(rows, {"dune-part-three"}, self.today)
        keys = set(selected)
        self.assertIn(session_key("village-rivoli", "dune-part-three", "2026-12-26", "19:00:00"), keys)
        self.assertIn(session_key("imax-melbourne", "small-indie", "2027-01-10", "19:00:00"), keys)
        self.assertIn(session_key("hoyts-melbourne-central", "small-indie", "2027-01-10", "20:00:00"), keys)
        # Non-IMAX sessions outside the popular window and past IMAX sessions stay out.
        self.assertNotIn(session_key("village-fountain-gate", "small-indie", "2027-01-10", "18:00:00"), keys)
        self.assertNotIn(session_key("imax-melbourne", "dune-part-three", "2026-12-25", "19:00:00"), keys)
        self.assertNotIn(session_key("village-rivoli", "small-indie", "2026-12-26", "18:00:00"), keys)

    def test_village_counts_merge_and_sold_out_is_kept(self):
        hits = {"023": [{
            "cinema": {"cinemaId": "023"},
            "showtime": "2026-12-26T19:00:00.000000+11:00",
            "movie": {"title": "Dune Part Three", "titleOverride": None},
            "seatsAvailable": 7,
        }]}
        cache = build_cache(self.rows(), self.cinemas(), self.today, village_hits=hits, now=self.now)
        r = cache["sessions"]
        self.assertEqual(r[session_key("village-rivoli", "dune-part-three", "2026-12-26", "19:00:00")]["state"], "limited")
        self.assertEqual(r[session_key("village-rivoli", "dune-part-three", "2026-12-26", "19:00:00")]["remaining"], 7)
        self.assertEqual(r[session_key("imax-melbourne", "dune-part-three", "2026-12-26", "20:00:00")]["state"], "sold_out")
        # No provider data for Hoyts -> omitted from the cache, not a guessed badge.
        self.assertNotIn(session_key("hoyts-chadstone", "dune-part-three", "2026-12-27", "18:00:00"), r)
        self.assertNotIn(session_key("village-rivoli", "small-indie", "2026-12-26", "18:00:00"), r)

    def test_fetch_failure_keeps_fresh_cache_entry(self):
        first = build_cache(self.rows(), self.cinemas(), self.today, village_hits={"023": [{
            "cinema": {"cinemaId": "023"},
            "showtime": "2026-12-26T19:00:00+11:00",
            "movie": {"title": "Dune Part Three"},
            "seatsAvailable": 3,
        }]}, now=self.now)
        second = build_cache(self.rows(), self.cinemas(), self.today, previous=first,
                             village_hits={}, now=datetime(2026, 12, 26, 6, 30, tzinfo=timezone.utc))
        key = session_key("village-rivoli", "dune-part-three", "2026-12-26", "19:00:00")
        self.assertEqual(second["sessions"][key]["remaining"], 3)
        self.assertEqual(second["sessions"][key]["state"], "limited")

    def test_stale_cache_is_dropped(self):
        cache = build_cache(self.rows(), self.cinemas(), self.today, village_hits={"023": [{
            "cinema": {"cinemaId": "023"},
            "showtime": "2026-12-26T19:00:00+11:00",
            "movie": {"title": "Dune Part Three"},
            "seatsAvailable": 30,
        }]}, now=self.now)
        self.assertIn(session_key("village-rivoli", "dune-part-three", "2026-12-26", "19:00:00"), cache["sessions"])
        later = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(prune(cache, later)["sessions"], {})

    def test_parse_hoyts_ticket_url(self):
        self.assertEqual(
            parse_hoyts_ticket(
                "https://www.hoyts.com.au/orders/tickets?cinemaId=MCECIN&sessionId=399814"
            ),
            ("MCECIN", "399814"),
        )
        self.assertIsNone(parse_hoyts_ticket(
            "https://example.com/orders/tickets?cinemaId=MCECIN&sessionId=399814"
        ))
        self.assertIsNone(parse_hoyts_ticket(
            "https://www.hoyts.com.au/orders/tickets?cinemaId=MCECIN"
        ))
        self.assertIsNone(parse_hoyts_ticket(""))

    def test_hoyts_seat_map(self):
        payload = {"rows": [
            {"name": "", "seats": [{"typeId": "gap"}]},
            {"name": "A", "seats": [
                {"typeId": "gap"},
                {"name": "A1", "typeId": "standard"},
                {"name": "A2", "typeId": "standard", "sold": True},
                {"typeId": "daybed", "group": [
                    {"name": "A3", "typeId": "daybed"},
                    {"name": "A4", "typeId": "daybed", "unavailable": True},
                ]},
            ]},
            {"name": "B", "seats": [
                {"name": "B1", "typeId": "wheelchair"},
                {"name": "B2", "typeId": "standard"},
            ]},
            {"name": "C", "seats": [
                {"name": "C1", "typeId": "standard"},
                {"name": "C2", "typeId": "standard", "sold": True},
            ]},
        ]}
        # Ordinary seats: A 4 (2 open, front), B 1 (1 open, front), C 2 (1 open).
        # Wheelchair seat B1 is tracked separately, not counted as ordinary.
        self.assertEqual(parse_hoyts_seat_map(payload), (4, 7, 3, 1))
        self.assertEqual(parse_hoyts_seat_map({"rows": []}), (None, None, None, None))
        self.assertEqual(parse_hoyts_seat_map(None), (None, None, None, None))
        only_accessible = {"rows": [{"name": "A", "seats": [
            {"name": "A1", "typeId": "standard", "sold": True},
            {"name": "A2", "typeId": "wheelchair"},
        ]}]}
        self.assertEqual(parse_hoyts_seat_map(only_accessible), (0, 1, 0, 1))
        self.assertEqual(classify(*parse_hoyts_seat_map(only_accessible)[:3],
                                  parse_hoyts_seat_map(only_accessible)[3]), "accessible_only")

    def test_imax_seat_map(self):
        payload = {"seatAvailabilities": [
            {"seatId": "1_1_1", "status": "Available"},
            {"seatId": "1_2_1", "status": "Sold"},
            {"seatId": "1_3_1", "status": "Available"},
            {"seatId": "2_1_1", "status": "House"},
            {"seatId": "2_2_1", "status": "available"},
        ]}
        self.assertEqual(parse_imax_seat_map(payload), (3, 5, 2, None, None))
        # Wheelchair/Companion seats from the layout are excluded from ordinary counts.
        self.assertEqual(parse_imax_seat_map(payload, {"1_1_1"}), (2, 4, 1, 1, None))
        only_accessible = {"seatAvailabilities": [
            {"seatId": "1_1_1", "status": "Available"},
            {"seatId": "1_1_2", "status": "Available"},
            {"seatId": "1_2_1", "status": "Sold"},
        ]}
        obs = parse_imax_seat_map(only_accessible, {"1_1_1", "1_1_2"})
        self.assertEqual(obs, (0, 1, 0, 2, None))
        self.assertEqual(classify(obs[0], obs[1], obs[2], obs[3]), "accessible_only")
        self.assertEqual(parse_imax_seat_map({}), (None, None, None, None, None))
        self.assertEqual(parse_imax_seat_map({"seatAvailabilities": []}),
                         (None, None, None, None, None))
        # Future showtimes may only publish summary counts, without a seat map.
        summary = {"seatAvailabilities": [], "isSoldOut": False,
                   "summary": {"totalCount": 459, "availableCount": 435}}
        self.assertEqual(parse_imax_seat_map(summary), (435, 459, None, None, None))
        summary["isSoldOut"] = True
        self.assertEqual(parse_imax_seat_map(summary), (0, 459, None, None, None))

    def test_imax_premium_area_category(self):
        payload = {
            "seatAvailabilities": [], "isSoldOut": False,
            "summary": {"totalCount": 459, "availableCount": 82},
            "areaCategorySummaries": [
                {"areaCategoryId": "0000000001", "totalCount": 434, "availableCount": 82},
                {"areaCategoryId": "IMAX-0000000002", "totalCount": 25, "availableCount": 12},
            ],
        }
        self.assertEqual(parse_imax_seat_map(payload), (82, 459, None, None, 12))
        payload["isSoldOut"] = True
        self.assertEqual(parse_imax_seat_map(payload), (0, 459, None, None, 0))
        payload.pop("areaCategorySummaries")
        self.assertEqual(parse_imax_seat_map(payload), (0, 459, None, None, None))

    def test_imax_seat_layout(self):
        layout = {"seatLayout": {"areas": [{"rows": [{"seats": [
            {"id": "1_1_1", "type": "Wheelchair"},
            {"id": "1_1_2", "type": "Companion"},
            {"id": "1_1_3", "type": "Normal"},
        ]}]}]}}
        self.assertEqual(parse_imax_seat_layout(layout), frozenset({"1_1_1", "1_1_2"}))
        self.assertEqual(parse_imax_seat_layout({}), frozenset())
        self.assertEqual(parse_imax_seat_layout(None), frozenset())

    def test_imax_showtime_mapping(self):
        class FakeHttp:
            def __init__(self):
                self.urls = []

            def get_json(self, url, **kw):
                self.urls.append(url)
                return {
                    "showtimes": [
                        {"id": "st-1", "filmId": "f1", "screenId": "s1",
                         "seatLayoutId": "IMAX-1-26",
                         "schedule": {"startsAt": "2026-12-27T09:00:00+11:00"}},
                        {"id": "", "filmId": "f1", "screenId": "s1",
                         "schedule": {"startsAt": "2026-12-27T09:00:00+11:00"}},
                        {"id": "st-2", "filmId": "f1", "screenId": "s2",
                         "schedule": {"startsAt": "2026-12-27T09:00:00+11:00"}},
                        {"id": "st-3", "filmId": "f2", "screenId": "s1",
                         "schedule": {"startsAt": "2026-12-27T11:15:00+11:00"}},
                        {"id": "no-time", "filmId": "f2", "screenId": "s1", "schedule": {}},
                    ],
                    "relatedData": {
                        "films": [
                            {"id": "f1", "title": {"text": "DUNE: PART THREE - IMAX 70MM"}},
                            {"id": "f2", "title": "Other Film"},
                        ],
                        "screens": [
                            {"id": "s1", "name": {"text": "IMAX Melbourne Screen"}},
                            {"id": "s2", "name": "IMAX 2"},
                        ],
                    },
                }

        http = FakeHttp()
        index = imax_showtime_index(http, "2026-12-27", "tok", "https://example.test/ocapi/v1")
        self.assertEqual(len(index), 3)
        self.assertEqual(index[("dune-part-three", "2026-12-27", "09:00", "IMAX Melbourne Screen")], "st-1")
        self.assertEqual(index[("dune-part-three", "2026-12-27", "09:00", "IMAX 2")], "st-2")
        self.assertEqual(index[("other-film", "2026-12-27", "11:15", "IMAX Melbourne Screen")], "st-3")
        catalog = imax_showtime_catalog(http, "2026-12-27", "tok", "https://example.test/ocapi/v1")
        self.assertEqual(catalog[("dune-part-three", "2026-12-27", "09:00",
                                  "IMAX Melbourne Screen")], ("st-1", "IMAX-1-26"))
        self.assertIn("siteIds=IMAX", http.urls[0])

    def test_generic_observations_merge(self):
        rows = self.rows() + [
            {"cinema_id": "imax-melbourne", "film_key": "dune-part-three",
             "local_date": "2026-12-27", "local_time": "12:10:00",
             "sold_out": False, "screen": "IMAX Melbourne Screen"},
        ]
        hoyts_key = session_key("hoyts-chadstone", "dune-part-three", "2026-12-27", "18:00:00")
        imax_sold_key = session_key("imax-melbourne", "dune-part-three", "2026-12-26", "20:00:00")
        imax_known_key = session_key("imax-melbourne", "dune-part-three", "2026-12-27", "12:10:00")
        observations = {
            hoyts_key: (7, 100, 2, "hoyts"),
            imax_sold_key: (None, None, None, "imax"),
            imax_known_key: (50, 400, 5, None, 14, "imax"),
        }
        cache = build_cache(rows, self.cinemas(), self.today,
                            observations=observations, now=self.now)
        sessions = cache["sessions"]
        self.assertEqual(sessions[hoyts_key]["state"], "limited")
        self.assertEqual(sessions[hoyts_key]["remaining"], 7)
        self.assertEqual(sessions[hoyts_key]["total"], 100)
        self.assertEqual(sessions[hoyts_key]["source"], "hoyts")
        self.assertEqual(sessions[imax_known_key]["state"], "available")
        self.assertEqual(sessions[imax_known_key]["remaining"], 50)
        self.assertEqual(sessions[imax_known_key]["total"], 400)
        self.assertEqual(sessions[imax_known_key]["source"], "imax")
        self.assertEqual(sessions[imax_known_key]["premium_remaining"], 14)
        # An unknown observation must not overwrite the schedule's sold-out state.
        self.assertEqual(sessions[imax_sold_key]["state"], "sold_out")
        self.assertEqual(sessions[imax_sold_key]["source"], "schedule")

        second = build_cache(rows, self.cinemas(), self.today, previous=cache,
                             observations={}, now=datetime(2026, 12, 26, 6, 30, tzinfo=timezone.utc))
        self.assertEqual(second["sessions"][hoyts_key]["remaining"], 7)
        self.assertEqual(second["sessions"][imax_known_key]["source"], "imax")

    def test_accessible_only_is_not_general_availability(self):
        hoyts_key = session_key("hoyts-chadstone", "dune-part-three", "2026-12-27", "18:00:00")
        cache = build_cache(
            self.rows(), self.cinemas(), self.today,
            observations={hoyts_key: (0, 80, 0, 2, "hoyts")}, now=self.now,
        )
        entry = cache["sessions"][hoyts_key]
        self.assertEqual(entry["state"], "accessible_only")
        self.assertEqual(entry["remaining"], 0)
        self.assertEqual(entry["accessible_remaining"], 2)
        table, slots = bundle_rows(
            cache, self.rows(),
            {"village-rivoli": 0, "imax-melbourne": 1, "hoyts-chadstone": 2},
            {"dune-part-three": 0, "small-indie": 1},
            {"2026-12-26": 0, "2026-12-27": 1},
        )
        self.assertEqual(table[slots[2]], [ACCESSIBLE_ONLY, 2])
        # Ordinary seats remain when mixed with accessible seating; the badge
        # reports only the ordinary count.
        mixed = build_cache(
            self.rows(), self.cinemas(), self.today,
            observations={hoyts_key: (4, 80, 0, 2, "hoyts")}, now=self.now,
        )
        self.assertEqual(mixed["sessions"][hoyts_key]["state"], "limited")
        self.assertEqual(mixed["sessions"][hoyts_key]["remaining"], 4)
        self.assertEqual(mixed["sessions"][hoyts_key]["accessible_remaining"], 2)

    def test_premium_remaining_is_an_optional_bundle_row_field(self):
        key = session_key("hoyts-chadstone", "dune-part-three", "2026-12-27", "18:00:00")
        rows = self.rows()
        cache = build_cache(
            rows, self.cinemas(), self.today,
            observations={key: (40, 100, None, None, 11, "imax")}, now=self.now,
        )
        self.assertEqual(cache["sessions"][key]["premium_remaining"], 11)
        table, slots = bundle_rows(
            cache, rows,
            {"village-rivoli": 0, "imax-melbourne": 1, "hoyts-chadstone": 2},
            {"dune-part-three": 0, "small-indie": 1},
            {"2026-12-26": 0, "2026-12-27": 1},
        )
        self.assertEqual(table[slots[2]], [AVAILABLE, 40, 11])

    def test_threshold_and_ttl_boundaries(self):
        self.assertEqual(classify(12, 100), "limited")
        self.assertEqual(classify(13, 100), "available")
        self.assertEqual(classify(16, 200), "limited")      # exactly 8% left
        self.assertEqual(classify(17, 200), "available")
        self.assertEqual(classify(12, None), "limited")
        cache = build_cache(self.rows(), self.cinemas(), self.today, village_hits={"023": [{
            "cinema": {"cinemaId": "023"},
            "showtime": "2026-12-26T19:00:00+11:00",
            "movie": {"title": "Dune Part Three"},
            "seatsAvailable": 30,
        }]}, now=self.now)
        key = session_key("village-rivoli", "dune-part-three", "2026-12-26", "19:00:00")
        self.assertIn(key, prune(cache, datetime(2026, 12, 26, 7, 29, tzinfo=timezone.utc))["sessions"])
        self.assertNotIn(key, prune(cache, datetime(2026, 12, 26, 7, 31, tzinfo=timezone.utc))["sessions"])

    def test_hoyts_compact_seat_layout(self):
        payload = {"rows": [
            {"name": "A", "seats": [
                {"typeId": "standard"},
                {"typeId": "gap"},
                {"typeId": "wheelchair"},
                {"typeId": "recliner", "sold": True},
                {"group": [{"typeId": "daybed"}, {"typeId": "daybed"}]},
            ]},
            {"name": "B", "seats": [
                {"typeId": "standard", "unavailable": True},
                {"typeId": "standard"},
            ]},
            {"name": "C", "seats": [{"typeId": "gap"}]},
        ]}
        layout, status = hoyts_seat_layout(payload)
        self.assertEqual(layout, {"rows": [["A", "s.wrb"], ["B", "ss..."]]})
        self.assertEqual(status, "1.10101...")
        self.assertTrue(valid_seat_layout(layout))
        self.assertTrue(valid_seat_map(layout, status))
        self.assertEqual(hoyts_seat_layout({"rows": []}), (None, None))
        self.assertEqual(hoyts_seat_layout(None), (None, None))
        self.assertFalse(valid_seat_layout({"rows": [["A", "x"]]}))
        self.assertFalse(valid_seat_layout({"rows": [["A", "s"], ["B", ""]]}))
        self.assertFalse(valid_seat_map(layout, "1"))
        self.assertFalse(valid_seat_map(layout, "1.1x101..."))

    def test_imax_compact_seat_layout(self):
        layout_payload = {"seatLayout": {"areas": [
            {"areaCategoryId": "0000000001", "rows": [{"label": "A", "seats": [
                {"id": "1_1_1", "type": "Wheelchair",
                 "position": {"columnNumber": 1}},
                {"id": "1_1_2", "type": "Companion",
                 "position": {"columnNumber": 2}},
                {"id": "1_1_3", "type": "Normal",
                 "position": {"columnNumber": 4}},
            ]}]},
            {"areaCategoryId": "0000000002", "rows": [{"label": "B", "seats": [
                {"id": "2_1_1", "type": "Normal",
                 "position": {"columnNumber": 2}},
            ]}]},
        ]}}
        availability_payload = {"seatAvailabilities": [
            {"seatId": "1_1_1", "status": "Available"},
            {"seatId": "1_1_2", "status": "Available"},
            {"seatId": "1_1_3", "status": "Unavailable"},
            {"seatId": "2_1_1", "status": "Available"},
        ]}
        # Third standard seat is sold; the premium row's normal seat becomes p.
        availability_payload["seatAvailabilities"][2]["status"] = "Available"
        layout, status = imax_seat_layout_map(layout_payload, availability_payload)
        self.assertEqual(layout, {"rows": [["A", "wc.s"], ["B", ".p.."]]})
        self.assertEqual(status, "11.1.1..")
        self.assertTrue(valid_seat_map(layout, status))
        availability_payload["seatAvailabilities"][2]["status"] = "Unavailable"
        layout2, status2 = imax_seat_layout_map(layout_payload, availability_payload)
        self.assertEqual(status2, "11.0.1..")
        self.assertEqual(imax_seat_layout_map(None, availability_payload), (None, None))
        self.assertEqual(imax_seat_layout_map(layout_payload, {}), (None, None))

    def test_bundle_seat_maps_keys_and_validation(self):
        rows = self.rows()
        key = session_key("hoyts-chadstone", "dune-part-three", "2026-12-27", "18:00:00")
        layout = {"rows": [["A", "srb"]]}
        cache = build_cache(
            rows, self.cinemas(), self.today,
            observations={key: (40, 100, None, None, 5, "hoyts")},
            maps={key: (layout, "101")}, now=self.now,
        )
        self.assertEqual(cache["sessions"][key]["layout"], layout)
        self.assertEqual(cache["sessions"][key]["seat_status"], "101")
        maps = bundle_seat_maps(
            cache, rows,
            {"village-rivoli": 0, "imax-melbourne": 1, "hoyts-chadstone": 2},
            {"dune-part-three": 0, "small-indie": 1},
            {"2026-12-26": 0, "2026-12-27": 1},
            {"": 0},
        )
        self.assertEqual(maps["layouts"], [layout])
        self.assertEqual(maps["sessions"], {"2,0,1,1080,0": [0, "101"]})
        # Duplicate layout objects share one index; unknown/invalid entries drop.
        key2 = session_key("village-rivoli", "dune-part-three", "2026-12-26", "19:00:00")
        cache["sessions"][key2] = {"layout": layout, "seat_status": "101"}
        maps2 = bundle_seat_maps(
            cache, rows,
            {"village-rivoli": 0, "imax-melbourne": 1, "hoyts-chadstone": 2},
            {"dune-part-three": 0, "small-indie": 1},
            {"2026-12-26": 0, "2026-12-27": 1},
            {"": 0},
        )
        self.assertEqual(len(maps2["layouts"]), 1)
        self.assertEqual(maps2["sessions"]["0,0,0,1140,0"], [0, "101"])
        cache["sessions"][key2] = {"layout": layout, "seat_status": "10"}
        maps3 = bundle_seat_maps(
            cache, rows,
            {"village-rivoli": 0, "imax-melbourne": 1, "hoyts-chadstone": 2},
            {"dune-part-three": 0, "small-indie": 1},
            {"2026-12-26": 0, "2026-12-27": 1},
            {"": 0},
        )
        self.assertNotIn("0,0,0,1140,0", maps3["sessions"])

    def test_cache_round_trip_and_bundle_slots(self):
        import tempfile
        cache = build_cache(self.rows(), self.cinemas(), self.today, now=self.now)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "availability.json"
            save_cache(cache, path)
            self.assertEqual(load_cache(path)["sessions"], cache["sessions"])
        table, slots = bundle_rows(cache, self.rows(), {"village-rivoli": 0, "imax-melbourne": 1,
                                                        "hoyts-chadstone": 2},
                                   {"dune-part-three": 0, "small-indie": 1},
                                   {"2026-12-26": 0, "2026-12-27": 1})
        self.assertEqual(len(slots), len(self.rows()))
        self.assertEqual(slots[0], -1)  # unknown is omitted, not guessed
        self.assertEqual(table[slots[1]], [SOLD_OUT, 0])
        self.assertEqual(slots[3], -1)
        # Codes stay within the bundle contract.
        self.assertTrue({row[0] for row in table} <= {
            AVAILABLE, LIMITED, FRONT_ONLY, SOLD_OUT, ACCESSIBLE_ONLY})


if __name__ == "__main__":
    unittest.main()
