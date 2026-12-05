# Technical reference

How the data gets in, what the commands do, and where the boundaries are. The
product overview is `README.md`; the venue list is `docs/cinemas.md`; the
static site's behaviour is `docs/site.md`; the UI contract is `SPEC.md`.

## Pipeline

```
scripts/harvest_registry.py   → data/cinemas.json     (where venues are)
scripts/enrich_registry.py    → data/cinemas.json     (what platforms call them)
cinemelb refresh              → data/cinemelb.sqlite3 (what's on)
cinemelb buzz                 → data/buzz.json        (Flicks chart + new week)
cinemelb <query>              → answers
```

**`data/cinemas.json`** is the master venue registry: name, address, suburb,
postcode, lat/lon, phone, website, tags, and which adapter owns the venue plus
its upstream IDs. It is generated from Flicks' per-venue pages (the only source
covering independents) and cross-checked against each chain's own location feed
by coordinates.

**`cinemelb/adapters/`** holds one module per booking *platform*, not per venue.
Adding a new cinema that runs on an existing platform is usually a registry
entry, not code.

**`cinemelb/models.py`** normalises everything into `Cinema`, `Film`,
`Screening`. Times are stored twice: the advertised **Melbourne wall-clock**
time and an aware UTC instant. Cinemas publish wall-clock times, and several
Australian APIs append a `Z` to local timestamps — reading those as UTC shifts
every session by 11 hours, so the wall-clock value is what adapters supply.

**`cinemelb/query.py`** is the question layer: fuzzy film resolution, time
windows, distance ranking with travel-time estimates, tag/format/accessibility
filters.

A refresh is **authoritative per venue**: whatever a venue's source says is
live replaces that venue's future screenings (so cancelled shows disappear),
but a platform that fails leaves the previous rows intact rather than blanking
them.

## Setup

```bash
uv sync

uv run python scripts/harvest_registry.py       # rebuild data/cinemas.json (63 venues)
uv run python scripts/enrich_registry.py        # attach upstream chain IDs

uv run python -m cinemelb refresh               # scrape session times
uv run python -m cinemelb trending              # sanity check
```

`--json` is a global flag and goes **before** the command:

```bash
python -m cinemelb --json film dune | jq '.screenings[].cinema'
python -m cinemelb --json trending | jq -r '.[] | "\(.rank)\t\(.title)"'
```

## Commands

Examples below write `python -m cinemelb`; inside the project environment use
`uv run python -m cinemelb …` (or `uv run cinemelb …`).

### `film` — where is this film showing?

```bash
python -m cinemelb film "the odyssey"                 # every venue, grouped
python -m cinemelb film "the odyssey" --date friday --after 18:00
python -m cinemelb film "the odyssey" --near brunswick --radius 5
python -m cinemelb film "the odyssey" --tag arthouse  # art-houses only
python -m cinemelb film "the odyssey" --format 70mm   # presentation format
python -m cinemelb film "the odyssey" --accessible    # captions / audio description
python -m cinemelb film "the odyssey" --list          # flat list, sorted by time
```

Titles are matched fuzzily, so `hunger games` finds *The Hunger Games: Sunrise
on the Reaping*. A title that is not on screen yet returns no sessions — the
data only covers what venues have actually published.

### `at` — what starts around a given time?

```bash
python -m cinemelb at 20:00 --date friday            # ±30 min by default
python -m cinemelb at 8pm --window 15 --near fitzroy
```

### `now` — what can I see in the next few hours?

```bash
python -m cinemelb now --hours 3 --near "melbourne cbd"
```

### `next` — when is the next showing near me?

```bash
python -m cinemelb next dune --near brunswick
```

Answers "the soonest screening, and how far it is" in one line per cinema.

### `week` — a film's week at a glance

```bash
python -m cinemelb week dune --days 10
```

Day-by-day venue and session counts, which is how you spot that an arthouse
release only plays weekends.

### `map` — an interactive map of results

```bash
python -m cinemelb map dune --near brunswick --radius 12 --open
python -m cinemelb map --date tomorrow --near 3000 --radius 3
```

Writes a self-contained HTML page: Leaflet map with a pin per venue (sized by
how many sessions it has), your origin and search radius, and a sidebar listing
every session with booking links. Opens instantly and works offline apart from
the basemap tiles.

### `near` — everything within a radius

```bash
python -m cinemelb near brunswick --radius 2
python -m cinemelb near "-37.7981,144.9679" --radius 1.5
python -m cinemelb near 3000 --films                # one row per film
```

Locations can be a suburb, postcode, landmark (`fed-square`), street address,
or raw `lat,lon`. Suburbs and landmarks resolve offline; anything else uses a
cached Nominatim lookup.

### `whats-on` / `trending` / `buzz` — the shape of the week

```bash
python -m cinemelb whats-on --date tomorrow
python -m cinemelb trending                      # the site's badge order
python -m cinemelb trending --local              # Melbourne demand only
python -m cinemelb buzz --refresh                # the Flicks chart + new week
```

`trending` is the same blend the site badges: 75% Melbourne demand (venue breadth
and session density over the next seven days, three venues minimum) and 25% the
Flicks Melbourne top ten. `buzz` shows the cached Flicks lists; `refresh` warms
that cache, and a missing cache degrades `trending` to local demand alone.

### `cinemas` — the venue registry

```bash
python -m cinemelb cinemas --detail
python -m cinemelb cinemas --tag arthouse
python -m cinemelb cinemas --suburb Carlton
```

### `refresh` / `stats` / `doctor` — operations

```bash
python -m cinemelb refresh                       # all venues
python -m cinemelb refresh --source hoyts        # one platform
python -m cinemelb refresh --only brunswick      # venues matching text
python -m cinemelb refresh --fresh               # bypass the HTTP cache
python -m cinemelb stats                         # what's in the database
python -m cinemelb doctor                        # adapter coverage
```

`normalise` repairs an existing catalogue after a title rule changes: it folds
listing programme prefixes (`BFF26 Parky`, `JIFF: …`, `Cult Classix: …`,
`Astor: …`) into the film's real title and key, keeps the published string in
`aka`, and moves screenings onto the merged key. A full `refresh` runs it
automatically; the command exists so a database can be corrected without
re-scraping.

### `serve` — a read-only web page

```bash
python -m cinemelb serve                # http://127.0.0.1:8787
python -m cinemelb serve --port 8799
```

Server-rendered, no JavaScript, no CDN: the same queries as the CLI in a
browser, with every view bookmarkable and the state carried in the URL. Useful
when you want to hand someone a link rather than a terminal.

### `export` — build the static site

```bash
python -m cinemelb export                        # writes ./dist
python -m cinemelb export --out site             # elsewhere
python -m cinemelb export --days 30              # next 30 days only
python -m cinemelb export --synopsis 0           # keep full synopses
```

See `docs/site.md` for the bundle shape, the build/deploy sequence and the
release gate.

## Ratings — attach IMDb / RT / Metacritic scores

```bash
python -m cinemelb ratings                  # fill data/ratings.json
python -m cinemelb ratings --limit 20       # smoke run (new lookups only)
python -m cinemelb ratings --scrape-rt-mc   # add Rotten Tomatoes
OMDB_API_KEY=... python -m cinemelb ratings # also Metacritic/IMDb via OMDb
python -m cinemelb ratings --refresh        # ignore the cache
```

Build-time only: the browser never sees a key or calls a ratings service. Titles
are normalised (`- IMAX 70MM`, `JFF26 …`, `(2003)`, `, The`, `Se7en`) and matched
against the official IMDb bulk files, with Wikidata as a fallback for IDs. The
confidence gate stores ambiguous matches as `needs_review` and never displays
them; runtime and vote count outrank recency, so a repertory screening of
*AKIRA* resolves to the 1988 film rather than the remake.

IMDb scores come from `title.ratings.tsv.gz`. OMDb's free key (1,000
requests/day) returns IMDb and Metacritic scores, but it stopped returning
Rotten Tomatoes data — its `Ratings` array no longer carries a Tomatometer.
Tomatometers therefore come from `--scrape-rt-mc`: one batched Wikidata query
maps the catalogue's IMDb IDs (`P345`) to RT pages (`P1258`), then the film
page's scorecard is parsed and gated on the IMDb year, so a remake cannot lend
its score to the original. No request touches RT's robots-disallowed `/search`.
That path is against RT/MC's terms and stays opt-in — see
`docs/api-reference/rt-metacritic.md`. Everything lands in `data/ratings.json`
(gitignored); `export` bakes it in, and `--no-ratings` leaves the fields null.

## Posters — resolve a real cover for every film

```bash
python -m cinemelb posters                  # fill data/posters.json
python -m cinemelb posters --limit 20       # smoke run (new lookups only)
python -m cinemelb posters --refresh        # ignore the cache
```

Build-time only, like ratings. IMDb's public search-suggestion endpoint returns
a poster URL with each candidate; the gate accepts an exact normalised title,
a near-exact title with a release year within one, or the IMDb id the ratings
pass resolved. Nothing looser — a wrong cover is worse than no cover. Films with
no confident match keep their venue's poster if it is real (Palace's
`/poster/` endpoint is always its logo, so it is treated as a placeholder), and
otherwise render a typographic tile. Cached URLs are requested at 300×444 from
the IMDb image CDN, roughly 16 KB per cover.

## Adding a venue or platform

1. **Venue on a known platform** — append its Flicks slug to `REGIONS` in
   `scripts/harvest_registry.py`, re-run the two harvest scripts.
   `enrich_registry.py` will match it to its chain ID by coordinates.
2. **New platform** — subclass `Adapter` in `cinemelb/adapters/base.py`,
   implement `fetch()` (and `fetch_many()` if the platform serves all venues in
   one request), register it in `cinemelb/adapters/__init__.py`, and point the
   venue's `source` at it.
3. **One-off venue needing special handling** — add a strategy to
   `GenericHtmlAdapter`.

Verify with:

```bash
python -m unittest discover -s tests -v    # offline: parsing, geo, queries
python scripts/verify.py                   # live: adapters return real data
```

Platform coverage and the inactive registry rows are listed in
`docs/cinemas.md`.

## Notes

- **Politeness.** Requests are cached to `data/cache/` for 15 minutes and
  throttled per host (350 ms default, `CINEMELB_DELAY` to override). One Hoyts
  refresh downloads the chain once, not twelve times.
- **Time zones.** Everything is anchored to `Australia/Melbourne`, with
  AEST/AEDT handled, including a fallback that works on Windows without the
  `tzdata` wheel.
- **No secrets, no accounts, no headless browser.** Only public pages and public
  JSON endpoints.
- **Data freshness.** Session times reflect the last `refresh`. Run it before
  trusting "what's on tonight".

## Verification

The cheap checks, in order:

```bash
node --check cinemelb/web/app.js
uv run python scripts/check_tokens.py --coverage --literals
uv run python scripts/check_contrast.py
uv run python scripts/check_manifest.py
uv run python scripts/check_bundle.py --against-db
uv run python scripts/check_budget.py dist
uv run python scripts/security_gate.py
uv run python tests/ui/layout.py
uv run python -m unittest discover -s tests
```

`uv run python scripts/release.py --dry-run` runs all of them plus the UI
suites. `SPEC.md` §13 lists every tier and its current status.
