"""Polite, cache-first HTTP layer.

Every adapter talks to the network through :class:`Http`.  Two behaviours
matter for a scraper that fans out across ~60 venues:

* **Caching.**  Cinema sites are slow and change at most a few times a day.
  Responses are cached on disk keyed by URL + the headers that alter the
  response (notably the "is-ajax-call" header the Flicks API keys on).  A
  ``refresh`` flag on the caller bypasses the cache.
* **Failing loudly but not fatally.**  One dead cinema must not abort a
  refresh; :meth:`Http.get` raises :class:`FetchError` which the orchestrator
  records per-venue.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Mapping

import requests

from .config import CACHE_DIR, USER_AGENT

#: Headers that change *what* a URL returns, and so belong in the cache key.
KEYED_HEADERS = ("is-ajax-call", "accept")

#: Hosts that refuse non-Australian clients, mapped to their egress-proxy path
#: prefix (see ``egress/``). Only used when ``CINEMELB_EGRESS_URL`` and
#: ``CINEMELB_EGRESS_KEY`` are set; otherwise the request goes direct.
#: FoMo's API (Imunify360) rejects GitHub's US runners but answers the
#: Australian-pinned proxy with 200. Village is absent on purpose: its WAF
#: still 403s the proxy because the visitor-country signal follows the caller,
#: so the Village adapter falls back to Flicks when the index is blocked.
EGRESS_HOSTS = {
    "prod-api.readingcinemas.com.au": "reading",
    "api.fomocinemas.com.au": "fomo",
}


class FetchError(RuntimeError):
    """A request failed in a way the caller should surface per-venue."""

    def __init__(self, url: str, status: int | None, detail: str = "") -> None:
        self.url = url
        self.status = status
        super().__init__(f"{url} -> {status} {detail}".strip())


@dataclass(slots=True)
class Response:
    url: str
    status: int
    text: str
    content_type: str = ""
    from_cache: bool = False

    def json(self) -> Any:
        return json.loads(self.text)


class Http:
    """Thread-safe cached HTTP client."""

    def __init__(
        self,
        *,
        cache_dir: Path | None = None,
        ttl: int = 1800,
        timeout: float = 30.0,
        max_retries: int = 2,
        max_retry_after: float = 60.0,
    ) -> None:
        self.cache_dir = Path(cache_dir or CACHE_DIR)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ttl = ttl
        self.timeout = timeout
        self.max_retries = max_retries
        #: longest inline wait we accept from Retry-After; longer limits fail fast
        self.max_retry_after = max_retry_after
        self._local = threading.local()
        #: set True to ignore TTL and refetch (a "hard" refresh)
        self.force_refresh = False
        #: per-host politeness: minimum seconds between starts
        self.delay = float(os.environ.get("CINEMELB_DELAY", "0.35"))
        self._last_hit: dict[str, float] = {}
        self._host_blocked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    # -- internals ---------------------------------------------------------
    def _session(self) -> requests.Session:
        s = getattr(self._local, "session", None)
        if s is None:
            s = requests.Session()
            s.headers.update(
                {
                    "User-Agent": USER_AGENT,
                    "Accept-Language": "en-AU,en;q=0.9",
                }
            )
            self._local.session = s
        return s

    def _cache_path(self, url: str, headers: Mapping[str, str], body: str = "") -> Path:
        key_bits = [url]
        for h in KEYED_HEADERS:
            v = {k.lower(): val for k, val in headers.items()}.get(h, "")
            key_bits.append(f"{h}={v}")
        # A POST body changes the response just as much as the URL does (a
        # GraphQL endpoint returns a different document per query), so it has
        # to be part of the cache key.
        if body:
            key_bits.append("body=" + hashlib.sha256(body.encode()).hexdigest())
        key = hashlib.sha256("|".join(key_bits).encode()).hexdigest()[:32]
        return self.cache_dir / key[0:2] / f"{key}.json"

    def _cache_read(self, path: Path) -> Response | None:
        try:
            blob = json.loads(path.read_text(encoding="utf-8"))
            return Response(
                url=blob["url"],
                status=blob["status"],
                text=blob["text"],
                content_type=blob.get("content_type", ""),
                from_cache=True,
            )
        except (json.JSONDecodeError, KeyError):
            path.unlink(missing_ok=True)
            return None

    @staticmethod
    def _write_cache_blob(path: Path, blob: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as tmp:
            json.dump(blob, tmp)
            tmp_path = Path(tmp.name)
        try:
            tmp_path.replace(path)
        finally:
            tmp_path.unlink(missing_ok=True)

    def _cache_write(self, path: Path, url: str, r: Any) -> Response:
        resp = Response(
            url=url,
            status=r.status_code,
            text=r.text,
            content_type=r.headers.get("Content-Type", ""),
        )
        blob = {"url": url, "status": resp.status, "text": resp.text,
                "content_type": resp.content_type}
        if r.headers.get("ETag"):
            blob["etag"] = r.headers["ETag"]
        if r.headers.get("Last-Modified"):
            blob["last_modified"] = r.headers["Last-Modified"]
        self._write_cache_blob(path, blob)
        return resp

    def _cached_validators(self, path: Path) -> dict[str, str]:
        """Conditional-request headers for a cached response, if it has any."""
        try:
            blob = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        headers: dict[str, str] = {}
        if blob.get("etag"):
            headers["If-None-Match"] = blob["etag"]
        if blob.get("last_modified"):
            headers["If-Modified-Since"] = blob["last_modified"]
        return headers

    def _cache_revalidate(self, path: Path, url: str, r: Any) -> Response:
        """Refresh a cached response after a 304 without paying for the body."""
        cached = self._cache_read(path)
        if cached is None:
            raise FetchError(url, 304, "not modified but cached copy is missing")
        blob = {"url": cached.url, "status": cached.status, "text": cached.text,
                "content_type": cached.content_type}
        old = {}
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
        for key, header in (("etag", "ETag"), ("last_modified", "Last-Modified")):
            value = r.headers.get(header) or old.get(key)
            if value:
                blob[key] = value
        self._write_cache_blob(path, blob)
        return cached

    @staticmethod
    def _host(url: str) -> str:
        return url.split("/")[2] if "//" in url else url

    def _check_host(self, url: str) -> None:
        with self._lock:
            until = self._host_blocked_until.get(self._host(url), 0.0)
        remaining = until - time.time()
        if remaining > 0:
            raise FetchError(url, 429, f"host cooling down for {math.ceil(remaining)}s")

    def _block_host(self, url: str, seconds: float) -> None:
        host = self._host(url)
        with self._lock:
            until = time.time() + seconds
            self._host_blocked_until[host] = max(self._host_blocked_until.get(host, 0.0), until)

    @staticmethod
    def _retry_after(r: Any) -> float | None:
        """Parse Retry-After as delay seconds (numeric or HTTP-date)."""
        value = r.headers.get("Retry-After")
        if not value:
            return None
        try:
            return max(0.0, float(value.strip()))
        except ValueError:
            try:
                when = parsedate_to_datetime(value)
            except (TypeError, ValueError):
                return None
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())

    def _retry_delay(self, url: str, r: Any, attempt: int) -> float:
        """Delay before retrying, or raise when the requested wait is too long."""
        retry_after = self._retry_after(r)
        if retry_after is not None:
            self._block_host(url, retry_after)
            if retry_after > self.max_retry_after:
                raise FetchError(url, r.status_code, f"Retry-After {math.ceil(retry_after)}s")
            return retry_after + random.random() * 0.2
        if r.status_code == 429:
            return 5.0 * (attempt + 1) + random.random()
        return 1.0 * (attempt + 1) + random.random()

    def _egress(self, url: str) -> tuple[str, dict[str, str]]:
        """Rewrite an allowlisted host through the Australian egress proxy."""
        base = os.environ.get("CINEMELB_EGRESS_URL", "").rstrip("/")
        key = os.environ.get("CINEMELB_EGRESS_KEY", "")
        if not base or not key:
            return url, {}
        from urllib.parse import urlsplit

        parts = urlsplit(url)
        prefix = EGRESS_HOSTS.get(parts.netloc.lower())
        if not prefix:
            return url, {}
        target = f"{base}/{prefix}{parts.path or '/'}"
        if parts.query:
            target += "?" + parts.query
        return target, {"X-Egress-Key": key}

    def _throttle(self, url: str) -> None:
        host = url.split("/")[2] if "//" in url else url
        with self._lock:
            last = self._last_hit.get(host, 0.0)
        wait = self.delay - (time.monotonic() - last)
        if wait > 0:
            time.sleep(wait)
        with self._lock:
            self._last_hit[host] = time.monotonic()

    # -- public ------------------------------------------------------------
    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, Any] | None = None,
        fresh: bool = False,
        allow_status: tuple[int, ...] = (),
    ) -> Response:
        headers = dict(headers or {})
        if params:
            from urllib.parse import urlencode

            sep = "&" if "?" in url else "?"
            url = url + sep + urlencode(params, doseq=True)

        path = self._cache_path(url, headers)
        conditional: dict[str, str] = {}
        if not fresh and path.exists():
            if not self.force_refresh:
                age = time.time() - path.stat().st_mtime
                if age < self.ttl:
                    cached = self._cache_read(path)
                    if cached is not None:
                        return cached
            # Stale (or force-refreshed) cache: ask the server to revalidate.
            conditional = self._cached_validators(path)

        request_url, egress_headers = self._egress(url)
        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            if attempt == 0:
                self._check_host(url)
            self._throttle(url)
            try:
                r = self._session().get(
                    request_url, headers={**headers, **conditional, **egress_headers},
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:  # network-level
                last_err = exc
                time.sleep(0.6 * (attempt + 1) + random.random() * 0.3)
                continue

            if r.status_code == 304 and conditional:
                return self._cache_revalidate(path, url, r)
            if r.status_code in allow_status or r.ok:
                return self._cache_write(path, url, r)

            if r.status_code in (403, 429, 500, 502, 503, 504):
                retry_after = self._retry_after(r)
                if retry_after is not None:
                    self._block_host(url, retry_after)
                if attempt < self.max_retries:
                    time.sleep(self._retry_delay(url, r, attempt))
                    last_err = FetchError(url, r.status_code)
                    continue
                if retry_after is not None:
                    raise FetchError(url, r.status_code, f"Retry-After {math.ceil(retry_after)}s")
                raise FetchError(url, r.status_code, r.text[:200])

            raise FetchError(url, r.status_code, r.text[:200])

        raise FetchError(url, None, str(last_err))

    def post_json(
        self,
        url: str,
        payload: Mapping[str, Any],
        *,
        headers: Mapping[str, str] | None = None,
        fresh: bool = False,
        allow_status: tuple[int, ...] = (),
    ) -> Response:
        """POST a JSON body, with the same cache/throttle/retry semantics.

        Some platforms only speak POST — the Indy Systems GraphQL endpoint
        returns 404 for a GET — and a POST body is part of what identifies the
        response, so it is folded into the cache key.
        """
        headers = dict(headers or {})
        headers.setdefault("Content-Type", "application/json")
        body = json.dumps(payload, sort_keys=True)
        # Both the body *and* the identity headers (site-id, client-type) decide
        # what comes back, so the cache key has to cover them.
        key_material = json.dumps(
            {"headers": sorted(headers.items()), "body": body}, sort_keys=True
        )
        path = self._cache_path(url, headers, key_material)
        if not fresh and not self.force_refresh and path.exists():
            age = time.time() - path.stat().st_mtime
            if age < self.ttl:
                cached = self._cache_read(path)
                if cached is not None:
                    return cached

        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            if attempt == 0:
                self._check_host(url)
            self._throttle(url)
            try:
                r = self._session().post(url, headers=headers, data=body,
                                         timeout=self.timeout)
            except requests.RequestException as exc:  # network-level
                last_err = exc
                time.sleep(0.6 * (attempt + 1) + random.random() * 0.3)
                continue

            # A GraphQL validation error is a 200/400 with an `errors` body, so
            # callers inspect the payload; only transport-level failures retry.
            if r.status_code in allow_status or r.ok:
                return self._cache_write(path, url, r)

            if r.status_code in (403, 429, 500, 502, 503, 504):
                retry_after = self._retry_after(r)
                if retry_after is not None:
                    self._block_host(url, retry_after)
                if attempt < self.max_retries:
                    time.sleep(self._retry_delay(url, r, attempt))
                    last_err = FetchError(url, r.status_code)
                    continue
                if retry_after is not None:
                    raise FetchError(url, r.status_code, f"Retry-After {math.ceil(retry_after)}s")
                raise FetchError(url, r.status_code, r.text[:200])

            raise FetchError(url, r.status_code, r.text[:200])

        raise FetchError(url, None, str(last_err))

    def get_json(self, url: str, **kw: Any) -> Any:
        resp = self.get(url, headers={"Accept": "application/json", **kw.pop("headers", {})}, **kw)
        return resp.json()


_DEFAULT: Http | None = None


def default_http() -> Http:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = Http()
    return _DEFAULT
