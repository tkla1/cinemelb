"""Tests for the cache/retry layer, without touching the network."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cinemelb.http import FetchError, Http


class FakeResponse:
    def __init__(self, status: int, text: str = "", headers: dict | None = None) -> None:
        self.status_code = status
        self.text = text
        self.headers = headers or {}

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []

    def get(self, url, *, headers=None, timeout=None):
        self.calls.append({"method": "GET", "url": url, "headers": dict(headers or {})})
        return self.responses.pop(0)

    def post(self, url, *, headers=None, data=None, timeout=None):
        self.calls.append({"method": "POST", "url": url, "headers": dict(headers or {})})
        return self.responses.pop(0)


class HttpCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.http = Http(cache_dir=Path(self.tmp.name), ttl=60, max_retries=2,
                         max_retry_after=5)
        self.http.delay = 0

    def test_fresh_cache_hit_skips_network(self) -> None:
        session = FakeSession([FakeResponse(200, "v1")])
        self.http._session = lambda: session  # type: ignore[method-assign]
        first = self.http.get("https://example.test/cinema")
        second = self.http.get("https://example.test/cinema")
        self.assertEqual(first.text, "v1")
        self.assertEqual(second.text, "v1")
        self.assertTrue(second.from_cache)
        self.assertEqual(len(session.calls), 1)

    def test_stale_cache_revalidates_with_etag_and_last_modified(self) -> None:
        session = FakeSession([
            FakeResponse(200, "v1", {
                "ETag": '"abc"',
                "Last-Modified": "Wed, 01 Jan 2025 00:00:00 GMT",
            }),
            FakeResponse(304),
        ])
        self.http._session = lambda: session  # type: ignore[method-assign]
        url = "https://example.test/cinema"
        self.http.get(url)
        self.http.ttl = 0
        revalidated = self.http.get(url)
        self.assertEqual(revalidated.text, "v1")
        self.assertTrue(revalidated.from_cache)
        headers = session.calls[-1]["headers"]
        self.assertEqual(headers.get("If-None-Match"), '"abc"')
        self.assertEqual(headers.get("If-Modified-Since"),
                         "Wed, 01 Jan 2025 00:00:00 GMT")
        # The 304 refreshed the cached entry's freshness.
        self.http.ttl = 60
        self.http.get(url)
        self.assertEqual(len(session.calls), 2)

    def test_force_refresh_uses_validators_but_fresh_does_not(self) -> None:
        session = FakeSession([
            FakeResponse(200, "v1", {"ETag": '"abc"'}),
            FakeResponse(304),
            FakeResponse(200, "v2", {"ETag": '"def"'}),
        ])
        self.http._session = lambda: session  # type: ignore[method-assign]
        url = "https://example.test/cinema"
        self.http.get(url)
        self.http.force_refresh = True
        self.assertEqual(self.http.get(url).text, "v1")
        self.assertIn("If-None-Match", session.calls[-1]["headers"])
        self.http.force_refresh = False
        self.assertEqual(self.http.get(url, fresh=True).text, "v2")
        self.assertNotIn("If-None-Match", session.calls[-1]["headers"])
        self.assertNotIn("If-Modified-Since", session.calls[-1]["headers"])

    def test_invalid_cache_entry_is_ignored(self) -> None:
        path = self.http._cache_path("https://example.test/cinema", {})
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{broken", encoding="utf-8")
        session = FakeSession([FakeResponse(200, "v1")])
        self.http._session = lambda: session  # type: ignore[method-assign]
        self.assertEqual(self.http.get("https://example.test/cinema").text, "v1")
        self.assertEqual(len(session.calls), 1)


class HttpRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.http = Http(cache_dir=Path(self.tmp.name), ttl=60, max_retries=2,
                         max_retry_after=5)
        self.http.delay = 0

    def test_long_retry_after_fails_fast_and_blocks_host(self) -> None:
        session = FakeSession([FakeResponse(429, "slow down", {"Retry-After": "120"})])
        self.http._session = lambda: session  # type: ignore[method-assign]
        with patch("cinemelb.http.time.sleep") as sleep:
            with self.assertRaises(FetchError) as ctx:
                self.http.get("https://example.test/one")
            self.assertIn("Retry-After 120s", str(ctx.exception))
            with self.assertRaises(FetchError) as ctx2:
                self.http.get("https://example.test/two")
            self.assertIn("cooling down", str(ctx2.exception))
        sleep.assert_not_called()
        self.assertEqual(len(session.calls), 1)

    def test_short_retry_after_is_honoured_then_retried(self) -> None:
        session = FakeSession([
            FakeResponse(429, "wait", {"Retry-After": "1"}),
            FakeResponse(200, "ok"),
        ])
        self.http._session = lambda: session  # type: ignore[method-assign]
        with patch("cinemelb.http.time.sleep") as sleep:
            self.assertEqual(self.http.get("https://example.test/one").text, "ok")
        waited = sleep.call_args[0][0]
        self.assertGreaterEqual(waited, 1.0)
        self.assertEqual(len(session.calls), 2)

    def test_http_date_retry_after_is_parsed(self) -> None:
        from datetime import datetime, timedelta, timezone
        from email.utils import format_datetime

        future = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=120),
                                 usegmt=True)
        session = FakeSession([FakeResponse(503, "busy", {"Retry-After": future})])
        self.http._session = lambda: session  # type: ignore[method-assign]
        with patch("cinemelb.http.time.sleep") as sleep:
            with self.assertRaises(FetchError) as ctx:
                self.http.get("https://example.test/one")
        self.assertIn("Retry-After", str(ctx.exception))
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
