"""Unit tests for seating tracking derived from formats, attributes and maps."""

from __future__ import annotations

import unittest
from datetime import date, datetime, time, timezone

from cinemelb.models import Cinema, Film, Screening
from cinemelb.seating import SEAT_FEATURES, bundle_seating, valid_seating
from cinemelb.store import Store
from cinemelb.export import _validate, build_bundle


class BundleSeatingTests(unittest.TestCase):
    def test_features_from_formats_attrs_and_maps(self):
        rows = [
            {"cinema_id": "hoyts", "format": "LUX"},
            {"cinema_id": "hoyts", "format": ""},
            {"cinema_id": "palace", "format": ""},
            {"cinema_id": "village", "format": "Vmax"},
            {"cinema_id": "imax", "format": "IMAX"},
        ]
        row_attrs = [
            [],
            ["Recliner", "Mobility Friendly"],
            ["BOUTIQUE RCLN", "Filling fast - 2 left. Lounge", "GOLD SNEAK"],
            ["Daybed", "Recliner"],
            [],
        ]
        formats = ["", "LUX", "Vmax", "IMAX"]
        format_index = {f: i for i, f in enumerate(formats)}
        cinema_index = {"hoyts": 0, "palace": 1, "village": 2, "imax": 3}
        seat_maps = {
            "layouts": [
                {"rows": [["A", "srw"], ["B", ".b."]]},
            ],
            "sessions": {
                "0,0,0,600,0": [0, "111..1."],
                "3,0,0,700,0": [0, "111..1."],
            },
        }
        data = bundle_seating(
            rows, row_attrs, formats, format_index, cinema_index, seat_maps
        )
        features = [f[0] for f in data["features"]]
        self.assertEqual(features, [f[0] for f in SEAT_FEATURES])
        by_cinema = {
            cid: [features[i] for i in data["cinemas"][ci]]
            for cid, ci in cinema_index.items()
        }
        self.assertEqual(
            by_cinema["hoyts"],
            ["lux", "recliner", "daybed", "standard", "wheelchair"],
        )
        self.assertEqual(
            by_cinema["palace"],
            ["lounge", "boutique-recliner"],
        )
        # Daybed and recliner come from attributes even without a map.
        self.assertEqual(
            by_cinema["village"],
            ["recliner", "daybed"],
        )
        # Standard/wheelchair/daybed are added from the map; LUX in format.
        self.assertEqual(
            by_cinema["imax"],
            ["recliner", "daybed", "standard", "wheelchair"],
        )
        self.assertTrue(valid_seating(data, len(cinema_index)))
        # Every feature kind is one the renderer offers.
        self.assertTrue({item[2] for item in data["features"]} <=
                        {"premium", "seating", "special", "access"})

    def test_unknown_cinema_has_no_guessed_seating(self):
        data = bundle_seating(
            [{"cinema_id": "acmi", "format": "4K"}],
            [["AD", "CC"]],
            ["", "4K"],
            {"": 0, "4K": 1},
            {"acmi": 0},
            None,
        )
        self.assertEqual(data["cinemas"], [[]])
        self.assertTrue(valid_seating(data, 1))

    def test_valid_seating_rejects_dangling_and_duplicate_indices(self):
        good = bundle_seating([], [], [""], {"": 0}, {"a": 0}, None)
        self.assertTrue(valid_seating(good, 1))
        self.assertFalse(valid_seating({**good, "cinemas": []}, 1))
        self.assertFalse(valid_seating({**good, "cinemas": [[99]]}, 1))
        self.assertFalse(valid_seating({**good, "cinemas": [[0, 0]]}, 1))
        self.assertFalse(valid_seating({"features": [], "cinemas": []}, 1))

    def test_export_bundle_includes_valid_seating(self):
        import tempfile
        from pathlib import Path

        tmp = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
        tmp.close()
        store = Store(tmp.name)
        try:
            store.upsert_cinemas([
                Cinema(id="hoyts", name="Hoyts Test", chain="Hoyts",
                       latitude=-37.8, longitude=144.9, metro=True),
                Cinema(id="nova", name="Cinema Nova", chain="",
                       latitude=-37.79, longitude=144.96, metro=True),
            ])
            store.upsert_films([Film(key="film", title="Test Film")])
            day = date(2026, 12, 28)
            store.replace_screenings("hoyts", [Screening(
                id="h1", cinema_id="hoyts", film_key="film", film_title="Test Film",
                starts_at=datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc),
                local_date=day, local_time=time(19, 0), source="t",
                format="LUX", attributes=["Recliner"],
            )])
            store.replace_screenings("nova", [Screening(
                id="n1", cinema_id="nova", film_key="film", film_title="Test Film",
                starts_at=datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc),
                local_date=day, local_time=time(19, 0), source="t",
                format="", attributes=["Daybed"],
            )])
            bundle = build_bundle(store, buzz={"chart": [], "new": []})
            features = [item[0] for item in bundle["seating"]["features"]]
            rows = {
                bundle["cinemas"][i][0]: [features[k] for k in row]
                for i, row in enumerate(bundle["seating"]["cinemas"])
            }
            self.assertEqual(rows["Hoyts Test"], ["lux", "recliner"])
            self.assertEqual(rows["Cinema Nova"], ["daybed"])
            broken = dict(bundle)
            broken["seating"] = {"features": bundle["seating"]["features"],
                                  "cinemas": [[0]]}
            with self.assertRaises(SystemExit):
                _validate(broken)
        finally:
            store.close()
            Path(tmp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
