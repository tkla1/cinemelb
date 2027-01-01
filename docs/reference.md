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
cinemelb availability         → data/availability.json (seat states, plus compact seat maps where Hoyts/IMAX publish them)
cinemelb <query>              → answers
```

Curated static metadata lives in git beside the generated data: `data/imax.json`
is the hand-verified Melbourne IMAX venue guide (specs, confidence, sources),
validated by `cinemelb/imax.py` and exported as bundle key `imax`.

**`data/usage.json`** is the committed GitHub activity snapshot shown on
`#/stats` (bundle v7 `usage`). Refresh it with
`uv run python scripts/usage_snapshot.py` (default repo `tkla1/cinemelb`).
The script calls `gh api` for the 14-day traffic views/clones and repository
stats (stars, forks, watchers, open issues, commits_30d, commits_14d,
active_days_14d, pushed_at); GitHub's traffic endpoints require push access, so
run it locally with an authorised `gh` login or pass a token with a repo-scoped
`gh` config. `export` copies the file when present, validates its shape, and
omits the panel if it is absent (an invalid file aborts the export). The schedule
workflows never refresh it — commit an updated snapshot when you want the stats
page to move.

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

uv run python scripts/harvest_registry.py       # rebuild data/cinemas.json (67 venues)
uv run python scripts/enrich_registry.py        # attach upstream chain IDs
uv run python scripts/mark_dormant.py           # keep known non-cinema rows inactive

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

### `availability` — ticket availability for popular films and every IMAX session

```bash
python -m cinemelb availability                  # refresh cache, then report
python -m cinemelb availability --offline        # use cache only
```

`cinemelb/availability.py` picks up to 12 films in the next three days that
screen at two or more venues, plus every upcoming IMAX session (there are only
a few hundred, and they sell out fastest). It queries seat maps on supported
sources (Village public index, Hoyts ticket seat map, IMAX OCAPI
seat-availability), and caches results in `data/availability.json` keyed by
`cinema_id|film_key|local_date|HH:MM`. States are available (0), limited ≤ 12
seats or under 8% left (1), front rows only (2), sold out (3), accessible seats
only (4); unknown is omitted and never guessed. Where a provider exposes seat
types (Hoyts `typeId: wheelchair`/companion; IMAX OCAPI seat-layout endpoint
`type: Wheelchair`/`Companion`), wheelchair/companion spaces are kept out of
ordinary seat counts: if only those remain the session is accessible seats only,
not generally available or sold out. Village's public index does not expose
seat types, so it cannot report accessible-only. A failed provider fetch leaves
its rows unknown and keeps any still-fresh prior entry. Front rows are Hoyts
rows A/B and IMAX seatId rows 1–2 when the provider returns a seat map; IMAX
future showtimes that only publish summary counts can still be classified by
remaining seats but cannot split accessible or front-only. IMAX OCAPI
`areaCategorySummaries` also reports available **Premium** seats (area category
`0000000002`); those counts are carried as an optional third field on
`availability.rows` (`[state, remaining, premium]`) and rendered as
"N premium seats left" alongside or instead of the ordinary badge (never on sold
out). In the UI every availability badge is prefixed with the session's own format
label (`Standard` fallback; IMAX always wins), so `Only accessible seats left` and
limited-seat cues stay attached to a named screening instead of reading as a
generic count. Rows from older caches or providers without Premium info stay
two-field.
IMAX OCAPI calls are paced at 1.5 seconds and back off on 429
because the host allows roughly 50 requests per rolling minute. Cache entries
expire after 90 minutes; the same 90-minute TTL caps reuse after a failed fetch.
`refresh` and `export` include availability when the cache exists; the hourly
CI workflow refreshes it.

Cache entries for sessions whose provider published a seat map also carry two
compact, validated fields: `layout` (`{"rows": [[label, cells], ...]}` with
one-character cell codes: `s` standard, `r` recliner, `p` premium, `b` daybed,
`d` DBOX, `w` wheelchair, `c` companion, `g` other, `.` gap) and `seat_status`
(a flattened row-major string of `1` available, `0` unavailable, `2` partly
available, `.` gap, exactly as long as the sum of cell counts). Hoyts maps come
from the ticket seat-map endpoint (`hoyts_seat_layout`); IMAX maps combine the
OCAPI seat-layout endpoint's `seatLayout.areas` with the decimal availability
string (`imax_seat_layout_map`). The export deduplicates layouts and writes
bundle v6 `seat_maps` (`layouts` plus `sessions` keyed
`cinema,film,date,minute,screen` using the screening's original pre-shift
coordinates, with `[layout index, status]` values); validation rejects unknown
characters, length mismatches, out-of-range indices and dangling keys. The film
page exposes each published map through a lazy **Seat map** disclosure; Village
has counts only, so no map. See SPEC D-047/D-049 and AC-068.

The same pass derives a venue seating catalogue (`cinemelb/seating.py`) from
session formats, canonical attribute badges and published seat-map types. It
exports bundle v6 `seating` (`features: [[key, label, kind]]`, `cinemas: [feature
indices per cinema]`), with no guessed venue features; venues with no matching
evidence have an empty list. See SPEC D-050 and AC-067.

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
them; export only accepts rows with `confidence == "high"` and `needs_review`
false, hiding scores, links and IMDb ids on low/review rows even if an old cache
entry carried them. Runtime and vote count share the decision: a repertory
screening of *AKIRA* resolves to the 1988 film rather than the remake, while
recent (2025+) releases use a ±10-minute runtime window (older titles ±5) and a
2025+ candidate with at least 50 votes is accepted only when its known runtime
is compatible. A chosen candidate whose known runtime is outside the window is
marked for review instead of trusting its vote lead. When a listing keeps a
programme prefix (`La Scala: …`), a candidate whose raw IMDb title matches the
raw listing title wins before vote sorting. Cached review rows are rechecked
once via `match_version`; a fresh row with no `omdb` source, no Metacritic score
and no review flag is retried when an OMDb key is available.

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
The validated cache is also committed as `data/ratings.seed.json`. Every workflow
that restores the state cache runs `scripts/merge_metadata.py` before enriching or
exporting: it overlays the seed onto the restored cache, preferring resolved
evidence (scores, a known IMDb id, no review flag) and newer resolved updates,
while preserving extra cache-only keys. The refresh job saves the merged cache,
so a stale unresolved CI cache cannot hide scores.

## Posters — resolve a real cover for every film

```bash
python -m cinemelb posters                  # fill data/posters.json
python -m cinemelb posters --limit 20       # smoke run (new lookups only)
python -m cinemelb posters --refresh        # ignore the cache
```

Build-time only, like ratings. IMDb's public search-suggestion endpoint returns
a poster URL with each candidate. When the accepted ratings row names an IMDb
id, the poster lookup asks that endpoint for the exact id and accepts only it
(no title-lookalike fallback); without a rating id the gate accepts an exact
normalised title or a near-exact title with a release year within one. A
cached cover whose id differs from the accepted high-confidence rating id —
including an older title-matched cover — is stale and re-resolved; a hidden
review/low rating never exposes a resolver cover. Cache entries carry
`resolver_version` (currently 2); the refresh workflow runs
`posters --retry-misses --limit 120`, which rechecks a miss from an older
resolver once even inside the 30-day TTL and retries a current-version miss
when that TTL lapses.
Films with no confident match keep their venue's poster if it is real (Palace's
`/poster/` endpoint is always its logo, so it is treated as a placeholder), and
otherwise render a typographic tile. Venue posters are exempt from the rating-id
check. Cached URLs are requested at 300×444 from the IMDb image CDN, roughly
16 KB per cover. The committed `data/posters.seed.json` is merged into the
restored CI poster cache by the same `scripts/merge_metadata.py` step, preferring
ok URLs, higher confidence, ratings-id matches and newer resolver versions or
timestamps so a fresh CI miss cannot replace a validated cover.

## Automation (GitHub Actions)

Three workflows keep **https://melb.mov** current without a local machine — two
periodic data workflows and a push-triggered deploy-only workflow:

- **`.github/workflows/refresh.yml`** (daily 07:15 Melbourne, plus Friday and
  Saturday 16:00 for weekend listings) scrapes all venues with a single
  `run_id`, retries failed venues once, gates coverage (every active venue
  attempted, no missing programme, non-zero sessions, no emptied programme),
  merges the committed metadata seeds, refreshes ratings/posters/availability, exports,
  runs the T1 checks, deploys with pinned Wrangler 4.166.0, and writes
  `data/refresh-status.json` from the write-scoped `record` job. `refresh.yml`,
  `availability.yml` and `deploy.yml` all run `scripts/merge_metadata.py` after
  restoring the state cache and before enriching or exporting.
- **`.github/workflows/availability.yml`** (hourly 11:17–23:17 Melbourne, off the top of the hour) shares
  concurrency group `refresh`, restores the refresh state cache read-only plus
  its own `data/availability.json` cache, runs `cinemelb availability`,
  re-exports from cached scrape state, and runs the same checks. It never
  writes the refresh cache or status file. `scripts/check_noop.py` compares the
  canonical bundle (all keys except top-level `generated`) and skips the deploy
  when nothing changed; `scripts/check_live.py` checks the deployed hashes.
- **`.github/workflows/deploy.yml`** runs on every push to `master`. It restores
  the same seven-path refresh state cache and the availability cache read-only,
  saves the state cache's availability copy aside, restores the dedicated
  availability cache, and uses `scripts/pick_availability.py` to keep whichever
  copy has the newest session observations (the caches stay read-only),
  fails if the cached scrape state is absent, re-exports the site, runs the T1
  checks, uploads `dist`, then deploys with pinned Wrangler 4.166.0 using
  production-scoped Cloudflare secrets and checks live hashes. It never runs
  `cinemelb refresh` or `cinemelb availability`, the coverage gate or
  `refresh_status.py`, and writes no cache or status file. Push code changes to
  `master` to publish without re-checking sessions or tickets; the scheduled
  refresh's heartbeat commits use `GITHUB_TOKEN`, so they do not retrigger it.

- **Egress proxy (`egress/`).** Reading (CloudFront/WAF) and FoMo's API
  (Imunify360) answer non-Australian IPs with 403, so GitHub's US runners
  cannot fetch them directly. `cinemelb-egress` is a small Cloudflare Worker
  whose Durable Object is pinned to the Oceania location hint (`oc`) so it runs
  in an Australian colo for any caller. `cinemelb/http.py` rewrites
  `prod-api.readingcinemas.com.au` to
  `https://cinemelb-egress.thomasklash.workers.dev/reading/…` and
  `api.fomocinemas.com.au` to `.../fomo/…` when `CINEMELB_EGRESS_URL`
  (environment variable) and `CINEMELB_EGRESS_KEY` (production secret) are set;
  local runs without them go direct. Deploy with
  `cd egress && npx wrangler@4.166.0 deploy`; set the `EGRESS_KEY` secret with
  `wrangler secret put EGRESS_KEY`. Village is not proxied: its Cloudflare WAF
  still 403s the worker because the visitor-country signal follows the caller.
- **Flicks fallback (`cinemelb/adapters/flicks.py`).** Sometimes GitHub's US
  runners receive Sun's wp-cinema pages with no bookable sessions, and a feed
  can still be unavailable when the egress proxy is not reachable. `VillageAdapter`,
  `SunAdapter` and the FoMo strategy in `generic_html`, plus the dedicated
  `FlicksAdapter` for four venues whose own sites are not parsed, therefore
  share a Flicks public timetable reader
  (`https://www.flicks.com.au/cinema/sessions/<flicks_slug>/<date>/`) for the
  next 14 days from today (Melbourne) whenever the venue's own feed fails or
  returns zero sessions. Flicks lists the same sessions, format labels and
  ticket links, plus film title/rating/director/poster, but has no accessibility
  labels or sold-out flags. A day page that fails marks the venue `partial`; if
  every day fails the venue reports an error, combining the primary feed failure
  with the fallback failure. The fallback request goes direct (Flicks is not on
  the egress allowlist). A run that uses Flicks records `covered_through` as
  Melbourne today + 13 days on its `scrape_runs` row; Sun's primary wp-cinema
  pages cover today plus six days and record today + 6 days. The coverage gate
  ignores today (its remaining sessions naturally expire through the day) and
  baseline dates after that horizon, while still failing if a future date
  inside the horizon disappears. This keeps a shorter source window (FoMo's
  direct API publishes months ahead; one-off Sun events picked up by an
  earlier Flicks fallback sit beyond wp-cinema's seven-day tabs) from looking
  like a lost programme when the primary feed returns.

Concurrency is serialised (`cancel-in-progress: false`), actions are pinned to
full commit SHAs, `permissions` is `{}` at workflow level, and Cloudflare
secrets are mapped only on the deploy step. See `docs/security-design.md` §10 for
the trust boundary, and `SPEC.md` D-035/D-037 for the rationale. `scripts/
refresh_status.py` writes UTC `Z` timestamps; `scripts/security_gate.py`
publishes its outcome through `GITHUB_OUTPUT` for workflow branching.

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
  throttled per host (350 ms default, `CINEMELB_DELAY` to override). Cached
  responses with `ETag`/`Last-Modified` are revalidated conditionally once
  stale. A short `Retry-After` is honoured; a long one fails fast and cools the
  host down for the rest of the batch. One Hoyts refresh downloads the chain
  once, not twelve times.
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
