"""Check the crawlable static site: canonical URLs, metadata, JSON-LD, links, sitemap.

    uv run python scripts/check_seo.py dist

Exit 0 = clean, 1 = violation. Stdlib only; runs on the built dist/ directory.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote

SITE_URL = "https://melb.mov"
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
DESC_RE = re.compile(
    r'<meta\s+name="description"\s+content="([^"]*)"', re.I
)
CANON_RE = re.compile(r'<link\s+rel="canonical"\s+href="([^"]*)"', re.I)
H1_RE = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.S | re.I)
JSONLD_RE = re.compile(
    r'<script\s+type="application/ld\+json">(.*?)</script>', re.S | re.I
)
MAIN_RE = re.compile(r"<main\b[^>]*>(.*?)</main>", re.S | re.I)
HREF_RE = re.compile(r'<a\b[^>]*href="([^"]*)"', re.I)
TAG_RE = re.compile(r"<[^>]+>")


def text_of(fragment: str) -> str:
    return html.unescape(TAG_RE.sub("", fragment)).strip()


def page_file(dist: Path, path: str) -> Path:
    if path == "/" or path == "":
        return dist / "index.html"
    if path.endswith("/"):
        return dist / path.strip("/") / "index.html"
    return dist / path.lstrip("/")


def local_path(dist: Path, href: str) -> Path | None:
    if not href.startswith("/") or href.startswith("//"):
        return None
    clean = unquote(href.split("#", 1)[0].split("?", 1)[0])
    if not clean:
        return None
    target = dist / clean.lstrip("/")
    if clean.endswith("/"):
        target = target / "index.html"
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", nargs="?", default="dist")
    args = parser.parse_args()
    dist = Path(args.dist)
    failures: list[str] = []

    def fail(message: str) -> None:
        failures.append(message)

    for required in ("index.html", "robots.txt", "sitemap.xml", "data/bundle.json"):
        if not (dist / required).is_file():
            fail(f"missing {required}")

    if failures:
        for message in failures:
            print(f"FAIL {message}")
        return 1

    bundle = json.loads((dist / "data" / "bundle.json").read_text(encoding="utf-8"))
    n_cinemas = len(bundle.get("cinemas") or [])
    n_films = len(bundle.get("films") or [])

    robots = (dist / "robots.txt").read_text(encoding="utf-8")
    if "User-agent: *" not in robots or "Allow: /" not in robots:
        fail("robots.txt does not allow crawling")
    if f"Sitemap: {SITE_URL}/sitemap.xml" not in robots:
        fail("robots.txt does not point at the canonical sitemap")

    try:
        root = ET.fromstring((dist / "sitemap.xml").read_text(encoding="utf-8"))
    except ET.ParseError as exc:
        print(f"FAIL sitemap.xml is not valid XML: {exc}")
        return 1
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    urls = [el.text or "" for el in root.findall(f"{ns}url/{ns}loc")]
    if len(urls) != len(set(urls)):
        fail("sitemap.xml has duplicate URLs")
    expected = 3 + n_cinemas + n_films
    if len(urls) != expected:
        fail(f"sitemap.xml has {len(urls)} URLs, expected {expected} "
             f"(3 indexes + {n_cinemas} cinemas + {n_films} films)")
    for required in (f"{SITE_URL}/", f"{SITE_URL}/cinemas/", f"{SITE_URL}/films/"):
        if required not in urls:
            fail(f"sitemap.xml is missing {required}")

    all_html = sorted(dist.rglob("*.html"))
    if len(all_html) != len(urls):
        fail(f"dist has {len(all_html)} HTML pages but sitemap lists {len(urls)}")

    titles: dict[str, str] = {}
    descriptions: dict[str, str] = {}
    valid_paths = {u[len(SITE_URL):] for u in urls if u.startswith(SITE_URL + "/")}
    inbound: dict[str, set[str]] = {path: set() for path in valid_paths}
    page_links: dict[str, set[str]] = {}

    for loc in urls:
        if not loc.startswith(SITE_URL + "/"):
            fail(f"sitemap URL is not on {SITE_URL}: {loc}")
            continue
        path = loc[len(SITE_URL):]
        file = page_file(dist, path)
        if not file.is_file():
            fail(f"{loc}: no file at {file.relative_to(dist)}")
            continue
        raw = file.read_text(encoding="utf-8")
        titles_in = TITLE_RE.findall(raw)
        if len(titles_in) != 1 or not text_of(titles_in[0]):
            fail(f"{loc}: expected exactly one non-empty <title>")
        else:
            title = text_of(titles_in[0])
            if title in titles:
                fail(f"{loc}: duplicate <title> {title!r} (also {titles[title]})")
            titles[title] = loc
        desc_in = DESC_RE.findall(raw)
        if len(desc_in) != 1 or not html.unescape(desc_in[0]).strip():
            fail(f"{loc}: expected exactly one non-empty meta description")
        elif len(html.unescape(desc_in[0])) > 200:
            fail(f"{loc}: meta description is longer than 200 characters")
        canon = CANON_RE.findall(raw)
        if canon != [loc]:
            fail(f"{loc}: canonical {canon!r} does not match sitemap URL")
        h1 = [text_of(x) for x in H1_RE.findall(raw)]
        if len(h1) != 1 or not h1[0]:
            fail(f"{loc}: expected exactly one non-empty <h1>")
        ld_blocks = JSONLD_RE.findall(raw)
        if not ld_blocks:
            fail(f"{loc}: no JSON-LD block")
        for block in ld_blocks:
            try:
                data = json.loads(block)
            except json.JSONDecodeError as exc:
                fail(f"{loc}: invalid JSON-LD: {exc}")
                continue
            objects = data if isinstance(data, list) else [data]
            for obj in objects:
                if not isinstance(obj, dict) or obj.get("@context") != "https://schema.org":
                    fail(f"{loc}: JSON-LD object missing schema.org @context")
                if not obj.get("@type"):
                    fail(f"{loc}: JSON-LD object missing @type")
        main = MAIN_RE.search(raw)
        if not main:
            fail(f"{loc}: no <main>")
            continue
        mains = main.group(1)
        if 'class="loading"' in mains or "Loading showtimes" in mains:
            fail(f"{loc}: static main is still the loading spinner")
        if "javascript:" in raw.lower():
            fail(f"{loc}: javascript: URL in page")
        links: set[str] = set()
        for href in HREF_RE.findall(mains):
            href = html.unescape(href)
            if href.startswith(("http://", "https://", "mailto:", "tel:")):
                continue
            if href.startswith("#"):
                fail(f"{loc}: static main link is a hash route: {href}")
                continue
            target = local_path(dist, href)
            if target is None:
                fail(f"{loc}: static main link is neither internal nor absolute http(s): {href}")
                continue
            if not target.is_file():
                fail(f"{loc}: broken internal link {href} -> {target.relative_to(dist)}")
                continue
            target_path = "/" + target.relative_to(dist).as_posix()
            if target_path.endswith("/index.html"):
                target_path = target_path[:-len("index.html")]
            if target_path not in valid_paths:
                fail(f"{loc}: links to a non-page target {href}")
                continue
            links.add(target_path)
            inbound[target_path].add(path)
        if not links:
            fail(f"{loc}: static main has no internal links")
        page_links[path] = links

    # Every detail page must be reachable from its index page by a real link.
    for path, links in page_links.items():
        if path.startswith("/cinemas/") and path != "/cinemas/":
            if "/cinemas/" not in links:
                fail(f"{path}: no link back to /cinemas/")
            if path not in page_links.get("/cinemas/", set()):
                fail(f"/cinemas/ does not link to {path}")
        if path.startswith("/films/") and path != "/films/":
            if "/films/" not in links:
                fail(f"{path}: no link back to /films/")
            if path not in page_links.get("/films/", set()):
                fail(f"/films/ does not link to {path}")

    if failures:
        for message in failures[:60]:
            print(f"FAIL {message}")
        if len(failures) > 60:
            print(f"FAIL … and {len(failures) - 60} more")
        return 1
    print(f"OK   seo     {len(urls)} canonical pages, {len(page_links)} with static links, "
          f"{n_cinemas} cinemas, {n_films} films")
    return 0


if __name__ == "__main__":
    sys.exit(main())
