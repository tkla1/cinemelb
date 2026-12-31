"""Regression tests for CI helpers and workflow contracts."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CiHelperTests(unittest.TestCase):
    def test_iso_timestamps_are_utc_z(self):
        from scripts.refresh_status import _iso, _parse_dt
        stamp = _iso(datetime(2026, 12, 26, 18, 30, 5, tzinfo=timezone.utc))
        self.assertEqual(stamp, "2026-12-26T18:30:05Z")
        self.assertEqual(_iso(datetime(2026, 1, 2, 3, 4, 5)), "2026-01-02T03:04:05Z")
        parsed = _parse_dt(stamp)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.tzinfo, timezone.utc)

    def test_baseline_changes_respect_fallback_horizon_and_today(self):
        from scripts.refresh_status import _baseline_changes
        prev = {"2027-01-01": 2, "2027-01-02": 3, "2027-03-01": 1}
        cur = {"2027-01-02": 3}
        lost, shrank = _baseline_changes(prev, cur, "2027-01-01", "2027-01-14")
        self.assertEqual(lost, [])
        self.assertFalse(shrank)
        lost, _ = _baseline_changes(prev, cur, "2027-01-01")
        self.assertEqual(lost, ["2027-03-01"])

    def _gate_status(self, current_dates):
        from datetime import datetime as dt, timedelta
        from cinemelb.models import make_screening
        from cinemelb.store import Store
        from scripts.refresh_status import main

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            from zoneinfo import ZoneInfo
            today = dt.now(ZoneInfo("Australia/Melbourne")).date()
            registry = root / "cinemas.json"
            registry.write_text(json.dumps([{"id": "venue", "active": True}]))
            db = root / "state.sqlite3"
            with Store(db) as store:
                store.conn.execute(
                    "INSERT INTO cinemas (id,name,active) VALUES ('venue','Venue',1)"
                )
                rows = [
                    make_screening(
                        cinema_id="venue", film_title=f"Film {i}",
                        local_naive=dt.combine(day, dt.min.time()).replace(hour=19),
                        source="flicks",
                    )
                    for day, n in current_dates(today).items() for i in range(n)
                ]
                store.replace_screenings("venue", rows)
                started = dt.now(timezone.utc) - timedelta(seconds=2)
                store.log_run(
                    source="flicks", cinema_id="venue", ok=True, detail="fallback",
                    n_screenings=len(rows), started_at=started, run_id="ci-test",
                    covered_through=today + timedelta(days=13),
                )
            previous = root / "previous.json"
            previous.write_text(json.dumps({"venues": {"venue": {"dates": {
                today.isoformat(): 1,
                (today + timedelta(days=1)).isoformat(): 1,
                (today + timedelta(days=60)).isoformat(): 1,
            }}}}))
            out = root / "status.json"
            since = (dt.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
            rc = main([
                "gate", "--out", str(out), "--since", since,
                "--previous", str(previous), "--db", str(db),
                "--registry", str(registry),
            ])
            return rc, json.loads(out.read_text())

    def test_gate_ignores_baseline_dates_beyond_fallback_horizon(self):
        from datetime import timedelta
        from zoneinfo import ZoneInfo

        today = datetime.now(ZoneInfo("Australia/Melbourne")).date()
        rc, status = self._gate_status(
            lambda d: {d: 1, d + timedelta(days=1): 1}
        )
        self.assertEqual(rc, 0)
        self.assertTrue(status["ok"])
        self.assertEqual(status["emptied"], [])

        # A future date inside the Flicks horizon that genuinely vanished still fails.
        rc, status = self._gate_status(
            lambda d: {d + timedelta(days=2): 1}
        )
        self.assertEqual(rc, 2)
        self.assertIn("venue", status["emptied"])

    def test_security_gate_publishes_github_output(self):
        from scripts.security_gate import _github_output
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "output.txt"
            old = os.environ.get("GITHUB_OUTPUT")
            os.environ["GITHUB_OUTPUT"] = str(target)
            try:
                _github_output("pass", Path("security.json"))
                _github_output("fail")
            finally:
                if old is None:
                    os.environ.pop("GITHUB_OUTPUT", None)
                else:
                    os.environ["GITHUB_OUTPUT"] = old
            text = target.read_text(encoding="utf-8")
            self.assertIn("result=pass\n", text)
            self.assertIn("report=security.json\n", text)
            self.assertIn("result=fail\n", text)

    def test_pick_availability_chooses_fresher_valid_cache(self):
        from scripts.pick_availability import freshness, pick
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state.json"
            cache = root / "availability.json"

            def write(path, stamp, fetched, count=1):
                sessions = {
                    f"s{i}": {"state": "available", "fetched_at": fetched}
                    for i in range(count)
                }
                path.write_text(
                    json.dumps({"schema": 1, "generated_at": stamp, "sessions": sessions}),
                    encoding="utf-8",
                )

            write(state, "2026-12-28T00:02:00Z", "2026-12-28T00:02:00Z")
            write(cache, "2026-12-27T17:12:00Z", "2026-12-27T17:12:00Z")
            self.assertGreater(freshness(json.loads(state.read_text())), freshness(json.loads(cache.read_text())))
            self.assertEqual(pick(state, cache), "state cache")
            self.assertEqual(cache.read_bytes(), state.read_bytes())

            write(cache, "2026-12-28T01:00:00Z", "2026-12-28T01:00:00Z")
            self.assertEqual(pick(state, cache), "availability cache")
            self.assertEqual(
                json.loads(cache.read_text())["generated_at"], "2026-12-28T01:00:00Z"
            )

            cache.write_text("{broken", encoding="utf-8")
            self.assertEqual(pick(state, cache), "state cache")

            state.unlink()
            cache.unlink()
            self.assertEqual(pick(state, cache), "none")

    def test_no_cross_job_output_or_run_tag_in_refresh_workflow(self):
        text = (ROOT / ".github" / "workflows" / "refresh.yml").read_text(encoding="utf-8")
        self.assertNotIn("CINEMELB_RUN_TAG", text)
        self.assertNotIn("steps.", text)
        self.assertIn("uv run python -m cinemelb availability", text)
        self.assertRegex(text, r"grep -Eq .*4\\\.166\\\.0")

    def test_availability_workflow_is_hourly_and_scoped(self):
        text = (ROOT / ".github" / "workflows" / "availability.yml").read_text(encoding="utf-8")
        self.assertRegex(text, r'cron: "17 11-23 \* \* \*"')
        self.assertIn('timezone: "Australia/Melbourne"', text)
        self.assertIn("group: refresh", text)
        self.assertIn("python -m cinemelb availability", text)
        self.assertIn("scripts/check_noop.py", text)
        self.assertNotIn("cinemelb refresh", text)
        self.assertNotIn("refresh-status.json", text.replace("never writes refresh-status", ""))
        self.assertIn("secrets.CINEMELB_EGRESS_KEY", text)
        self.assertIn("if: needs.build.outputs.ready == 'true' && inputs.dry_run != true", text)

    def test_state_cache_paths_match_across_workflows(self):
        def state_paths(name):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            steps = re.findall(
                r"- name: (?:Restore|Save) refresh state cache\n(.*?)(?=\n      - name:|\Z)",
                text,
                re.S,
            )
            self.assertTrue(steps)
            lists = []
            for step in steps:
                match = re.search(r"path: \|\n((?:\s+data/\S+\n)+)", step)
                self.assertIsNotNone(match)
                lists.append([line.strip() for line in match.group(1).splitlines()])
            return lists

        refresh = state_paths("refresh.yml")
        availability = state_paths("availability.yml")
        deploy = state_paths("deploy.yml")
        self.assertEqual(availability[0], refresh[0])
        self.assertEqual(availability[0], refresh[1])
        self.assertEqual(len(deploy), 1)
        self.assertEqual(deploy[0], refresh[0])

    def test_deploy_workflow_is_deploy_only_and_uses_cached_state(self):
        text = (ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")
        self.assertIn("  push:\n    branches: [master]", text)
        self.assertNotIn("workflow_dispatch:", text)
        self.assertNotIn("schedule:", text)
        self.assertIn("group: refresh", text)
        self.assertNotIn("cinemelb refresh", text)
        self.assertNotIn("cinemelb availability", text)
        self.assertNotIn("refresh-status.json", text)
        self.assertNotIn("refresh_status.py", text)
        self.assertNotIn("CINEMELB_EGRESS", text)
        self.assertIn("Restore refresh state cache", text)
        self.assertIn("Restore availability cache", text)
        self.assertIn("Save state-cache availability", text)
        self.assertIn("scripts/pick_availability.py", text)
        self.assertLess(
            text.index("Restore refresh state cache"),
            text.index("Save state-cache availability"),
        )
        self.assertLess(
            text.index("Save state-cache availability"),
            text.index("Restore availability cache"),
        )
        self.assertLess(
            text.index("Restore availability cache"),
            text.index("Pick newest availability cache"),
        )
        self.assertIn("Require cached scrape state", text)
        self.assertIn("uv run python -m cinemelb export --out dist", text)
        self.assertIn("scripts/check_live.py", text)
        self.assertIn("actions/cache/restore", text)
        self.assertNotIn("actions/cache/save", text)
        self.assertEqual(text.count("CLOUDFLARE_API_TOKEN:"), 1)
        self.assertEqual(text.count("CLOUDFLARE_ACCOUNT_ID:"), 1)
        self.assertEqual(text.count("OMDB_API_KEY:"), 1)
        self.assertNotIn("dry_run", text)
        self.assertRegex(text, r"grep -Eq .*4\\\.166\\\.0")

    def test_refresh_workflow_wires_egress_secret_only_on_fetch_steps(self):
        text = (ROOT / ".github" / "workflows" / "refresh.yml").read_text(encoding="utf-8")
        self.assertEqual(text.count("CINEMELB_EGRESS_KEY: ${{ secrets.CINEMELB_EGRESS_KEY }}"), 3)
        self.assertIn("CINEMELB_EGRESS_URL: ${{ vars.CINEMELB_EGRESS_URL }}", text)


class MetadataSeedTests(unittest.TestCase):
    def test_resolved_seed_beats_fresh_unresolved_cache(self):
        from scripts.merge_metadata import merge_posters, merge_ratings

        seed_rating = {
            "imdb": 8.1,
            "imdb_id": "tt0000001",
            "mc": 90,
            "confidence": "high",
            "fetched_at": "2026-12-20T00:00:00Z",
        }
        miss = {"confidence": "low", "fetched_at": "2026-12-31T00:00:00Z"}
        newer_good = {
            "imdb": 8.2,
            "imdb_id": "tt0000001",
            "mc": 91,
            "confidence": "high",
            "fetched_at": "2026-12-31T00:00:00Z",
        }
        merged = merge_ratings({"film": seed_rating}, {"film": miss, "extra": miss})
        self.assertEqual(merged["film"], seed_rating)
        self.assertIn("extra", merged)
        merged = merge_ratings({"film": seed_rating}, {"film": newer_good})
        self.assertEqual(merged["film"], newer_good)

        seed_poster = {
            "url": "https://example.test/seed.jpg",
            "status": "ok",
            "confidence": "high",
            "match_method": "ratings-id",
            "resolver_version": 2,
            "fetched_at": "2026-12-20T00:00:00Z",
        }
        poster_miss = {
            "status": "missing",
            "url": "",
            "confidence": "low",
            "fetched_at": "2026-12-31T00:00:00Z",
        }
        poster_newer = dict(seed_poster, fetched_at="2026-12-31T00:00:00Z")
        merged = merge_posters(
            {"film": seed_poster}, {"film": poster_miss, "extra": poster_miss}
        )
        self.assertEqual(merged["film"], seed_poster)
        self.assertIn("extra", merged)
        merged = merge_posters({"film": seed_poster}, {"film": poster_newer})
        self.assertEqual(merged["film"], poster_newer)

    def test_ci_workflows_merge_metadata_seed_before_export(self):
        for name in ("refresh.yml", "availability.yml", "deploy.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertIn("scripts/merge_metadata.py", text)
            self.assertLess(
                text.index("Restore refresh state cache"),
                text.index("scripts/merge_metadata.py"),
            )
            self.assertLess(
                text.index("scripts/merge_metadata.py"),
                text.index("python -m cinemelb export"),
            )

    def test_committed_metadata_seeds_are_usable(self):
        ratings = json.loads(
            (ROOT / "data" / "ratings.seed.json").read_text(encoding="utf-8")
        )
        posters = json.loads(
            (ROOT / "data" / "posters.seed.json").read_text(encoding="utf-8")
        )
        scored = sum(
            1
            for entry in ratings.values()
            if any(entry.get(key) is not None for key in ("imdb", "rt", "mc"))
        )
        covers = sum(
            1
            for entry in posters.values()
            if entry.get("status") == "ok" and entry.get("url")
        )
        self.assertGreaterEqual(scored, 100)
        self.assertGreaterEqual(covers, 150)


class _Resp:
    ok = True
    status_code = 200
    text = '{"nbHits": 0, "hits": []}'
    headers = {"Content-Type": "application/json"}

    def json(self):
        return json.loads(self.text)


class _Session:
    def __init__(self):
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, dict(headers or {})))
        return _Resp()


class EgressTests(unittest.TestCase):
    def test_http_routes_allowlisted_hosts_through_proxy(self):
        from cinemelb.http import Http

        class ProbeHttp(Http):
            def __init__(self, tmp):
                super().__init__(cache_dir=tmp)
                self.delay = 0
                self.session = _Session()

            def _session(self):
                return self.session

        names = ("CINEMELB_EGRESS_URL", "CINEMELB_EGRESS_KEY")
        old = {name: os.environ.get(name) for name in names}
        os.environ["CINEMELB_EGRESS_URL"] = "https://egress.example/"
        os.environ["CINEMELB_EGRESS_KEY"] = "test-key"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                http = ProbeHttp(Path(tmp))
                # Village is not proxied: the WAF 403s the worker too, so the
                # adapter falls back to Flicks instead.
                http.get("https://villagecinemas.com.au/api/algolia/sessions/hits",
                         params={"f.c": "303"})
                self.assertEqual(
                    http.session.calls[0][0],
                    "https://villagecinemas.com.au/api/algolia/sessions/hits?f.c=303",
                )
                self.assertNotIn("X-Egress-Key", http.session.calls[0][1])
                # The cache stays keyed on the original URL, not the proxy URL.
                http.get("https://prod-api.readingcinemas.com.au/settings/1")
                url, headers = http.session.calls[1]
                self.assertEqual(url, "https://egress.example/reading/settings/1")
                self.assertEqual(headers.get("X-Egress-Key"), "test-key")
                http.get("https://prod-api.readingcinemas.com.au/settings/1")
                self.assertEqual(len(http.session.calls), 2)

                http.get("https://api.fomocinemas.com.au/api/front/film/with-show")
                url, headers = http.session.calls[2]
                self.assertEqual(
                    url, "https://egress.example/fomo/api/front/film/with-show"
                )
                self.assertEqual(headers.get("X-Egress-Key"), "test-key")

                http.get("https://example.com/x", fresh=True)
                self.assertEqual(http.session.calls[3][0], "https://example.com/x")
                self.assertNotIn("X-Egress-Key", http.session.calls[3][1])

                os.environ.pop("CINEMELB_EGRESS_URL")
                http.get("https://prod-api.readingcinemas.com.au/settings/1", fresh=True)
                self.assertEqual(
                    http.session.calls[4][0],
                    "https://prod-api.readingcinemas.com.au/settings/1",
                )
                self.assertNotIn("X-Egress-Key", http.session.calls[4][1])
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


if __name__ == "__main__":
    unittest.main()
