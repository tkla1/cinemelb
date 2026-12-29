"""Static SEO output: one canonical HTML page per index/venue/film, sitemap, robots."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from cinemelb.export import SITE_URL, write_site


def sample_bundle() -> dict:
    dates = [f"2026-12-{day:02d}" for day in range(29, 32)] + [
        f"2027-01-{day:02d}" for day in range(1, 16)
    ]
    return {
        "version": 6,
        "generated": "2026-12-28T23:00:00+00:00",
        "dates": dates,
        "formats": ["2D", "35mm"],
        "cinemas": [
            [
                "Evil <script>alert(1)</script> Cinema",
                "Independent",
                "Brunswick",
                "1 Test St & Co",
                "javascript:alert(1)",
                ["independent"],
                -37.77,
                144.96,
                "03 1234 5678",
                "https://booking.example/x?a=1&b=2",
            ],
            [
                "Cameo Cinemas",
                "Independent",
                "Hawthorn",
                "2 Test St",
                "https://cameo.example/",
                ["independent"],
                -37.82,
                145.03,
                "",
                "https://booking.example/cameo",
            ],
        ],
        "films": [
            [
                "evil-film",
                'Evil </script><script>alert(2)</script> & "Film"',
                2026,
                "PG",
                125,
                ["Drama", "Sci-Fi"],
                "https://img.example/poster.jpg?x=1&y=2",
                "Synopsis </script><img src=x onerror=alert(3)>",
                "",
                "1234567",
                7.5,
                90,
                80,
                "",
                "",
            ],
            [
                "second-film",
                "Second Film",
                2025,
                "PG",
                100,
                ["Comedy"],
                "http://img.example/second.jpg",
                "A second synopsis.",
                "",
                "7654321",
                None,
                None,
                None,
                "",
                "",
            ],
        ],
        "screenings": [
            # date, film, minute, cinema, format, attr, sold, url, screen, avail
            [0, 0, 19 * 60 + 30, 0, 1, 0, 0, 0, 0, -1],
            [0, 0, 21 * 60, 1, 0, 0, 1, 0, 0, -1],
            [1, 1, 13 * 60 + 5, 0, 0, 0, 0, 0, 0, -1],
            [2, 0, 18 * 60, 1, 0, 0, 0, 0, 0, -1],
        ],
    }


class TestSeoSite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "site"
        write_site(sample_bundle(), self.out)

    def read(self, rel: str) -> str:
        return (self.out / rel).read_text(encoding="utf-8")

    def test_indexes_and_detail_pages_exist(self) -> None:
        for rel in (
            "index.html",
            "cinemas/index.html",
            "cinemas/evil-script-alert-1-script-cinema/index.html",
            "cinemas/cameo-cinemas/index.html",
            "films/index.html",
            "films/evil-film/index.html",
            "films/second-film/index.html",
            "sitemap.xml",
            "robots.txt",
        ):
            self.assertTrue((self.out / rel).is_file(), rel)

    def test_every_page_has_canonical_unique_metadata_and_root_assets(self) -> None:
        pages = sorted(self.out.rglob("*.html"))
        self.assertEqual(len(pages), 7)
        titles: set[str] = set()
        for page in pages:
            raw = page.read_text(encoding="utf-8")
            rel = page.relative_to(self.out).as_posix()
            path = "/" if rel == "index.html" else "/" + rel[:-len("index.html")]
            canonical = re.findall(r'<link rel="canonical" href="([^"]+)">', raw)
            self.assertEqual(canonical, [SITE_URL + path], rel)
            titles_found = re.findall(r"<title>(.*?)</title>", raw, re.S)
            self.assertEqual(len(titles_found), 1, rel)
            titles.add(titles_found[0])
            self.assertIn('href="/assets/app.', raw)
            self.assertIn('src="/assets/app.', raw)
            self.assertNotIn("./assets/", raw)
            self.assertNotIn("Loading showtimes", raw)
            self.assertIn('<meta name="description"', raw)
            self.assertNotIn('href="#/', raw.split('<main', 1)[1].split('</main>', 1)[0])
        self.assertEqual(len(titles), len(pages))

    def test_sitemap_robots_and_counts(self) -> None:
        sitemap = self.read("sitemap.xml")
        for loc in (
            SITE_URL + "/",
            SITE_URL + "/cinemas/",
            SITE_URL + "/films/",
            SITE_URL + "/cinemas/cameo-cinemas/",
            SITE_URL + "/films/evil-film/",
        ):
            self.assertIn(f"<loc>{loc}</loc>", sitemap)
        self.assertEqual(sitemap.count("<url>"), 7)
        self.assertNotIn("#/", sitemap)
        robots = self.read("robots.txt")
        self.assertIn("Allow: /", robots)
        self.assertIn(f"Sitemap: {SITE_URL}/sitemap.xml", robots)

    def test_untrusted_text_is_escaped_in_html_and_jsonld(self) -> None:
        film = self.read("films/evil-film/index.html")
        # Text/attribute context: escaped.
        self.assertIn("&lt;script&gt;alert", film)
        self.assertNotIn("<script>alert(2)", film)
        self.assertNotIn("<img src=x onerror", film)
        self.assertIn("Evil &lt;/script&gt;&lt;script&gt;", film)
        # Inline script context: valid JSON-LD, no raw closing script.
        blocks = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', film, re.S
        )
        self.assertTrue(blocks)
        parsed = [json.loads(block) for block in blocks]
        movie = next(obj for obj in parsed[0] if obj["@type"] == "Movie")
        self.assertEqual(movie["name"], 'Evil </script><script>alert(2)</script> & "Film"')
        self.assertNotIn("</script><script>", blocks[0])

    def test_javascript_urls_are_dropped(self) -> None:
        cinema = self.read("cinemas/evil-script-alert-1-script-cinema/index.html")
        self.assertNotIn("javascript:", cinema.lower())
        cameo = self.read("cinemas/cameo-cinemas/index.html")
        self.assertIn("https://cameo.example/", cameo)
        film = self.read("films/evil-film/index.html")
        blocks = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', film, re.S
        )
        movie = next(
            obj for obj in json.loads(blocks[0]) if obj["@type"] == "Movie"
        )
        self.assertEqual(movie["image"], "https://img.example/poster.jpg?x=1&y=2")
        self.assertEqual(
            movie["sameAs"], "https://www.imdb.com/title/tt1234567/"
        )

    def test_static_content_links_to_real_paths_and_shows_sessions(self) -> None:
        home = self.read("index.html")
        self.assertIn('href="/cinemas/"', home)
        self.assertIn('href="/films/"', home)
        self.assertIn('href="/films/evil-film/"', home)
        evil_cinema = self.read("cinemas/evil-script-alert-1-script-cinema/index.html")
        self.assertIn('href="/films/evil-film/"', evil_cinema)
        self.assertIn("7:30pm", evil_cinema)
        self.assertIn("1 session", evil_cinema)
        cameo = self.read("cinemas/cameo-cinemas/index.html")
        self.assertIn('href="/films/evil-film/"', cameo)
        self.assertIn("9:00pm", cameo)
        film = self.read("films/evil-film/index.html")
        self.assertIn('href="/cinemas/cameo-cinemas/"', film)
        self.assertIn("sold out", film)


if __name__ == "__main__":
    unittest.main()
