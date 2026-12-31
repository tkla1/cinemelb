"""Build data/catalog.json: canonical film genres, directors, year and retro flag.

Sources:
* venue feeds already stored in data/cinemelb.sqlite3 (fallback)
* IMDb bulk datasets cached in data/cache/ (matched via data/ratings.json)

The committed catalog keeps the static export reproducible in CI where the
large IMDb caches are absent. Run after refreshing films or IMDb caches:

    uv run python scripts/build_catalog.py
"""

from __future__ import annotations

import csv
import gzip
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "cinemelb.sqlite3"
RATINGS = ROOT / "data" / "ratings.json"
OUT = ROOT / "data" / "catalog.json"
CACHE = ROOT / "data" / "cache"

#: Broad display order; every film genre is folded into one of these.
ORDER = [
    "Action", "Adventure", "Animation", "Comedy", "Crime", "Documentary",
    "Drama", "Family", "Fantasy", "Horror", "Music & Stage", "Mystery",
    "Romance", "Sci-Fi", "Thriller", "War", "Western", "Sport",
]

#: Raw label (lowercased) -> canonical bucket(s). Tags that are release
#: metadata rather than genre (Retrospective, New Release, Foreign, ...) are
#: deliberately absent and therefore dropped.
GENRE_MAP: dict[str, tuple[str, ...]] = {
    "action": ("Action",),
    "adventure": ("Adventure",),
    "animation": ("Animation",),
    "anime": ("Animation",),
    "animated": ("Animation",),
    "comedy": ("Comedy",),
    "dark comedy": ("Comedy",),
    "romantic comedy": ("Comedy", "Romance"),
    "rom-com": ("Comedy", "Romance"),
    "crime": ("Crime",),
    "documentary": ("Documentary",),
    "docu": ("Documentary",),
    "music documentary": ("Documentary", "Music & Stage"),
    "drama": ("Drama",),
    "historical drama": ("Drama",),
    "period": ("Drama",),
    "biography": ("Drama",),
    "history": ("Drama",),
    "family": ("Family",),
    "kids": ("Family",),
    "fantasy": ("Fantasy",),
    "horror": ("Horror",),
    "music": ("Music & Stage",),
    "musical": ("Music & Stage",),
    "opera": ("Music & Stage",),
    "ballet": ("Music & Stage",),
    "concert": ("Music & Stage",),
    "live performance": ("Music & Stage",),
    "main stage": ("Music & Stage",),
    "theatre": ("Music & Stage",),
    "mystery": ("Mystery",),
    "romance": ("Romance",),
    "sci-fi": ("Sci-Fi",),
    "science fiction": ("Sci-Fi",),
    "thriller": ("Thriller",),
    "war": ("War",),
    "western": ("Western",),
    "sport": ("Sport",),
    "film-noir": ("Crime", "Thriller"),
}


def canonical_genres(values: list[str]) -> list[str]:
    found: set[str] = set()
    for value in values:
        found.update(GENRE_MAP.get(" ".join(str(value).split()).lower(), ()))
    return [name for name in ORDER if name in found]


#: Composite programmes and seasons have no single IMDb film row.
MANUAL_TCONSTS = {
    "lord-of-the-rings-marathon-extended-editions": "tt0120737",
    "twin-peaks-the-return-ep-1-9": "tt0098936",
    "twin-peaks-the-return-eps-10-18": "tt0098936",
}


def _normalise_title(value: str) -> str:
    """Loose key for matching cinema listing titles to IMDb titles."""
    text = str(value).lower().replace("\u2019", "'").replace("&", "and")
    text = re.sub(r"'s\b", "s", text)
    text = re.sub(r"\s*\((?:[^)]*)\)\s*$", "", text)    # "(4k)", "(1984)"
    text = re.sub(r"\s*\[[^\]]*\]\s*", " ", text)        # "[70MM]"
    text = re.sub(r"\s*\+\s*.*$", "", text)            # double bills
    text = re.sub(r"^(?:wheatley series|open[- ]air)\s*:\s*", "", text)
    text = re.sub(
        r"\b(?:advance screening|boxing day previews?|final cut|directors?\s+cut|"
        r"extended editions?|4k|3d|2d|70mm|35mm|imax|remaster(?:ed)?|"
        r"restoration|20th anniversary|anniversary|previews?)\b",
        "",
        text,
    )
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return re.sub(r"^the ", "", text)


def _fallback_tconsts(
    films: list[tuple[str, str, int | None, int | None]],
    matched: dict[str, str],
) -> dict[str, str]:
    """Resolve unmatched films by normalised exact title, most-voted first."""
    wanted: dict[str, list[str]] = {}
    for key, title, _year, _runtime in films:
        if key in matched:
            continue
        wanted.setdefault(_normalise_title(title), []).append(key)
    if not wanted:
        return {}
    candidates: dict[str, set[str]] = {}
    basics_path = CACHE / "title.basics.tsv.gz"
    if not basics_path.exists():
        return {}
    types = {"movie", "tvMovie", "short", "video", "tvSpecial"}
    with gzip.open(basics_path, "rt", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(reader)
        for row in reader:
            if len(row) < 9 or row[1] not in types:
                continue
            for name in (row[2], row[3]):
                norm = _normalise_title(name)
                if norm in wanted:
                    candidates.setdefault(norm, set()).add(row[0])
    ids = {t for group in candidates.values() for t in group}
    votes: dict[str, int] = {}
    ratings_path = CACHE / "title.ratings.tsv.gz"
    if ratings_path.exists():
        with gzip.open(ratings_path, "rt", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
            next(reader)
            for row in reader:
                if len(row) >= 3 and row[0] in ids:
                    try:
                        votes[row[0]] = int(row[2])
                    except ValueError:
                        pass
    out: dict[str, str] = {}
    for norm, keys in wanted.items():
        best = max(candidates.get(norm, ()), key=lambda t: votes.get(t, -1), default="")
        if not best:
            continue
        for key in keys:
            out[key] = best
    return out


def _wanted_tconsts(
    films: list[tuple[str, str, int | None, int | None]]
) -> dict[str, str]:
    """film key -> IMDb tconst for confident matches.

    Prefer the ratings cache (already gated); for films it missed, resolve
    against the cached IMDb title index. Review-flagged matches are skipped.
    """
    from cinemelb.ratings import cache_key

    data = json.loads(RATINGS.read_text(encoding="utf-8"))
    by_cache_key = {
        key: str(entry["imdb_id"])
        for key, entry in data.items()
        if isinstance(entry, dict)
        and entry.get("imdb_id")
        and not entry.get("needs_review")
        and entry.get("confidence") != "low"
    }
    out: dict[str, str] = {}
    for key, title, year, _runtime in films:
        ck = cache_key(title, year)
        tconst = by_cache_key.get(ck) or by_cache_key.get(key)
        if tconst:
            out[key] = tconst
    out.update(_fallback_tconsts(films, out))
    for key, tconst in MANUAL_TCONSTS.items():
        out.setdefault(key, tconst)
    return out


def _imdb_basics(tconsts: set[str]) -> tuple[dict[str, list[str]], dict[str, int]]:
    path = CACHE / "title.basics.tsv.gz"
    if not path.exists():
        return {}, {}
    out: dict[str, list[str]] = {}
    years: dict[str, int] = {}
    with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
        header = next(reader)
        idx = {name: i for i, name in enumerate(header)}
        for row in reader:
            if len(row) <= idx["genres"]:
                continue
            tconst = row[idx["tconst"]]
            if tconst not in tconsts:
                continue
            raw = row[idx["genres"]]
            if raw and raw != "\\N":
                out[tconst] = raw.split(",")
            start = row[idx["startYear"]] if len(row) > idx["startYear"] else ""
            if start and start != "\\N" and start.isdigit():
                years[tconst] = int(start)
    return out, years


def _imdb_directors(tconsts: set[str]) -> dict[str, list[str]]:
    crew_path = CACHE / "title.crew.tsv.gz"
    names_path = CACHE / "name.basics.tsv.gz"
    if not crew_path.exists() or not names_path.exists():
        return {}
    by_title: dict[str, list[str]] = {}
    wanted_names: set[str] = set()
    with gzip.open(crew_path, "rt", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(reader)
        for row in reader:
            if len(row) < 2 or row[0] not in tconsts:
                continue
            if row[1] and row[1] != "\\N":
                ids = row[1].split(",")
                by_title[row[0]] = ids
                wanted_names.update(ids)
    names: dict[str, str] = {}
    with gzip.open(names_path, "rt", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(reader)
        for row in reader:
            if len(row) >= 2 and row[0] in wanted_names:
                names[row[0]] = row[1]
    return {
        tconst: [names[n] for n in ids if n in names]
        for tconst, ids in by_title.items()
    }


def main() -> None:
    con = sqlite3.connect(DB)
    rows = con.execute(
        "SELECT key, title, year, runtime_minutes, genres, directors FROM films ORDER BY key"
    ).fetchall()
    con.close()
    films = [(key, title, year, runtime) for key, title, year, runtime, _g, _d in rows]
    tconst_by_key = _wanted_tconsts(films)
    all_ids = set(tconst_by_key.values())
    print(f"films={len(films)} matched={len(tconst_by_key)} tconsts={len(all_ids)}")
    imdb_genres, imdb_years = _imdb_basics(all_ids)
    imdb_directors = _imdb_directors(all_ids)
    out: dict[str, dict[str, object]] = {}
    for key, _title, db_year, _runtime, raw_genres, raw_directors in rows:
        db_genres = json.loads(raw_genres or "[]")
        db_dirs = json.loads(raw_directors or "[]")
        tconst = tconst_by_key.get(key, "")
        genres = canonical_genres(db_genres + imdb_genres.get(tconst, []))
        directors: list[str] = []
        for name in imdb_directors.get(tconst, []) or db_dirs:
            clean = " ".join(str(name).split())
            if clean and clean not in directors:
                directors.append(clean)
        year = imdb_years.get(tconst) or db_year
        raw_retro = any(
            str(value).strip().lower() in ("retrospective", "classic")
            for value in db_genres
        )
        retro = bool(raw_retro or (year and 1901 <= year <= 2005))
        if genres or directors or year or retro:
            out[key] = {
                "genres": genres,
                "directors": directors,
                "year": year,
                "retro": retro,
            }
    payload = {
        "version": 2,
        "source": "IMDb bulk datasets + venue feeds",
        "films": dict(sorted(out.items())),
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(out)} films)")


if __name__ == "__main__":
    main()
