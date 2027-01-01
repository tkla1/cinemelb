# STATE — cinemelb build state (handoff document)

> Written to survive a context compaction. If you are resuming, read this first,
> then `git log --oneline | head -20` and `python -m cinemelb doctor`.

## Objective

Find every cinema in Melbourne (multiplex **and** independent), build a scraper
for each, and expose a tool that answers:
- "which cinemas is film X showing at?"
- "what's on at time/date T?"
- "what's closest to location L?"

## Where things stand

| Item | State |
|---|---|
| Registry | 67 rows in `data/cinemas.json` (62 active) |
| Venues with live data | **62 of 62 active** (4 outer venues added 2026-12-30) |
| Screenings | 16,714 (2026-12-26 refresh; 230 films, 117 dates, 58 cinemas at that time) |
| Coverage window | 26 Dec 2026 – 11 Aug 2027 |
| Working adapters | hoyts, village, palace, reading, movingstory, nova, sun, acmi, imax, indy, lumos, waverley, flicks, generic_html |
| Missing adapters | none |
| CLI | `python -m cinemelb {film,at,now,near,next,week,whats-on,trending,buzz,cinemas,search,stats,doctor,refresh,availability,normalise,map,ratings,posters,serve,export}` |
| Web UI | `python -m cinemelb serve --port 8765` — SSR, stdlib, read-only |
| Static site | **https://melb.mov** (custom domain) · https://cinemelb.pages.dev — `python -m cinemelb export` → Cloudflare Pages |
| Tests | 239 unit tests, 1 skipped; `uv run python -m unittest discover -s tests` + 7 Playwright UI suites (`layout`, `states`, `search`, `film`, `alias`, `search_history`, `features`) |
| Verification | `uv run python scripts/security_gate.py` + the SPEC §9 ladder |
| Docs | `README.md` is the product page; CLI/data in `docs/reference.md`, site in `docs/site.md`, venues in `docs/cinemas.md` (SPEC D-028) |

### Refresh gate respects fallback coverage horizon (2026-12-31)

- FoMo East Brunswick's direct API is blocked from GitHub runners (Imunify360
  403), so it is scraped through Flicks, which publishes only a 14-day window.
  The committed baseline still held future dates from an earlier direct FoMo
  scrape, so the coverage gate flagged those far dates as `emptied` even though
  the fallback had every date it offers.
- Flicks fallback results now set `AdapterOutput.covered_through` (today + 13
  days); `scrape_runs` stores it (`covered_through`, migrated in place), and
  `scripts/refresh_status.py gate` ignores baseline dates after that horizon
  while still failing when a date within the horizon disappears. `record`
  keeps per-date baselines and only updates them after a deployed run.
- Covered by `tests/test_flicks_fallback.py` and `tests/test_ci.py`; docs in
  `docs/reference.md`.
- `cinemelb-egress` now also proxies `api.fomocinemas.com.au` under `/fomo/`;
  a Cloudflare Worker pinned to Oceania returned 200 with the full timetable
  (vs. Imunify360 403 from GitHub's US runners), so normal runs use FoMo's
  direct API again. Flicks remains the fallback when the proxy or feed fails.
- The gate now also excludes the in-progress Melbourne day from baseline
  comparisons: an evening run legitimately has fewer of today's sessions than a
  morning baseline and previously flagged 16 venues as `emptied`.
- Sun's primary wp-cinema pages cover only today + 6 days and now record that
  horizon in `covered_through` (the wider Flicks fallback still records today +
  13). This prevents one-off Jan 9–10 sessions left in the baseline by an
  earlier Flicks fallback from flagging Sun as emptied when the primary feed
  recovers. Covered by `tests/test_flicks_fallback.py`.

### Seating catalogue and in-site seat maps (2026-12-28, D-049/D-050, phases 28–29)

- `cinemelb/seating.py` maps published session formats, canonical attribute badges
  and seat-map type codes to 15 ordered features (premium / seating / special /
  access; 8 formats such as Vmax/GMAX/IMAX excluded as screen or event labels).
  Export writes bundle v6 `seating` (`features`, one feature-index list per
  cinema); current data fills 37 of 62 venues, the rest stay honestly unknown.
  Chips show on `#/cinemas`, venue hero, and day-view venue cards; `Live seat
  map` appends where a mapped session exists.
- `availability.py` now keeps validated compact `layout` + `seat_status` on
  cached Hoyts/IMAX sessions (`data/availability.json`; 2,385 sessions observed,
  430 with maps). `refresh`/CLI write maps through `build_cache(maps=...)`;
  `bundle_seat_maps` emits bundle v6 `seat_maps.layouts` (deduped) +
  `seat_maps.sessions` keyed by original pre-shift screening coordinates to
  match each session row. Validation rechecks layout/status chars, lengths and
  every ref.
- Sessions with a map get a lazy **Seat map** button in the session-table notes
  cell; opening expands a labelled `role="img"` summary grid (token-styled seat
  shapes by type, available/unavailable/partial states, legend, no per-seat tab
  stops) with an internally scrolling region on phones (`contain: inline-size`)
  and no extra network request. Village remains counts-only. Current export:
  52 deduped layouts / 432 session refs; bundle ~215 KB gz (cap raised to
  500 KB, D-049).
- Available evidence: `data/availability.json` (fresh maps at export), no new
  CI secrets or workflows; `.github/workflows/availability.yml` already runs
  the refresh that populates map fields, and `deploy.yml` deploys on push.
- Docs: SPEC v10 §3/§5/§6/§8, D-049/D-050, AC-067/AC-068; `docs/site.md`,
  `docs/reference.md`. Tests: `tests/test_seating.py`, `tests/test_features.py`,
  `tests/test_export.py`, `tests/ui/features.py`.

### Deploy availability cache selection (2026-12-28, D-053)

- `deploy.yml` now copies the state cache's `data/availability.json` aside
  before restoring `cinemelb-avail-v1`, then `scripts/pick_availability.py`
  keeps the valid copy with the newest session observation (max `fetched_at`,
  then `generated_at`). Previously the older availability cache could
  overwrite the refresh cache's fresh counts and seat maps, leaving live with
  zero availability after TTL pruning. Caches stay read-only; no cache is
  saved. Covered in `tests/test_ci.py`; docs in D-053,
  `docs/reference.md`, `docs/security-design.md`.

### CI egress proxy and Village fallback (2026-12-27)

- GitHub's US runners are 403 from Village (Cloudflare) and Reading
  (CloudFront/WAF); Australian IPs get 200. `egress/` deploys
  `cinemelb-egress`, a Cloudflare Worker whose Durable Object is pinned to
  Oceania (`locationHint: "oc"`), with an `EGRESS_KEY` secret and an allowlist
  of Reading only (GET only).
- The DO fixes Reading, but Village still answers 403 through it: the
  Cloudflare WAF decides by visitor country, which follows the caller rather
  than the colo (`cf.colo` is already `MEL`; a no-visitor fetch from the DO is
  still 403). Village is therefore not proxied.
- `cinemelb/http.py` rewrites Reading through the proxy when
  `CINEMELB_EGRESS_URL` (production variable) and `CINEMELB_EGRESS_KEY`
  (production secret, fetch steps only) are set. Local runs without them go
  direct.
- `.github/workflows/deploy.yml` (runs on pushes to master, D-046) rebuilds and deploys
  code from the latest cached scrape state: it restores the seven-path state cache
  and availability cache read-only, fails if `data/cinemelb.sqlite3` is absent,
  exports and runs the T1 checks, then deploys with pinned Wrangler 4.166.0 and
  checks live hashes. Pushing to `master` is the normal deploy path. It never runs
  `cinemelb refresh`, `cinemelb availability`, the coverage gate or
  `refresh-status.json` and saves no cache; periodic data refresh stays in
  `refresh.yml` and `availability.yml`, sharing `refresh` concurrency.
- `availability.yml` restores the same seven-path state cache as `refresh.yml`
  (actions/cache versions keys by the path list, so a shorter list never
  matched), and its deploy job runs only when the build restored state
  (`needs.build.outputs.ready == 'true'`), so a missing cache skips instead of
  failing on the absent `dist` artifact.
- `VillageAdapter` falls back to Flicks' public timetable
  (`https://www.flicks.com.au/cinema/sessions/<flicks_slug>/<date>/`, 14 days)
  when the Village index query fails and the venue has `flicks_slug`. Flicks
  supplies films (title, rating, director, poster), times, premium format
  labels (Gold Class, Vmax, Vpremium, Drive-In, Vjunior, …) and Village ticket
  links; it carries no captions/audio-description labels or sold-out flags, so
  those stay empty/unknown on the fallback path. A day page that fails marks
  the venue `partial`; all days failing is a venue error.
- 2026-12-30: the Flicks fallback was extracted to
  `cinemelb/adapters/flicks.py` and shared with `SunAdapter` and FoMo
  (`generic_html`). The scheduled refresh run 52653431542 failed coverage with
  Sun emptied (CI got wp-cinema pages with zero bookable sessions) and FoMo
  stale (API 403 from Imunify360). Sun now falls back when it reads no pages or
  no sessions; FoMo falls back when its API raises or returns zero rows. Both
  keep the primary failure in `note` and report both failures if Flicks also
  fails.

### Metadata confidence fix (2026-12-27, D-044, phase 24)

- Recent-release runtime tolerance: ±10 minutes when either side is 2025+ (base ±5);
  a 2025+ candidate with ≥50 votes is accepted only when its known runtime is
  compatible. A chosen candidate whose known runtime is outside the window becomes
  `needs_review`, even if it leads on votes. Cached review rows recheck once via
  `match_version=2`.
- Export displays only `confidence == "high"` rows with `needs_review` false; hidden
  review/low rows export null/empty scores, links and IMDb id, and no resolver cover.
  Resolver posters are accepted only when their `imdb_id` equals the accepted rating
  id; stale `ratings-id` entries are re-resolved. Venue posters remain exempt.
- Data repaired from backups in `scratch/backups/metadata-fix-2026-12-27/`:
  Minotaur → tt37118301 (IMDb 7.6, MC 90), Hexed/Disney’s Hexed → tt38077943
  (6.6/RT 68/MC 57), Behemoth! → tt36415529 (7.2/MC 71), Fatherland, Look Back and
  Sense and Sensibility corrected; BTS Arirang, Chopin, La Scala Otello, Opéra de
  Paris Eugene Onegin and Grey Gardens stay hidden (no scores). Metadata audit shows
  16 benign legacy/aka/runtime-difference or hidden rows and no low-confidence scores.
- Verified: `tests.test_ratings tests.test_posters tests.test_export` 96 tests green;
  full unit suite 218 tests, 1 skipped; `node --check`, `check_tokens --coverage
  --literals`, `check_contrast`, `check_manifest`, `security_gate` PASS; export
  16,714 sessions · 230 films · 58 cinemas · 117 dates; `check_bundle --against-db
  --titles` OK; budgets OK (203.8 KB gz bundle); all 7 UI suites pass. Rollback:
  restore the two cache backups and revert the code/docs/tests; no DB/schema change.

### CI, IMAX guide and ticket availability (2026-12-26, D-035–D-037)

- `.github/workflows/refresh.yml` — daily 07:15 + Fri/Sat 16:00 Melbourne full
  scrape/export/deploy with coverage gate, retry pass and pinned Wrangler
  4.166.0. `.github/workflows/availability.yml` — hourly 11:00–23:00 Melbourne,
  same `refresh` concurrency group, restores refresh state read-only, refreshes
  only `data/availability.json`, re-exports and skips deploy when
  `scripts/check_noop.py` sees the canonical bundle unchanged. CI helpers
  (`scripts/refresh_status.py`, `scripts/check_noop.py`, `scripts/check_live.py`)
  and workflows are tested in `tests/test_ci.py`.
- IMAX: `data/imax.json` holds 4 curated Melbourne venues (screen size, seats,
  projection, 70mm, laser, confidence, sources); `#/imax` guide ranks screens and
  day filter has an IMAX chip. See SPEC D-036 / AC-053.
- Availability: `cinemelb availability` refreshes seat states for up to 12
  popular films in the next 3 days plus every upcoming IMAX session into
  `data/availability.json` (Village/Hoyts public seat maps; IMAX seat map with
  summary fallback; limited / front rows only / sold out / accessible seats only).
  Hoyts wheelchair seats and IMAX seat-layout `Wheelchair`/`Companion` seats
  are tracked separately so an accessible-only session is never shown as
  generally available; Village does not expose seat types, and IMAX
  summary-only future showtimes cannot split accessible counts.
  Bundle v5 appends the slot per screening; cards and film rows show the badge;
  `tests/ui/features.py` covers both features.
- Docs: SPEC D-035–D-037, AC-053–054; `docs/security-design.md` §10;
  `docs/reference.md` Automation + availability command.

### Static site

`cinemelb export --out dist` writes a self-contained SPA: `index.html`, two
content-hashed assets, `_headers`, `robots.txt`, and `data/bundle.json`
(16,397 sessions · 366 films · 58 cinemas · through 11 Aug 2027; 1.6 MB raw,
~205 KB gzipped). Deployed to the Cloudflare Pages project `cinemelb`, served
at **https://melb.mov** (apex + `www`, proxied CNAMEs in zone
`fb761027bb579a86024a0e26380ae68b`) and at https://cinemelb.pages.dev:

```bash
python -m cinemelb refresh
python -m cinemelb ratings --scrape-rt-mc
python -m cinemelb posters
python -m cinemelb export --out dist
npx wrangler pages deploy dist --project-name cinemelb --branch main
```

Pushing a commit to `master` triggers the **Deploy site** workflow (D-046),
which verifies and publishes from the latest cached state. For local verification,
`uv run python scripts/release.py --dry-run` runs the full T0-T3 ladder
(including all five Playwright suites), rebuilds `dist`, and stops before
push/deploy. A full `scripts/release.py` run remains a local fallback that also
pushes and deploys with a pinned wrangler and polls the production alias until
its hashed assets match.

`dist/` is gitignored — it is a build artifact of `data/cinemelb.sqlite3`.
`cinemelb/web/` is the source shell and is committed (`.gitignore` had a blanket
`*.html` rule that silently excluded the shell's `index.html`; there is now an
exception for `cinemelb/web/*.html`).

### Cinema type and Rotten Tomatoes (2026-11-26, phase 9)

- The filter bar now has **All cinemas / Cinema chains / Independent cinemas**.
  The exporter derives an `independent` tag on each bundle cinema row from
  `CHAIN_BRANDS = {Hoyts, Village, Reading, Palace, IMAX}` (`export._cinema_tags`);
  `_validate` rejects a missing/duplicated tag, so the filter cannot silently
  turn a multiplex into an indie. The chain dropdown only lists brands in the
  chosen half.
- OMDb no longer returns a Tomatometer (`Ratings` carries IMDb + Metacritic
  only; `tomatoes=true` is `N/A`). `ratings --scrape-rt-mc` now joins IMDb IDs
  to Wikidata's RT IDs (`P345` -> `P1258`) in five batched SPARQL requests
  (`_wikidata_rt_ids`, 177/239 mapped), then reads the film page's scorecard
  with the existing year gate. RT's site search is robots-disallowed and is not
  used; generated slug guesses remain a fallback. Still an explicit opt-in
  because RT/MC terms forbid automated collection.
- 2026-11-26 build: **184 of 390 films carry a Tomatometer** (217 IMDb, 154
  Metacritic) after the P1258 join plus slug-guess fallback. The OMDb key is
  optional for MC coverage; the key is a secret, keep it in `.env`
  (`OMDB_API_KEY`), never in the bundle.

Bugs found and fixed while finishing the SPA (all verified in a browser against
the built bundle and again against the live deploy):

1. `boot()` called `tickClock()` before `loadBundle()`, and `tickClock` read
   `S.bundle.dates` — the page threw on first paint and never loaded the data.
2. The chain filter read `.chain` on a cinema **row array** (always `undefined`),
   so choosing any chain emptied the page.
3. `isPast()` only considered today's rows, so yesterday's sessions still
   appeared in a film's "all sessions" list. It now compares the date index.
4. `render()` read `S.route` after rendering the rail, leaving the highlighted
   day one click behind.
5. Replaced the stylesheet, which had been written for an older `app.js` and no
   longer matched the markup (the rewrite died mid-step; see Git below).
6. Smaller: duplicate start times in the card time row, duplicated session
   notes (`IMAX 3D … 3D`), "nothing left today" shown when a filter hid the
   sessions, missing `#foot-meta` counts, no-op suggestion list, no `/` focus
   shortcut, low-contrast active day in light mode.
7. Poster URLs were not always URLs. Palace publishes `posterOverride` as a
   bare CMS filename (`BFF26 Parky 345x500.gif`) and Cinema Nova has
   site-relative teaser images (`/media/Webtiles/…`), so 20 films asked the
   static host for `/BFF26 Parky 345x500.gif` and 404ed. The Palace adapter now
   resolves those through its `/poster/` endpoint (verified 200 for all 12) and
   Nova resolves against its own site.

Grouping and time filters were added after the location work. A day holds ~1,900
sessions, so the listing pivots three ways — by film (default), by cinema (one
expandable card per venue) and by time (film cards split into morning /
afternoon / evening / late night). A film page offers the same pivot: by day,
by cinema or by time. Two session-level filters sit alongside the existing chips:
**After** a time of day, and **Within** a drive time once a location is set.
"Leaves time to get there" is now travel-aware — it uses the drive estimate plus
20 minutes rather than a flat 20. The grouping choice is a view preference and
is persisted in `localStorage`; filters are in memory only. Clearing the location
also clears the drive-time filter, so a hidden control cannot keep hiding
sessions.

Three follow-ups after using it on a phone: the time-of-day sections are now
`<details open>` and collapse on a tap; sessions starting before 06:00 are
shifted onto the previous listing day (`minute + 1440`, `date - 1` at index time,
rows on the first day dropped), so a 00:31 on the 27th is the 26th's Late night
and `isPast`/`isTooSoon` compare absolute minutes; and the grouping control moved
into the day/section heading row, with tighter padding and a shortened mobile
count, cutting the chrome above the first card from ~371 px to ~337 px on an
iPhone 13 viewport. Verified in Chrome at both sizes with no console errors.

Bundle v3 adds the `aliases` map (`film key -> published titles`) on top of v2:
search matches the listing strings kept in `aka`, so programme codes still find
the cleaned film (D-016). Bundle v2 adds venue and rating fields: cinema rows are
`[name, chain, suburb, address, website, tags, lat, lon, phone, booking_url]` and
film rows append `[imdb_id, imdb, rt, mc, rt_url, mc_url]`. Every film card now
carries an arrow into its own page, every venue line shows its address plus a
Google Maps "Directions" link (and site/booking/phone when known), and ratings
render only when present. Scores are build-time data: `python -m cinemelb ratings`
fills `data/ratings.json` (local IMDb bulk join, Wikidata fallback, OMDb for
IMDb/MC when keyed, opt-in direct RT/MC parsing), and `export` bakes whatever
is cached into the bundle. See `docs/api-reference/` for sources and terms.

First full ratings pass (26 Nov, no OMDb key): 248 of 393 films resolved to an
IMDb id, **218 IMDb scores**, **158 Metascores** via the keyless Metacritic
finder, 0 Rotten Tomatoes, 0 failures. RT needs `--scrape-rt-mc` (OMDb no
longer returns it); `AKIRA` resolved to `tt0094625` (1988), which is the case
the confidence gate exists for. The datasets live in `data/cache/` (755 MB, cached
and pickled); `data/ratings.json` is gitignored and rebuilt by the command.

**Covers and sorting (26 Nov follow-up).** Palace's `/poster/<name>` endpoint
answers every filename with the same Palace Cinemas logo, so films at its nine
venues were showing the house advert as a cover, and only 192 of 393 films had
any cover at all. `python -m cinemelb posters` now resolves covers from IMDb's
public search-suggestion endpoint into `data/posters.json` (gitignored),
accepting an exact normalised title, a near-exact title with a year within one,
or the ratings pass's IMDb id; Palace `/poster/` URLs are treated as
placeholders and dropped. Result: **287 IMDb covers + 31 real venue covers =
318 of 393 films**, and 16 of today's 17 films have a real cover; the remaining
75 fall back to an initials tile. The card shows a 44×66 cover and puts
`IMDb 7.5 · MC 55` in its meta line, the film page shows a 132×198 (96×144 on
mobile) cover, and a broken/missing image degrades to the initials tile. A
**Sort** select beside the grouping control offers Soonest / Top rated /
Title A–Z / Nearest (the last only with a place set); Top rated averages the
available scores normalised to 0–1, unrated films last. Both the sort and the
grouping are persisted in `localStorage`. Metascore `0` (Metacritic's "no
reviews yet" sentinel) is dropped at export, so no card shows a bogus `MC 0`.

**Poster grid + full search (26 Nov, second follow-up).** The day listing has a
layout toggle beside Sort: the list, or a responsive poster grid (3 columns on
a phone, up to 8 on desktop). Tiles carry the cover, scores and next session;
the whole tile links to the film page. Grid/list is stored with the grouping in
`cinemelb-view`. Pressing Enter in the header search now routes to
`#/search/<query>` — a full results page with every match as poster tiles,
Best match / Top rated / Title A–Z sorting, and the day filters and location
bar hidden (they describe sessions, not films). The header dropdown stays a
six-item shortcut and adds a **See all N results** row. Search-result tiles
show the date when the next session is not today; on phones the cinema count is
dropped so the next time fits.

**Title hygiene (26 Nov).** Listings inject the programme into the film title:
`BFF26 Parky`, `JIFF: Paper Tiger`, `Cult Classix: Suspiria (4k)`,
`Astor: The Last Waltz`, `CASFFA: …`, `Jodofest: …`. Those prefixes split one
film from its screenings elsewhere and broke scores/covers, which are keyed by
title. `cinemelb/titles.py` strips the programme/venue prefix before the key is
built, keeps the published string in `aka`, and `Store.normalise_films()` (run
by every `refresh`, or manually via `cinemelb normalise`) renames and merges
existing rows and moves their screenings. Result: 45 prefixed titles cleaned,
390 films after 3 merges, 0 orphans, 0 duplicates, and the ratings cache still
resolves because its keys were already prefix-free.

**Spec-driven UI harness (26 Nov).** `SPEC.md` is now the authoritative UI spec
(problem, constraints, data contracts, required states, 39 acceptance criteria,
decision log, phase plan). It was produced with the reusable
`spec-driven-design` skill and the prior design-tooling research. Phase 1 is
complete: `cinemelb/web/tokens.json` -> generated block in `app.css` (25 tokens,
`scripts/build_tokens.py`), `components.json` (18 components), `gallery.html`
driven by the real `window.CINEMELB.render` functions, and the T0/T1 checks
(`check_tokens`, `check_contrast`, `check_manifest`, `check_bundle`,
`check_budget`). Score colours and focus rings moved from literals to tokens;
`--text-3` was raised to meet AA.

Phases 2-10 are also complete: card/tile/session states, control sizes and the
token focus ring, live-count announcements and reduced motion, combobox option
semantics, the film-page groupings, alias search (bundle v3), and film-page
continuity (phase 10: time-bucket scope links, the session table, icon venue
actions, Time/Distance cinema sort). The structural gate is four Playwright
scripts (`layout`, `states`, `search`, `film`) plus `alias`, all under
`tests/ui/` and run with plain `uv run python` (Playwright is a dev dependency).
They measure geometry, computed style, focus and ARIA at 320/390/1280 and never
screenshot. Current build: bundle 203.3 KB gz, JS 48.3 KB gz, CSS 9.0 KB gz,
HTML 1.9 KB gz; 186 unit tests; text contrast 4.5:1 in both themes. Border
contrast is a recorded phase-3 warning (D-010). `components.json` is the
agent's index; screenshots are reserved for appearance questions.

**Security gate (26 Nov).** `uv run python scripts/security_gate.py` is the one
deterministic, offline check: gitleaks scans the publishable snapshot and every
commit, ruff's flake8-bandit rules cover Python sinks, the three reviewed JS
sinks are checked directly, and the project invariants + lock + bundle follow.
It runs in about 1.1s and exits 2 rather than pass if a scanner cannot run.
Dependency CVEs are deliberately an online companion (`uvx pip-audit`), not part
of the fast gate. Design and rejected alternatives: `docs/security-design.md` §9.

A Cloudflare Pages *probe* project (`cinemelb-spa-probe`) still exists from the
hosting experiment; it is unreferenced and can be deleted from the dashboard.

**Location.** The SPA has a "Near me" bar: a typed suburb/address or the
browser's geolocation, resolved against a `places` gazetteer in the bundle
(83 landmarks + every venue suburb) with a Nominatim fallback for street
addresses. With a place set, each film leads with `1.6 km` and both estimates
(`~4 min drive`, `~7 min PT`), and every venue on a film page shows the same
pair. Distances are great-circle; car time divides by 22 km/h (`DRIVE_KMH`) and
PT by 18 km/h plus a 5-minute wait/egress (`TRANSIT_KMH`, `TRANSIT_WAIT`),
matching `cinemelb.geo.SPEED_KMH` so the page and CLI agree. Each estimate is
also a Google Maps directions link in its own mode (venue coordinates as the
destination, no origin, new tab) — phase 16, D-029. Since phase 13 the
page also reads a position silently when `navigator.permissions.query` already
reports `granted`; a first-time visitor is not prompted and can use the bar.
Clear writes a `cinemelb-nolocate` preference and stops the silent reacquire
until the user asks for a place again. GPS coordinates stay in memory; only
typed places are persisted.

**Day view (phase 13, D-023).** The current day now opens with **Starting
soon**: up to five unique films with a catchable session in the next 120
minutes, each naming time, venue, suburb and (with a place) distance plus both
travel estimates. Without a place the rows order by start; with one they order
by leave-by time under the active travel mode.
The module is hidden when nothing qualifies, respects every filter, and uses the
session's ticket URL for the time link. The film cards below are denser: 36x54
cover, 14px title, 11.5px meta, a relevant venue (`Cinema Nova +2`; nearest when
placed), and up to three distinct start times at every width (all when <=3, `+N`
otherwise). The old
`display:none` on phone time pills is gone. `app.js` moved to 27.0 KB gz, so the
JS cap is 28 KB gz (D-024), still 4% headroom; bundle/CSS/HTML caps unchanged.

**Dual travel estimate (2026-12-05, D-025).** Every distance now carries two
planning figures — the car estimate and a public-transport one — as one pair,
car first: a drawn car then `~9 min drive`, a tram then `~16 min PT`. The icons
are `aria-hidden`; the words name the mode. The pair appears on film cards, the
Starting soon rows, venue lines, cinema cards and the film hero, and in the near
bar. PT divides by 18 km/h and adds a 5-minute wait/egress, so a short hop does
not read as "1 min". Two new day sorts, **Soonest by car** and **Soonest by PT**,
order films by the leave-by minute under each mode; they can produce different
first cards. Both persist in `cinemelb-sort` and disappear (falling back to
Soonest) when the place is cleared. The Within filter stays a car ceiling, and
the carry-time lead still uses the drive estimate.

Phase 13 is committed as `4ecbf5d` and pushed to `origin/master`; the full
`release.py` ladder (syntax, tokens, contrast, manifest, bundle, budget,
security, unit and all five Playwright suites) is green. The Cloudflare deploy
step stopped because this shell has no `CLOUDFLARE_API_TOKEN`, so the live alias
may still serve the previous build. Rerun `uv run python scripts/release.py`
with the token exported, or deploy `dist` with the pinned wrangler command.

**Venue index and chain marks (phase 15, D-026/D-027; marks restated in D-030/D-031).** `#/cinemas` is a real
route now, linked as **Cinemas** in the header: every venue in the build, grouped
by chain (Village, Hoyts, Palace, Reading, IMAX, ACMI, Metro, United) with the
fourteen independents in a final **Independent** group. Each card carries the
venue and its suburb once, street address, up to four tags, the four icon
actions and the next session it sells ("Next 7:30pm today · 412 sessions ahead",
or "No sessions in this build"); the head reports the venue count and the
sessions ahead through the last covered date. The day filters and near bar hide
on that route.

Chain marks are the chains' **own wordmarks**, drawn in `currentColor` at 15px
in the group heading, `aria-hidden` with the chain name in `.sr-only` text
beside it. Four are inlined SVG path data (`CHAIN_LOGOS`): Village (196x18,
one path), Hoyts (133x40, ten paths), Reading (111x31, two paths) and ACMI
(248x56, one path). Palace publishes only a 460x84 white-on-alpha PNG, which
is used as a CSS **mask** (`CHAIN_MASKS`) so its ink is `currentColor` too; its
canvas is mostly padding, so it is cropped to the ink (459x62, aspect 7.403,
7.3 KB gz) and drawn 111x15 rather than 82x15 — the uncropped version halved
the letter height and read as a smudge (D-034). IMAX Melbourne and United sit
behind Cloudflare
bot protection with no vector mark, and Metro's logo is full-colour raster, so
those three show their name as text; the independents never had a mark. No
request, no logo file in `dist/assets`, no export change. The eight
`--brand-*` tokens from the first pass were deleted (tinting a real wordmark
with a guessed hue misrepresents the brand), so the token set is back to 25.
The marks took `app.js` to 48.3 KB gz, so the JS cap is now **100 KB gz**
(D-031, at the user's direction); CSS is 9.0 of 12 KB and HTML 1.9 of 6 KB.

**Venue names read once (phase 19, D-033).** Four surfaces printed the stored
name and then the suburb beside it, so "Hoyts Frankston" became "Hoyts
Frankston Frankston". `venueNameHtml` now splits the chain's brand from its
branch for display only — the brand at 620, the branch at 450 in `--text-2`,
both on the same line — and `suburbInName` hides the separate suburb when the
stored name already contains it. 43 chain rows split and 30 repeated suburbs
(23 chains + 7 independents) are suppressed; venues whose branch does not name
the suburb keep it ("Hoyts Northland · Preston", "Village Century City · Glen
Waverley"). Labels, Maps links and sort keys still use the full stored name, and
independents render unchanged as one phrase. No bundle, token or schema change;
app.js 43.2 KB gz, CSS 8.9 of 12.

**Village ticket links (2026-12-05).** Every Village session used to link to
`/order/tickets`, which is a mid-flow step: opened cold it answers "Invalid Order
State — This page was not accessed correctly. Please follow the correct order
process." The adapter now builds `/order/seats?cinemaId=<id>&sessionId=<sid>`,
verified in a browser on an allocated-seating venue (Southland, full seat map)
and a drive-in (Coburg, "Drive-in sessions do not require seat selection"). All
6,316 Village ticket URLs in the current bundle use the new path.

iOS was handled explicitly after it "did nothing" in testing: the top-left brand
mark was a circle with crosshair ticks, which read as a second locate button and
swallowed taps (it is a film-strip now, and the locate control is a map pin);
`#q`/`#near-q` are exactly 16px so Safari does not zoom on focus; the request
checks `isSecureContext`, names the iOS permission path on `code 1`, and puts a
15-second watchdog on a prompt that never answers (in-app browsers). Verified in
Chrome at iPhone 13 size: grant, denial message, silent-prompt watchdog, and a
single locate control.

### Adapter coverage (venues / screenings)

- hoyts 12 / 4,422 — JSON API, whole chain in one request
- village 14 / 6,711 — Algolia proxy `/api/algolia/sessions/hits?f.c=<id>`
- palace 9 / 2,800 — `_next/data` JSON keyed by slug
- reading 7 / 2,193 — Cognito Bearer from `/settings`, then `/films?cinemaId=`
- movingstory 3 / 990 — date-addressed `/now-showing/<date>` pages
- nova 1 / 530 — `/films-by-date-<epoch>` HTML
- sun 1 / 245 — `?wp-cinema-day=N` HTML
- **imax 1 / 175** — Vista OCAPI (`/sites`, `/film-screening-dates`, `/showtimes/by-business-date/<day>`)
- indy 2 / 95 — Indy Systems GraphQL
- lumos 1 / 429 — United Craigieburn gasapi
- waverley 1 / 200 — Flicks white-label JSON
- acmi 1 / 34 — Nuxt `__NUXT__` devalue blob
- generic_html 10 / 267 — Veezi / wp-cinema / JSON-LD fallbacks

## IMAX — how the "blocked" venue was actually reachable

The earlier conclusion was wrong. `web.imaxmelbourne.com.au` is a Lumos SPA and
the *legacy* GAS route `/v2/experiences/get` really does return Cloudflare 403.
But the OCAPI routes the same page calls are open to plain `requests` with the
bearer token from the page's own `__NEXT_DATA__`:

- `GET /ocapi/sites` — tenant list (`id` is `IMAX`)
- `GET /ocapi/film-screening-dates?siteIds=IMAX` — business dates
- `GET /ocapi/showtimes/by-business-date/<date>?siteIds=IMAX` — one day's sessions

Lesson: a 403 on one endpoint is not a 403 on the host. Probe the routes the
page itself calls before declaring a venue unscrapable.

IMAX rate-limits hard (Cloudflare 1015 after ~40 rapid requests), so the adapter
runs through the throttled `Http` client and treats a 429 as a failed day rather
than an empty one.

## Defects found while exercising the CLI against the real database (all fixed)

1. **`find_film` truncated a time-sorted list** — a venue whose only session is
   weeks out vanished behind venues with many sessions. IMAX's 70mm run was
   invisible in "where is Dune: Part Three showing?". Every venue's earliest
   session is now reserved before the total cap applies.
2. **ALL-CAPS titles leaked into the catalogue** — IMAX publishes
   `DUNE: PART THREE - IMAX 70MM`; the suffix split the film into its own key and
   the caps overwrote the cased title. Suffixes are stripped to the base title
   (kept in `aka`); `upsert_films` no longer lets an all-caps title overwrite a
   properly cased one.
3. **`refresh()` filtered inactive venues out before `upsert_cinemas`** — the
   registry's `active` flag never reached the database, so 5 dormant venues kept
   appearing in queries. Now 63 rows stored, 58 active.
4. **A bare "dune" query showed 10 screenings** (the 1984/2021 film) with no hint
   that "Dune: Part Three" was playing at 40+ venues. The CLI now names the
   bigger alternative.
5. **`nearest` let one megaplex fill every slot** — it truncated a distance-sorted
   list with `hits[:limit]`, so asking for 8 sessions near Melbourne Central
   returned 8 sessions at Chinatown Cinema and nothing else within 2 km. It now
   uses the same breadth-first truncation as `find_film`; the per-venue cap
   scales with the limit (`limit=200` returns 200, not the 64 a fixed cap of 8
   allowed).
6. **Display mixed title casing** — Hoyts publishes `THE HUNGER GAMES: SUNRISE
   ON THE REAPING` while the catalogue holds the cased form, so result tables
   and the web page shouted for some rows and not others. `Hit.film` now returns
   the catalogue spelling; the raw row title is unchanged in the database.

## Auditor findings — all fixed in `movingstory.py`

1. **Date shift** — weekday tabs resolved by block index; dropped "Today" tab
   shifted every block one day early. Fixed by using date-addressed pages.
2. **Missing sessions** — only home-page `/movies/` links were followed; now
   `/now-showing/<date>` pages are parsed (recovers JIFF, repertory, one-offs).
3. **HTML entities** — `Disney&#x2019;s Hexed` now decoded to `Disney's Hexed`.
4. **Title fragmentation** — entity fix removes the `disney-and-x2019-s-hexed` key split.
5. **Sold-out sessions were dropped** — a sold-out performance renders as a bare
   `<a class="Link sessions-link" data-id="..." ...>` with **no href**, and the
   session regex required one. Every sold-out Moving Story session was silently
   missing. The href is now optional and `sold_out` is set from the
   `Attribute SoldOut` span. Confirmed by the Classic Live Comedy 20:00 session
   on 2026-11-27, which is now stored with `sold_out=1`.

Verified by the independent auditor (`_recon/audit.py`, 40/40 samples pass):
movingstory coverage is now **1/744 absent** (was 94/751) and 0 date-shifted.
All four platforms audited (hoyts, village, palace, movingstory) are rated
"Trustworthy".

## Git

`master` at `9ed0c07` (static site: exporter, shell, deploy). The three agent
branches (`feat/quality`, `feat/reading-adapter`, `feat/indie-hard`) are all at
the baseline commit and hold no work — master is strictly ahead of them. The
public repo is `https://github.com/tkla1/cinemelb`.

## Remaining work

The objective is met: every active venue is scraped, every query shape the user
asked for works against live data, and the results have been reconciled against
the venues' own pages. Nothing is known-broken.

Optional, not requested:
1. A "watch" / notification feature (e-mail or desktop when a session appears).
2. Retire the `_recon/` scripts into a proper `scripts/audit.py` if the audit is
   to be re-run routinely.

## House rules learned the hard way

- Never `echo;` in PowerShell — use `Write-Output ""`.
- Run long things (>20 s) as background jobs.
- ASCII-only in console output (`scripts/verify.py` uses `OK`/`FAIL`, not tick marks).
- 0.0 km is falsy — never `distance or 1e9` in sort keys.
- Name agreement is required when matching venues to chain platforms; a
  rooftop 200 m from a multiplex must not be absorbed into it.
- A 403 on one endpoint is not a 403 on the host — probe the routes the page
  itself calls.
- A "recount" that disagrees with the adapter may be the broken instrument:
  a 429 read as an empty day made IMAX look like 175 vs 0.
- A sold-out session may have **no booking link at all** — if the parser
  requires an `href` on the session anchor, it silently drops every full house.
- An auditor that re-uses a cached snapshot re-audits yesterday's database.
  `_recon/audit.py` skipped regeneration whenever `audit_snapshot.json` existed,
  so it kept reporting a 94/751 gap long after the adapter was fixed.
