# Spec: cinemelb — static showtimes UI and design system

Status: active | Owner: project maintainer (agent-authored) | Updated: 2026-12-30
Spec version: 13 | Supersedes: 12

How to read this file: §0–§9 and §11–§13 are normative and carry the **current** truth.
§10 is an append-only decision log: entries keep their original rationale and dates, and a
heading marked "— superseded by D-xxx" / "— refined by D-xxx" means its *values* no longer
bind even though its reasoning is still history. Where the two disagree, the normative
section wins; see D-068.

This is the project's single authoritative spec for the web UI. `docs/plan-2026-11-26.md`
is a historical feature plan (ratings/posters), not a rival spec. The skill default path
`docs/spec.md` was overridden by the requesting session; the authority lives at repo root.

## 0. Discovery block (Phase A)

```
INSTRUCTION FILES: README.md (short product overview), docs/reference.md (setup, CLI, data,
  ratings, posters), docs/site.md (site behaviour, bundle shape, deploy), docs/cinemas.md
  (venues),
  STATE.md (handoff, bundle v2 fields, defect history),
  docs/plan-2026-11-26.md (ratings/posters decisions),
  docs/api-reference/*.md (source terms), AGENTS.md (project rules added with this spec),
  C:\Users\alyosha\AGENTS.md + global AGENTS.md.
  No prior docs/spec.md. Rules that constrain UI work: (1) zero-build — no bundler,
  no npm build, no framework; (2) Python only through `uv run`, never bare python;
  (3) screenshots answer appearance questions only; structure is verified by aria/DOM
  checks; (4) the spec is authoritative for UI work.

ARCHITECTURE: vanilla JS IIFE — cinemelb/web/app.js (239,177 B), one stylesheet app.css
  (74,597 B), one shell index.html (9,523 B source; the exported home is pre-rendered,
  D-056). Sizes measured 2026-12-30; the budget table is §8. Zero-build. Entry
  cinemelb/web/index.html.
  Hash routing: #/ (films today), #/day/<iso>[?cinema=<name>],
  #/film/<key>[?time=<bucket>][&history=1], #/search/<q>[?history=1], #/cinemas,
  #/cinema/<venue>[/<iso>], #/offbeat, #/imax, #/trending[?view=new|all],
  #/stats[?window=30d|all] — nine route names in parseRoute.
  Build: cinemelb/export.py::write_site -> dist/{index.html, assets/app.<hash>.{css,js},
  _headers, robots.txt, sitemap.xml, data/bundle.json} plus the pre-rendered crawlable
  pages /cinemas/, /cinemas/<slug>/, /films/, /films/<key>/ (D-056). Render functions are
  private to the IIFE, with a frozen window.CINEMELB.render namespace for the gallery.

CONSTRAINTS: Cloudflare Pages static (D-019: unmetered bandwidth, 200-status SPA fallback,
  `_headers` honoured), no server, no CSP header, hashed assets immutable
  (1 year), bundle cached 5 min + revalidate, nosniff + strict-origin-referrer.
  No offline/SW. Runtime network: one Nominatim geocode on explicit typed address, plus
  remote poster images (IMDb CDN / venue hosts). Browser matrix: iOS Safari 16+,
  Android Chrome, desktop Chrome/Edge, Firefox ESR. Budgets in §8.

SPEC: this file (SPEC.md), version 12. It is the only UI spec.

UI INVENTORY: 9 routes + shared chrome (header/search, page nav, day rail, filter bar, near
  bar, footer). Components exist as functions in app.js: renderRail, renderFilters,
  renderNear, pageNav, viewBar, sortSelect, layoutToggle, filmSortSelect, startingSoon,
  filmCard, posterTile, dayByFilmGrid, dayByCinema, cinemaCard, dayByTime, venueBlocks,
  venueActions, sessions (session table), scoreChips, chainBadge, renderDay, renderFilm,
  renderImax, renderSearch, renderSuggest, renderCinemas, renderCinema, renderOffbeat,
  renderRetro, renderTrending, renderStats, freshnessBar, usageSection, uiIcon. One CSS file; no
  per-component CSS; tokens generated
  from tokens.json (47 tokens); components.json (33 components) + gallery.html.

DESIGN SYSTEM: cinemelb/web/tokens.json -> generated block in app.css; components.json;
  cinemelb/web/gallery.html. See §7.

VERIFY COMMANDS (the current ladder is §13; dated figures re-measured 2026-12-30):
  `uv run python -m unittest discover -s tests` -> 246 tests, OK
  (skipped=1), 2026-12-30; `node --check cinemelb/web/app.js` -> exit 0, verified;
  `uv run python -m cinemelb export --out dist` -> bundle build + _validate();
  `uv run python scripts/release.py --dry-run` -> full release gate without push/deploy,
  verified 2026-11-26;
  `uv run python scripts/check_tokens.py --coverage --literals --motion`,
  `check_contrast.py`, `check_manifest.py`, `check_bundle.py --titles --against-db`,
  `check_budget.py dist`, `security_gate.py` (gitleaks + ruff + JS sinks + invariants)
  -> all green (security phase). `python
  scripts/verify.py` -> live adapters, not UI. Playwright layout/states/search are green.

BROWNFIELD RISK: one global stylesheet and one global reset (`*{box-sizing}`); `:root`
  custom properties are the de-facto tokens and every selector reads them;
  `html[data-theme="light"]` redefines tokens; the score colours are the one component-level
  exception and are migrated to tokens in phase 1. The theme is set by an inline head script
  before CSS (FOUC guard) and meta[theme-color] is a literal #0b0b14; app.js is one IIFE with
  no inline onclick (`.film-open` is a sibling anchor, not a summary child); load order is
  theme script -> CSS -> body -> app.js at end. State-gap census (as found 2026-11-26; every
  item except the loading state is now closed): route changes did not move focus -> closed by
  AC-022; no aria-live for filtered result counts -> closed by AC-023; combobox options were
  <button role="option"> -> now non-interactive role=option rows, AC-021; some controls were
  32-38px on mobile vs the 44px house rule -> closed by AC-025/AC-077. Loading still exists
  only as first paint (§6).
```

## 1. Problem

As found on 2026-11-26: the data layer is finished (then 58 cinemas, 19,057 sessions, 390
films, 128 dates — counts are not frozen, see §5 and AC-029) and the app
answers every query, but its visual layer is one-off: colours, radii and spacing are
literals inside a single stylesheet, states are inconsistent between surfaces, and an agent
changing UI must read ~80 KB of JS and ~28 KB of CSS to guess what exists. The cost is paid
three ways: inconsistent states (no route focus, silent filter changes), unbounded
regressions (nothing characterizes current behaviour), and token burn (screenshots used to
discover structure that an aria snapshot would state for free).

## 2. Users and jobs

| User | Job to be done | Success signal |
|---|---|---|
| Melburnian planning tonight | "What is on near me after 7pm?" | Day list reachable in one tap; filters visible; distance and next time on every card |
| Repertory/arthouse regular | "When is this film on, at which venue?" | Film page lists every remaining session by day/venue free of festival-prefix noise |
| Cinema-goer on a phone, one hand | "Is it worth opening?" | First card within one screen; 3-column poster grid; no horizontal page scroll |
| Screen-reader/keyboard user | "What changed, where am I?" | Focus follows route, counts announced, labels on every control, visible focus |
| Agent (this repo's actual maintainer) | "Change one component without breaking the rest" | Tokens + manifest + gallery + aria snapshot name the component and its states |
| Deployer | "Ship today's scrape" | `refresh -> ratings -> posters -> export -> wrangler` unchanged; bundle validated |

## 3. Non-goals

- Rewriting the app shell, routing, or data flow. The IIFE and hash routes stay.
- A framework, bundler, SSR, or hydration. The app must run from three static files.
- User accounts, watchlists, notifications, ticket purchase in-app.
- Regional Victoria coverage, Event Cinemas, or new adapters (data work, not UI).
- Runtime ratings/poster APIs, analytics, cookies, or any new third-party runtime call.
- Replacing native `<details>`/`<select>` with custom widgets where they pass the checks.
- Dark/light auto-switching beyond the existing preference + `prefers-color-scheme` default.

## 4. Constraints

| Area | Constraint |
|---|---|
| Tech | Vanilla ES5-compatible IIFE, no modules, no polyfills; native HTML elements first |
| Build | Zero-build. `cinemelb export` copies/hashes `cinemelb/web/*` only; no npm, no Tailwind CLI |
| Deploy | Cloudflare Pages (D-019), static, root base path `./`, hash routing plus pre-rendered paths (D-056), SPA fallback to index.html; Direct Upload, so `dist/` stays a gitignored artifact. Publishing is automated in GitHub Actions: daily/weekend refresh, hourly availability (D-035) and a push-to-`master` deploy (D-046); `scripts/release.py` remains the local gate (D-021) |
| CSP | None today. Any new inline handler is a liability; prefer delegated listeners. Security design in `docs/security-design.md`; external assets require SRI (D-012) |
| Offline | No. Bundle is fetched once; no service worker |
| Security | Untrusted by default: scraped text and URLs. Four output contexts (terminal, HTML text/attr, URL, inline script) each have one helper in `cinemelb/sanitize.py`; `export` filters URLs at the trust boundary; the loopback server checks `Host`; `export --out` refuses unmarked directories. Invariants INV-1..INV-10 in `docs/security-design.md` |
| Licensing | IMDb datasets non-commercial; OMDb CC BY-NC (IMDb/Metacritic only — it no longer returns RT); Metacritic keyless finder undocumented; RT page parsing against ToS (opt-in only, no `/search`). App code has **no LICENSE file** (open question) |
| Bundle budget | §8 caps; exceeding one requires a decision entry |
| Browser matrix | iOS Safari 16+, Android Chrome (last 2), Chrome/Edge (last 2), Firefox ESR |
| Data/privacy | Typed places persisted in localStorage; GPS coordinates in memory only and requested on load only when permission is already granted, until Clear opts out; no keys or PII in the bundle; Nominatim is the only outbound call, on user action |
| House rules | 44px primary tap targets; 16px inputs on iOS; ASCII in console output; `uv` only |

## 5. Data contracts

Upstream is SQLite (`data/cinemelb.sqlite3`, gitignored) -> `build_bundle()` -> one JSON
file. The bundle is versioned rather than back-compatible: a field change bumps
`version` and the exporter validates it.

| Entity | Shape (fields + types) | Source | Validation | Failure mode |
|---|---|---|---|---|
| bundle | `{version:9, generated:ISO, counts:{cinemas,films,screenings,dates,urls,rated,posters}, cinemas[], films[], aliases{}, trending{}, new[], screenings[], imax[], dates[], formats[], attrs[], screens[], urls[], places[], availability{generated_at,rows[]}, seat_maps{layouts[],sessions{}}, seating{features[],cinemas[]}, usage{...}}` | `export.build_bundle` | `_validate()` raises `SystemExit` on version/arity/index/range/alias/badge errors, seat-map shape/refs, seating indices and usage shape (D-054) | Export aborts — never a half-valid deploy |
| usage | optional object `{source:"github", repo:str, repo_url:"https://github.com/...", fetched_at:ISO, window_days:int, traffic:{views,clones}{count,uniques,daily:[[date,count,uniques]]}, repo_stats:{stars,forks,watchers,open_issues,commits_30d,commits_14d,active_days_14d,pushed_at}}`; absent when `data/usage.json` does not exist | `scripts/usage_snapshot.py` via GitHub CLI (`gh api`) under `cli._usage_for` | `_validate` checks source, repo, repo_url prefix, positive window, non-negative traffic counts and integer repo stats | Missing or invalid snapshot file: invalid file aborts export; missing file omits `usage`, and the stats page omits its usage panel |
| seat_maps | `layouts`: deduplicated compact maps `{rows: [[label, cells], ...]}` where `cells` uses `s r p b d w c g .` (standard, recliner, premium, daybed, DBOX, wheelchair, companion, other, gap); `sessions`: `{"<cinema_i>,<film_i>,<date_i>,<minute>,<screen_i>": [layoutIdx, status]}` keyed on the pre-shift screening fields, with `status` row-major `1 available / 0 unavailable / 2 partly / . gap` | `data/availability.json` entries from Hoyts ticket seat maps and IMAX OCAPI seat-layout + seat-availability (D-049) | cache entries validate `layout` + `seat_status`; `_validate` checks layout chars/length, key ranges and status alignment | No published map or stale cache -> no map button for that session; parse failure -> map omitted, availability counts unchanged |
| seating | `features`: ordered `[key, label, kind]` list (`kind` in premium/seating/special/access); `cinemas`: one row per bundle cinema of ordered unique feature indices derived from published formats, attribute badges and published seat-map seat types; an unmatched cinema is `[]` | `cinemelb/seating.py::bundle_seating` from session formats/attrs and attached maps (D-050) | `valid_seating` checks row count, feature shape/labels/kinds, unique in-range indices | Cinemas with no published details render `No seating details published`; never inferred from venue name |
| imax | curated venue records `{cinema_id, venue, chain, suburb, opened, screen_width_m, screen_height_m, seats, projection, laser, film_70mm, sound, seating, notes, confidence:official\|reported\|announced, sources[{label,url}]}`; unpublished dimensions and seat counts stay `null` | `data/imax.json` (committed) via `cinemelb/imax.py::load_imax` -> bundle key `imax` (D-036) | `cinemelb/imax.py` validates the records on load; `_validate` (run by `check_bundle.py`) requires an `imax` list and a unique non-empty `cinema_id` per row | Missing file -> empty `imax` list and `#/imax` has no cards; `null` specs render "Not published", never a guess |
| film row | 16 fields: `[key:str, title:str, year:int\|null, rating:str, runtime:int\|null, genres:str[], poster:str, synopsis:str(<=200), trailer:str, imdb_id:str, imdb:float\|null, rt:int\|null, mc:int\|null, rt_url:str, mc_url:str, retro:bool]` | `store.films()` + ratings + posters + catalog | arity 16; imdb 0..10; rt/mc 0..100; imdb 0 and mc 0 normalised to null; `year` falls back to the catalog year; `retro` is the catalog flag when present, else true for a 1901–2005 year or a `Retrospective`/`Classic` genre | Missing score -> null -> chip omitted; never `0` or `—`; year absent -> year hidden; retro defaults false |
| cinema row | 10 fields: `[name, chain, suburb, address, website, tags:str[], lat:float\|null, lon:float\|null, phone, booking_url]`; `tags` always carries the derived `independent` tag for non-big-brand venues and never for `CHAIN_BRANDS` (Hoyts, Village, Reading, Palace, IMAX) | `store.cinemas(active_only=True)` + `export._cinema_tags` | arity 10; lat/lon rounded 5dp; `independent` unique and authoritative for the type filter | No coords -> Maps link falls back to name+address; no address and no links -> venue meta omitted; absent tag would read as chain |
| screening row | 10 ints: `[date_i, film_i, minute, cinema_i, format_i, attr_i, sold:0\|1, url_i(-1=none), screen_i, availability_slot(-1=none)]` | `store.screenings()` + `availability.bundle_rows` | each index in range; minute 0..1439; sold in {0,1}; url -1..len-1; availability slot -1..len-1 | Dangling index aborts export |
| dates / formats / attrs / screens / urls | sorted string tables; attrs is `string[][]` of canonical badges (`CC, AD, Open Captions, HI, Subtitled, NFT`) in fixed order | export | attr spellings canonicalised before indexing | UI renders one vocabulary; unknown badge kept verbatim |
| places | `[[name, lat, lon], ...]` = landmarks + every venue suburb | `geo.known_places()` + registry | lat -90..90, lon -180..180, non-empty name | No places -> export aborts (SPA cannot geocode) |
| ratings.json | map `film key -> {imdb_id, imdb, rt, mc, rt_url, mc_url, source[], match_method, confidence, needs_review, match_version, fetched_at}` (gitignored) | `cinemelb ratings` | confidence gate; only rows with `needs_review` false and `confidence == "high"` are displayed; runtime ±5 min (or ±10 when either side is 2025+); ambiguous or runtime-mismatched rows -> `needs_review`, never exported; stale review rows rechecked once via `match_version` | Missing file -> all nulls; `--no-ratings` skips; hidden review/low row exports no scores, links or IMDb id |
| posters.json | map `film key -> {url, source, imdb_id, matched_title, matched_year, confidence, match_method, status, fetched_at}` (gitignored) | `cinemelb posters` | exact/near-exact/year±1/ratings-id only; Palace `/poster/` treated as placeholder; resolver cover accepted only when its `imdb_id` matches the accepted high-confidence rating (stale `ratings-id` entries re-resolved); venue posters exempt | No entry or mismatched/forbidden resolver cover -> venue poster if real, else initials tile |
| title contract | `titles.display_title()` strips programme/venue prefixes (`BFF26`, `JIFF:`, `MIFF`, `JFF`, `SFF`, `CASFFA:`, `Cult Classix:`, `Astor:`, `Palace Cinemas:`, ...) at ingestion; `film_key()` keys on the cleaned title; `Store.normalise_films()` rewrites and merges collisions, original strings kept in SQLite `aka` and shipped in the bundle `aliases` map | `cinemelb/titles.py`, `models.film_key`, `store.normalise_films`, `export.build_bundle` | `tests/test_titles.py`, `tests/test_export.py`; conservative guards: bare `Astor`/`Palace` alone untouched, bare-word strip only for `astor`/`cult classix`, `_CODE` case-sensitive so "Staff Only" survives | Regression = duplicate film rows, broken rating/cover joins, festival noise in search |
| aliases | map `film key -> [published title, ...]` for films whose `aka` differs from the cleaned title (79 films when D-016 shipped; the count moves with every refresh and `check_bundle.py` reports it) | `store.films()[].aka`, normalised in `build_bundle` | `_validate`: keys are exported films, lists non-empty strings <=160 chars; title-equal aliases dropped | Missing alias -> that spelling does not match; an empty map is valid |
| trending | map `film key -> rank 1..15`, at most fifteen entries, ranks a gapless 1..N prefix; evidence is 75% Melbourne demand (venue breadth + session density over the next 7 days, films at >=3 venues) and 25% the Flicks Melbourne top ten | `cinemelb/buzz.py::collect(..., limit=15)` in `build_bundle` | `_validate`: keys are exported films, len <=15, ranks exactly 1..N; `tests/test_buzz.py`, `tests/test_export.py` | No Flicks cache -> local demand alone; fewer than fifteen qualifying films -> shorter map |
| new | list of film keys in Flicks' weekly "new" collection; chain release dates are a fallback only when Flicks yields no collection | `cinemelb/buzz.py::new_keys` | `_validate`: keys are exported films, no duplicates | Flicks unreachable -> chain dates within ±7 days, so most independents are untagged |
| release_date | `films.release_date` ISO `YYYY-MM-DD` or empty; populated by Hoyts/Reading/Village/IMAX adapters where published. Not shipped in the bundle — it feeds the precomputed `new` list | adapters -> `Film.release_date` -> `Store.upsert_films` | `models._clean_date` keeps only a valid ISO date; empty on anything else; a re-scrape never erases a known date | Most independents publish none; `new` then relies on Flicks |
| buzz.json | `{fetched_at:ISO, source:str, chart:[slug], new:[slug]}` (gitignored) | `cinemelb buzz`, and every `refresh` | 6-hour TTL; unparseable page or network error returns the stale cache, then `{chart:[],new:[]}` | No file -> local-only ranking; never a failed export |
| derived fields | `minute + 1440` and `date - 1` for starts before 06:00 at index time; first exported day's early rows dropped; `independent` tag on each cinema row; `rowMapLayout`/`rowMapStatus` joined by pre-shift `cinema,film,date,minute,screen` key | `app.js::index`, `export._cinema_tags`, `availability.bundle_seat_maps`, `seating.bundle_seating` | `isPast`/`isTooSoon` compare absolute minutes; `cinemaKind` reads the tag; map refs validated and ignored if dangling | A 00:31 session belongs to the previous listing day, shown as `12:31am`; a missing tag falls back to "chain" rather than mislabelling a multiplex; a shifted session keeps its original map |

Deploy freshness: `counts` + `generated` + last date are printed in the footer, and the
stats page plus the footer name when the data was last updated (AC-079). The app
checks `Content-Type` before parsing so an SPA-fallback HTML page cannot be "parsed" as
JSON. The bundle's counts are **never frozen in this spec**: a build reports whatever the
database holds that day, and `check_bundle.py --against-db` (AC-029) is the only statement
of them. Rotten Tomatoes coverage comes from the Wikidata join (D-018), so the rated and
covered counts move with each refresh too.

Security at the data boundary: `Cinema`/`Film`/`Screening.__post_init__` strip C0/C1 control
characters, so no adapter can put ESC/BEL into the store. `build_bundle` admits only
`http(s)` values into `urls` and `films[].poster`, so a renderer that forgets a check cannot
reintroduce a `javascript:` link. The bundle contract is **v7**, and `export._validate`
refuses any other version: v3 added the `aliases` map (D-016), v4 the `trending` and
`new` badge maps (D-032), v5 each screening's availability slot plus
`availability.rows` (D-037), v6 compact `seat_maps` plus the derived `seating`
feature table (D-049/D-050), and v7 the optional GitHub `usage` snapshot (D-060).

## 6. UI inventory and required states

| Surface | Route | Component ids | States required | Empty / loading / error |
|---|---|---|---|---|
| App shell | all | `app-header`, `brand`, `theme-toggle`, `clock` | default, scrolled/sticky, compact phone bar (53px), light, dark, 320px | clock and `/` key hint hidden <640px; no loading state |
| Page navigation | all | `page-nav`, `page-nav-item` | default, current (`aria-current="page"`), labelled sections with symbols, Trending/Stats icon links, single phone row, 320px | Films for day/film/search; route name for others; Films/Cinemas/Offbeat/Retro/IMAX show visible labels; Trending/Stats keep their names in aria-label and sr-only text with no title |
| Search box + suggestions | all | `search-box`, `search-suggest`, `suggest-option`, `suggest-all` | closed, open, no-match, 6 results, cinema matches (up to 2), keyboard-selected, query preserved, route-owned query, unsubmitted draft kept on same-route controls | `sug-empty` "No films match ... or any cinema"; suggestions closed on route change |
| Day rail | all | `day-rail`, `day-rail-item` | default, hover, focus-visible, current (`aria-current="date"`), 14-day window, scrolled | not rendered before bundle; no error state |
| Filter bar | day, film | `filter-bar`, `filter-chip`, `filter-select`, `filter-toggle`, `clear-filters` | off, on (`aria-pressed`), disabled n/a, <640px one row with short travel label "In time" and selects behind the Filters disclosure (active-filter count), >=641px selects inline, cinema type (all / chains / independents), chain list narrowed by type, chain absent when 1 chain, genre (All genres plus sorted unique film genres), "within" absent until place | hidden on search route |
| Near bar | day, film | `near-bar`, `near-me`, `near-toggle`, `near-input`, `near-status`, `near-clear` | unset, requesting (button disabled + status), set (distance line), denied, insecure context, 15s timeout, geolocation vs typed, active place + error keeps Clear; `near-me` is an accent GPS symbol button; address field inline >=641px and behind the pin disclosure <640px (opened by GPS failure or Clear) | normalized error copy; active place, distances and Clear survive a failed lookup/geolocation; input remains usable; hidden on search route |
| Day — starting soon | `#/`, `#/day/<today>` | `starting-soon`, `soon-row`, `soon-time` | open, collapsed, phone starts collapsed, remembered choice, 1..5 rows, ticket-link time, no-URL row, soon accent, place-set distance, filtered, empty hidden | omitted when no catchable session starts in the next 120 min |
| Day list — by film | `#/`, `#/day/<iso>[?cinema=<name>]` | `film-list`, `film-card`, `film-times`, `film-open`, `popularity-badges` | collapsed, expanded, soon pill, +N overflow, 1..3 times shown, relevant venue, sold-out-free (card level), collapsed scarcity cue names the exact venue and time of the earliest scarce session, matches its expanded row, no place, place set, 1 vs many cinemas, trending rank 1..15 (pill only 1..5), new, neither, both, separate open link, venue-scoped `Sessions at <venue>` + `All cinemas` | three distinct empties: no sessions that day / day over / filters hid N sessions with Clear; unknown venue is `Cinema not found` with `#/cinemas` recovery |
| Day grid — poster tiles | same | `poster-grid`, `poster-tile`, `poster`, `poster-fallback` | 3 cols phone, 8 max desktop, no cover, broken image, no scores, next session not today, long title (2-line clamp) | same empties as list |
| Day — by cinema | same | `cinema-card`, `day-sub` | collapsed, expanded, distance, from-time, 1 film vs many, address shown once | same empties |
| Day — by time | same | `time-section` (`<details open>`) | open, collapsed, empty bucket omitted, late-night >24:00 label, film links carry `?time=<bucket>` | same empties |
| Venue block + session table | day, film | `venue-block`, `venue-actions`, `session-table` | icon actions, linked / no-url / sold-out / soon rows, time-scoped list, no repeated address, chain branch styled | table omitted when no rows |
| Film page | `#/film/<key>[?time=<bucket>][&history=1]` | `film-hero`, `film-poster`, `score-chip`, `film-facts`, `trailer`, `session-section`, `scope-clear`, `film-sort`, `history-section` | by day / by cinema / by time (persisted), time-scoped from a day bucket, film sort soonest/car/PT/nearest, no poster, no scores, no synopsis, many days, not found, past-only film, include-history from search, lazy group shells, single-group auto-open, expand/close body removal, bounded initial DOM | "Film not found" h1 + title; "No sessions left" only when no past rows; "No <bucket> sessions" + Show all; "N hidden by filters" + Clear; past screenings are static "Past" rows with no ticket link |
| Search page | `#/search/<q>[?history=1]` | `search-head`, `search-result-grid`, `search-sort`, `search-history-toggle` | upcoming results, 1 result, 0 upcoming results, 0 results, empty query, long query, sort by relevance/rating/title, past screenings included, past-only results | default excludes films with no upcoming sessions; 0 upcoming results names the query and offers the past-screenings toggle when history exists; empty query invites browsing |
| View bar | day, film, search | `view-bar`, `sort-select`, `layout-toggle`, `film-sort` | pressed/unpressed, place sorts absent without place, grid active, mobile wrap | n/a |
| Empty / loading / error | all | `empty-state`, `loading`, `error-panel` | first paint, 404 film, wrong Content-Type, HTTP error, offline fetch | already implemented; needs aria-live + retry affordance |
| Footer | all | `footer-meta`, `footer-notes`, `foot-credit` | ratings hidden when 0, posters hidden when 0, long date range, sessions updated time, availability updated time or no snapshot, "Made by Tom ·" with icon-only GitHub link in new tab | n/a |
| Cinemas index | `#/cinemas` | `cinemas-page`, `cinema-row`, `chain-badge` | grouped by chain with each chain's inlined wordmark, independents last, venue card with address/tags/next session, venue-name link to its own page, suburb once, no past session, 320px | whole page is the state; no empty build in practice |
| Cinema page | `#/cinema/<venue>[/<iso>]` | `cinema-page`, `cinema-row`, `venue-actions`, `session-table` | venue details, contact actions, tags, seating feature chips (or `No seating details published`) + `Live seat map` when mapped, distance, day heading, per-film session table with optional `Seat map` disclosure, rail day switching, today/tomorrow recovery, empty day, unknown venue, 320px | `Cinema not found` + `#/cinemas`; `No screenings at <venue> on <day>`; `Nothing left at <venue>`; `No screenings on that day` |
| Seat map disclosure | film / cinema / day session tables | `session-table`, `seat-map` | closed by default; lazy-opened per session; labelled rows + seat types (standard, recliner, premium, daybed, DBOX, wheelchair, companion, other); available/unavailable/partly states; gap cells; legend; accessible summary counts; horizontal scroll inside the map on 390px without widening the page; closes/reopens without refetching | no map button for sessions without cached published map; sold-out/past session keeps its map button |
| Trending page | `#/trending[?view=new\|all]` | `page-nav`, `subnav`, `trending-card`, `empty-state` | ranked up to 15, new, plain, empty, 320px, icon-led subnav and rank symbols | ranked/new/all include only films with at least one non-past screening; empty list shows "No upcoming screenings" |
| Stats page | `#/stats[?window=30d\|all]` | `page-nav`, `subnav`, `stats-card`, `stats-row`, `freshness-bar`, `usage-panel`, `empty-state` | populated, zero, 7d, 30d, all upcoming, 320px, icon-led tabs/cards/sections/metrics, freshness times for sessions and availability, GitHub usage snapshot (views, clones, stars, commits) with snapshot time and icon-only repo link | zero rows show cards with 0/'—' and "No sessions in this range"; missing availability says "Not included in this build"; absent usage omits the usage panel |
| Offbeat page | `#/offbeat` | `page-nav`, `offbeat-page`, `offbeat-room`, `offbeat-film` | film-centric guide to independent cinema: hero, a compact room preview for every independent venue (initials mark, short name, unique cinema tone, next-7-day film/session count, link to `#/cinema/<venue>`), then a poster-tile grid of every film screening there in the next seven days with next session time and venue, 320/390/1280 | rooms with nothing show `Nothing in the next 7 days`; no films shows an empty state; page still renders hero + header |
| Retro page | `#/retro` | `page-nav`, `offbeat-page`, `retro-film` | hero, then a poster-tile grid of every retro film (bundle `retro` flag) with upcoming screenings, each showing year badge, next session time and venue, links to `#/film/<key>`, 320/390/1280 | no retro screenings shows an empty state; page still renders hero + header |
| Data freshness | stats + footer | `freshness-bar` | session data time (`bundle.generated`) and availability data time (`availability.generated_at`) in Australia/Melbourne; missing availability is named explicitly | "Not included in this build" / "no availability snapshot in this build"; never a stale timestamp |

Breakpoints: 640px (mobile chrome/rail/filters, 3-column grid), 980px max content width.
Themes: `dark` (default) and `light`, both first-class; no auto beyond initial default.

## 7. Design system

- **Token source:** `cinemelb/web/tokens.json` (DTCG 2025.10-style; `$type`/`$value`/`$description`).
- **Generator:** `uv run python scripts/build_tokens.py` writes a marker block
  (`/* tokens:begin */ … /* tokens:end */`) at the top of `cinemelb/web/app.css`.
  No second stylesheet: one request, no `export.py` change, hashing covers the result.
- **Semantic layer:** the generated block emits the existing names (`--bg`, `--panel`,
  `--card`, `--line`, `--text`, `--text-2`, `--text-3`, `--accent`, `--radius`, ...) plus
  `--score-imdb`, `--score-rt`, `--score-mc`, `--focus-ring`, and the Offbeat
  `--curtain-deep`/`--cine-*` venue tones (D-061): **47 tokens today** (AC-002). The
  `--surface-0/1/2` / `--text-strong|muted|faint` / `--space-*` alias layer sketched in
  D-008 was never emitted — the legacy names are still the semantic layer, so no component
  selector has been renamed and D-008's deletion rule has nothing queued.
- **Manifest:** `components.json` (schema v1, `components.schema.json`), gallery at
  `cinemelb/web/gallery.html` (dev-only, never exported). Render access:
  `window.CINEMELB.render.<fn>` added at the end of the IIFE (~200 B shipped).
- **Gallery contract:** imports `./app.css` and `./app.js`, fetches
  `/dist/data/bundle.json`, builds fixtures from real rows, and renders each component by
  calling the same function the app calls. `?theme=light` switches the theme; `#<id>`
  deep-links a component. No copied markup, ever.
- **A11y:** WCAG 2.2 AA. Native semantics first (`button`, `a`, `summary`, `select`,
  `label`, landmarks). Keyboard map: `/` focus search, Up/Down move suggestions, Enter
  activates, Escape closes, Tab visits controls in DOM order. Visible `:focus-visible`
  ring on every interactive element (`--focus-ring`). `prefers-reduced-motion` respected.
- **Responsive:** must work at 320px and at 200% zoom on 1280px (≈640 CSS px). Content
  max-width 980px. Filter bar may scroll horizontally by design; the page must not.
- **Themes:** token switch only. `[data-theme]` may redefine semantic values; it must not
  style components. Contrast targets: 4.5:1 body text, 3:1 large text and UI borders.

Component set (all real, all in `app.js` today):

| id | status | source fn | notes |
|---|---|---|---|
| `app-header` | stable | inline HTML + `onTheme` | brand, search slot, clock, theme toggle |
| `search-suggest` | beta | `renderSuggest`, `moveSuggest` | combobox/listbox; options are buttons today |
| `day-rail` | stable | `renderRail` | 14 days, `aria-current="date"` |
| `filter-bar` | stable | `renderFilters`, `onChip`, `onSelect` | chips + native selects |
| `near-bar` | beta | `renderNear`, `requestLocation`, `setPlace` | 5 error paths incl. iOS in-app browser |
| `view-bar` | stable | `viewBar`, `sortSelect`, `layoutToggle`, `filmSortSelect` | grouping + sort + grid toggle + film sort (Soonest / Soonest by car / Soonest by PT / Nearest) |
| `starting-soon` | stable | `startingSoon` | today only; up to five catchable films in the next 120 min, ticket-link time, venue and distance |
| `film-card` | stable | `filmCard` | `<details>` with a 36x54 cover, a relevant venue, up to three time pills on every width, arrow; time-section links carry `?time=` |
| `poster-tile` | stable | `filmTile`, `posterTile` | one link per film; initials fallback |
| `poster-grid` | stable | `dayByFilmGrid`, `renderSearch` | 3..8 columns |
| `score-chip` | stable | `scoreBits`, `scoreChips` | inline in meta vs linked chips |
| `venue-block` | stable | `venueBlocks`, `venueActions` | name (brand + branch), suburb only when the name lacks it, distance, icon actions, session table; no repeated address |
| `session-table` | stable | `sessions` | Time, Format table; the time is the ticket link; linked / no-URL / sold-out / soon rows |
| `cinema-card` | stable | `cinemaCard` | day grouped by venue |
| `time-section` | stable | `dayByTime` | `<details open>` buckets |
| `chain-badge` | stable | `chainBadge` | the chain's own wordmark inlined as paths, `currentColor`, `aria-hidden`; name fallback |
| `cinemas-page` | stable | `renderCinemas`, `cinemaRow` | every venue by chain, independents last, suburb once, next session, icon actions |
| `cinema-page` | stable | `renderCinema` | one venue's page: details, contact actions, rail day switching, per-film session tables, empty/unknown states |
| `film-hero` | stable | `renderFilm` | 132x198 cover, facts, trailer |
| `empty-state` | stable | `renderDay`, `renderFilm`, `renderSearch` | three distinct empties |
| `error-panel` | stable | `fail` | Content-Type / HTTP / JSON errors |
| `loading` | stable | shell markup | first paint only |
| `page-nav` | stable | `pageNav`, `syncNav` | route navigation below the header; each route has an inline symbol, Films/Cinemas/Offbeat/Retro/IMAX show visible labels, Trending/Stats stay symbol-only; current route marked `aria-current="page"` |
| `trending-card` | stable | `trendCard` | poster, rank with flame/trend symbol, title, badges and next upcoming session meta; links to `#/film/<key>` |
| `stats-card` | stable | `statCard` | optional leading symbol, metric label, value and optional note; renders in icon-led state |
| `stats-row` | stable | `statRow` | name, count and a proportional bar; optional link |
| `offbeat-page` | stable | `renderOffbeat` | independent-cinema guide: red-curtain hero, compact tone-graded preview per independent cinema, then poster-tile grid of upcoming films |
| `retro-page` | stable | `renderRetro` | retro guide: red-curtain hero and poster-tile grid of films from 2005 and earlier or retrospective/classic seasons |
| `freshness-bar` | stable | `freshnessBar`, `stampHtml` | session + availability timestamps in Melbourne time with a leading clock symbol; absence states named |
| `usage-panel` | stable | `usageSection`, `usageMetric` | GitHub repository traffic/star/commit metrics (symbol-led labels) with snapshot time and an accessible icon-only repo link; omitted without a snapshot |

## 8. Performance budget

Caps are enforced by `uv run python scripts/check_budget.py dist` (`CAPS_KB = {bundle: 500,
js: 120, css: 16, html: 8}`). `app.js`/`app.css` below are measured 2026-12-30 from
`cinemelb/web/` (gzip level 9 — `export` copies these bytes verbatim under a hashed name);
`data/bundle.json` and the pre-rendered `index.html` are the last recorded build
(2026-12-29, D-063), because `dist/` is a gitignored artifact. Gzip figures use
`check_budget.py`'s convention (gzip level 9, KB = bytes / 1024). Cloudflare serves brotli,
not measured — no brotli module installed and none to be added. Re-measure after an export
and bring this table, AC-028 and §13 to the same figures in one edit.

| Asset | Raw | Gzip | Cap | Headroom |
|---|---|---|---|---|
| `data/bundle.json` (v7 build, 2026-12-29) | — | 214.0 KB | 500 KB | 57% |
| `app.js` | 239,177 | 72.0 KB | 120 KB | 40% |
| `app.css` (with generated tokens) | 74,597 | 14.5 KB | 16 KB | 9% |
| `index.html` (pre-rendered home, 2026-12-29) | — | 5.8 KB | 8 KB | 27% |
| Font files | 0 | 0 | 0 | system stack only |

Earlier measurement kept for comparison: the pre-merge 2026-12-29 build was 1,671,471 B raw
/ 194.2 KB gz for `data/bundle.json` and 17,274 B raw / 4.9 KB gz for the pre-rendered
`index.html`; the post-merge figures in the table are D-063's. Raw sizes are omitted above
rather than paired with gzip figures from a different build.

- JS <= 120 KB gz, CSS <= 16 KB gz, HTML <= 8 KB gz, bundle <= 500 KB gz. These are the
  only live caps: D-055 raised JS/CSS/HTML from 100/12/6 KB (superseding the 26/28/30/100 KB
  JS ladder in D-024/D-027/D-031), and D-049 raised the bundle from 260 KB so compact seat
  maps fit while leaving room. CSS has the least headroom, so it is the binding constraint.
- Poster images are lazy, 300x444, `referrerpolicy="no-referrer"`, ~16 KB each, never
  counted in first load. Adding a poster to a card must not add a request per tile beyond
  the image itself.
- LCP <= 2.5s on a mid-range Android over 4G, CLS <= 0.1 (poster `aspect-ratio: 2/3`
  reserves space). **Unmeasured** — labelled `manual:` until an LCP harness exists.
- No network request added without a decision entry.

## 9. Acceptance criteria

```
AC-001 [must] The generated token block in app.css is byte-identical to a fresh
regeneration from tokens.json.
  given: cinemelb/web/tokens.json
  check: tokens: uv run python scripts/check_tokens.py
  status: passing (2026-11-26)

AC-002 [must] Every var(--x) referenced in app.css is defined by the generated block, and
every generated token is referenced by at least one rule or manifest entry.
  check: tokens: uv run python scripts/check_tokens.py --coverage
  status: passing (47 tokens defined and referenced, 2026-12-30)

AC-003 [must] No colour literal (hex, rgb(), hsl()) appears in app.css outside the
generated block; the one inline SVG data-URI stroke is allowlisted by name.
  check: tokens: uv run python scripts/check_tokens.py --literals
  status: passing

AC-004 [must] Body text meets 4.5:1 and large text/UI borders 3:1 in both themes, computed
from tokens.json.
  check: tokens: uv run python scripts/check_contrast.py
  status: text pairs passing (4.5:1, 2026-12-30); 4 border warnings remain, still
          deliberately deferred by D-010

AC-005 [must] No new runtime dependency or third-party request; the only outbound call is
Nominatim, on an explicit typed address.
  given: #/ with no place set
  check: static: uv run python scripts/security_gate.py (JS sinks + invariants) and review
         of every new request against §3/§4
  status: held, but unmeasured — the planned `tests/ui/network.py` harness was never
          built, so no automated check counts runtime requests. Treat a new host as a
          decision entry (§8) rather than a test failure.

AC-006 [must] Every components.json id resolves to an existing window.CINEMELB.render
function and a live gallery example; missing ids fail the check.
  check: manifest: uv run python scripts/check_manifest.py
  status: passing (33 components, 2026-12-30)

AC-007 [must] Every token named in components.json exists in the generated block.
  check: manifest: uv run python scripts/check_manifest.py --tokens
  status: passing (47 tokens, 2026-12-30)

AC-008 [must] The gallery renders components by calling the app's render functions, and
each manifest state has an aria snapshot.
  given: cinemelb/web/gallery.html#film-card
  check: manifest: uv run python scripts/check_manifest.py (render + gallery agreement);
         aria: aria snapshots of `main` are taken by `uv run python tests/ui/layout.py`
  status: partial — the gallery renders through the real renderers and the manifest check
          is green for all 33 components, but per-state gallery aria snapshots were never
          built: the planned `tests/ui/aria.py` was replaced by the route-level aria
          snapshots in `tests/ui/layout.py` (D-011). This is the one open harness gap.

AC-009 [must] Every shipped bundle has film rows of 16, cinema rows of 10, screening rows
of 10 (D-037 appended the availability slot); all indices in range; counts equal array
lengths; version == 9 (`export._validate` raises on any other version, §5).
  given: dist/data/bundle.json
  check: bundle: uv run python scripts/check_bundle.py dist/data/bundle.json
  status: passing

AC-010 [must] No exported film title begins with a programme or venue prefix.
  given: a fresh export
  check: bundle: uv run python scripts/check_bundle.py --titles
  status: passing

AC-011 [must] Titles that differ only by a programme prefix collapse to one film row; the
published strings stay in SQLite `aka` and never appear as bundle titles.
  check: unittest: uv run python -m unittest tests.test_titles -v
  status: passing (12 cases, 2026-11-26)

AC-012 [must] A missing score renders no chip; Metascore 0 is dropped at export; no card
or page shows a dash or a zero for a score.
  check: dom: uv run python tests/ui/states.py  (no-scores case)
  status: passing (no chip, no source name; 0 zero-scored film rows)

AC-013 [must] A missing or broken cover renders the initials tile without layout shift.
  check: dom: uv run python tests/ui/states.py  (poster-fallback case)
  status: passing (initials tile, absolute fallback, cover/fallback boxes equal)

AC-014 [must] Session times render as a two-column table (Time, Format & screen). A
session with no ticket URL is a non-link time cell with its time and "At venue"; a sold-out
session is dashed, struck through, labelled "Sold out", and unlinked.
  check: dom: uv run python tests/ui/states.py  (session-variants + session-table cases)
  status: passing (table headers, one link per row, span/no-href for no-URL and sold out)

AC-015 [must] While a filter hides every session on a day, the results region says how
many sessions were hidden and offers a Clear control.
  check: dom: uv run python tests/ui/states.py  (filtered-empty case)
  status: passing (hidden count named, Clear restores the day)

AC-016 [must] On day-scoped pages the day rail marks exactly one day with
aria-current="date" and shows the 14-day window from today. The film page hides the
global day rail; its own Days grouping (or cinema/time grouping) is its schedule
navigation, so there are no two day strips at once.
  check: dom: uv run python tests/ui/layout.py  (rail case, 320/390/1280)
         uv run python tests/ui/film.py  (film page hides the rail)
  status: passing (1 aria-current, 14 days at every width; film rail hidden)

AC-017 [must] Grouping and sort controls expose aria-pressed/selected state and persist
across reload via cinemelb-view/cinemelb-sort; "Nearest" and both travel sorts are absent
without a place.
  check: dom: uv run python tests/ui/layout.py  (persistence case)
  status: passing (Cinemas + Title survive reload; no near/car/pt option without a place)

AC-018 [must] In grid layout each film is exactly one link whose accessible name carries
the title, and that link opens #/film/<key>.
  check: dom: uv run python tests/ui/layout.py  (poster-tile case)
  status: passing (tile is one <a>, href #/film/, text includes the title)

AC-019 [must] When Enter is pressed with text in the header search, the app routes to
#/search/<q>; an empty query does not navigate; the suggestion list ends with "See all N
results". The header input reflects the current route: navigating to a non-search route
clears it, back/forward restores a search query, and an unsubmitted home draft survives
same-route filter/sort/view changes.
  check: dom: uv run python tests/ui/layout.py  (search cases), tests/ui/search.py
  status: passing ("See all 13 results", empty Enter keeps the hash, Enter routes;
          route-owned query and unsubmitted draft covered)

AC-020 [must] The search page hides the session filter bar and the near bar.
  check: dom: uv run python tests/ui/layout.py  (search-chrome case)
  status: passing (both display: none on #/search/<q>)

AC-021 [must] Arrow Down/Up move aria-activedescendant to a real option id, Enter opens
the highlighted film (or the results page), Escape closes the list and keeps the query.
  check: aria: uv run python tests/ui/search.py  (combobox cases)
  status: passing — options are non-interactive role=option rows; focus stays in the
          input; Escape closes, keeps the query and prevents the UA search-clear

AC-022 [must] Route changes move focus to the results heading and update document.title,
so a screen reader starts at the new content. Not-found views use an `<h1>` and their own
title too: unknown film is `Film not found` / `Film not found — cinemelb`, invalid or
out-of-range day is `No screenings on that day` / `No screenings on that day — cinemelb`,
with the recovery link and focus on the heading after in-app navigation and reload. The
Trending and Stats routes use their exact h1/title too (`Trending in Melbourne` /
`Trending in Melbourne — cinemelb`, `Melbourne cinema stats` /
`Melbourne cinema stats — cinemelb`) and focus their h1 after in-app navigation.
  check: dom: uv run python tests/ui/layout.py  (route-focus and not-found cases)
  status: passing (activeElement is H1; titles replace stale search/film titles; new
          Trending/Stats route focus cases)

AC-023 [must] When filters change the result set, the new film/session count is announced
politely.
  check: dom: uv run python tests/ui/layout.py  (announce-count case)
  status: passing (aria-live="polite"; a filter rewrites "1 film · 1 session" to "0 films · 0 sessions")

AC-024 [must] At 320px wide, document.scrollWidth <= clientWidth on every route,
including a film page with the session table, both Trending views and both Stats windows.
  check: dom: uv run python tests/ui/layout.py (320px route sweep) and tests/ui/film.py
  status: passing (day, search, film, film-table, Trending and Stats routes at 320px;
          also 390/1280; the 296px table fits its 296px column)

AC-025 [must] Every interactive target is >= 24x24 CSS px (WCAG 2.2 2.5.8); primary
mobile controls are >= 44px high as a project rule. A film card keeps disclosure and
navigation separate: `summary` has no interactive descendants, `a.film-open` is its direct
sibling (not a summary child, no inline click handler), both tab stops are >=24x24, and
their rectangles do not overlap at 320px.
  check: dom: uv run python tests/ui/layout.py (target-size and film-card cases) and tests/ui/film.py
  status: passing — targets measured at 320/390/1280, none below 24x24; session
          time/ticket link at least 28px high; primary mobile controls are 44px; summary
          toggles and the sibling link navigates without toggling the card. Inline links in
          a sentence use the 2.5.8 exception.

AC-026 [must] In both themes every interactive element shows the focus ring; ring colour
comes from --focus-ring, not a literal.
  check: dom: uv run python tests/ui/layout.py  (focus-ring case)
  status: passing — keyboard focus paints a 2px ring whose computed colour equals the
          active theme's --focus-ring (#f3c876 dark, #7d560d light)

AC-027 [must] prefers-reduced-motion removes non-essential animation and shortens the
spinner.
  check: dom: uv run python tests/ui/layout.py  (reduced-motion case)
  status: passing (spinner 2.4s; no other infinite animation; media query active)

AC-028 [must] Budgets hold: bundle <= 500 KB gz (D-049), JS <= 120 KB gz, CSS <= 16 KB gz,
HTML <= 8 KB gz (D-055).
  check: budget: uv run python scripts/check_budget.py dist
  status: passing — bundle 214.0 KB and html 5.8 KB gz from the last recorded build
          (2026-12-29); js 72.0 KB and css 14.5 KB gz measured from source 2026-12-30.
          See §8 for provenance; CSS is the binding cap.

AC-029 [must] A fresh export from the current database reports the same counts as the
Store, whatever they are on the day: the bundle is the current database, not a frozen
snapshot.
  check: bundle: uv run python scripts/check_bundle.py --against-db
  status: passing (2026-12-05: 366 films, 58 cinemas, 16,397 screenings, 131 dates)

AC-030 [should] The film page groups sessions by day, cinema or time, and remembers the
choice with the day view's preference. It hides the global 14-day day rail (D-052) so
the page's own day rows are the only day control. Multi-group views start as bounded native
disclosures (day shells, cinema-day shells, time buckets) whose bodies render on first open
and are removed on close; a lone group at a level auto-opens. Summaries contain text only;
cinema venue headings/actions stay visible outside the disclosure. Counts, sorting, time
scope, availability badges and session/venue actions are preserved in every view.
  check: dom: uv run python tests/ui/film.py  (grouping + bounded-DOM cases)
  status: passing — Days/Cinemas/Times; choice survives reload; hero, score chips,
          icon venue actions and session table verified; multi-group pages start without
          session tables and expansion/removal work per group

AC-031 [must] Scraped text cannot close the map's inline script or inject an element from
it; a title containing `</script><script>…` renders as inert JSON.
  check: unittest: uv run python -m unittest tests.test_security.TestMapExport -v
  status: passing (2026-11-26; browser witness: scratch/review/browser/prove.js)

AC-032 [must] Only absolute http(s) URLs reach an href/src or the bundle. A `javascript:`,
`data:` or `file:` ticket URL is dropped at export and again at render.
  check: unittest: uv run python -m unittest tests.test_security.TestSanitize tests.test_security.TestMapExport -v
  status: passing (2026-11-26; prove_bundle.py shows `bundle.urls == []`)

AC-033 [must] `cinemelb export --out` refuses to replace a directory that lacks the
`.cinemelb-site` marker (unless `--force`), refuses filesystem roots and cwd/ancestors, and
builds aside before renaming.
  check: unittest: uv run python -m unittest tests.test_security.TestExportGuard -v
  status: passing (2026-11-26)

AC-034 [must] On a loopback bind the server answers only loopback `Host` names and returns
421 for anything else, so a DNS-rebinding page cannot read the API; a non-loopback bind
prints a warning and disables the check.
  check: unittest: uv run python -m unittest tests.test_security.TestServer -v
  status: passing (2026-11-26)

AC-035 [must] A 500 response contains a reference id and no exception text, path or SQL;
the detail is written to stderr.
  check: unittest: uv run python -m unittest tests.test_security.TestServer -v
  status: passing (2026-11-26)

AC-036 [must] Scraped control characters never reach the terminal: values are stripped at
ingestion and rendered as plain text, so ESC/OSC sequences cannot reach stdout even for rows
written before the strip existed.
  check: unittest: uv run python -m unittest tests.test_security.TestCliOutput tests.test_security.TestModelIngestion -v
  status: passing (2026-11-26; prove_cli_ansi.py shows no ESC)

AC-037 [must] Every external asset in a generated artefact carries a pinned SRI hash and
`crossorigin`; Leaflet 1.9.4 loads with integrity in a real browser.
  check: unittest: uv run python -m unittest tests.test_security.TestMapExport -v
  status: passing (2026-11-26; browser check: scratch/review/browser/sri.js)

AC-038 [must] The security invariants are checked statically: `check_security.py` fails on
raw `json.dumps` in the map, a bare `esc()` href/src, an external tag without `integrity`,
an unguarded `rmtree`, exception text in the 500 page, or a missing `Host` allowlist.
  check: static: uv run python scripts/check_security.py
  status: passing (2026-11-26)

AC-039 [must] While a query matches a film's published alias, search returns that film, and a
real title match ranks above an alias match for the same film. When the literal title/alias
matcher has no match, title matching retries once with standalone numerals 0–10 mapped to
words (`Dune Part 3` → `Dune: Part Three`); larger numbers, years, punctuation/attached
ordinals and aliases are unchanged, and literal scores/order stay unchanged when a literal
match exists.
  given: #/search/BFF26, #/search/500 Miles, #/search/Dune Part 3
  check: dom: uv run python tests/ui/alias.py and tests/ui/search.py
  status: passing (2026-11-26 alias ranking; 2026-12-27 bounded numeral fallback)

AC-040 [must] One offline, deterministic command scans the publishable worktree and every
git commit for secrets, runs the Python S-rules and JS sinks, checks the static invariants,
the lock contract and the exported bundle, and exits 2 rather than pass if a scanner cannot
run.
  check: static: uv run python scripts/security_gate.py
  status: passing (2026-11-26; ~1.1s; gate caught a staged AWS-shaped key and an
          unreachable history blob during its own test, then both were purged)

AC-041 [must] The cinema-type filter offers All / Cinema chains / Independent cinemas; choosing
one restricts every day and film view to venues whose bundle row carries (or omits) the derived
`independent` tag, and the chain dropdown only offers brands in that half. Clearing the filter
restores the unfiltered list.
  given: #/day/<date> with the first indie session, then cinema-type=indie
  check: dom: uv run python tests/ui/states.py  (independent-filter case)
  status: passing (2026-11-26; 41 chain / 17 independent venues in the bundle)

AC-042 [must] A film opened from a day-view time section keeps that section's range: the card
link carries `?time=<bucket>`, the film page names the bucket, lists only sessions inside it,
and "Show all times" restores the full list. In the lazy film schedule the scoped target
group expands on demand while the range/count stays exact. A film opened from the existing
After filter keeps that filter selected.
  given: #/day/<date>, group Times, Late night, then the film arrow
  check: dom: uv run python tests/ui/film.py  (time-scope and after-filter cases)
  status: passing (2026-11-26; scoped buckets verified with lazy shells)

AC-043 [should] Film-page venues sort by their next session by default through a
**Sort** select offering **Soonest**, **Soonest by car**, **Soonest by PT**, and
**Nearest**. The last three appear only once a place is set; travel modes order by
leave-by time (session start minus estimated travel, tie-broken by next session) and
Nearest orders by distance. The choice persists as `filmSort` in `cinemelb-view`;
older `cinemaSort` values (`distance` → `near`, `time` → `soonest`) migrate. Cinema
venue headings/actions remain visible outside lazy disclosures and the order is
unchanged.
  check: dom: uv run python tests/ui/film.py  (film sort case)
  status: passing (2026-12-28; all four orders, reload persistence, legacy migration)

AC-044 [must] Session times render as a table whose time cell is the single ticket link,
its time is underlined, and the only visible ticket cue is a glyph (no "Tickets" text).
Sold-out and no-URL rows are static. Venue actions are icon buttons with accessible names,
and the repeated film-page venue blocks omit the street address. Tables live inside lazy
group bodies: opening a group adds its table/actions, closing removes its rows and links.
  check: dom: uv run python tests/ui/states.py and tests/ui/film.py
  status: passing (2026-11-26; 1 link per row, glyph-only cue on linked rows, named
          actions, 0 addresses in day venue blocks; lazy open/close verified 2026-12-27).
          Appearance witness: scratch/visual/phase10-film-390.png — the underlined time and
          ticket glyph read cleanly; verdict: keep.

AC-045 [must] On today's day view, a "Starting soon" module lists at most five unique films
with a catchable session in the next 120 minutes, before the day's grouping. Each row names
the start time, film, venue and suburb; with a place set it also shows distance, drive time
and public-transport time. Past, sold-out, filtered and leaves-too-little-time sessions are
excluded, and the module is absent when no row qualifies. It is a native disclosure
(`details.soon` > `summary.soon-head`): the summary keeps the heading and count visible,
starts collapsed below 641px and open on desktop, and an explicit open/collapsed choice
persists across reloads in `localStorage` `cinemelb-soon`.
  given: 2026-11-27 19:00 Melbourne, #/
  check: dom: uv run python tests/ui/layout.py  (starting-soon case)
  status: passing (2026-12-29; phone starts collapsed with rows hidden and the first film
          in the fold, toggles open with one tap, remembers open and closed across reloads;
          desktop starts open; 5 rows, ascending start, 120-min window, safe ticket links,
          both travel estimates with icons in every row once a place is set)

AC-046 [must] Every collapsed day film card shows up to three distinct start times at every
width, including 390px; a film with three or fewer shows all of them, and a busier film ends
with +N. The meta line names a relevant venue and, with a place set, the distance plus both
travel estimates (car and public transport) for the nearest one, each with its own icon.
  check: dom: uv run python tests/ui/states.py  (card-times case) and layout.py
  status: passing (2026-12-05; 3 pills at 390px, +N for a busy film, nearest/next venue in
          meta, car/PT pair on all 59 cards at 1280px)
  evidence: scratch/visual/phase13-day-df9eb69-390.png and -1280.png — the Starting
          soon module and denser cards read cleanly; verdict: keep (appearance only).

AC-047 [must] Geolocation is requested on load only when permission is already granted; a
first-time visitor is not prompted. A granted location sets the place, shows distances
immediately, and is never written to localStorage. Clear stops the silent request until the
user asks for a place again. A failed typed lookup or geolocation request never clears an
active place, its distances or stored place: the status shows a concise normalized error,
`Still showing distances from <Place>.`, and a working Clear button; with no active place
only the escaped error is shown.
  given: context geolocation (-37.8136, 144.9631) + permission granted, #/; saved Fitzroy
  check: dom: uv run python tests/ui/layout.py  (auto-locate + near-error cases)
  status: passing (state.place.source=geolocation, km in cards, no cinemelb-place;
          invalid/denied keeps Fitzroy, travel badges, storage and Clear; Clear removes all)

AC-048 [must] With a place set, every travel estimate appears in a pair: the car icon and
`~N min drive`, then the public-transport icon and `~M min PT` (tram/train/bus), in that
order and with the same wording on the near bar, Starting soon rows, film cards, cinema cards,
venue blocks and the film hero. Each estimate is a link to Google Maps directions for that
venue in its own mode (`/maps/dir/?api=1&destination=<lat>,<lon>&travelmode=driving|transit`,
opened in a new tab), and the link carries the visible words plus the mode and venue in its
accessible name. The origin is never put in the URL. The car estimate is 22 km/h
(`SPEED_KMH.drive`); PT divides by
18 km/h (`SPEED_KMH.transit`) plus a 5-minute wait/egress. The day sort offers
**Soonest by car** and **Soonest by PT**; each orders films by the leave-by minute
(`minutes until start - travel minutes` for the earliest catchable session) so a nearer or
better-connected venue can outrank an earlier one, and the choice persists in
`cinemelb-sort`. Both modes appear only once a place is set, and fall back to plain
**Soonest** when the place is cleared.
  given: 2026-11-27 19:00 Melbourne, place Brunswick (-37.766, 144.961), #/
  check: dom: uv run python tests/ui/layout.py  (dual-eta and travel-sort cases)
  status: passing (2026-12-05; 59/59 cards and every soon row carry the pair with one
          aria-hidden icon each, car first; 64/64 pairs are Maps links, car to
          `travelmode=driving` and PT to `transit`, destination present, no origin, new tab;
          car and PT orders pick different first cards; `pt` survives a reload; Clear
          returns to soonest and drops both options)

AC-049 [must] `#/cinemas` lists every venue in the build, grouped by chain with the
independents last, one card per venue naming the venue and its suburb once, the address,
up to four tags, the icon actions, a venue-name link to that venue's own page
(`#/cinema/<venue>`, AC-065), and the next session it sells ("Next 7:30pm today · 412
sessions ahead", prefixed "Nothing showing today · " when that session is on a later
date, or "No sessions in this build"). The head reports the venue count and the
sessions ahead through the last covered date. The filter bar and near bar are hidden, the
route gets its own `document.title`, and the page never lists a past session.
  given: 2026-12-05, #/cinemas
  check: dom: uv run python tests/ui/layout.py  (cinemas case + venue link)
  status: passing (58 venues, 9 groups, exact-name links, 24px targets, no horizontal
          scroll at 320/390/1280)

AC-050 [must] Each chain that publishes a mark shows **that mark**: Village, Hoyts,
Reading and ACMI inline their own SVG path data in `app.js`, and Palace's own
white-on-alpha PNG is used as a CSS mask, so all five are drawn in `currentColor` and
follow the theme. Each is `aria-hidden`, with the chain name beside it in `.sr-only`,
and each draws its ink on the shared 15 px baseline — a mask's source is cropped to
its ink (Palace 459x62 → 111x15), so padding cannot shrink the letters. Chains with no
usable mark (IMAX Melbourne is a Cloudflare-gated Event Cinemas
white-label, Metro's logo is full-colour raster, United is a single venue) show their
name as text rather than an invented badge. No third-party logo file is fetched at
runtime, bundled into `dist/assets` as a separate file, or linked from another origin.
  check: dom: uv run python tests/ui/layout.py  (chain-badge case)
  status: passing (2026-12-05; 5 wordmarks, theme ink, 15px baseline, Palace cropped, zero logo requests)

AC-051 [must] A film that ranks in the build's trending top five shows a **Trending #N**
pill beside its title on the day cards, the poster grid and the film page, where N is
its rank 1..5 (the bundle ranks up to 15 films; ranks 6..15 carry no pill). A film in this week's openings shows a **New** pill in the same three
places. The two are independent: a film can carry both, one, or neither, and a film
with neither shows no pill and no gap. The rank comes from the bundle (`trending`) and
the openings from the bundle (`new`), both precomputed by `cinemelb/buzz.py`: 75%
Melbourne demand (a film must screen at three or more venues in the next seven days)
and 25% the Flicks Melbourne top ten; the New list is Flicks' weekly new collection,
which is authoritative — chain release dates fill in only when that page yields no
collection, because a chain's booking date is when a season opens, not when the film
was made. The pills are real text, so the rank is read aloud, and they sit outside the
meta line so a long title truncates rather than the badge.
  given: 2026-12-05 build, `#/`
  check: dom: uv run python tests/ui/layout.py  (popularity-badges case)
  status: passing (2026-12-05; 5 trending, 19 new, 3 surfaces, both themes)

AC-052 [must] Every surface that names a chain venue — the index card, the day venue block,
the film page's venue blocks and the Starting soon meta line — reads the chain's brand and
then its branch on the same line, the branch lighter than the brand (620 vs 450 and
`--text-2` ink; 520 and inherited ink on `.soon-meta`). The stored name is never rewritten:
the rendered text is the whole name with the branch only styled (`venueNameHtml` splits
`.vn-brand` / `.vn-branch`), so aria labels, Maps links and sort keys keep the full name. A
suburb appears beside the name only when the name does not already contain it, so "Hoyts
Frankston, Frankston" is gone while "Hoyts Northland, Preston" keeps the suburb. A name with
no chain prefix, or whose remainder does not start with a word ("ACMI (Australia Centre for
the Moving Image)", every independent), renders as the plain stored name.
  given: 2026-12-05 build, `#/cinemas`, `#/day/<today>`, `#/film/<key>`
  check: dom: uv run python tests/ui/layout.py  (cinemas case: label measurements)
         dom: uv run python tests/ui/film.py    (venue blocks: no branch/suburb repeat)
  status: passing (2026-12-05; 43 chain rows split, 30 repeated suburbs suppressed
          (23 chains, 7 independents), 226/261 day venue blocks split with 0 repeats,
          brand 620 vs branch 450 and different ink, 390/1280)

AC-053 [must] `#/imax` is a guide to every current IMAX venue in Melbourne, read from
`data/imax.json` (bundle key `imax`): one card per venue with the screen size ranked
largest first ("Largest screen" tag on the single widest), a projection/format tag
(True IMAX 15/70, IMAX with Laser or Digital IMAX), a confidence label (Official,
Reported, Announced), and a specification list (screen, seats, projection, 70mm
film, laser, sound, seating, opened) drawn from the curated record. The guide
lists IMAX Melbourne (True IMAX 15/70, 32 × 23 m) and the three newer IMAX with
Laser sites (Hoyts Chadstone, Hoyts Melbourne Central, Village Fountain Gate);
unpublished dimensions and seat counts remain null and render "Not published".
Each card cites its source links, opened safely in a new tab, and offers "Show
IMAX sessions" which turns on `S.filters.imax` (the delegated `main`/`#filters` click
handler, reflected by `aria-pressed="true"` on the IMAX chip) and opens today's day view. The day
filter bar gains an IMAX chip (`data-filter="imax"`) that keeps only screenings
whose format matches IMAX; guides for other routes are unchanged. The guide hides
the day filter bar and near bar, has its own `document.title`, and does not imply
an IMAX venue can show 70mm film unless `film_70mm` is true.
  given: local build 2026-12-26, 4 IMAX venues, `#/imax`
  check: dom: uv run python tests/ui/features.py  (IMAX guide + filter cases)
  status: passing (2026-12-26; 4 cards, 28 spec rows, source links, filter 34→1;
          2026-12-27 CTA delegated via main updates real filter state)

AC-054 [must] A session for a popular film or any upcoming IMAX session carries live
ticket availability from `cinemelb/availability.py` (bundle `availability.rows`,
each screening's slot index): `available` shows no badge, `limited` shows "Only N
seats left" (or "Limited seats left" without a count), `front_only` shows "Only
front-row seats left" when a provider exposes a seat map, `sold_out` removes the
ticket link and shows "Sold out", and `accessible_only` shows "Only accessible seats
left" when only wheelchair/companion spaces remain. Every badge is prefixed with
that session's format (`Standard` when none is listed; IMAX sessions always read
`IMAX`) in `.st-avail-fmt` (`.is-imax` emphasis), so e.g. `IMAX · Only 3 seats left`
or `LUX · Only accessible seats left` stays attached to the named screening and
never reads as a generic count.
Where a provider exposes seat types (Hoyts `typeId: wheelchair`, IMAX OCAPI
seat layout `type: Wheelchair`/`Companion`), accessible seats are excluded from
ordinary seat counts and never counted as general availability; Village's
public index does not expose seat types.
The collapsed day card shows a deterministic scarce cue: the earliest front-only/accessible-only session if any, otherwise the earliest chronologically sorted limited session (not the globally fewest seats across venues), and names that session's format, exact venue and time so it matches its expanded row, e.g. "IMAX · Only 8 seats left at 10am · Cinema Nova". The badge appears on the day card for that chosen session, on every film-page and cinema-page session row, and its format and wording are included in the ticket link's accessible name. Availability
is refreshed for the next three days' popular films (at least two venues) and for
every upcoming IMAX session, cached in `data/availability.json` (90-minute TTL;
the same 90 minutes caps reuse after a failed fetch), and a failed or unknown
fetch never guesses: unknown slots render no badge and do not remove the link.
IMAX summary-only responses still classify sold out/limited/available by remaining
counts but cannot report front-only. IMAX OCAPI `areaCategorySummaries` also exposes
available **Premium** seats (area category `0000000002`): availability rows may carry
an optional third `premium` count, and non-sold-out sessions show "N premium seat(s)
left" appended with ` · ` or alone when ordinary availability is `available`. The
hourly workflow reuses the cached scrape state and deploys only when the canonical bundle (ignoring `generated`) changes.
  given: local build 2026-12-26 with 1,881 cached availability entries (all 289 upcoming IMAX sessions covered; 89 IMAX seat maps parsed with layout accessible seats)
  check: dom: uv run python tests/ui/features.py  (availability cases)
         unit: uv run python -m unittest tests.test_features
  status: passing (2026-12-28; format-prefixed wording and IMAX accessible-only clarity verified; 5 accessible-only sessions = 4 Hoyts + 1 IMAX Dune 27 Dec 12:10; 1,881 entries; day/film badge counts time-dependent)

AC-055 [must] Default title search — both the header suggestion popup and
`#/search/<q>` — returns only films with at least one upcoming screening. A film whose
only screenings are in the past is absent from default results and default suggestions.
  given: a bundle with a past-only film matching "dune" plus upcoming Dune films
  check: dom: uv run python tests/ui/search_history.py  (default-exclusion case)
  status: passing (2026-12-26; fixture: Pastonly Dune excluded, Mixed Dune included)

AC-056 [must] For a non-empty query the search page offers an "Include past screenings"
toggle (`aria-pressed`) carried as `?history=1`; when on, past-only films match and their
tiles link to the film page with `?history=1`. Past-only films always show a "Past
screenings" section on the film page; films with future screenings show past rows only with
the history flag. Past rows are static ("Past", no ticket link) and sorted by day.
Suggestion popups remain upcoming-only and name the query when only historical matches exist.
  given: the AC-055 fixture, #/search/dune and #/search/dune?history=1
  check: dom: uv run python tests/ui/search_history.py  (toggle and film-page cases)
  status: passing (2026-12-26; history toggle, past-only section, no ticket links)

AC-057 [must] A venue-scoped day route `#/day/<iso>?cinema=<encoded full venue name>`
still works: the day route resolves the decoded name by exact match against the bundle's
cinema names, filters rows to that venue before product filters and past checks, derives
all counts/empty states from the scoped rows, shows `Sessions at <venue>` with an `All
cinemas` exit, and preserves the cinema query on day-rail links. Grouping views, normal
chips and Clear Filters compose with the scope (Clear keeps the venue scope); an unknown
non-empty name renders `Cinema not found` with a `#/cinemas` recovery link and never
silently shows all venues; an empty parameter is unscoped. Cinema cards in `#/cinemas`
and search results now link to the venue page (AC-065), not this day route.
  given: local build, `#/day/<iso>?cinema=...`, Village Airport West, unknown/empty `?cinema=`
  check: dom: uv run python tests/ui/layout.py  (venue-scope cases)
  status: passing (2026-12-28; venue page split into AC-065)

AC-058 [must] Film-page schedules are progressive: multi-group Days/Cinemas/Times views
render bounded native disclosures with text-only summaries and empty lazy bodies; no
session tables exist initially and a lone group at a level auto-opens. Opening a group
renders only its rows (and opening a cinema/time child shell renders only that child day);
closing removes its generated body/rows/links while keeping the summary and enabling
reopen. Stable selectors exist for day, cinema, cinema-days and time shells; no summary has
interactive descendants; all three views, time scopes, history mode, counts, sorting,
venue actions and 320/390/1280 geometry are preserved.
  given: rich film with many sessions, #/film/<key> (Days/Cinemas/Times, scoped and history)
  check: dom: uv run python tests/ui/film.py, tests/ui/states.py, tests/ui/features.py,
         tests/ui/search_history.py
  status: passing (2026-12-27; bounded initial DOM, per-group open/close, singleton
          auto-open, no summary controls, all view/scope/history/overflow checks)

AC-059 [must] `#/trending` defaults to `view=trending`, accepts `?view=new` and `?view=all`,
and falls back to `trending` for unknown values. The page title is
`Trending in Melbourne — cinemelb`, the h1 is `Trending in Melbourne`; subnav links are
symbol-only Trending / New this week / All upcoming (no visible text or hover title; each
has an `aria-label` with its name) with `aria-current="page"` on the active view.
Trending orders S.trending keys by rank ascending and lists up to 15 ranked films (ranks 1..15, pills only on ranks 1..5); New uses S.fresh order deduped; All lists
every film with at least one non-past screening sorted by upcoming count descending, then
title case-insensitive A-Z, then key. Only films with at least one non-past screening appear.
Each card is `li.trend-item` containing `a.trend-card[href="#/film/<key>"]` with
posterTile(film,'trend-thumb'), h2.trend-title, filmBadges(film), and meta
"N upcoming session(s) · next {relative(iso)} {clock(minute)}" from the earliest non-past row.
An empty list renders `.empty` with h2 `No upcoming screenings`. Both pages hide #rail,
#filters and #nearbar; #page-nav marks Films for day|film|search, Cinemas, IMAX, Trending and
Stats for their own routes, and focus moves to the h1.
  given: built bundle with ranked, new, plain, upcoming and past-only films, #/trending views
  check: dom: uv run python tests/ui/layout.py, tests/ui/features.py
  status: passing (2026-12-27; views, fallback, only-upcoming ordering, chrome hidden,
          exact title/h1/focus, 320/390/1280 no overflow)

AC-060 [must] `#/stats` defaults to `window=7d`, accepts `?window=30d` and `?window=all`, and
falls back to `7d` for unknown values. The page title is `Melbourne cinema stats — cinemelb`,
the h1 is `Melbourne cinema stats`; subnav links are symbol-only 7 days / 30 days / All
upcoming (no visible text or hover title; each has an `aria-label` with its name) with
`aria-current="page"` on the active window. Windows are 7d=[today,today+7),
30d=[today,today+30), all=[today,dates.length); a row is included iff its date is in range
and `!isPast(row)`. Cards are Upcoming sessions (included row count), Films on screen
(distinct S.rowFilm), Cinemas open (distinct S.rowCinema), and Busiest day (max per-day count,
tie earliest ISO, note "{n} sessions" or value '—' when none). Sections are Sessions by day
(each date in range, count and bar width percent of max), Top chains (group
S.cinemas[ci][1]||'Independent', count desc then name A-Z, top 5) and Top venues (group
S.cinemas[ci][0], count desc then name A-Z, top 5). Zero rows render cards with 0/'—' and
`.empty` h2 `No sessions in this range`. Both pages hide #rail, #filters and #nearbar; focus
moves to the h1.
  given: built bundle, #/stats windows, and a fixture with only past screenings
  check: dom: uv run python tests/ui/layout.py, tests/ui/features.py
  status: passing (2026-12-27; windows, fallback, metrics/bars/top lists, zero state,
          exact title/h1/focus, 320/390/1280 no overflow)

AC-061 [must] The day and film filter bar has a native `<select id="genre" aria-label="Filter by genre">`
with an "All genres" option plus every distinct genre present in the bundle's film rows
(`film[5]`), sorted case-insensitively. Choosing a genre keeps only screenings whose film
has an exact case-insensitive genre match; it composes with every other filter, is part of
`filtersActive`/Clear (Clear returns it to All genres), and shows the existing filtered-empty
state when no session matches. Genre options are not persisted or put in the URL, no bundle
or schema change is made, and the control does not overflow at 320/390px.
  given: built bundle with genre-tagged films, day and film routes
  check: dom: uv run python tests/ui/features.py  (genre filter case)
  status: passing (2026-12-27; 40 sorted genres, Drama narrows 53 to 21 films,
          composes on day and film routes, Clear resets, no overflow at 320px)

AC-062 [must] Metadata export never displays ambiguous or wrong matches. Recent
(2025+) films with a compatible runtime resolve to the current release after the
±10-minute rule (Minotaur → tt37118301, Hexed → tt38077943, Behemoth! → tt36415529);
a single fuzzy candidate or a vote-dominant candidate whose known runtime is
outside the ±5/±10 window becomes `needs_review`. Rows with `needs_review` or
low confidence export null/empty scores, links and IMDb id, and no resolver
poster; a cached resolver poster is ignored when its `imdb_id` differs from the
accepted rating id, while a real venue poster remains allowed. Stale review rows
are rechecked once via `match_version`.
  given: ratings/posters caches and the built bundle
  check: unit: `uv run python -m unittest tests.test_ratings tests.test_posters tests.test_export`; data: `scratch/audit_metadata.py` and `check_bundle.py --against-db`
  status: passing (2026-12-27; fixture regressions and post-fix cache audit)

AC-063 [must] Search also matches cinemas from the bundle's cinema index. `#/search/<q>`
renders an optional `section.cine-group.search-cinemas` with `h2#search-cinemas-head`
and `ul.cine-list` of `li.cine` rows generated by `cinemaRow`; the header count is films
plus cinemas (for example `0 films · 1 cinema`). Name matches rank above chain/suburb
metadata matches (metadata is penalized 25 points), and cinema results have no search
sort control. The top-bar suggestion popup now includes cinema options (AC-065). An empty
search page says "Search films or cinemas"; zero results names both.
  given: built bundle including IMAX Melbourne, `#/search/IMAX%20Melbourne` and `#/search/`
  check: dom: uv run python tests/ui/search.py  (cinema search and empty-state cases)
  status: passing (2026-12-28; cinema group, count, suggestion popup)

AC-064 [must] Under the IMAX day filter, the IMAX venue with the widest published
`screen_width_m` leads every venue ordering (film body venue blocks, cinema cards, day
groups and collapsed film venue summary) while the remaining venues keep their normal
order. IMAX OCAPI Premium seats (`areaCategorySummaries` category `0000000002`) appear as
`N premium seats left` on session badges, appended to ordinary availability with ` · ` and
shown alone for state 0; sold-out sessions never show a premium count. Older bundles or
rows without a third field keep their existing rendering.
  given: bundle with IMAX metadata and availability rows (optional third `premium` count)
  check: dom: uv run python tests/ui/features.py  (IMAX ordering and premium cases)
         unit: uv run python -m unittest tests.test_features
  status: passing (2026-12-27; lead-first order, premium badges and legacy rows)

AC-065 [must] The top-bar search suggests cinemas alongside films, and each venue has its
own page. For a venue query, `renderSuggest` lists up to two `.sug.sug-cinema` options
(`role="option"`, `data-cinema="<venue>"`) after the film options, with the venue name and
`Cinema · <chain> · <suburb>`; when more than two venues match and no film does, the
popup ends with a `See all N cinemas` row that opens the cinema list on
`#/search/<q>`. Enter or click on a venue row opens `#/cinema/<encoded venue>`.
`renderCinema` resolves the exact venue name (unknown: `Cinema not found` with
`#/cinemas`), renders its own title (`<short day> at <venue> — cinemelb`, `Cinema not
found — cinemelb`), an `All cinemas` back link, h1 venue name, chain badge, address,
suburb, icon actions, distance/travel line when a place is set, tags, then an h2 day
heading with film/session counts and, per film, a linked poster, title, facts, badges
and a full `session-table` for that venue only. Sessions ignore day-page filters and
exclude past rows; the 14-day rail remains visible and links only to
`#/cinema/<venue>/<iso>`; the optional date segment selects a day and an invalid date
renders `No screenings on that day`. Other empty days show `No screenings at <venue> on
<day>` or `Nothing left at <venue>` with the next-day/today recovery. When today has no
sessions at all (not even past ones), the page shows `Nothing showing today` with a
sentence, then an `Upcoming showings` section listing every later session grouped by
date, each date using the same film/session cards; with no later sessions the sentence
says so and no upcoming section is rendered. `#/cinemas` and search cinema cards link to
the venue page. The venue page hides the filter and near bars and marks page nav
`Cinemas` (`aria-current="page"`).
  given: built bundle including IMAX Melbourne, `#/cinema/IMAX%20Melbourne`,
  `#/cinema/IMAX%20Melbourne/<iso>`, a venue with nothing today and later sessions,
  an unknown name, and the top-bar `IMAX Melbourne` query
  check: dom: uv run python tests/ui/search.py (cinema suggestion, venue page, rail day
  switch, empty-today upcoming list and unknown states); uv run python
  tests/ui/layout.py (route chrome)
  status: passing (2026-12-29; tests/ui/search.py covers a nothing-today venue and its
  index-card prefix; tests/ui/layout.py)

AC-066 [must] Every displayed cinema name links to that venue's page. In day film-card
meta lines, expanded film venue rows, day-by-cinema headings, the scoped day banner,
film-page venue headings, Starting soon rows and IMAX guide headings, the venue name is
an `a.venue-name-link` with href `#/cinema/<encoded venue>`; stats top venues use
`a.stat-name` with that href (still restricted by `safeHref`). Every such link carries
an accessible label starting `Open the cinema page for `. IMAX guide entries whose
venue has a trailing ` IMAX` suffix resolve to the matching cinema index entry.
Activating one opens that venue's cinema page.
  given: built bundle with venues on day, film, stats, IMAX and Starting soon surfaces
  check: dom: uv run python tests/ui/search.py (cinema links and click target);
         uv run python tests/ui/layout.py (Starting soon venue links)
  status: passing (2026-12-28; tests/ui/search.py and tests/ui/layout.py)

AC-067 [must] Every cinema tracked from published session data carries seating
feature chips derived only from its sessions' formats, canonical attribute badges and
published seat-map seat types: Gold Class, LUX, Premium seating, Titan Luxe, Vpremium
(premium); Recliner seats, Daybed seating, Lounge seating, Deluxe seating, Boutique
recliners, Standard seats (seating); DBOX motion seats, 4DX motion seats (special);
Wheelchair & mobility, Companion seats (access). Chips appear on `#/cinemas` rows, the
venue page hero (`Live seat map` appended when the venue has at least one session map),
and day-view `cinema-card` venue rows when by-cinema listing is used. A cinema with no
matching published data renders `No seating details published` and is never inferred
from its name. A `Vmax`/`GMAX`/`IMAX`/`4K`/`35mm`/`Drive-in`/`Gold Sneak` format or event
does not by itself create a seating chip, and `Boutique + recliner` collapses to the
single `Boutique recliners` feature.
  given: built bundle with Hoyts, Village, Palace, Reading, IMAX and independent venues
  check: unit: uv run python -m unittest tests.test_seating
         dom: uv run python tests/ui/features.py (seating cases)
  status: passing (2026-12-28; 37/58 cinemas derived, 21 explicit unknown fallbacks,
          cinema index + venue page checks pass)

AC-068 [must] Each Hoyts or IMAX session with a cached published seat map exposes a
`Seat map` disclosure in its session table (`aria-expanded`, `aria-controls`). Opening
it renders the compact layout with one labelled row per provider row, cells carrying
type and availability states, a legend for the types present and statuses, and a
text summary of seat/available/unavailable counts; the grid uses `role="img"` with an
accessible summary while individual hundred-plus seat cells are hidden from the
accessibility tree and named by tooltip. Closing and reopening keeps the rendered map
without refetching; missing/stale cache or an unparseable map renders no button for
that session. On a 390px viewport the map scrolls inside its own region and never
widens the page. Bundle validation rejects malformed layouts, malformed status strings,
out-of-range session keys and dangling references.
  given: built bundle from fresh availability cache (Hoyts and IMAX maps) or a fixture
  check: unit: uv run python -m unittest tests.test_features tests.test_seating tests.test_export
         dom: uv run python tests/ui/features.py (map disclosure, layout and validation cases)
  status: passing (2026-12-28; 52 shared layouts, 432 session refs in dist; row toggle
          and internal horizontal scroll verified at 390/1280)

AC-069 [must] `python -m cinemelb export` writes crawlable static HTML for `/`,
`/cinemas/`, every `/cinemas/<slug>/`, `/films/`, and every `/films/<key>/`. Each
page has a unique non-empty title, meta description, canonical URL on
`https://melb.mov`, Open Graph/Twitter metadata, one non-empty `h1`, a valid
schema.org JSON-LD block, and a static main with real internal links, session
information and no loading spinner or hash-only links. All bundle text is escaped
for its output context (HTML text/attributes and JSON-LD inline script), and
untrusted URLs pass through `safe_href`. `sitemap.xml` lists exactly those canonical
paths; `robots.txt` allows crawling and names the sitemap. Opening a static path in
the SPA boots the matching route. Hash-only routes stay out of the sitemap.
  given: exported `dist/` or fixture bundle with hostile text and URLs
  check: unit: uv run python scripts/check_seo.py
         unit: uv run python -m unittest tests.test_seo
         dom: uv run python tests/ui/layout.py (path routes)
  status: passing (2026-12-29; 291 pages, 58 cinemas, 230 films)

AC-070 [must] A hash route change opens the new route at the saved scroll offset for that
history entry (0 for a fresh route), and browser Back restores the previous list position.
  check: dom: uv run python scratch/verify_fixes.py (navigation case)
  status: passing (2026-12-29; film opened at 0 from 1400px, Back restored 1400px)

AC-071 [must] The skip link stays on the current route and moves focus/scroll to the
results heading below the sticky header and day rail; the Starting soon module refreshes
in place when the clock minute changes while preserving its open state.
  check: dom: uv run python scratch/verify_fixes.py (skip and clock cases)
  status: passing (2026-12-29; #/trending stayed on #/trending; home heading at 161px
          below 106px chrome; soon countdown rows changed after a fake 95-minute advance)

AC-072 [must] An empty search submitted from a search route leaves the stale results and
returns home; choosing a filter keeps Clear as the first chip and resets the filter row
scroll to 0.
  check: dom: uv run python scratch/verify_fixes.py (search and filter cases)
  status: passing (2026-12-29; #/search/the -> #/, Clear first, scrollLeft 0)

AC-073 [must] At 320px poster-grid badges stay inside their tiles; long film titles can
use two lines below the badges; dark Rotten Tomatoes score text meets 4.5:1 on both card
surfaces; Films/Cinemas/Offbeat/Retro/IMAX nav links show their visible labels with symbols at
every width, while Trending/Stats stay symbol-only and never reveal visible text on hover
or focus while keeping their accessible names.
  check: unit: uv run python scripts/check_contrast.py
         dom: uv run python scratch/verify_fixes.py (badge case), tests/ui/offbeat.py (nav labels/symbols)
  status: passing (2026-12-30; badge overflow 0 at 320px, dark score-rt 5.81:1,
          five labelled nav sections (Films/Cinemas/Offbeat/Retro/IMAX) + two 44px
          symbol links at 390px, no title or ::after text)

AC-074 [must] Closed day and cinema card bodies stay out of the DOM until opened; opening
hydrates them once, and Back restores a previously opened card open with its body filled
without leaving cards blank.
  check: dom: uv run python scratch/verify_cards.py && uv run python scratch/verify_round2.py
  status: passing (2026-12-29; 48 closed bodies empty on today's 48-film home, 1,455 home
          nodes; Back restored open card with venues/sessions; closed state also survived
          Back)

AC-075 [must] Filter chips, selects, view/layout segments, sort and Clear keep keyboard focus
on the same named control after a re-render; the theme button names the theme it switches to
and flips sun/moon icon and theme-color meta; remote near-me geocode success returns focus to
the place input.
  check: dom: uv run python scratch/verify_round2.py (focus, theme, geocode cases)
  status: passing (2026-12-29; focus retained on each control; theme flip light<->dark;
          geocode focus #near-q)

AC-076 [must] Near-mode cards show their full cinema/runtime meta (no 2-line clipping), Near
Clear is a 44px target, the active deep-linked rail day scrolls into view on narrow phones,
light theme tertiary text passes 4.5:1 on bg-2, and hover changes are visible on brand, card
summaries and the Starting soon header.
  check: unit: uv run python scripts/check_contrast.py
         dom: uv run python scratch/verify_round2.py (near, rail, hover cases)
  status: passing (2026-12-29; near meta 0/50 clipped, Clear 44x44, day 2027-01-10 rail
          scrollLeft 422; hover colors change)

AC-077 [must] Expanded card-body controls and mobile session chips are at least 44px in
both dimensions; closing a card clears its body back to the lazy placeholder and removes
its open key; Near Clear stays inside the near bar and returns focus to the place input;
search and near inputs show a 2px focus ring; the skip link is 44px tall, route-neutral,
and bare `#/search` matches `#/search/`; footer dot and rail day labels meet 4.5:1 in
both themes; Starting soon meta is unclipped at 320px.
  check: dom: uv run python scratch/verify_round3.py
         dom: uv run python tests/ui/layout.py && uv run python scratch/verify_cards.py
  status: passing (2026-12-29; 0 small body controls, closed body html 0, Clear 44x44 +
          focus #near-q, `#/search` empty state, dark/light rail+dot 5.06:1–9.64:1,
          0 clipped soon rows at 320)

AC-078 [must] `#/offbeat` is a film-centric static guide to independent cinema with
title `Offbeat — cinemelb` and h1 `Offbeat`. A compact `offbeat-rooms` section previews
every independent cinema (derived `independent` tag) exactly once as an
`offbeat-room` link to `#/cinema/<venue>` with initials mark, short venue name, a
`cine-<venue>` theme class and non-empty tone token, and next-7-day film/session
counts or `Nothing in the next 7 days`. Below it, `offbeat-film` poster tiles list
every film screening at an independent cinema in the next seven days, ordered by next
session, each linking to `#/film/<key>` with poster, year badge, next session time
and venue (`N cinemas` when more than one); an explicit empty state appears when no
films remain. Old-soul picks are gone from this page (moved to `#/retro`). The page
has no day rail, fits 320px/390px with no horizontal scroll, and its nav item uses
`aria-current="page"`.
  given: built bundle with independent venues and a fixed Melbourne clock
  check: dom: uv run python tests/ui/offbeat.py
         layout: uv run python tests/ui/layout.py
  status: passing (2026-12-30; 17 room previews and 46 film tiles checked against the bundle at 390/320)

AC-082 [must] `#/retro` is a static guide to retro films with title `Retro — cinemelb`
and h1 `Retro`. The Retro nav item uses `aria-current="page"`. A `retro-film` poster
tile appears for every film with the bundle `retro` flag and upcoming screenings,
ordered by next session, each linking to `#/film/<key>` with poster, year badge,
next session time and venue (`N cinemas` when more than one), or an explicit empty
state when none remain. The page has no day rail, hides the day chrome, fits
320px/390px with no horizontal scroll.
  given: built bundle with retro films and a fixed Melbourne clock
  check: dom: uv run python tests/ui/offbeat.py
         layout: uv run python tests/ui/layout.py
  status: passing (2026-12-30; retro tiles match the bundle set, ordered by next session, 390/320 fit)

AC-079 [must] Stats and the footer name when data was last updated in
Australia/Melbourne time. `#/stats` always renders a `freshness-bar` with two labelled
rows: `Session data` from `bundle.generated`, and `Availability data` from
`availability.generated_at`; when no availability snapshot is present the row says
`Not included in this build` and has no fake timestamp. The footer meta repeats
`sessions updated <time>` and either `availability updated <time>` or
`no availability snapshot in this build`. Times use a semantic `<time datetime>` where
a value exists.
  given: built bundle with or without `availability.generated_at`
  check: dom: uv run python tests/ui/offbeat.py
  status: passing (2026-12-29; session time matches bundle, missing availability named)

AC-080 [must] The footer carries `Made by Tom ·` followed by an icon-only GitHub link
that opens `usage.repo_url` / `https://github.com/tkla1/cinemelb` in a new tab with
`rel="noopener noreferrer"` and an accessible `aria-label` of `tkla1/cinemelb on
GitHub`. `#/stats` renders a `usage-panel` from the bundle's optional GitHub snapshot:
Repository views (unique viewers), Repository clones (unique cloners), Stars and
Commits · 30 days (active days), with their counts, explanatory notes, an icon-only
repo link with the same accessible name and label, and the snapshot fetch time. When
the bundle has no `usage` key the section is omitted and the rest of the stats page
still renders. Bundle v7 accepts an optional valid GitHub usage snapshot and rejects
bad source, repo URL, window, traffic counts or repo stats at export.
  given: built bundle with `data/usage.json`, and a bundle without `usage`
  check: unit: uv run python -m unittest tests.test_export.TestBundleAliases.test_bundle_carries_usage_snapshot_and_rejects_bad_one
         dom: uv run python tests/ui/offbeat.py
  status: passing (2026-12-29; icon-only footer/repo links, snapshot and absent-usage route checked)

AC-081 [must] A shared inline SVG symbol set (`ui-icon`, `aria-hidden="true"`,
`focusable="false"`) supplies the restored symbols: the seven page-nav routes (Films,
Cinemas, Offbeat, Retro and IMAX pair their symbol with a visible label; Trending and
Stats stay symbol-only with accessible names), the
stats and trending view tabs (symbol-only, named by `aria-label` with no hover title),
filter chips (Accessible screenings is a symbol-only wheelchair button with an `aria-label`
and no hover title; IMAX and travel chips keep their labels), the freshness title, stats cards, stats
sections, usage metric labels, and every trending rank. Primary surfaces are compact without dropping below the
44px mobile target or introducing horizontal scroll: trending cards form two columns
at >=760px, stats and usage metric grids form two columns from 320px, and page/panels
use tighter padding and gaps. No route may ship an icon font or a network icon
request.
  given: built bundle at 320/390/1280 and a fixed Melbourne clock
  check: dom: uv run python tests/ui/offbeat.py
         layout: uv run python tests/ui/layout.py
  status: passing (2026-12-30; 7 nav icons with labels on five named sections and symbol-only Trending/Stats, symbol-only wheelchair chip and stats/trending tabs with accessible names, 0px overflow at 320/390/1280)
```

## 10. Decision log

Append-only and in date order: an entry is never rewritten to match a later change. A
heading carrying "— superseded by D-xxx" or "— refined by D-xxx" keeps its context,
rejected options and revisit conditions as history, but its stated values (budgets, copy,
markup, thresholds) have been replaced — read the normative sections for the current rule.
Unmarked entries are active. Current budget caps live in §8; the current bundle contract in
§5; current UI state in §6/§7; current status of each AC in §9. The chains that run through
several entries are: budgets D-024 → D-027 → D-031 → D-049 (bundle) → D-055 (JS/CSS/HTML);
chain marks D-026 → D-030 → D-034; travel D-023 → D-025 → D-029; nav symbols and labels
D-054 → D-057 → D-058 → D-063 → D-064 → D-065 → D-066 → D-067.

### D-001 Design library: tokens-first CSS + native HTML (2026-11-26)

Context: zero-build static SPA, three hand-written web files, 26 KB gz JS cap, no bundler,
no server, no framework, and one maintainer (often an agent). Hard filters applied first:
must work as static files with no build step; no npm install for the app; must not add a
runtime request; must not require a rewrite of the IIFE.

| Criterion (weight) | Current (vars only) | **A: tokens+native** | B: utility CSS (Tailwind/Pico) | C: component lib (DaisyUI/Bootstrap) | D: web components (Web Awesome) |
|---|---|---|---|---|---|
| Fits build/hosting (3) | 2 | **2** | 0 | 1 | 1 |
| Bundle cost (2) | 2 | **2** | 0 | 0 | 0 |
| A11y of required primitives (3) | 1 | **1** | 0 | 1 | 2 |
| Maintenance + licence (2) | 2 | **2** | 1 | 1 | 1 |
| Token-friendly styling (2) | 1 | **2** | 0 | 0 | 1 |
| Agent legibility (1) | 1 | **2** | 1 | 1 | 1 |
| Migration cost (3) | 2 | **2** | 0 | 0 | 0 |
| **Weighted total /32** | 26 | **29** | 3 | 9 | 14 |

Decision: DTCG `tokens.json` -> generated block in `app.css`; native HTML elements; a
machine-readable manifest and a gallery that calls the app's own render functions. Open
Props is used as naming vocabulary for scales (`--size-*`, `--font-size-*`), never as a
runtime dependency or a file to copy.
Rejected:
- Tailwind (CLI or CDN): needs a build step for the real thing; the CDN build is dev-only
  and 100+ KB (https://tailwindcss.com/docs/installation/play-cdn).
- Pico CSS: unmaintained upstream and supplies no primitive this app lacks
  (https://picocss.com/docs/maintenance).
- DaisyUI/Bootstrap: opinionated component classes, 100+ KB, would fight the existing
  selector vocabulary and the amber theme.
- React + Radix: full rewrite of the shell; violates zero-build and the JS budget.
- Web Awesome now: MIT core, zero-build, and a real candidate — rejected only because no
  named primitive is missing yet (https://www.webawesome.com/). Escape hatch if a dialog
  or searchable multi-select becomes required and native elements fail the aria checks.
- Storybook: requires a bundler; the gallery route replaces it.
Revisit when: a modal/combobox/menu is required and native `<dialog>`/`<select>`/`<details>`
fail an aria AC, or when a second maintainer joins and needs a component API.
Consequences: we own focus management and state styling; every new value must be a token.

### D-002 Token delivery: generated block inside `app.css` (2026-11-26)

Context: `export.py::write_site` hashes exactly two assets; a second stylesheet would need
an exporter change and a second blocking request.
Decision: `scripts/build_tokens.py` rewrites a marker block at the top of `app.css`;
`check_tokens.py` fails on drift.
Rejected: `tokens.css` linked separately (extra request, exporter change); CSS `@import`
(serial request, not hashed); runtime CSS variables from JS (FOUC, no static diff).
Revisit if: the token block exceeds ~120 lines or the gallery needs tokens without the
app stylesheet.
Consequences: `app.css` is generated in part; hand edits inside the markers are overwritten
and caught by the drift check.

### D-003 Gallery is a dev route driven by a render namespace (2026-11-26)

Context: the gallery must not drift from the app, but `app.js` is an IIFE with private
functions.
Decision: append `window.CINEMELB = Object.freeze({render: {...}, state: S, hydrate})`
inside the IIFE; `cinemelb/web/gallery.html` (never exported) loads `app.css`, `app.js` and
`/dist/data/bundle.json`, then calls those functions with real rows and state fixtures.
Rejected: copied markup samples (drift by construction); Storybook (bundler); exporting a
module build (adds an export step and duplicates the file).
Revisit if: the namespace grows past ~12 functions or the gallery needs its own data
fixtures beyond real rows.

### D-004 Title normalisation at ingestion (shipped 2026-11-26)

Context: listings inject the programme into the title (`BFF26 Parky`, `JIFF: ...`,
`Cult Classix: ...`, `Astor: ...`). Prefixes fragmented one film into several rows and
broke rating/cover joins.
Decision: strip at ingestion — `models.film_key()` calls `titles.display_title()`;
`Store.normalise_films()` rewrites existing rows and merges key collisions; the published
string is kept in SQLite `aka`; the bundle ships only the cleaned title. Catalogue went
393 -> 390 (3 merges).
Rejected: display-only stripping (leaves duplicate keys, ratings and covers still split);
export-only stripping (keeps the bad keys in the DB and in CLI output); keeping prefixes
(search reads like a festival schedule, CLI and web disagree).
Revisit if: a venue uses a prefix that is genuinely part of the title (add a fixture and a
guard, not a global loosening). Known consequence: search does not match `aka` yet (§12).
Verification: `uv run python -m unittest tests.test_titles` (12 cases).

### D-005 Poster grid plus a full search page (shipped 2026-11-26)

Context: a day holds ~1,900 sessions; list-only reading is slow for browsing, and the
six-item dropdown was being mistaken for search.
Decision: keep the list as the default; add a persisted List/Grid toggle where the grid is
one poster tile per film linking to the film page; Enter in the header search routes to
`#/search/<q>` where every match is a tile with Best match / Top rated / Title A–Z, and the
dropdown keeps a "See all N results" row. Session filters and the near bar are hidden on
the search route because they describe sessions, not films.
Rejected: grid-only (loses showtimes per venue); list-only (unbrowsable at 1,900 rows);
a separate search HTML page (breaks the one-file shell and hash routing).
Revisit if: result sets routinely exceed ~200 tiles on a phone, or grid tiles need session
times (then reuse `session-table` inside the tile).

### D-006 Ratings and covers are build-time data (shipped 2026-11-26)

Context: scores and posters are wanted on every card, but keys, CORS and rate limits make
runtime calls hostile, and the page must make no third-party API call.
Decision: `python -m cinemelb ratings` and `posters` populate gitignored caches; `export`
bakes them into bundle v2; the browser never holds a key or calls a ratings service.
Missing data is null and the UI omits it.
Rejected: a runtime proxy (needs a server); client-side OMDb (leaks a key, adds a request);
dash/zero placeholders (misread as a real score).
Revisit if: a licensed score feed with redistribution rights appears, or covers move to a
self-hosted CDN.

### D-007 Verification ladder, screenshots exceptional (2026-11-26)

Context: agents burn tokens screenshotting to discover page structure; the repo has no
browser test harness at all.
Decision: T0 parse/JSON, T1 tokens+manifest+contrast, T2 aria snapshots and DOM
assertions, T3 Python unit tests, T4 visual diffs for appearance only, T5 manual.
Playwright is a dev dependency (`uv add --dev playwright`), so it runs with plain
`uv run python` and no npm enters the repo; baselines live in `tests/ui/snapshots/` and
`scratch/visual/` (gitignored) for one-offs.
Rejected: Playwright via npm (`npx playwright test`) — pulls Node packages into a repo that
has none; manual browser-only checks (the current cost); screenshot-first review (the
anti-pattern this spec exists to stop).
Revisit if: `uv run playwright install chromium` cannot provision browser binaries here,
in which case fall back to `manual:` with recorded evidence and log the gap in §4.

### D-008 Tokens adopted without renaming existing custom properties (2026-11-26)

Context: every selector in `app.css` reads `--bg`, `--panel`, `--card`, `--line`,
`--text*`, `--accent*`. Renaming them in one pass would touch every rule and make the
diff unreviewable.
Decision: `tokens.json` is the source; the generator emits the existing names as the
semantic layer, plus new aliases (`--score-*`, `--focus-ring`) used by phase 1. Components
migrate to further aliases one at a time; old names survive until no selector reads them,
then get deleted with a decision note.
Rejected: a rename-first migration (big-bang diff, no rollback boundary); parallel token
sets with no deletion rule (orphan tokens forever).
Revisit when: the last consumer of a legacy name is migrated.

### D-009 Phase 1 substrate (complete 2026-11-26)

Context: the spec requires token-first UI work and a gallery/manifest harness before
component changes.
Decision: implemented `tokens.json` + generated block, `components.json` + gallery, and the
T0/T1 check scripts in one phase. Existing component markup and CSS selectors stay
unchanged except for moving score colours and the focus ring onto tokens.
Implementation: `scripts/build_tokens.py` (generate/check/strip), `check_tokens.py`
(coverage/literals/motion), `check_contrast.py`, `check_manifest.py`, `check_bundle.py`,
`check_budget.py`; `window.CINEMELB.render`; `gallery.html` with 14 live sections and 5
planned. `--text-3` was raised to 4.5:1 in both themes; score colours and focus ring moved
to tokens. All phase-1 checks are green.
Rejected: component work first (would hardcode values again); a second stylesheet
(violates D-002); Storybook (D-001).
Revisit when: the gallery needs interactive state fixtures beyond the real render output.

### D-010 Border contrast deferred (2026-11-26) — still active; borders remain warnings

Context: `--line`/`--line-2` are 1.3–1.6:1 against the page background. Raising them to
3:1 would change the quiet 1px card language across every surface, and controls remain
identifiable through their fill, text and focus ring.
Decision: gate text and accent contrast at 4.5:1 now; report border ratios as warnings in
`check_contrast.py` and revisit in phase 3 with a measured, component-scoped change.
Status 2026-12-30: phase 3 shipped without raising the borders, so the deferral stands and
`check_contrast.py` still reports 4 border warnings (AC-004). Reopening it is a design
choice, not an outstanding task.
Rejected: a global border lightening in phase 1 (visual rewrite with no component
isolation); dropping the check entirely (loses the measurement).
Revisit when: phase 3 touches `view-bar`/`filter-bar`/`near-bar` controls.

### D-011 Measurement-first verification; screenshots are appearance-only (2026-11-26)

Context: the prior working loop captured screenshots to discover structure and to check
whether a layout change worked, which burnt tokens and produced verdicts like "looks off"
with no citable state. The design system now exposes tokens, a manifest and real render
functions, and the app is deterministic enough to measure.
Decision: `tests/ui/layout.py` is the structural oracle for the SPA. It boots the built
`dist`, then at 320px, 390px and 1280px asserts: no horizontal scroll, rail `aria-current`
and 14-day window, live result count, poster tile is one link naming its title, empty-query
Enter does not navigate, suggestions end with "See all N results", search chrome is hidden,
route focus lands on the h1, film heading matches the row, and primary mobile controls are
44px. Aria snapshots of `main` are taken in the same run.
Consequences: a UI change is reviewed by running the script and reading the numbers
(`view-row` control tops, control heights, scroll width), not by re-capturing the page.
Screenshots remain allowed only for appearance questions that measurements and token
values cannot answer (contrast, rhythm, clipping), recorded once in `scratch/visual/` with
the verdict next to the AC. The 390px view-row wrap that motivated this entry was found by
the measured control tops (`[301, 302, 302]`), not by a screenshot.
Revisit when: a new surface has states the script cannot express (e.g. hover-only or
animation timing); add a case before falling back to images.

### D-012 Security by design: four output contexts, one helper each (2026-11-26)

Context: the 2026-11-26 review (`docs/security-review-2026-11-26.md`) found the same root
cause in three artefacts - server HTML was escaped and scheme-checked, while the map and SPA
were neither. `json.dumps` in `<script>`, `esc()` without a scheme allowlist, and raw
control characters in rich tables are each one missing context rule, not three unrelated
bugs.
Decision: `cinemelb/sanitize.py` is the only home for output-context guards:
`clean_text` (terminal/storage), `safe_href` (href/src), `json_for_script` (inline script).
`serve`, `mapview`, `export`, `cli` and `models` import it; `build_bundle` filters URLs at
the trust boundary so a missed renderer is not a single point of failure. Invariants and
the "adding a renderer" checklist live in `docs/security-design.md`. `scripts/security_gate.py`
is the one deterministic gate (gitleaks, ruff S-rules, JS sinks, and `check_security.py`), and
`tests/test_security.py` is the behavioural suite.
Rejected:
- Fix each sink inline (three copies of the rule; the review already showed the drift).
- HTML-escape JSON (`src`/`href` semantics unchanged; `</script>` still parses as markup).
- Trust `esc()` for URLs (it escapes characters, not schemes).
Revisit when: a new output context appears (CSV, PDF, response headers, log format) - add a
helper and a test before the first use, not after the first incident.
Consequences: one extra module; renderers must import it; the guard makes the old patterns
fail loudly.

### D-013 `export --out` requires a site marker (2026-11-26)

Context: `write_site` deleted any existing `--out` directory that was not cwd or an ancestor;
a sibling folder or another drive root passed the guard.
Decision: a `.cinemelb-site` marker authorises replacement; otherwise refuse unless
`--force`. Filesystem roots are refused explicitly. The site is built in a sibling
`.building` directory and renamed into place only after a successful build.
Rejected: prompt on stdin (breaks scripts); compare directory contents (heuristics rot);
delete only files the tool knows (leaves stale hashed assets).
Revisit when: export gains an incremental mode, which would change the replacement model.

### D-014 Loopback server: `Host` allowlist and generic errors (2026-11-26)

Context: the read-only server answered any `Host` header (DNS rebinding) and rendered the
exception text on a 500. The data is public and the server cannot write, so the impact was
low - but the controls are cheap and the class recurs.
Decision: a loopback bind accepts only `127.0.0.1`, `localhost`, `[::1]`, `::1` and answers
421 otherwise; a deliberate non-loopback bind prints a warning and disables the check
(it is already reachable). 500s log the exception with a short reference and render only the
reference. Request lines are stripped of control characters before logging.
Rejected: authentication (no state to protect, adds a credential to a local tool); Origin-only
checks (Host is the rebinding signal and needs no CORS preflight).
Revisit when: the server gains a write route or serves private data; then add origin/CSRF
checks and reconsider auth.

### D-015 External assets: pinned SRI, no new request without a decision (2026-11-26)

Context: the generated map pulled Leaflet 1.9.4 from unpkg without integrity, in an artefact
users are expected to open and host. The SPA itself has no external assets.
Decision: external `<script>`/`<link>` carry `integrity` (sha256 of the pinned bytes) and
`crossorigin="anonymous"`; the static guard fails an external tag without integrity. Vendoring
remains the fallback if offline map use matters more than file size.
Rejected: vendoring now (+162 KB per generated map, new files to ship); version pin alone
(pins the URL, not the bytes).
Revisit when: maps are used offline, or unpkg availability/CORS becomes unreliable.

### D-016 Alias search through a bundle-level map (2026-11-26)

Context: D-004 strips programme prefixes at ingestion and keeps the published strings in
SQLite `aka`. Search read only the cleaned title, so "BFF26" found nothing and the title fix
read as a regression for anyone who knew the festival code.
Decision: bundle v3 adds `aliases: {film key: [published title, ...]}` for films whose `aka`
differs from the cleaned title (79 films today). `searchMatches` scores an alias 25 points
below the same title match, so a real title match always ranks first; the suggestion row says
"listed as …" so the result is explicable.
Rejected: aliases inside each 15-field film row (arity churn for every consumer); shipping
`aka` on unaliased rows (size for nothing); client-side prefix guessing (finds "BFF26 500
Miles" but not arbitrary venue spellings); search ignoring `aka` (the regression).
Consequences: `_validate` rejects dangling or empty aliases; the bundle grows ~4 KB raw;
`check_bundle.py` reports the aliased count.
Revisit if: alias volume passes ~200 films, or non-Latin aliases need folding — then add a
normalised search key rather than loosening substring matching.

### D-017 Cinema type is a derived bundle tag (2026-11-26)

Context: the registry's `chain` field is empty for most independents but also non-empty for
the suburban Metro and United brands, so the UI cannot split "big chain" from "independent"
from that field alone. The request was a filter between the big chains and indie cinemas.
Decision: `export._cinema_tags` appends one `independent` tag to every cinema row whose chain
is not in `CHAIN_BRANDS` = {Hoyts, Village, Reading, Palace, IMAX}, and strips any hand-written
duplicate. The SPA reads the tag (`cinemaKind`) and narrows the chain dropdown to the selected
half; changing type resets a chain that no longer applies. The bundle stays v3: tags already
exist, so no row arity or consumer changes.
Rejected: duplicating the brand list in `app.js` (two sources of truth); a new cinema-row
field or top-level map (schema/validation churn for one boolean); using `chain != ""` as the
test (would make Metro and United chains).
Consequences: Palace counts as a chain despite its arthouse catalogue; the split changes in
one Python constant. A future per-venue override needs a registry field, not a regex.
Revisit if: a venue changes brand, or users want a third bucket (festival/ACMI).

### D-018 Rotten Tomatoes via Wikidata P1258, not OMDb (2026-11-26)

Context: the site shipped zero RT chips. The pipeline assumed OMDb returned a Tomatometer in
its `Ratings` array; as of 2026-11-26 a fresh key returns only IMDb and Metacritic for every
tested title (classics and current releases). RT slugs are not derivable from a title
(`/m/the_fly` is a 2025 short; the 1986 film is `/m/1133213-fly`), RT's private JSON search is
404, and its site search is disallowed in robots.txt.
Decision: when `--scrape-rt-mc` is passed, `_wikidata_rt_ids` joins the catalogue's IMDb IDs
(`P345`) to RT IDs (`P1258`) with batched SPARQL requests (50 per query, five for today's 239
IDs), then `_rt_scores` reads the film page's scorecard with its year gate. Generated slug
guesses remain as a fallback for films Wikidata does not map; no request touches `/search`.
Rejected: flipping the scrape default (RT/MC terms forbid automated collection; stays
explicit); trusting OMDb's `tomatoes=true` legacy fields (return `N/A`); RT site search
(robots-disallowed, and the project's politeness rule forbids it); fuzzy title matching (puts
a remake's score on the original); the RT sitemap index (76 MB for a join Wikidata already
provides); a paid RT API (no public tier).
Consequences: one page request per resolved film, cached for the TTL; 177/239 IMDb IDs resolve
today; `data/ratings.json` carries `rt`/`rt_url`; the footer names RT as a source. OMDb stays
optional for MC coverage.
Revisit if: Wikidata coverage drops below ~70%, or OMDb restores RT data.

### D-019 Host: Cloudflare Pages, because bandwidth is unmetered and SPA fallback is free (2026-11-25)

Context: the request was "research online and find a suitable free service to eventually
deploy this app as an SPA webapp. Maybe github pages or vercel". The app is a Python + SQLite
SSR server, so an SPA is a *different shape*: a static export (JSON bundle + vanilla JS) with
no server at all. Four free hosts were compared on the same five axes — bandwidth, SPA
deep-link behaviour, custom cache headers, commercial-use terms, and how a *daily data
refresh* interacts with the free tier — and the winner was verified with a throwaway deploy
before the real one.
Decision: **Cloudflare Pages**, Direct Upload (`npx wrangler pages deploy dist --project-name
cinemelb --branch main`). The deciding properties, in order:
1. **Bandwidth is unmetered.** The bundle is ~235 KB gz loaded once per visit; 100 GB/month on
   the rivals is a ceiling this app would have to keep thinking about, and Cloudflare's is not.
2. **SPA deep links need no configuration.** Cloudflare answers an unknown path with
   `index.html` and a 200, so hash routing plus any hand-typed URL works with no `_redirects`
   entry and no `404.html` copy. GitHub Pages serves its 404 fallback **with a 404 status** and
   needs the copy trick; Vercel needs a `vercel.json` rewrite.
3. **`_headers` is honoured**, which is what makes the cache contract in §8 possible: hashed
   assets `max-age=31536000, immutable`, the bundle `max-age=300, must-revalidate`, plus
   nosniff and referrer policy. GitHub Pages has **no custom headers** (assets get the fixed
   600 s cache), so hashed-forever assets would be revalidated every ten minutes.
4. **No commercial-use clause and no public-repo requirement.** Vercel Hobby is
   non-commercial-only; GitHub Pages requires a public repo on the free plan, which would
   publish the scraper and the data.
5. **A daily refresh fits the free tier.** Netlify's post-2025 credit model charges 15 credits
   per production deploy against 300/month, so 30 daily deploys exhaust the allowance before
   any bandwidth is counted. Cloudflare's 500 builds/month is defined as *git-push-triggered*
   builds, so Direct Upload deploys do not consume it.

Rejected:
- **GitHub Pages** — the requested default, and the closest runner-up: static-only, no custom
  headers, 404-status deep links, 1 GB site cap, public repo on the free plan.
- **Vercel Hobby** — the other requested default: 100 GB/month, `vercel.json` rewrites, and an
  explicit non-commercial-only restriction.
- **Netlify Free** — credit-metered deploys make a refreshing app the wrong shape for it.
- **Cloudflare Workers + D1** — the SQLite-in-the-edge path: needs a Python→JS port or WASM
  for no gain, since the whole dataset is 235 KB gz and the query engine runs fine in memory.
- **PythonAnywhere / Render / Fly.io / Hugging Face Spaces** — keep the Python server, which
  contradicts the SPA decision; Render spins down, Fly.io no longer has a real free tier, and
  PythonAnywhere is whitelist-only outbound with no custom domain on free.
Consequences (all load-bearing for later work):
- The deploy is a **Direct Upload**, not a git build, so `dist/` stays a gitignored build
  artifact and the release command is a T5 step (§13 verification ladder). It was a manual
  step until D-035/D-046 moved Direct Upload into GitHub Actions; `dist/` is still never
  committed.
- `_headers` and the SPA fallback are Cloudflare semantics. **Moving hosts reopens this
  decision**: `_headers` has no equivalent on GitHub Pages, and the fallback's 200-not-404
  behaviour is what `app.js` tolerates.
- The 200-with-HTML behaviour for a *missing* file is a real gotcha — a renamed or absent
  `data/bundle.json` returns the shell, not a 404 — so the loader checks `Content-Type`
  before `JSON.parse` (`app.js:585`), and `_headers` pins the bundle's type explicitly.
- Refresh was local (`cinemelb refresh` → `export` → `wrangler`) and the free tier imposes no
  schedule, so the cron/automation question was left open here. **Resolved by D-035**
  (daily refresh + hourly availability workflows) and **D-046** (push-to-`master` deploy),
  both still Direct Upload with a pinned Wrangler, so none of the properties above change.
Revisit if: bandwidth stops being unmetered, the app grows a server need (then Workers/D1 or a
Python host re-enters), GitHub Pages gains header control, or a git-build CI deploy is wanted
(then the 500-builds/month accounting becomes relevant).
Verification: the choice was smoke-tested before adoption with a 4-file throwaway deploy
(`cinemelb-spa-probe.pages.dev`): `/film/dune` and `/near/brunswick` both returned
`200 text/html`, `/assets/app.js` returned the immutable cache header exactly as written, and
`/assets/missing.js` returned `200 text/html` — the gotcha above, found for real rather than
assumed. The probe project still exists and is unreferenced (`STATE.md`).

### D-020 Film-page continuity: time scope, session table, icon actions, cinema sort (2026-11-26) — cinema sort superseded by D-051; eager venue rendering by D-040

Context: the day page's "Late night" section showed a film's late sessions, but opening the
film page dropped that range and listed every session. The session display was a pile of
pills with no visible ticket affordance; every venue block repeated the street address and
text links; and the film page flipped its venue order to distance whenever a place was set.

Decision:
- A film link inside a time section carries `?time=<bucket>`; `renderFilm` applies that
  bucket range **on top of** the ordinary filter bar, names the bucket in the section
  heading, and offers "Show all times" as a route link. The scope is route state, not a
  global filter, so Back returns to the section and the filter bar keeps working within it.
- Session times render as a two-column table (Time | Format & screen). The time cell is the
  one link per row, with the time underlined and a ticket glyph as the visible cue; sold-out
  and no-URL rows are static. The table keeps the `.sessions` wrapper and `.session` time-cell
  vocabulary so the gallery and state checks keep working.
- Venue actions (directions, tickets, website, phone) are icon buttons with accessible
  names and tooltips. The street address is dropped from the repeated film-page venue
  blocks and kept only in the day-by-cinema card, where each venue appears once.
- Film-page venues sort by next session by default; the sort control reorders them
  and persists in `cinemelb-view`. (Its Time/Distance segment was replaced by the
  place-aware Sort select in D-051.)

Rejected: reusing only the `after` filter (a section has a lower and upper bound; "After 9pm"
would leak later buckets into Evening); a separate scoped film page (breaks the film page's
own filters and Back); a flat day-wide table (loses the per-venue action row and the
distance sort); making a whole table row a link (invalid table markup and duplicate tab
stops); keeping text action links (the requested icon affordance).

Revisit if: the film page needs a date-range picker, the session table gains price/seat
data, or the time buckets become user-defined rather than code constants.

### D-021 Release gate: one deterministic script after the commit (2026-11-26)

Context: releases were a hand-run ladder (`refresh -> ratings -> posters -> export ->
wrangler`) with the same syntax, token, bundle, security and UI checks repeated from memory.
A skipped check or a dirty tree could reach production, and the deploy could not prove the
live alias was serving the build that was just pushed.

Decision: `scripts/release.py` is the single release gate. It refuses a dirty working tree,
runs `node --check`, the token/contrast/manifest checks, builds `dist`, then runs the bundle,
budget, security, unit and five Playwright checks. Only after all pass does it push the
current git branch, verify `origin/<branch>` equals `HEAD`, deploy `dist` with a pinned
`wrangler@4.166.0` to the Pages production branch `main`, and poll
`https://cinemelb.pages.dev` until the live hashed asset names match `dist/index.html`.
`--dry-run` runs every check and stops before push/deploy. The data refresh remains a manual
pre-step because it needs network and the ratings/posters rights; the gate builds from the
current database and caches.

Rejected: a shell one-liner (quoting and exit-code drift across PowerShell and POSIX); a
Makefile or npm script (two toolchains, Windows/POSIX split); deploying before pushing (the
live build would not correspond to an upstream commit); unpinned wrangler (a tool update
silently changes the release); letting the script refresh data (network/rights side effects
inside a gate).

Revisit if: the Pages project or production branch changes, or the release needs a data
refresh step (add an explicit flag with network consent, not a default).

### D-022 Ticket cue is the glyph, not the word (2026-11-26)

Context: after the session table shipped, every linked time repeated the word "Tickets".
On a venue with six sessions that is six identical words, and on a phone it crowded the
time pill without adding information.

Decision: linked rows show only the ticket glyph after the time; the time is underlined
(`--text-3`, accent on hover) so it reads as the link. The link's `aria-label` and `title`
still say "Tickets for <time> at <venue>, <day>", so assistive technology and hover keep
the action explicit. Sold-out and no-URL rows keep their text ("Sold out" / "At venue").
Each row still has exactly one link.

Rejected: a glyph-only cue without underlining the time (loses the click affordance);
keeping the word (noise); making the whole row a link (invalid table markup and duplicate
tab stops); a separate ticket column (two tab stops per session).

Revisit if: the glyph tests poorly with real users, or the session table gains a separate
price/ticket column.

### D-023 Day view starts with what is catchable now (2026-11-26) — single drive estimate superseded by D-025; the module became a collapsible disclosure in D-054

Context: a day holds ~1,900 sessions and ~100 film cards. On a phone the time pills were
hidden below 640px, so the first screen showed titles and scores but not when or where the
next session was. Distance appeared only after an explicit location action, and the default
"Soonest" order had no "can I actually get there" signal.

Decision:
- Today's day view opens with a **Starting soon** module before the grouping: up to five
  unique films with a catchable session starting in the next 120 minutes. Rows order by
  start time without a place and by `minutes until start - drive minutes` once a place is
  set, so a nearby 9:30 session can outrank a distant 9:10 one. Each row names the start,
  film, venue and suburb, plus the distance and both travel estimates when known; the start
  is the ticket link when
  the session has a URL and the title opens the film page. Past, sold-out, filtered and
  leaves-too-little-time rows are excluded; the module disappears when nothing qualifies.
- The collapsed day card is denser: 14px title, 11.5px meta, 36x54 cover, 58px summary. It
  names a relevant venue (`Cinema Nova +2`): the nearest one with a place, so the distance
  matches, otherwise the next session's venue. It shows the distance and both estimates
  when a place is set,
  and shows up to three distinct start times at every width (all when <=3, `+N` otherwise).
  The phone-only `display:none` on time pills is removed.
- On load the app requests geolocation only when
  `navigator.permissions.query({name:'geolocation'})` already reports `granted`; a
  first-time visitor gets no surprise prompt and can use the near bar. GPS coordinates stay
  in memory (never localStorage); typed places still persist. The explicit Near me action
  keeps its 15-second watchdog. **Clear** writes a `cinemelb-nolocate` preference so a
  cleared location is not silently reacquired; Near me or typing a place removes it.

Rejected:
- A separate "now" route or tab: splits the day and hides the rest of the schedule.
- Auto-prompting geolocation on first paint: a surprise prompt is easy to deny, and a denial
  sticks; permission state is the honest signal for a silent request.
- Keeping five time pills: three is the most that fits a 320px card without wrapping, and
  fewer, larger targets read better.
- Removing list posters: recognition is worth the 36x54 box, which is about a sixth of the
  row.
- Showing every session in the module: five is a decision screen; the full list below keeps
  the complete schedule.

Revisit if: the app learns session end times (then "already started but catchable" enters
the module), or walk/transit modes replace the single drive estimate.

Consequences: the module respects filters and sold-out data and duplicates at most five
films from the list by design. Auto-location adds no network request; it only reads a
permission the user already granted.

### D-024 JS budget raised to 28 KB gz for the day-view decision layer (2026-11-26) — cap superseded by D-027/D-031/D-055; its 260 KB bundle cap by D-049

Context: D-023 added the Starting soon module, the venue/time-card logic and the
granted-permission locator. A fresh export measured `app.js` at 103,291 raw / 27.0 KB gz,
1.0 KB over the 26 KB cap; the release before this change was 25.1 KB gz (0.9 KB headroom),
so the old cap could not absorb a decision surface that renders session rows separately from
the film list.

Decision: raise the `app.js` cap to **28 KB gz** and keep the bundle (260), CSS (12) and HTML
(6) caps unchanged. The cap remains a real ceiling: the measured build is 27.0 KB with ~4%
headroom. This is a decision entry, not a silent budget change.

Rejected:
- Hand-minifying the IIFE: no build step, and an unreadable diff defeats the agent-legible
  source the project depends on.
- Dropping the module: it is the requested behaviour (what can I catch now, near me).
- Shipping it behind a flag: the bytes still ship, and the default path is the one that
  matters.
- Shaving comments to fit 26 KB: it would buy a few hundred bytes at the cost of the
  rationale future agents need.

Revisit when: `app.js` passes 28 KB gz, or a real minifier becomes acceptable; then reopen
the zero-build budget rather than shaving meaning out of the source.

### D-025 Two travel estimates, one sort per mode (2026-12-05)

Context: D-023 shipped one estimate — `~N min drive` at 22 km/h — as the distance line on
cards, the Starting soon order and the "Within" filter. That silently assumed a car. The
request that opened this phase was explicit: show the ETA for **car and public transport**,
with an icon per mode, and let the user sort by soonest **either way**. `cinemelb.geo` already
carries `SPEED_KMH = {"walk": 4.8, "drive": 22.0, "transit": 18.0}`, and D-023's revisit
condition ("walk/transit modes replace the single drive estimate") is now met.

Decision:
- Travel is a **pair**, always in the same order: car first, then public transport. Each is an
  inline token `icon + ~N min + mode` (`~4 min drive`, `~6 min PT`), rendered by one helper
  (`travelBits(km)`) so no surface can drift. The car icon is a car profile; PT is a tram
  front (Melbourne's surface network). Both are drawn on a 20-unit grid with 2-unit strokes
  and shown at 12px, which is the smallest size where the two silhouettes still read as
  different vehicles; below that they collapse into blobs. The words stay — icons alone
  fail at meta size and in forced-colour mode — and the icon is `aria-hidden`, so screen
  readers hear the same text everyone sees.
- The PT estimate divides by the same 18 km/h as `SPEED_KMH.transit`, plus a 5-minute
  wait/egress allowance, because a tram is slower than a car and the wait is part of the trip.
  The car estimate keeps its existing 22 km/h basis and the `+5` catchability allowance in
  `leavesTooLittleTime`, so filters and "Leaves time to get there" do not silently change
  meaning.
- Sorting gains **Soonest by car** and **Soonest by PT** in the day sort select, both offered
  only with a place set (like Nearest). Each orders film cards (and cinema cards) by
  `minutes until start - travel minutes of that mode`, clamping past sessions, with the plain
  start time as the tie-break. The `+5` catchability buffer is constant within one mode, so
  it cannot change either order and is not counted twice. **Soonest** stays the default and
  means schedule order. The choice persists in `cinemelb-sort`; clearing the place falls back
  to **Soonest**, matching how Distance already behaves on a film page.
- The within-filter stays a **car** ceiling: its presets read "Within N min drive" and the
  accessibility control is "Show sessions within a drive time". A PT ceiling would be a second
  filter with its own control cost; the request was an ETA and a sort, not a second filter.

Rejected:
- Replacing the drive estimate with PT: the car is still the right default for people driving,
  and silently changing `~N min drive` would rewrite AC-045/046 evidence.
- A single "best travel" figure without a mode: it hides which mode the number describes, and
  the user asked for both.
- Two letter badges (C / PT) instead of drawn icons: the request asked for logos/symbols, and
  letters restate the word that follows them.
- A mode toggle that swaps car for PT in place: it doubles state (which mode is showing) and
  hides one of the two numbers the page can already afford to show.
- Sorting by start time only and putting ETAs in the row text: it looks measurable but leaves
  the decision ("can I make the 7pm at the Astor or the 7:15 in Carlton?") to the reader.

Consequences: `app.js` carries one more icon pair, a transit speed, a shared `travelBits`
helper and two sort branches. The meta line gets ~10 characters longer per travel pair, which
is why travel bits are `white-space: nowrap` units and the meta line wraps: an estimate never
splits mid-icon, and the pair may break between its two figures when space runs out. PT is
still a great-circle estimate at a flat speed — it cannot know a tram line is 200 m away or
that the venue is on the 96 — and the copy says "PT" rather than naming a route for that
reason.

Revisit if: real transit routing (GTFS/Trips) becomes available, or a PT within-filter is
asked for; then the flat 18 km/h becomes a fallback rather than the model.

### D-026 Chain marks are drawn in place, and the index is a route (2026-12-05) — marks superseded by D-030

Context: the request asked for "pretty logos for each of the cinema chains", and for a page
listing every venue. Nine chain values reach the bundle (`Village`, `Hoyts`, `Palace`,
`Reading`, `IMAX`, `Acmi`, `Metro`, `United`, plus `''` for the independents), and the
existing UI showed the chain only as a word in the sub line. Three constraints decided the
shape: the site is zero-build and `export.write_site()` copies only `app.css`/`app.js`, so a
logo directory would be a new export step; each logo bitmap would be a network request and a
third-party trademark shipped by us; and most of those marks are wordmarks that turn to mush
at 22 px.

Decision:
- Marks are **drawn monograms** (`chainBadge`), not image files: a 22 px rounded square inked
  by a per-chain `--brand-*` token, with one to four letters from `CHAIN_MARKS`
  (V, H, P, R, IMAX, ACMI, M, U). No request, no export change, no logo licence question, and
  the mark is legible at the size the layout can afford.
- Eight `--brand-*` tokens exist in both themes, contrast-checked against `--card` at >= 4.5:1
  (dark/light worst pair: Village 7.58/6.67). Colour alone never carries meaning: the badge is
  `aria-hidden` and the chain name is always adjacent text.
- The index is a real route, `#/cinemas`, not a modal or a footer list. It groups venues by
  chain in `CHAIN_MARKS` order with **Independent** last, one card per venue (suburb, address,
  up to four tags, the four icon actions, and the next session it sells), and reports the
  session count ahead through the last covered date. The day controls (`#filters`,
  `#nearbar`) hide there because they describe sessions, not venues. The header gains one
  `Cinemas` link so the page is reachable.

Rejected:
- Fetching the chains' real logo files: four trademark owners, hotlink fragility, an export
  change, and ~8 requests for 22 px of ink.
- A text-only chain name: the request was explicitly about logos; the monogram is the
  smallest honest answer that still reads as a brand mark.
- Sorting the index alphabetically across chains: a chain's venues belong together, and the
  chain order is the one people scan for.
- Putting the index behind a modal: it is a destination with its own title and its own URL.

Consequences: `app.js` grows by `CHAIN_MARKS`, `chainBadge`, `renderCinemas` and `cinemaRow`
(~1.6 KB gz), CSS by the badge and index blocks (~0.7 KB gz), and the manifest by two
components with the eight brand tokens. `cinemaRow` is reused nowhere else, so the venue
metadata stays in one place (`venueActions`).

Revisit if: a chain supplies an official SVG under terms that allow self-hosting, or a
second index dimension (suburb, region) is asked for; then the grouping key becomes a prop
rather than a constant.

### D-027 JS budget raised to 30 KB gz for the venue index (2026-12-05) — cap superseded by D-031/D-055; its 260 KB bundle cap by D-049

Context: D-026 shipped the index and the chain marks on top of the day view at 27.4 KB gz.
A fresh export measures `app.js` at 113,424 raw / 29.8 KB gz: 0.9 KB over the 28 KB cap
D-024 set, with the CSS (8.5 KB of 12) and HTML (1.9 KB of 6) caps untouched. Four compaction
passes on the new block recovered ~0.2 KB — the rest is structure (two renderers, a grouping
pass, the badge helper) that cannot be squeezed without deleting behaviour.

Decision: raise the `app.js` cap to **30 KB gz**; keep bundle (260), CSS (12) and HTML (6)
unchanged. Measured build is 29.8 KB, ~0.7% headroom, so the cap stays a ceiling rather than a
formality.

Rejected:
- Cutting the address or the tag row from the index to save ~0.3 KB: those are the reason to
  have a venue page at all.
- Shipping `renderCinemas` as a lazy-loaded second file: a second request and a split
  `window.CINEMELB` contract for one route.
- Hand-minifying again: D-024 already rejected it; the agent-legible source is the asset.

Revisit when: `app.js` passes 30 KB gz; then the budget question reopens as a design question
(what leaves the first load), not as a minification pass.

### D-028 README is the product page; technical detail moves to `docs/` (2026-12-05)

Context: `README.md` had grown to 563 lines / 27 KB and carried the CLI reference, the
bundle contract, deploy steps, the ratings/posters internals and the venue table. It was
the first thing a visitor reads and the last thing a maintainer wants to skim.

Decision: `README.md` becomes the short product overview — what it is, the live URL, how
the pipeline works in four lines, coverage in two paragraphs, a quick start, a documentation
table, and limits. Detail splits by audience:
- `docs/reference.md` — setup, every CLI command, ratings/posters internals, adding a venue
  or platform, time zones, verification.
- `docs/site.md` — the static site: bundle shape, day view, filters, travel times, build
  and deploy.
- `docs/cinemas.md` — the venue list by chain and independent, platforms, inactive rows,
  limitations.
`AGENTS.md` and the SPEC instruction-files block point at the new split so future edits do
not drift back into the README.

Rejected: keeping one long README with a table of contents (still 27 KB to scroll); a
`docs/index.md` hub (the README is the hub); moving the venue list into `data/cinemas.json`
only (not readable on GitHub, and the registry is generated).

Revisit when: a doc grows past ~300 lines (split it again) or the README passes ~150 lines.

### D-029 Travel estimates are Maps directions links (2026-12-05)

Context: D-025 put the car/PT pair on every surface, but each estimate was inert text. The
decision it informs ("go to this venue, by this mode") is exactly the moment a directions link
is useful; the venue page already had a Maps *search* link, so the ETA was the one travel
surface that could not act. The request that opened this phase: the ETA itself should open
the destination in Google Maps.

Decision:
- Each estimate is its own link to
  `https://www.google.com/maps/dir/?api=1&destination=<lat>,<lon>&travelmode=driving|transit`,
  `target="_blank"` with `rel="noopener noreferrer"`. The car figure opens driving and the PT
  figure opens transit, so the mode the reader is looking at is the mode Maps starts in.
- The destination is the venue **coordinate** (`S.cinemas[i][6], [7]`), not the name or
  address: it is the same point the estimate is computed from, always present whenever an
  estimate exists (`kmTo` requires both), and it does not depend on a Maps geocode of a
  sometimes-ambiguous venue name. No `origin=`: Maps uses the reader's own location, and the
  typed place never rides in the URL, browser history or a shared link (the same reason
  GPS coordinates are not persisted).
- The whole unit is the target (icon + figure + mode word), not just the number: one tap
  region, and the accessible name is the visible words plus the mode and venue
  (`~9 min drive — driving directions to Palace Penny Lane (opens Google Maps)`).
- The link keeps the quiet underline the session time uses (`--text-3` at 1px, accent on
  hover/focus) so it reads as pressable at meta size; a pseudo-element raises the tap target
  to ~24px without changing the line box. Inline meta links are exempt from the 44px control
  rule; the two targets meet in the pair's 7px gap and do not overlap.
- No destination or a URL `safeHref` refuses falls back to a plain `<span>` estimate, so the
  number never disappears because a link could not be built. This keeps INV-3 (only http(s)
  hrefs) intact without a second URL builder.
- Component contract: `travelLine(km, cinemaIdx)`; the venue is optional so the gallery can
  still render an unlinked pair, and the gallery passes a real venue to show the link state.

Rejected:
- One link around the whole pair: the request was to click *the ETA*, and a pair link cannot
  express two modes — Maps would open in one mode regardless of which figure was pressed.
- `origin=<place>` so Maps skips the location prompt: it writes the reader's typed place into
  the URL and every copy of it; Maps already knows the device location, and the prompt is the
  reader's choice.
- Searching by venue name (`/maps/search/?query=Palace Penny Lane`): a geocode can land on a
  different "Palace" or on the chain's head office; the coordinate is the point the ETA used.
- Address fallback: the estimate itself cannot exist without coordinates, so the fallback
  would only ever be dead code.
- `window.open`/a click handler instead of a real `<a>`: a handler loses middle-click,
  long-press, keyboard Enter, and the status-bar URL preview; an anchor costs fewer bytes.

Consequences: `app.js` gains a mode-name map, the URL builder and the link fallback (~0.5 KB
raw, ~0.3 KB gz); measured build is 113,608 raw / 29.9 KB gz against the 30 KB cap (D-027),
so the next feature that touches `app.js` must reclaim space before it adds any. The
`travel-line` manifest entry gains the `cinemaIdx` prop, the `linked-with-venue` state and the
`--accent`/`--text` tokens. AC-048's check now also asserts link target, mode, destination,
no origin and the accessible name. The near bar's link sits in the status line, so clicking
it there navigates away from a live region — acceptable because the same link exists on every
card.

Revisit if: the URL contract changes (`maps/dir/?api=1` is documented but not versioned), a
second map provider is wanted, or an origin ever needs to be carried deliberately (for
example a shareable "from here" link). Then the link builder becomes a small module rather
than a line in `travelBit`.

### D-030 Chain marks are the chains' own wordmarks, inlined (2026-12-05)

Context: D-026 drew 22 px monogram badges (a letter in a per-chain `--brand-*` tint) because
real logo files meant trademark, hotlinks and an export change. The user rejected the result
directly: "The logo should be the actual logo from the chain for hoyts, reading, village, not
a little standin letter." A monogram is not a brand mark; at heading size it reads as a
placeholder, which is exactly what it was. So the constraint changed from "avoid the assets"
to "carry the real assets without a new request, a new file, or a new licence question".

Decision:
- The three chains that publish a usable mark — **Village, Hoyts, Reading** — have their own
  wordmark **inlined as SVG path data** in `app.js` (`CHAIN_LOGOS`), extracted from the
  vector each chain serves on its own site: Village `Village_Header_Logo_-_Desktop.svg`
  (196x18, one path), Reading `reading-cinemas-logo-white.svg` (111x31, two paths), Hoyts
  sprite symbol `#icon-logo` (133x40, ten paths). Paths only; no `<style>`, no `<image>`, no
  external reference survives the extraction.
- The marks are **monochrome in `currentColor`**, like the sites they come from, at 15 px
  tall. One asset therefore serves both themes and no invented brand hue is asserted. This
  is why the eight `--brand-*` tokens from D-026 were **deleted**: tinting a real wordmark
  with a guessed colour is a worse misrepresentation than the monogram was.
- **Palace and ACMI were added in a second pass.** Palace publishes only a 460x84 palette
  **PNG**, but it is white-on-alpha: that is exactly a CSS mask, so the asset becomes a
  `CHAIN_MASKS` entry whose ink is `currentColor` — no invented colour, no raster
  recolouring, and it works in both themes. (Its canvas was mostly padding, so D-034 crops
  it to the ink.) ACMI's 248x56
  single-path mark is inlined for 553 B gz. IMAX Melbourne and United are behind Cloudflare
  bot protection and publish no vector mark; Metro's mark is full-colour (182 palette hues),
  so a mask is impossible and a bitmap would be 11 KB for one venue. Those three, plus the
  independents, show their name as text.
- The mark appears **once per group heading**, not on every venue row: fourteen repeated
  Village wordmarks down a 14-row list is noise, and the heading is where the brand actually
  labels a set. The visible heading becomes `.sr-only`-named so the wordmark carries the
  sighted label and screen readers still get the name.
- No runtime fetch, no `dist/assets` logo directory, no `export.write_site()` change, and no
  hotlink: the paths ship inside the JS bundle that was already being downloaded. That keeps
  D-026's "no new request" property while dropping its "no real mark" compromise.

Rejected:
- Hotlinking or copying the SVG **files** the chains serve: a new request per chain, a
  cross-origin dependency that can move or 403, and the same licence question with extra
  failure modes.
- Shipping Palace's PNG: 5.5 KB of raster for 15 px of ink, unusable in light theme, and a
  new binary asset in an export that copies only `app.js`/`app.css`.
- Keeping the monogram as a fallback *instead of* the name: the user's objection was to the
  stand-in letter itself, so the fallback is the honest text.
- Recolouring each wordmark to a brand hue: invented colour is the same class of error as the
  invented letter.

Consequences: `app.js` grows by `CHAIN_LOGOS` (~15.6 KB raw / ~7.3 KB gz) plus the revised
`chainBadge`; measured build is 135,686 raw / 42.4 KB gz (three marks 38.1 KB, Palace's mask and
ACMI's paths the rest), which is why D-031 raises the cap. D-034 later crops Palace's mask,
taking the build to 48.3 KB gz.
Tokens drop 33 -> 25 (the eight `--brand-*` pairs go), so the manifest and gallery lose the
per-chain colour story and AC-050 now asserts five wordmarks. `tests/ui/layout.py` expects
exactly five badges, matching `{Village, Hoyts, Reading, Palace, Acmi}`.

Revisit if: IMAX Melbourne, Metro or United publish a vector wordmark we can inline, or a
chain objects to the inlining; then that chain's entry changes or is removed and its group
heading returns to text.

### D-031 JS budget raised to 100 KB gz for inlined wordmarks (2026-12-05) — cap superseded by D-055 (JS 120 KB); its 260 KB bundle cap by D-049

Context: D-030 inlined real wordmarks, taking `app.js` from 29.9 KB gz to 42.4 KB gz. That is
12.4 KB over D-027's 30 KB cap, and the assets are not compressible by rewriting code: the
paths and the Palace mask are the asset. The user set the ceiling directly — "Increase the app.js
budget to 50kb", then "or maybe 100kb".

Decision: raise the `app.js` cap to **100 KB gz**. Keep bundle (260), CSS (12) and HTML (6)
unchanged. The measured build is 42.4 KB, so the cap is now a guard against runaway growth
rather than a binding ceiling; the binding constraints stay the bundle and the CSS.

Rejected:
- Re-drawing the marks as hand-simplified paths to fit 30 KB: a lossy redraw of someone else's
  trademark is both worse-looking and less honest than the original geometry.
- Fetching the SVGs at runtime to keep them out of the JS: adds 3 requests and a cross-origin
  dependency, and loses the offline/export guarantees.
- Serving the three marks as a separate asset file: `export.write_site()` copies only
  `app.css`/`app.js`; a third asset is an export change for 7 KB.

Revisit when: `app.js` passes 100 KB gz, or a chain's mark is removed and the paths shrink
enough that a lower cap is again meaningful.

### D-032 Trending and New badges come from Flicks plus local demand (2026-12-05)

Context: the user asked for a `new` tag and a `trending #1/2/3/4/5` popularity badge, and
explicitly suggested looking past session counts: "try to find a better data driven metric
online somewhere potentially, like imdb or some cinema stats website". The database keeps no
past dates (`prune_before(today-1)` deletes them) and `film.year` is empty for 324 of 366
films, so nothing local can tell a genuine opening night from a film that has been running
for weeks. What *is* available: session breadth/density over a forward window (already in the
store), IMDb vote counts (all-time fame, not current demand), and two Flicks signals.

Probes (all live, 2026-12-05):
- **IMDb** has no public MOVIEmeter API; `/chart/moviemeter/` returns HTTP 202 with an empty
  body to non-browser clients, the Meters timeseries is paid AWS Data Exchange, and Box
  Office Mojo's robots is `Disallow: /` for all agents. Letterboxd's popular pages are behind
  a Cloudflare 403. None of these are usable.
- **TMDB** would be sanctioned but needs a free API key that is not configured, so it can only
  be a later upgrade — not a dependency.
- **Flicks' Melbourne page** is robots-allowed (`/now-playing/` is not disallowed, and the
  page declares `use=reference`), server-rendered, and carries two usable lists: **The Flicks
  10**, an editorially ordered top ten (order is the ranking; slides carry no numeric rank),
  and a **new-this-week collection** at `?collection=7` that narrows "All movies" from 109
  titles to ~20. The collection is the honest weekly-opening signal the database lacks.
- **Hoyts' catalogue API** (already scraped) dates 206 of 215 titles and Reading/Village/IMAX
  adapters already parsed a release date and threw it away; title coverage against the local
  catalogue is only ~56/366, so chain dates are additive, never sufficient.
- Measured blend at 7 days (0.8 breadth + 0.2 density, chart term `(11-rank)/10`): #1 Hunger
  Games (50 venues), #2 Focker-in-Law (49), #3 Behemoth! (37), #4 The Uprising (31), #5 Above
  the Below (33). A 14-day window let pre-sales (Dune Part Three, Avengers: Doomsday, both
  opening 16 Dec) rank as current demand, so the window stays 7 days.
- New coverage: 17 films in Flicks' weekly collection on the measured build, of which 13 also
  matched a chain date within a week; 155 films publish no date at all, so the collection —
  not the date — is what makes the badge usable.

Decision:
- **Trending #1..15** = `0.75 * local + 0.25 * chart`, where local is 80% venue breadth and
  20% session density over the next seven days, and the chart term is 1.0 at Flicks #1 down
  to 0.1 at #10. A film must screen at **three or more venues** to qualify, so a one-off
  event or a Q&A cannot outrank a wide release. Worst case (Flicks unreachable) the ranking
  degrades to local demand alone, which is still a better signal than raw session counts.
  The export ranks up to 15 films; **Trending #N pills remain top five only** so crowded
  day cards and poster tiles stay quiet. `buzz.trending` keeps its default limit of 5;
  `build_bundle` calls `buzz_collect(..., limit=15)`.
- **New** = the Flicks weekly collection. Chain release dates are a **fallback only** when
  the page yields no collection at all: a chain's `releaseDate` is the date a booking item
  opens, not the film's release, so on 2026-12-05 it marked "Home Alone (1990)" and "The
  Polar Express 3D" as new while the curated collection correctly excluded both. Flicks is
  hand-curated across the week (its list also spans titles that opened up to 23 days
  earlier), so it wins whenever it answers.
- Both are **precomputed at export** into bundle v4 (`trending: {key: rank}`, `new: [key]`)
  and ship as ~2 KB (up to 15 ranks; pills top five only), so the browser carries no ranking
  code and the film row stays 15 fields.
- Flicks is fetched at most once per refresh (`cinemelb refresh` warms it) into
  `data/buzz.json` (gitignored, 6h TTL), with a stale-cache-then-empty fallback so an export
  never depends on the network. `cinemelb buzz` shows the cache; `cinemelb trending` shows the
  same ranking the site badges, with `--local` to drop the chart term.
- The pills are **Trending #N** (amber, `--accent-ink` on `--accent`, N=1..5) and **New**
  (outlined `--accent-2` on `--accent-dim`), both on the day card, the poster tile and the
  film hero; ranks 6..15 show no pill but still appear on `#/trending` with their rank.
  No new tokens: the pair reuses checked pairs, so contrast stays verified.

Rejected:
- **Session counts alone** (the user's fallback): a film with 50 venues × 3 sessions would beat
  a genuine hit playing six sessions a day at one arthouse, and the long tail of one-venue
  festival films makes the raw number misleading.
- **IMDb votes/rating as the popularity metric**: measures all-time fame (The Matrix 2.3M) and
  would put repertory titles above this week's releases. Kept as the review score instead.
- **Hoyts `ranking` as the trending source**: vendor priority, not Melbourne demand, and it
  covers only 48 now-showing titles with no local session evidence.
- **Scraping IMDb/Box Office Mojo directly**: bot walls and a robots `Disallow: /`.
- **A TMDB dependency now**: a key is not configured, and the badge must build offline.
- **Storing a `release_date` field in the bundle**: the badge is already computed; shipping the
  dates would cost bytes and leak a field the UI does not render.
- **Tagging "new" from first-seen-in-DB**: the store prunes history, so 108 films "appear"
  today simply because yesterday was deleted — it cannot distinguish an opening from a
  long run.

Consequences: bundle v4 (+~1 KB, 205.3 KB gz of 260); `films` gained a `release_date` column
with a PRAGMA-guarded `ALTER TABLE` migration, and four adapters now pass one through; new
module `cinemelb/buzz.py` with 16 unit tests; `cinemelb trending` changes meaning from
"most venues" to the blended ranking, and `cinemelb buzz` is new. No new tokens, no new
component count beyond the manifest's `popularity-badges`.

Revisit if: a TMDB key is configured (its `trending/movie/week` with `region=AU` would be a
stronger chart than one editorial page), Flicks' markup changes, or the 7-day/3-venue
thresholds stop matching what is actually on.

### D-033 A chain's branch is part of the name, not a second suburb (2026-12-05)

Context: the user reported "Hoyts Frankston Frankston" — the index card, the day venue
block, the film page's venue blocks and the Starting soon line each printed the stored
name (`Hoyts Frankston`) and then the suburb again beside it. Naming the place twice is the
bug; the data is not wrong. The stored name already carries the brand and often the branch,
and 23 chain venues repeat their suburb that way (30 of 58 rows in all, counting
independents). But the suburb is *not* always in the name: Hoyts Northland is in Preston,
Village Century City in Glen Waverley, Palace Cinema Como in South Yarra, IMAX Melbourne in
Carlton. Dropping `.venue-sub` outright would lose real location for those, so the rule must
be conditional. Any split also has to leave the stored name intact: aria labels
("directions to …"), Maps links and sort keys use `c[0]`, and the independent-filter test
compares the rendered `.venue-name` text with the stored name.

Decision: split the chain prefix for display only. `venueBranch(c)` returns the name minus
the chain and a space only when the name actually starts with that chain and the remainder
starts with a word character — so ACMI's "ACMI (Australia Centre for the Moving Image)" and
every independent (no chain) are untouched. `venueNameHtml(c)` renders the brand in
`.vn-brand` and the branch in `.vn-branch`; the branch takes body weight (450) and
`--text-2` ink against the brand's 620, and on the dense `.soon-meta` line the brand lifts
to 520 with the branch inheriting the line's ink. `suburbInName(c)` suppresses the separate
`.venue-sub`/`.cine-sub` only when the suburb appears as a whole word inside the stored
name. Applied at `cinemaRow`, `venueBlocks`, `filmByCinema`, `soonRow` and `cinemaCard`'s
title; every aria label and link still uses `c[0]`. No bundle, DB, token or manifest-schema
change; the JS grows by three small functions.

Rejected:
- Drop the suburb span whenever the venue has a chain: loses the suburb for the 21 chain
  venues whose branch does not name it (Northland/Preston, Century City/Glen Waverley, …).
- Shorten the stored name itself: the registry and `docs/cinemas.md` keep full names, and
  labels and sort keys depend on them.
- A new `--text-4` level, or italics: `--text-3` is the quiet ink already; 450/620 plus
  `--text-2` reads as a hierarchy without another token, and no italic exists in the type
  system.
- Put the branch on its own line or in parentheses: adds height to every venue row and
  makes the index longer for no added meaning.

Consequences: index, day and film surfaces read "**Hoyts** Frankston" with no trailing
suburb, and "Hoyts Northland · Preston" keeps its suburb; 43 chain rows split and 30
repeated suburbs (23 chain venues, 7 independents) are suppressed across all four
surfaces. AC-052 is added and measured from `.cine-name` in `tests/ui/layout.py` (stored
name preserved, `.vn-branch` equals the remainder, suburb shown exactly when absent from
the name, brand and branch weights differ) and from `.venue` blocks in `tests/ui/film.py`
(no branch also repeated as a suburb). Manifest `venue-block` gains the `chain-branch`
state and a `nameText` a11y note; gallery note updated. Budgets hold at 205.1/260 KB gz
bundle, 43.2/100 JS, 8.9/12 CSS.

Revisit if: a branch is abbreviated in the name ("M-City" for Clayton) or a future chain
name becomes a prefix of another ("Hoyts" vs "Hoyts IMAX") — the startsWith plus
word-character check would need a longest-brand match.

### D-034 Palace's mask is cropped to its ink, and the badge box is now measured (2026-12-05)

Context: D-030's Palace entry used the chain's full 460x84 canvas as a mask. That canvas is
mostly empty: measured with an alpha profile (`scratch/measure_palace_alpha.py`), the ink
occupies rows 7..64 and columns 3..458, so at a 15 px badge the letterspaced serif caps were
drawn at roughly half the height of the surrounding wordmarks and read as a grey smudge beside
Village. Village/Hoyts/Reading/ACMI all carry tight viewBoxes, which is why only Palace looked
wrong. The layout test could not catch it: it asserted `getBoundingClientRect().width`, and the
box was correctly 82 px wide while the *ink inside it* was too small.

Decision: crop the PNG to the measured ink span plus a 2 px margin (459x62, aspect 7.403;
7,279 B png / 9,708 B b64 / 7,330 B gz) and set `.chain-badge.is-mask` width to `111px`. The
mask still draws from `currentColor`, so both themes are unchanged in principle. The test now
asserts the *drawn box*: every mark is 15 px tall and Palace's mask is 111x15 at aspect 7.4,
so a future reintroduction of padding fails the check instead of shipping quietly.

Rejected:
- Raising the badge height to 18–21 px so the uncropped canvas reads: the comparison sheet
  (`scratch/logos/palace-final.png`) shows the crop at 15 px is sharper than the full canvas
  at 21 px, and a taller badge breaks the shared 15 px baseline with the other four marks.
- Boosting alpha/contrast on the full canvas: the padding is the problem, not the ink level;
  a boost would thicken the serifs into a different mark.
- Shipping a hand-redrawn Palace wordmark: someone else's trademark, and a lossy redraw is
  the same error D-030 already rejected.

Consequences: `app.js` grows by 5,585 b64 chars (~2.3 KB gz), measured build 48.3 KB gz against
the 100 KB cap. Palace's heading now reads "PALACE CINEMAS" at 15 px like the other marks.
AC-050 gains the drawn-box clause; `tests/ui/layout.py` checks baseline height and the Palace
aspect at both widths.

Revisit if: Palace republishes a vector wordmark (drop the mask for an inline path), or the
heading size changes so the crop's margin no longer suits.

### D-035 Daily refresh CI, hourly availability CI, and deploy safety (2026-12-26)

Context: the site is static and was deployed by hand (`scripts/release.py`); sessions
change inside the coming week, so a weekly rebuild would miss 92–99% of newly published
dates. The existing automation plan (`docs/plan-2026-12-05-automation.md`) already
specified the refresh shape (coverage gate, caches, pinned Wrangler, three jobs) but the
workflows had no availability pass and several CI helpers were untested.

Decision: `.github/workflows/refresh.yml` runs daily at 07:15 Melbourne plus Friday/Saturday
16:00, scrapes all venues with one `run_id`, retries failed venues once, gates coverage,
refreshes ratings/posters/availability, exports, runs every T1 check and deploys through
pinned Wrangler 4.166.0; `record` commits `data/refresh-status.json`. A separate
`.github/workflows/availability.yml` shares concurrency group `refresh`, runs hourly
at minute 17 from 11:17–23:17 Melbourne (off the top of the hour, when GitHub's
scheduler is overloaded and may delay or drop runs), restores the refresh state cache read-only plus its own
`data/availability.json` cache, never writes refresh-status or the refresh cache, and
skips the deploy when `scripts/check_noop.py` sees the canonical bundle (all keys except
`generated`) unchanged. `scripts/security_gate.py` publishes `result`/`report` through
`GITHUB_OUTPUT` so workflow steps can branch on it; `scripts/refresh_status.py` writes
UTC `Z` timestamps even for naive datetimes. All actions are SHA-pinned, permissions are
opt-in per job, and the Cloudflare token is mapped on the deploy step only.

Rejected:
- Hourly full scrape: no measured session-set change in two refreshes minutes apart,
  and it multiplies politeness and CI exposure; only availability needs the hourly cadence.
- Deploying every hourly run: no-op hourly runs would burn the Cloudflare 500/month
  free deploy quota and churn the live bundle stamp; canonical comparison skips them.
- Committing generated data back to git: rebuilds stay artifact-based, with only the
  small status heartbeat written by the write-scoped `record` job.

Consequences: CI failures now fail the build before deploy; the local DB/bundle refresh
is no longer required to be current for the layout suite once CI runs on fresh data.
Tests: `tests/test_ci.py`, `tests/test_features.py`. Revisit if GitHub Actions removes
per-schedule `timezone:` support, Cloudflare raises/lowers limits, or cache schema
changes (`cinemelb-state-v2-` / `cinemelb-avail-v1-`).

### D-036 IMAX venues are a curated guide, not a scraped format flag (2026-12-26)

Context: Melbourne has one true IMAX GT 15/70 venue (IMAX Melbourne, Carlton) and three
newer IMAX with Laser sites (Hoyts Chadstone, Hoyts Melbourne Central, Village Fountain
Gate). The scraped format strings say only "IMAX"; the user asked to filter by IMAX and
compare screen size and real-IMAX status. Highpoint's legacy IMAX is no longer in the
current IMAX session listings and was removed from the guide.

Decision: keep the curated facts in git (`data/imax.json`, exported as bundle key `imax`)
with official/reported/announced confidence, screen dimensions, projection, 70mm film,
laser, sound, seating and source links; `cinemelb/imax.py` validates and exports them as
bundle key `imax`. The guide lives at `#/imax` with largest-screen ordering and tags,
sources opened via `safeHref`, and a "Show IMAX sessions" chip. The day filter chip uses
the existing format match (`/imax/i`) so any IMAX-branded screening is filterable without
hard-coding venue ids. Unpublished laser-site dimensions and seat counts stay null and
render "Not published" rather than guessed.

Rejected:
- Treating every "IMAX" format string as true 70mm IMAX: false for Chadstone, Melbourne
  Central and Fountain Gate (IMAX with Laser); the guide labels them explicitly.
- Adding IMAX as a new scrape source: the specs are static facts that change rarely and
  are better reviewed in git with confidence and citations; scraping comments/specs
  would be brittle and untrusted.

Consequences: bundle gains optional `imax`; `check_bundle.py` validates each record;
`tests/test_features.py` covers metadata; `tests/ui/features.py` covers guide/filter.
Revisit if any Melbourne IMAX venue is refurbished, closes, reopens, or a new one opens.

### D-037 Ticket availability for popular films and every IMAX session (2026-12-26)

Context: for popular films a screening link can exist while only disabled, single or
front-row seats remain; users need to know before tapping through, and checking every
session hourly is too costly. Demand is concentrated in the next few days' popular films,
while IMAX has few daily sessions and sells out fastest, so every upcoming IMAX session
is checked regardless of film popularity or date.

Decision: `cinemelb/availability.py` selects up to 12 films in the next 3 days that
screen at two or more venues (completed by buzz trending rank) plus every upcoming IMAX
session, queries seat maps on chains where it is reliable (Village public index, Hoyts
ticket seat map, IMAX OCAPI seat-availability plus its seat-layout endpoint), and caches
results under `cinema_id|film_key|local_date|HH:MM` in `data/availability.json`. Seat
counts classify to available (0), limited ≤ 12 seats or ≤ 8% left (1), front rows only
(2), sold out (3), accessible seats only (4); unknown is never guessed and never removes
a ticket link. Hoyts seat maps expose `typeId: wheelchair` (and companion types); IMAX
OCAPI seat layouts expose `type: Wheelchair` and `type: Companion`. Those
wheelchair/companion spaces are tracked separately from ordinary seats, so when only
accessible spaces remain the session is `accessible_only`, not generally available,
limited, or sold out. Village's public index publishes no seat type, so it cannot report
accessible-only. IMAX future showtimes with an empty seat-level map fall back to
OCAPI `summary` counts (and `isSoldOut`), which can classify sold out/limited/available
but cannot split accessible or front-only seats. IMAX OCAPI calls are paced at 1.5
seconds and back off on 429
because the host allows roughly 50 requests per rolling minute. Cache entries expire
after 90 minutes, with no reuse beyond the 90-minute TTL after a failed fetch. Failed
provider fetches leave rows unknown and keep fresh prior entries; front rows are Hoyts
rows A/B and IMAX seatId rows 1–2. Bundle v5 appends each screening's availability slot
as its 10th field (`-1` unknown) and carries `availability.rows` as `[state, remaining]`
(state 4 stores the accessible-space count), optionally `[state, remaining, premium]`
for IMAX OCAPI `areaCategorySummaries` `0000000002` (D-045). The UI shows "Only N seats
left" (or "Limited seats left" without a count) / "Only front-row seats left" / "Only
accessible seats left", each prefixed by the session's format label (`Standard` fallback;
IMAX always wins) per D-051, on day cards, film-page and cinema-page sessions, and treats
a sold-out availability result as sold out. The collapsed day-card cue selects the earliest
front-only/accessible-only session if any, otherwise the earliest limited session in
chronological row order (never the globally smallest remaining count across venues), and
names that session's format, exact venue and time so it matches the expanded row for that
venue.

Rejected:
- Any-provider scraping hourly: most venues use ticketing widgets with no stable seat
  count; only query supported chains and keep unknown as unknown.
- Storing seat-level maps in the bundle: inflates the bundle and leaks transient layout
  detail; state + remaining count is enough for the cue.

Consequences: bundle v5 (5 checks updated), new CLI `cinemelb availability` (called by
both refresh and hourly CI), cache gitignored. Tests: `tests/test_features.py`; UI:
`tests/ui/features.py`. Revisit if providers change seat-map endpoints or a film's
popularity threshold floods requests.

### D-038 Search defaults to upcoming screenings, with an opt-in history view (2026-12-26)

Context: bundles can retain historical screening rows (the live v4 bundle still carries
early-December Dune sessions), while a fresh bundle has none. Title search matched every
film with a title hit regardless of whether it had any future session, so "dune" returned
reissued and double-feature films whose only screenings were already past; opening one
showed "No sessions left".

Decision: default search (suggestions and `#/search/<q>`) returns only films with at least
one upcoming session (`!isPast(row)`). For a non-empty query the search page exposes an
"Include past screenings" toggle (`aria-pressed`), carried in the route as `?history=1`; when on, matches
also include films with past sessions and result tiles link with `?history=1`. Past-only
films always show their past screenings on the film page; films that also have upcoming
showings show historical sessions only when the history route flag is on. Past screenings
render in a "Past screenings" section, sorted by day, with static "Past" rows and no ticket
links. Suggestion popups stay upcoming-only; when only historical matches exist they say so
and direct Enter to the search page. This is a presentation-only change: no data retention,
bundle schema, or search-ranking change.

Rejected: hiding films in the data export (the bundle still has past rows and retention is a
separate data decision); a separate advanced-search page (one extra toggle on the existing
search surface is enough); showing past sessions mixed into the upcoming timetable (makes
tickets look live and buries what is actually bookable).

Consequences: `searchMatches(q, limit, includeHistory)` gains a third flag; `parseRoute`
reads `history` for search and film routes; `filmTile` accepts an optional history flag for
the link; `sessions()` marks past rows static. Tests: `tests/ui/search_history.py` injects a
past-only film and checks default exclusion, toggle inclusion, and film-page past rows.
Revisit if history should become a persisted preference instead of per-route state, or if
fresh bundles start retaining past rows.

### D-039 Venue-scoped day routes, route-owned search input, delegated IMAX CTA (2026-12-27)

Context: the dogfood review found cinema cards with no path to their showtimes, stale
search text surviving navigation (and hidden on back/forward), and the IMAX "Show IMAX
sessions" button doing nothing because `#filters` (its listener root) is hidden on `#/imax`.
Duplicating the day page for venues or adding a venue schema index would create unstable
bookmarks and duplicate rendering; a separate search-state variable would drift from the
route; a body-wide chip listener would double-fire on `#filters`.

Decision: reuse `#/day/<iso>?cinema=<exact full name>` (encoded) and keep `Clear Filters`
independent of route scope; resolve the decoded name exactly against bundle venue names,
filter before product/past checks, derive all counts and empty states from scoped rows, keep
the query on rail day links, and show `Cinema not found` with a `#/cinemas` exit for unknown
names. Add `syncSearchInput(route, routeChanged)` in `render()` so search routes restore
`#q`, non-search route changes clear it, and same-route controls never erase an unsubmitted
home draft. Add the `#main` click delegate beside `#filters` so `onChip()` remains the one
implementation and the IMAX CTA updates `S.filters.imax` and opens today's day view.

Rejected: a separate venue page (duplicates `renderDay`); bundle cinema IDs/slugs (schema
change for a display concern); body/document-wide chip delegation (events would invoke two
handlers); storing search drafts in localStorage (leaks irrelevant UI state).

Consequences: AC-019, AC-049, AC-053, AC-057; `parseRoute` reads the day query;
`renderRail` appends `?cinema=` only for a valid current scope; tests cover exact links,
scoped views/filters/rail/history, unknown names, route-owned query and the real IMAX CTA.
Revisit if duplicate venue names appear (define a stable venue ID then).

### D-040 Progressive film schedule and sibling film navigation (2026-12-27)

Context: the film page eagerly built every venue/table/session row (2,545 rows for Dune),
even inside closed `<details>`, so initial DOM, accessibility content and layout work were
unbounded. On day cards, `a.film-open` sat inside `<summary>` with an inline
`stopPropagation` handler, creating two tab stops and mixing the film link's accessible
name into the disclosure.

Decision: keep cheap grouping/count computations and defer only HTML bodies. Reset
`D.filmSchedule = {key, renderers, open}` per render; register group-level semantic
callbacks; render native disclosure shells with text-only `<summary>` and empty bodies;
attach toggle capture after insertion; render a group's body on first open and remove it on
close; ignore initial construction events; auto-open only a lone group at a level. Days
use `details.day-block[data-film-day]`; cinemas retain visible `.cinema-block > .venue-head`
and use `details.cinema-days[data-film-cinema]` around lazy day shells; time uses
`details.time-block[data-film-time]`. On film cards, move `a.film-open` immediately after
`</summary>` as a direct child of `details.film`, remove the inline handler, and reserve its
30px right-side footprint with sibling positioning and focus styling.

Rejected: merely closing existing `<details>` (all rows remain in DOM/a11y tree); virtual
scrolling (new JS complexity and breaks native interaction); putting venue actions in a
summary (recreates the nested-control bug); manual `aria-expanded` (drifts from native
`open`).

Consequences: AC-025, AC-030, AC-042, AC-043, AC-044, AC-058; `filmCard` keeps the exact
`<details class="film"` opening for the gallery; tests explicitly open target groups and
assert bounded initial DOM, open/close removal, text-only summaries, no overlap at 320px.
Revisit if groups become large enough that even one expanded day needs incremental rows.

### D-041 Bounded numeral search fallback, near errors and not-found route focus (2026-12-27)

Context: searching `Dune Part 3` missed `Dune: Part Three`; invalid near lookups/geolocation
failures replaced the status region and removed Clear while keeping the saved place; and
unknown-film/invalid-day early returns used `<h2>` and skipped title updates, leaving stale
document titles and no focus target after in-app navigation.

Decision: keep literal title/alias scoring first; only when it returns `-1`, retry the title
with standalone tokens `0`–`10` mapped to `zero`–`ten` (original aliases, years, larger
numbers and attached ordinals untouched). Compose near status through one helper that keeps
an active place, distances, localStorage and Clear on error, normalizes copy (including
`no match for that address`) into escaped user-facing text, and uses the existing state
setter only on explicit Clear/success. Make not-found views first-class routes: unknown
film and invalid/out-of-range day render an `<h1>` with matching `document.title` and the
recovery link so normal route-focus logic focuses it.

Rejected: normalizing numerals across all matching (changes alias semantics and could
lower literal precision); clearing the place on error (loses user intent and travel data);
adding a second status path for geolocation vs typed lookup; special-casing focus by route
name instead of fixing heading/title ownership.

Consequences: AC-022, AC-039, AC-047; alias tests remain authoritative; tests cover
`Dune Part 3`, boundary numbers, invalid/denied near with saved Fitzroy + Clear, and
not-found title/h1/focus across navigation, reload and back/forward.

### D-042 Trending and stats routes on the existing bundle (2026-12-27)

Context: the app already computes popularity (`S.trending`), new-this-week (`S.fresh`) and
every non-past session from the bundle, but there was no top-level place to browse what is
hot, what just opened, or how much is on across Melbourne; the day rail and search only
answer "what is on at a chosen time" and "find one film".

Decision: add two hash routes with no new data or network. `#/trending` renders ranked,
new and all-upcoming film cards from existing bundle fields, filtered to films with at least
one non-past screening, with the exact title/h1/subnav contract in AC-059. `#/stats` renders
7-day, 30-day and all-upcoming session counts, films, cinemas, busiest day, per-day counts
and top chains/venues from the hydrated rows, with the exact contract in AC-060. Move the
header's IMAX/Cinemas links into a shared `.page-nav` band below the header (Today, Cinemas,
IMAX, Trending, Stats); `syncNav` marks the active route. Both new pages hide the day rail,
filter bar and near bar, and use the existing loading/error path and focus-to-h1 behaviour.

Rejected: adding a server endpoint or bundle fields (duplicates data the client already
holds and changes the data contract); computing trending in the browser with a new
popularity model (the build's ranking is authoritative); reusing the day view with filters
(wrong information architecture and still shows session chrome on a film-list page); a
separate SPA build or router (zero-build, one IIFE, hash routes are the established
architecture).

Consequences: AC-006, AC-022, AC-024, AC-059, AC-060, phase 22; `components.json`,
`gallery.html`, `app.css` and `index.html` grow with the two routes but bundle schema,
adapters, `buzz.py`, tokens and deployment are unchanged. Revisit if the page needs
personalised or live data, which would require a new data decision.

### D-043 Genre filter (2026-12-27)

Context: users browse by taste as well as venue and time; the bundle already ships each
film's `genres` array (`film[5]`), but the day and film filter bar only exposes cinema
type, chain, time and travel. Adding a client-side genre control reuses existing data
without a bundle, schema or URL change.

Decision: add `genre: ''` to `S.filters` and a native `<select id="genre"
aria-label="Filter by genre">` in `renderFilters()`, listing "All genres" plus sorted
unique genres from `S.films[][5]`. `rowPasses()` keeps only rows whose film has an exact
case-insensitive genre match; `filtersActive()` and Clear include it, and `onSelect()`
handles it. Genre filtering composes with all other filters and works on day and film
routes; no persistence or URL parameter is added.

Rejected: a bundle-side genre enum (unnecessary, existing film arrays already carry the
strings); multi-select chips (too wide at 320px and no evidence users need OR semantics);
persisting genre in localStorage (filters are in-memory by established convention).

Consequences: AC-061, phase 23; `app.js` filter bar/state/tests and gallery/filter
examples only. No bundle, schema, `export.py`, `buzz.py` or deployment change.

### D-044 Metadata confidence and poster consistency (2026-12-27)

Context: the Minotaur card showed the 2006 film and its cover because exact-title
matching let an older vote leader outrank the 2026 runtime match; cached
`needs_review` rows still carried scores and links into export, and poster
`ratings-id` matches stayed visible after a rating changed.

Decision: accept recent releases (2025+, at least 50 votes) when runtime is
compatible; use a ±5 minute runtime window (±10 when either side is 2025+) and
always mark a chosen candidate whose known runtime is outside the window
`needs_review`. Stamp cached rows with `match_version` and recheck stale review
rows once. Export only `confidence == "high"` rows that are not `needs_review`;
suppress scores, URLs, IMDb id and resolver covers for hidden rows. Accept a
resolver poster only when its `imdb_id` equals the accepted rating id; re-resolve
stale `ratings-id` cache entries. Venue posters remain exempt.

Rejected: a blanket cache refresh (expensive and misses the gate defect);
showing a vote-dominant old film without a runtime check; rejecting all cached
review rows forever (they need one recheck); hiding venue posters too (they are
independent of ratings).

Consequences: AC-062, phase 24; `ratings.py`, `export.py`, `posters.py`, `cli.py`,
the three metadata test modules and cache data. No DB migration, bundle schema or
UI change. Rollback restores `data/ratings.json` and `data/posters.json` from
`scratch/backups/metadata-fix-2026-12-27/` and reverts the code/docs/tests.

### D-045 Cinema search, IMAX flagship ordering and premium-seat counts (2026-12-27)

Context: visitors know cinema names as often as film titles, so a title-only search
forced them to browse the index; under the IMAX filter the widest-screen flagship site
was not guaranteed to lead the list; and IMAX OCAPI availability publishes Premium
seating separately from ordinary seats, so "N left" hid how many premium seats remained.

Decision: extend `#/search/<q>` with `cinemaRow` results from `searchCinemaMatches`
(name substring plus chain/suburb matches penalized 25 points), leaving suggestions
upcoming-film-only and showing film + cinema counts; empty copy names both. Under the
IMAX filter, `imaxLeadCinema()` resolves the widest `S.imax` screen to its exact bundle
cinema and `leadFirst()` puts it first in `venueBlocks`, `dayByCinema` and film-by-cinema
ordering and in collapsed card summaries. IMAX OCAPI `parse_imax_premium_remaining()`
reads `areaCategorySummaries` category `0000000002`; availability observations carry an
optional premium count, bundle rows may be `[state, remaining, premium]`, and
`premiumSeatsText` renders `N premium seat(s) left` appended to or replacing the normal
badge (never on sold out). Legacy rows without the third field keep working unchanged.

Rejected: adding a second search box or routing cinema queries to `#/cinemas` (splits
one query across pages); hard-coded venue slugs for the flagship (bundle metadata already
names the widest screen); adding new scraping adapters for Premium counts (existing IMAX
OCAPI payload already publishes them); always showing a zero premium count (unknown must
stay unknown).

Consequences: AC-054, AC-063, AC-064, phase 25; `cinemelb/availability.py`,
`cinemelb/export.py`, `cinemelb/web/app.js`, `tests/test_features.py`,
`tests/ui/search.py`, `tests/ui/features.py`, docs and SPEC. No new network host,
token, database schema or adapter; `premium_remaining` is optional and ignored by older
bundles.

### D-046 Deploy-only workflow on cached scrape state (2026-12-27; push trigger 2026-12-28)

Context: `refresh.yml` and `availability.yml` each publish a bundle built from a
live scrape/availability pass. Local `scripts/release.py` is already deploy-only,
but CI code releases had no workflow that rebuilt and published without scraping
sessions, checking ticket availability, running the coverage gate or writing
refresh status. The user asked that session and ticket-availability checks run
only as periodic jobs, not on every deploy, and that the deploy workflow run
whenever `master` changes so a code change is published by simply pushing it.

Decision: add `.github/workflows/deploy.yml`, triggered by `push` to `master` only
(no `workflow_dispatch`, `dry_run` or scheduled trigger), sharing concurrency
group `refresh`. Its `build` job restores the seven-path `cinemelb-state-v2`
state cache and the `cinemelb-avail-v1` cache read-only with
`actions/cache/restore`, fails if `data/cinemelb.sqlite3` is absent, runs
`uv run python -m cinemelb export --out dist`, then the T1 checks (node syntax,
token coverage/literals/motion, contrast, manifest, `check_bundle --titles
--against-db`, budget, `security_gate` with step-scoped `OMDB_API_KEY`, unit
tests) and uploads `dist`. Its `deploy` job downloads that artifact, uses pinned
Wrangler 4.166.0 with production-scoped Cloudflare secrets on the deploy step
only, and runs `scripts/check_live.py`. `deploy.yml` never invokes `cinemelb
refresh` or `cinemelb availability`, the coverage gate, `refresh_status.py` or
cache save. `refresh.yml` (daily/Fri-Sat) and `availability.yml` (hourly,
`check_noop.py` skip) remain the periodic data jobs with their existing
publishing behavior; heartbeat commits they push with `GITHUB_TOKEN` do not
trigger a second deploy.

Rejected: manual `workflow_dispatch` only (requires an extra dispatch step after
pushing code); adding a skip-data input to `refresh.yml` (still couples code
deploys to the refresh workflow and its state); calling a shared build from the
scheduled workflow (a push-triggered code deploy still needs a workflow); relying
only on local `scripts/release.py` (reruns all 7 UI suites and needs local tools;
CI deploy needs cached state); adding a no-op skip to `deploy.yml` (asset-only
changes can differ while the canonical bundle is unchanged).

Consequences: pushing code to `master` verifies and publishes from the latest
cached state without scraping or checking tickets; missing state fails explicitly,
while data freshness stays with the scheduled workflows. Tests in
`tests/test_ci.py` assert the push trigger, deploy-only contract, cache paths and
step-scoped secrets. Rollback removes the push trigger or deletes `deploy.yml` and
its docs/tests; `refresh.yml` and `availability.yml` stay unchanged.

### D-047 Cinema suggestions and a dedicated cinema page (2026-12-28)

Context: a visitor who searches a cinema name by chain or suburb wants that venue, not
the whole index or a time-limited day list; the only cinema affordance was the day-scoped
`?cinema=` route, which dropped filters and had no home of its own. The top bar was
film-only, and cinema names in the index still linked to a single day.

Decision: keep the day-scoped cinema route (`#/day/<iso>?cinema=`) for compatibility
(AC-057), move cinema cards in `#/cinemas` and search results to a new venue page
`#/cinema/<venue>[/<iso>]` (AC-065), include up to two venue options in the suggestion
popup (after film options; `data-cinema`) plus a `See all N cinemas` row when more
venues match than those two and no film does, and let the existing 14-day rail act as the
venue page's own day filter by pointing its links at `#/cinema/<venue>/<iso>`. The page
reuses `venueNameHtml`, `venueActions`, `chainBadge`, `startingSoon`, `posterTile`,
`filmBadges` and `sessions`, ignores the global filters, and renders all sessions at the
venue for the chosen day. Unknown venues and out-of-range dates are explicit empty states.

Rejected: a second search box just for cinemas; adding a `view=cinema` query to the day
page (mixes two route meanings and keeps the global filter bar); a separate day strip
on the venue page (the rail already provides today/tomorrow and 14 days and now routes
within the venue); live filtering of the venue page by the day-page filters (a venue page
is a fixed slice of one cinema, not a filterable feed).

Consequences: AC-049, AC-057, AC-063, AC-065; `cinemelb/web/app.js` (`renderCinema`,
`openCinema`, `renderSuggest`, `parseRoute`, `renderRail`, `cinemaRow`),
`cinemelb/web/gallery.html`, `cinemelb/web/app.css`, `components.json`, `tests/ui/search.py`,
`tests/ui/layout.py`, SPEC; no bundle, data, schema or deployment change.

### D-048 Cinema names link to venue pages everywhere (2026-12-28)

Context: a cinema name on a day card, film page, stats list, Starting soon row or IMAX
guide was plain text even though the venue has its own page; only the index, search
results and top-bar suggestions navigated there. A visitor who spots a cinema mid-browse
had no direct path to its details and full day list.

Decision: add `venueLinkHtml(cinema)` as the one helper for a linked venue name, reusing
`venueNameHtml` and setting `href="#/cinema/<encoded venue>"` with an
`Open the cinema page for <venue>` label. Use it on day film-card meta lines (with the
nearest-venue fallback computed from the first sorted session when no place is set),
expanded venue rows, day-by-cinema headings, the scoped day banner, film-page venue
blocks, stats top venue rows, Starting soon rows and IMAX guide headings. For IMAX guide
entries whose display name has a trailing ` IMAX` suffix that is not a bundle cinema name,
strip the suffix and resolve the underlying venue index. Allow `#/cinema/...` hashes in
`safeHref` so stats rows keep their links. Style the link with inherited color and an
underline on hover/focus-visible so `.vn-brand`/`.vn-branch` marks keep their spacing.

Rejected: making the whole film card or IMAX card clickable (nested links and ambiguous
targets); a second wrapper markup path (the helper keeps brand/branch rendering and
accessible naming consistent); linking unknown guide venues to a not-found page (only
resolved index entries become links).

Consequences: AC-066; `cinemelb/web/app.js` (`venueLinkHtml`, `filmCard`, `metaLine`,
`imaxCard`, `renderStats`, `soonRow`, `venueBlocks`, `dayByCinema`, day scope banner,
`safeHref`), `cinemelb/web/app.css`, `tests/ui/search.py`, `tests/ui/layout.py`, SPEC;
no bundle, data, schema or deployment change.

### D-049 In-site seat maps from published Hoyts and IMAX data (2026-12-28)

Context: `availability.py` already fetched Hoyts ticket seat maps and IMAX OCAPI
seat-availability/seat-layout to classify counts, accessible-only rows and front rows,
but discarded provider geometry. The user asked that every session whose provider
publishes a seat map show it in the site, without adding new adapters, regions or
runtime calls. The existing 260 KB gzip bundle cap left only ~54 KB over the v5 build.

Decision: cache a validated compact representation per selected session
(`layout: {rows: [[label, cells], ...]}`, one-letter cell codes; `seat_status` flat
row-major over the same cells) rather than raw provider JSON, and export it as
top-level `seat_maps.layouts` deduplicated via canonical JSON plus
`seat_maps.sessions` keyed by original pre-shift screening coordinates
`cinema,film,date,minute,screen`. Raise the bundle gzip cap to **500 KB** in
`scripts/check_budget.py` (D-049 supersedes the 260 KB cap in D-024/D-027/D-031;
user said "We can increase the G zip budget 500 KB"). The browser maps shifted rows
back through a parallel lookup built before the late-night date shift in `index()`,
renders the map lazily inside a hidden `tr.st-map-row` opened by a `.st-map-btn`
delegated on `#main`, uses `role="img"` + summary `aria-label` with seat cells
`aria-hidden` (hundreds of focus targets rejected), a token-styled legend and an
internally scrolling `.seat-map-scroll` with `contain: inline-size` so a 390px screen
never widens. Row keys use every published map, including sold-out/past sessions.
Village keeps availability counts only (its public index publishes no map). Map
validation rejects unknown layout/status characters and mismatched lengths, and the
bundle validator rechecks all session refs.

Rejected: shipping raw provider payloads (large, noisy, unvalidated shape); fetching
provider maps from the browser (CORS, latency, hourly cache and runtime-network rule);
both raw JSON and rendered SVG at export time (bundle growth, lost live status); a
keyboard-focusable button per seat (hundreds of tab stops; `role="img"` exposes the
summary instead).

Consequences: bundle v6; `data/availability.json` entries may carry `layout` and
`seat_status`; `seat_maps` 52 deduplicated layouts / 432 session refs in the current
build, bundle ~215 KB gz against the new 500 KB cap; cache/export/API/UI/test/docs
touched. Revert: restore 260 KB cap, remove seat-map cache/export/UI/CSS and AC-068,
keep availability counts as before. Decision date 2026-12-28.

### D-050 Seating feature catalogue from published session data (2026-12-28)

Context: the user asked for premium/unique seating to be tracked across all cinemas.
The data layer already has session format labels, canonical attribute badges and, for
Hoyts/IMAX, published seat types, but no unified view; venue names alone cannot
distinguish seating from screens/presentation or event nights.

Decision: add `cinemelb/seating.py` mapping published evidence (formats, attribute
regexes, and seat-map type codes) to 15 ordered features with kind premium/seating/
special/access: Gold Class, LUX, Premium seating, Titan Luxe, Vpremium (premium);
Recliner seats, Daybed seating, Lounge seating, Deluxe seating, Boutique recliners,
Standard seats (seating); DBOX motion seats, 4DX motion seats (special); Wheelchair &
mobility, Companion seats (access). `Boutique + recliner` collapses to one
`Boutique recliners` feature; formats that only describe screens/events (`Vmax`,
`GMAX`, `IMAX`, `Europa`, `Vjunior`, `Drive-in`, `4K`, `35mm`, `Gold Sneak`) are
deliberately excluded; cinemas with no matching published evidence stay empty
(`No seating details published`). Export a small top-level `seating` table
(`features: [[key,label,kind]]`, `cinemas: feature indices per cinema`), validate it,
and render `.seat-tag` chips in the cinema index rows, day-view cinema cards and venue
page hero, with `Live seat map` appended to venues that have at least one mapped
session.

Rejected: inferring features from venue names/chain; treating every premium-sounding
word (e.g. `Vmax`, `Gold Sneak`) as seating; a separate venue schema or hand-curated
list (drifts from published data); rendering chips as fake controls (static chips
with text labels; no click target).

Consequences: AC-067; bundle v6 adds `seating`; current build fills 37 of 58 cinemas
and leaves 21 honest unknown; `cinemelb/seating.py`, `export.py`, `app.js`, `app.css`,
`tests/test_seating.py`, `tests/ui/features.py`, SPEC/docs touched. Revert: remove
seating module/export/UI/CSS/AC-067; no adapter or database change. Decision date
2026-12-28.

### D-051 Film-page sort control and format-prefixed availability cues (2026-12-28)

Context: the film page only offered the old Time/Distance segment built for a single
distance era, while the day view already had car, PT and nearest sorts; and seat cues
such as "Only accessible seats left" or "Only 3 seats left" did not say which session
format (or whether IMAX) they belonged to, so users comparing a standard and an IMAX
screening could confuse them.

Decision: replace `cinemaSortBar` with a Sort select on the film page offering
**Soonest**, **Soonest by car**, **Soonest by PT**, and **Nearest** (`filmSortSelect`
in `viewBar('film')`). Car/PT/Nearest appear only when a place is set; travel modes sort
by leave-by time (`minutesUntil - travelLead`, tie-broken by next session then venue
name) and Nearest by exact distance. The choice persists as `filmSort` in
`cinemelb-view`; legacy `cinemaSort` (`distance` → `near`, `time` → `soonest`) migrates
on boot. In `availabilityText` the wording is now "Only N seats left" / "Limited seats
left" / "Only front-row seats left" / "Only accessible seats left" / "Sold out" (premium
suffix unchanged). `availabilityTag(av, row)` prefixes the cue with
`sessionFormatText(row)` — the row's format, `Standard` when none, and `IMAX` whenever
the row's notes mention IMAX — in `.st-avail-fmt` (`.is-imax` emphasis). This covers
expanded session rows (day, film and cinema pages), the ticket link's accessible name
and the collapsed day-card scarce cue; the scarce cue keeps the single earliest matching
scarcity and now names format, venue and time together.

Rejected: keeping a second cinema-only sort model (diverges from the day view's travel
logic and tests); showing car/PT/nearest options without a place (they cannot compute
leave times); putting format only in the expanded row footer (the collapsed cue and
accessible name must agree with the row); renaming arrival times instead of rewording
the badge (users need the seat state and format at the glance point, not an arrival
calculation).

Consequences: AC-043 and AC-054 updated; `cinemelb/web/app.js`, `app.css` (removed dead
`.view-bar-sort` rules, wrap/format styles), `components.json` view-bar states,
`tests/ui/film.py`, `tests/ui/features.py`, SPEC/docs updated; no bundle or data schema
change. Revert: restore `cinemaSortBar` and old badge strings; remove `.st-avail-fmt`
styles and test cases.

### D-052 Hide the global day rail on film pages (2026-12-28)

Context: a film page showed two day controls at once: the global 14-day `#rail` under the
header (whose links opened the day page, not this film) and the film's own Days grouping as
collapsible rows. The rail highlighted today and navigated away, so it was both wrong for the
page and redundant with the film's schedule.

Decision: hide `#rail` on `#/film/...` routes (`render()` sets `rail.hidden` for `film`,
`trending` and `stats`). The film's own Days grouping (or Cinema/Time grouping, with the
existing sort/time-scope controls and filter bar) remains the single schedule navigation.
The rail stays visible on day, cinema, IMAX and other day-scoped routes.

Rejected: making the rail filter the film page to one date (would leave the day collapsibles
as a second model and hide sessions past the 14-day window); removing the film's Days
grouping (loses the all-dates overview and grouping persistence); hiding the whole flat
chrome on film pages (filters and near bar still narrow this film's sessions).

Consequences: AC-016 and AC-030 updated; `cinemelb/web/app.js` (`render`), `tests/ui/film.py`,
`tests/ui/layout.py`, `docs/site.md`, SPEC; no bundle, CSS or data change. Revert: remove
`route.name === 'film'` from the rail hidden expression and its test/doc clauses.

### D-053 Pick the fresher availability cache on deploy (2026-12-28)

Context: `refresh.yml` stores `data/availability.json` inside the `cinemelb-state-v2`
state cache, while `availability.yml` stores it in `cinemelb-avail-v1`. `deploy.yml`
restored the state cache first and the availability cache second, so when the refresh
had written newer availability and seat maps than the last hourly cache, the older
availability file overwrote it. `export` then pruned entries older than the 90-minute
TTL, publishing a bundle with no counts or seat maps even though the state cache held
fresh ones.

Decision: `.github/workflows/deploy.yml` copies `data/availability.json` to
`$RUNNER_TEMP/availability-state.json` immediately after restoring the state cache,
restores `cinemelb-avail-v1`, then runs `scripts/pick_availability.py`. The helper
validates both files and writes the one with the higher freshness rank — newest
`fetched_at` across sessions, then `generated_at`, then session count — to
`data/availability.json`. Both caches stay read-only; only the workspace file is
overwritten. Missing or malformed copies are ignored.

Rejected: reordering the two cache restores (still last-wins and breaks whichever cache
is older); making `refresh.yml` save the dedicated availability cache as well (leaves
the existing stale dedicated cache on the next deploy and duplicates writers); failing
the deploy when availability is stale (blocks code releases for a data-only refresh
lag).

Consequences: the deploy build uses the freshest availability from either periodic
workflow; TTL pruning still applies per entry. `tests/test_ci.py` covers the helper and
step order; `docs/reference.md` and `docs/security-design.md` are updated. No bundle,
schema, token, secret or cache-key change.


### D-054 Collapsible Starting soon and compact phone chrome (2026-12-29) — its Trending/Stats icon-link treatment superseded by D-063..D-067 (no `title`, no visible text)

Context: at 390px the default day screen spent 302px on header, nav, day rail, filter
row and near bar before the heading, and the always-open Starting soon module took
another 289px. The first film card began at 712px; at 320px it started at 864px, below
a 700px fold. Trending and Stats also spent two full-width words in the page nav.

Decision:
- Starting soon becomes a native `<details class="soon">` with a `summary.soon-head`
  holding the h2, count and a chevron. It starts collapsed at <=640px and open on
  desktop; an explicit toggle writes `open`/`closed` to `cinemelb-soon`, read in `boot`
  and applied by `soonIsOpen()`. The collapsed row is 46px tall on phones.
- Phone chrome is denser: the sticky header is 53px (padding 4px 12px, `/` hint hidden,
  shorter near placeholder), the page nav is one nowrap 44px-tall row (single scrolling
  row if needed), day-rail pills hide the month and tighten to 48px, the filter row
  keeps its one scrolling line, and the near bar keeps Near me and its input on one
  row at 320px (`near-form` flexes). First film card now starts at 404px/390 and
  455px/320; the sticky header plus rail is 106px instead of 141px.
- Trending and Stats in `page-nav` are icon links (up-arrow trend and bars) with
  `title` and `sr-only` text so the accessible name and the visible `aria-current`
  route name are unchanged; static `index.html` and the `pageNav` renderer match.

Rejected: making the header non-sticky on phones (hides search while scrolling);
hiding the day rail or filters behind menus (extra tap before the schedule); a custom
button disclosure (native details keeps keyboard, focus and no-JS semantics).

Consequences: `cinemelb/web/index.html`, `app.css`, `app.js`, `gallery.html`,
`components.json`, AC-045, §6 inventory, `tests/ui/layout.py`; no bundle or data change.
Revert: restore the section markup/CSS and remove `S.soonOpen`, `soonIsOpen`,
`onSoonToggle`, the mobile overrides and the two icon nav entries.

### D-055 Raise JS, CSS and HTML gzip caps for the growing UI (2026-12-29)

Context: the CSS cap had 0.6 KB headroom at 11.4/12 KB before this round's mobile chrome
and disclosure styling, while the bundle (194/500 KB), JS (63/120 KB) and HTML (2/8 KB)
still stood well below their caps. The site has added routes, seat maps and filters
since the 100/12/6 caps were set.

Decision: raise the caps to JS 120 KB gz, CSS 16 KB gz and HTML 8 KB gz. The bundle cap
stays 500 KB. Measured build after this round: bundle 194.2, JS 63.2, CSS 11.5, HTML
2.0 KB gz. Caps remain guards against runaway growth, not targets.

Consequences: `scripts/check_budget.py`, §8 table, AC-028. Revert: restore the old caps
and trim CSS/HTML below them.

### D-056 Static, pre-rendered SEO pages with real URLs (2026-12-29)

Context: the site was one JavaScript-rendered HTML shell whose real content only
appeared after a client-side hash route ran. `robots.txt` only said `Allow: /`;
there was no sitemap, canonical, Open Graph, or JSON-LD. Search engines could index the
brand shell but not reliably read venue/film pages or canonical URLs, and there were no
pages for high-intent venue or film queries. Current search guidance (Google's
JavaScript SEO basics, helpful-content guidance, structured-data and sitemap docs)
still favours server-rendered/static HTML with crawlable URLs, one clear canonical per
page, substantive unique content, valid structured data, and good Core Web Vitals over
client-only rendering or thin keyword pages.

Decision: keep the zero-build SPA and hash routes for in-app use, but have `export`
pre-render the public content into `/`, `/cinemas/`, `/cinemas/<slug>/`, `/films/`
and `/films/<key>/` using the existing shell. Each page replaces `<!-- seo:begin/end -->`
with a unique title/description/canonical/OG/Twitter block and valid JSON-LD
(`WebSite`, `CollectionPage`, `MovieTheater`, `Movie`, plus `BreadcrumbList`), and
replaces the spinner with a static `main` linking to real paths (venue and film pages
show addresses, film links and next-14-day sessions; film sessions cap at 400).
`sitemap.xml` and `robots.txt` are generated from the same page list; canonical host
is `https://melb.mov`. Root-absolute `/assets/...` and `/data/bundle.json` URLs let a
nested static page boot the SPA, and `pathRoute()` maps a clean path to the same route
as its hash equivalent. `scripts/check_seo.py`, `tests/test_seo.py` and
`tests/ui/layout.py` guard the result.

Rejected:
- Client-only meta/title tweaks or pre-rendering a static HTML block inside the home
  page only: venues and films still lack crawlable URLs and canonicals.
- Dynamic rendering / user-agent sniffing: extra infrastructure, against the static
  single-artifact model, and no longer a recommended default.
- Separate per-session or per-day pages: combinatorial near-duplicate, thin pages;
  sessions stay on the index, venue and film pages until demand justifies a page.
- A keyword-stuffed doorway page: against helpful-content guidance and poor for users.

Consequences: `cinemelb/export.py`, `cinemelb/web/index.html`, `app.js` (path boot,
root-absolute bundle fetch), `_headers` comment, `scripts/check_seo.py`,
`tests/test_seo.py`, `tests/ui/layout.py`, `scripts/release.py` (SEO gate), AC-069,
§8 measured HTML size (4.9 KB). Hash-only routes remain `#/...` for in-app navigation;
no bundle schema change. Revert: remove `_seo_pages`/`_page_html`/`_replace_region`
and marker blocks, restore relative asset/data URLs and `index.html`'s original head and
spinner, drop `pathRoute()` and generated `sitemap.xml`/extra pages, and remove the
SEO checks and docs.

### D-057 Round-1 dogfood fixes: navigation, freshness, overflow and contrast (2026-12-29) — its nav tooltip/`aria-label` treatment superseded by D-065/D-066

Context: parallel mobile and desktop dogfooding found that hash navigation kept the
previous scroll offset (new routes opened mid-page and Back lost list position), the
skip link was parsed as a route, Starting soon froze while a page stayed open, empty
search Enter left stale results, 320px poster badges overflowed tiles, selecting a
filter scrolled Clear offscreen, dark RT score text measured 4.21:1, and several phone
targets stayed below 44px.

Decision:
- Record `scrollY` in `history.replaceState` per hash entry; on a route change restore
  the entry's saved offset (0 for new routes) after render, before heading focus.
- Treat `a.skip` as an in-page control: it never changes the hash; it scrolls the
  heading below sticky header plus rail and focuses `main` without scrolling.
- `tickClock` refreshes the Starting soon module in place when the minute changes,
  preserving `open` and focus; no route change is needed.
- `submitSearch` with an empty query on a search route returns to `#/`; Clear is the
  first filter chip and every filter edit resets the filter row scroll to 0.
- On phones, film titles wrap to two lines below the badge row, poster badges wrap
  inside the tile, and compact rows get 44px tap targets. Icon-only nav links use an
  `aria-label` and a CSS tooltip on hover/focus (hidden on touch); the active icon also
  gets an accent border, not colour alone.
- Dark `score-rt` is `#e57a6e` (5.81:1 on card); `check_contrast.py` verifies all three
  score tokens on day and elevated cards in both themes.

Consequences: `cinemelb/web/app.js`, `app.css`, `index.html`, `tokens.json`,
`scripts/check_contrast.py`, AC-070..AC-073. Revert: remove saved scroll state, skip
handler, `refreshSoon`, empty-search route return, filter scroll reset, mobile title /
badge / target overrides, nav tooltip rules, and restore the old RT token and contrast
matrix.

### D-058 Round-2 dogfood fixes: lazy card bodies, retained focus and touch details (2026-12-29) — its "mobile nav links drop icons for text labels" rule superseded by D-065/D-066

Context: a second parallel mobile/desktop dogfood pass confirmed the round-1 scroll,
skip-link, freshness and 44px nav fixes, and found a second set: closed card bodies
rendered 21,176 hidden DOM nodes (2,886 anchors) on the 50-film home day; Back lost
opened cards and could reopen a blank body; filter/select/view/sort/layout/Clear
re-renders dropped keyboard focus; the theme button named the current theme rather
than the target and kept its old icon/meta; near-mode cards clipped cinema/runtime
with the 2-line clamp; Near Clear was 16x16; deep-linked day pills sat offscreen in
the phone rail; light `--text-3` was 4.40:1 on bg-2; and brand/card/Starting-soon
hover states had no visible change.

Decision:
- Card bodies are stored as HTML per card key and the closed `<details>` render an
  empty body with `data-lazy-card`; `toggle` hydrates once. Keys include the active
  route so Back renders a remembered-open card already filled and closed stays closed.
- `focusKey` / `restoreFocus` remember the focused control across non-route renders;
  each chip/select/view/sort/layout/Clear handler also restores its own focus target.
- `syncThemeButton` sets the label/title to the theme being switched to, swaps the
  sun/moon icon and updates `meta[name=theme-color]`; remote geocode refocuses `#near-q`.
- Mobile nav links drop icons for always-visible text labels; the rail centres a
  deep-linked active pill when it overflows; near-mode meta is unclipped and Clear is
  44x44; brand, card summary and Starting soon header gain hover color changes.
- Light `--text-3` becomes `#6e6657` on `--bg` (5.04:1) and bg-2 (4.59:1), still
  within the contrast matrix in `scripts/check_contrast.py`.

Consequences: `cinemelb/web/app.js`, `app.css`, `tokens.json`,
`scripts/check_contrast.py`, AC-074..AC-076; `scratch/verify_round2.py` and
`scratch/verify_cards.py`; `tests/ui/{layout,states,search,film,alias,search_history}.py`
all green. Revert: restore body rendering inline on closed cards, remove
`cardHtml`/`cardsOpen`/`cardBodyAttrs`, focus tracking, `syncThemeButton`/icon rules
and mobile nav label overrides, unclip near meta, remove 44px near Clear and hover
rules, and restore `--text-3` light plus the previous contrast surfaces.

### D-059 Round-3 dogfood fixes: close cleanup, touch targets, focus and route edges (2026-12-29)

Context: a third parallel mobile/desktop dogfood pass confirmed the round-2 fixes and
found: expanded card-body links (venue/travel/film links, and narrow mobile session
chips) were under 44px; Near Clear protruded 12.6px below the near bar because the mobile
override used a negative inline margin; Starting soon meta clipped at 320px from a
2.7em max-height against a larger line box; search/near focus was only a 1px border
color change; the skip link was 42.5px tall and said "Skip to showtimes" on flat routes;
closing a card left a hydrated hidden body and stale open key; bare `#/search` fell
through to Today; and micro-label opacity pushed footer dots and rail day labels below
4.5:1 in light/dark.

Decision:
- Mobile card-body links and session chips get a 44px minimum height/width with centered
  flex alignment; `.soon-meta` uses `line-height: 1.5` and `max-height: calc(2 * 1.5em + 1px)`;
  `.near-clear` loses the negative mobile margin and stays inside the near bar.
- `onCardToggle` deletes the open key and resets the body to its empty lazy placeholder
  on close; `clearPlace` explicitly refocuses `#near-q` because `renderNear` replaces
  `#near-status` before the render focus snapshot; `#q`/`#near-q` focus adds a 2px
  `--focus-ring` box-shadow.
- The skip link is 44px tall and says "Skip to main content"; `parseRoute` accepts bare
  `/search` and `/search?…` as the search empty state; `.foot .dot` and rail day labels
  drop opacity so their computed contrast is 5.06–9.64:1 across themes.

Consequences: `cinemelb/web/{app.js,app.css,index.html}`, AC-077;
`scratch/verify_round3.py` (20 checks), `scratch/verify_round2.py`,
`scratch/verify_cards.py`, and all `tests/ui/*.py` suites except the pre-existing
availability-fixture failure in `features.py`; unit/static/security/budget checks green
(bundle 194.2 / JS 66.3 / CSS 12.4 / HTML 5.0 KB gz). Revert: remove the round-3 CSS
overrides, close cleanup, `clearPlace` refocus, route parse branch, focus-ring shadow,
skip-link text/size and opacity removals.

### D-060 Offbeat guide, data freshness and GitHub activity on stats (2026-12-29)

Context: the site had session counts but no "last updated" line a visitor could read,
no curated entry point into independent cinema, and no usage numbers without adding
runtime analytics. The GitHub repository exposes traffic (views/clones, 14 days) and
repo activity only to privileged API tokens, so a browser call would leak a token or
add a third-party request (forbidden by constraints).

Decision: add `#/offbeat`, a curated guide built from the existing derived
`independent` tag. Eight named profiles carry editorial copy, eyebrow, tone and quote;
all other independent venues are listed as mini cards, so no venue is lost when the
registry changes. Old-soul picks accept a pre-2006 film year or a
`Retrospective`/`Classic` tag because catalogue years are often null. Add an optional
bundle v7 `usage` object sourced from committed `data/usage.json`
(`scripts/usage_snapshot.py` calls `gh api` at refresh time; the static build reads
only the committed file). Stats gets `freshness-bar` plus `usage-panel`; the footer
gets `Made by Tom · GitHub project` and session/availability update times; missing
availability is named, never faked, and absent usage simply hides that panel.

Rejected: runtime GitHub API calls (token/CSP/third-party constraint); scraping
private repo insights (none available); hard-coding venue names only (drops venues
added to the registry); requiring years for old picks (misses the 2001/9 to 5/Amadeus
catalogue entries with null years in the bundle); forcing availability data into the
UI when the cache is stale.

Consequences: AC-078–AC-080; `tests/ui/offbeat.py` covers the route, freshness and
usage states; `tests/test_export.py` validates the optional snapshot; docs/site.md and
docs/reference.md describe v7 and the refresh command. No adapter, database schema,
token or third-party request changes.

### D-061 Offbeat cards: per-cinema tones, red curtains and seven-day programme (2026-12-29)

Context: the first Offbeat guide paired editorial profiles and mini cards with a
red/green palette that read Christmassy, carried copy the page did not need, and hid
what each cinema was actually showing. Visitors asked for less flavour text, red
curtain backdrops, a card themed to each cinema, and each venue's upcoming programme
for the next week.

Decision: replace profiles, quotes and mini cards with one grid of equal
`offbeat-card` venue cards (every independent venue exactly once). Each card has its
own `--cine-*` tone token, red velvet side curtains and a red-curtain hero; remove
the green `--pine` token. Build each card's `offbeat-week` from existing screening
rows over today plus six days: group by day, show up to two time/title links per day,
and link `+N more` to that cinema's day route; an empty week says so explicitly.
Keep old-soul picks, freshness and usage panels unchanged.

Rejected: listing every session (hundreds per multiplex day); day tabs or filters
(extra state for a static guide); keeping blurbs and quotes (the user asked for less
flavour text); keeping red/green (Christmas association).

Consequences: AC-078 updated; tokens drop `pine` and add `curtain-deep`, the `cine`
fallback and 17 cinema tones; components manifest and gallery note follow; no bundle
or export change; `tests/ui/offbeat.py` checks unique tones, the absence of legacy
classes/pine and every rendered venue-day against the bundle. The merged stylesheet
measures 14.5 KB gz, within the D-055 16 KB budget.

### D-062 Venue pages: nothing today, then everything upcoming (2026-12-29)

Context: a venue with no sessions left today only showed `No screenings at ...` or
`Nothing left at ...` with one recovery link, so its later programme was hidden behind
a day navigation. Visitors asked that such a cinema say "Nothing showing today" and
then show all of its upcoming showings.

Decision: when today has no session rows at all for the venue, `renderCinema` shows
`Nothing showing today` and collects every non-past row on later bundle dates into one
`Upcoming showings` section, grouped by date and rendered through the shared
`cinemaFilmsHtml` film/session cards; each date heading links to that venue's day route.
The cinema index's `cinemaRow` prefixes its
next-session line with `Nothing showing today · ` when that next session is on a later
date. Other empty days and all-past-today keep the existing messages. The upcoming
list is derived from the bundle at render time, with no new route or data key.

Rejected: listing only the next day (hides later sessions and changes as dates pass);
a new upcoming route (the venue page already owns the day rail and cards); repeating
the index wording on the page (the page says `Nothing showing today` once).

Consequences: AC-049 and AC-065 updated; no bundle/export change; `tests/ui/search.py`
covers a nothing-today venue at 390px and its index card.

### D-063 Shared inline symbol set and denser surfaces (2026-12-29) — symbol/label split refined by D-064..D-067; the symbol set itself is current

Context: stats and trending had lost their symbols, the GitHub credit was a long
text link, Accessible screenings had no wheelchair mark, and cards/filters/panels
left too much dead space on phone and desktop.

Decision: add one inline SVG icon helper (`UI_ICONS`/`uiIcon`, `aria-hidden`,
`focusable="false"`, `currentColor`) and use it for page navigation, filter chips,
trending ranks and tabs, stats tabs/cards/sections, freshness and usage labels.
Accessible screenings takes a custom wheelchair line mark; GitHub links use the
filled Octocat mark only, with `aria-label` naming `tkla1/cinemelb on GitHub`.
Tighten spacing and padding across chips, filters, cards and panels; use two-column
trending cards at >=760px and fixed two-column stats/usage grids from 320px while
keeping the 44px touch target and no horizontal overflow. The footer credit reads
`Made by Tom ·` beside the icon-only GitHub link.

Rejected: emoji (platform-dependent and announced by screen readers), an icon font
or CDN (network request, budget, CSP surface), keeping visible GitHub link text
(width and repetition), shrinking controls below 44px (WCAG target), a third
colour/theme change (existing tokens suffice).

Consequences: AC-080 updated and AC-081 added; `components.json`, gallery notes and
`tests/ui/{offbeat,layout}.py` follow; no new tokens or bundle/export change. After
merging master the budgets hold at CSS 14.5 KB gz (D-055 cap 16 KB), JS 71.7 KB gz
(cap 120 KB) and HTML 5.8 KB gz (cap 8 KB); the merged bundle is 214.0 KB gz after
availability refresh.

### D-064 Symbol-only controls for Accessible screenings, stats and trending (2026-12-30) — the `title` attribute it added was removed by D-065

Context: after D-063, the wheelchair chip still paired its symbol with
`Accessible screenings`, and stats/trending tabs paired symbols with visible labels;
the request was symbols only, with no visible text.

Decision: Accessible screenings is a square 44px icon-only chip (`chip-icon`,
`aria-label`/`title` `Accessible screenings`, `aria-pressed`), while IMAX and travel
chips keep their text. Stats and trending view tabs render only the symbol inside a
44px square link, with the tab name in `aria-label` and `title` and the active state in
`aria-current="page"`. No hidden text span is rendered. UI and feature tests read tab
names from `aria-label`; the symbol set and bundle are unchanged.

Rejected: emoji or text labels beside the symbols (the request was symbols only),
removing accessible names (screen readers and hover tooltips need the tab names), and
shrinking the controls below 44px.

Consequences: AC-059, AC-060 and AC-081 updated; `components.json`, gallery notes,
`docs/site.md` and `tests/ui/{offbeat,features}.py` follow; no new tokens.

### D-065 No visible text on symbol-only controls at any width or hover (2026-12-30) — "all six nav links symbol-only" superseded by D-066; the no-visible-text rule still holds for Trending/Stats and the chip

Context: on narrow screens the phone-width nav rule hid the icons and revealed the
`sr-only` labels as words, and the pointer-layout tooltip (`::after` plus `title`)
still showed tab/chip names on hover or focus. The correction was symbols only, with
no visible text.

Decision: the six top-nav links stay symbol-only at every width, including phones,
using 44px targets that fit 320px without scrolling; `.sr-only` labels stay visually
hidden. Remove the nav `::after` tooltip and remove `title` from symbol-only controls
(nav, stats/trending tabs, Accessible screenings chip, GitHub/usage icon links).
Accessible names remain on `aria-label` (and `sr-only` where present), and the active
state stays on `aria-current="page"`.

Rejected: revealing text labels on touch layouts or hover/focus (the exact regression),
removing accessible names, and hiding the hover title only with CSS while leaving
platform tooltips.

Consequences: D-064 refined; AC-059, AC-060, AC-073 and AC-081 updated; CSS tooltip
rules and mobile label override removed; `components.json`, gallery notes,
`docs/site.md` and `tests/ui/offbeat.py` follow; no token, bundle or route change.

### D-066 Named nav sections keep visible labels; only Trending and Stats stay symbol-only (2026-12-30) — the "Today" label was renamed "Films" by D-067

Context: D-065 removed the phone label override from every top-nav link to stop the
Stats/Trending labels showing on small screens. That also removed the visible names
of Today, Cinemas, Offbeat and IMAX, leaving six bare symbols and no text for sections
that should keep their names.

Decision: render Today, Cinemas, Offbeat and IMAX as `nav-label` links with their inline
symbol plus a visible text label at every width; render Trending and Stats as 44px
`nav-icon` links with `aria-label` + `sr-only` names, no visible text, and no title or
hover/focus tooltip. The phone row remains one horizontally scrollable 44px strip.
Static `cinemelb/web/index.html` and `pageNav` render the same mixed markup.

Rejected: making all six links symbol-only (hides section names); restoring visible
text or tooltips to Trending/Stats (the D-064/D-065 regression); dropping the symbols
from the labelled sections.

Consequences: D-065 refined; AC-073 and AC-081 updated; `components.json`, gallery and
`docs/site.md` follow; `tests/ui/offbeat.py` checks four visible labels and zero visible
text on the two symbol-only links; no token, bundle or route change.

### D-067 The top-level Today section is labelled Films (2026-12-30)

Context: the `#/` section lists films with screenings today and across the day rail, but
its top-level label said Today, which reads like a date filter rather than the film
listing. The relative Today badge on today's date heading still describes the date.

Decision: label the existing `#/` page-nav route **Films** in both `pageNav` and the static
`index.html`; keep its internal `data-nav="today"` key, `#/` route, calendar symbol and the
Today/date badges unchanged. The visible-label pattern from D-066 and symbol-only
Trending/Stats tabs remain.

Rejected: renaming the `#/` route or internal `data-nav` key; changing the relative Today
date badge; relabelling Trending or Stats.

Consequences: AC-073 and AC-081 wording updated; `components.json`, gallery,
`docs/site.md`, `tests/ui/offbeat.py` and `tests/ui/layout.py` follow; no token, bundle,
CSS or route change.

### D-068 One cohesive spec: normative sections win, the log keeps the history (2026-12-30)

Context: 67 append-only decisions, 81 acceptance criteria and eleven spec versions had left
the file self-contradicting in ways a reader could not resolve: §0 still described the
2026-11-26 app (version 9, ~103 KB of JS, four routes, an unresolved state-gap census),
§5 called the bundle v6 while `export._validate` requires v7, AC-009 asserted
`version == 2` with nine-field screening rows, §8's budget note carried the superseded
260/100/12/6 KB caps next to the live 500/120/16/8 ones, token and component counts were
quoted as 25/23 against the real 47/31, a stray pair of code fences in §9 left two thirds of
the file inside an unterminated code block, resolved items were still listed as open
questions, and the phase plan marked a shipped phase pending.

Decision: no decision is renumbered, merged or deleted, and no AC is added, removed or
weakened; the only AC text edits correct facts in place (AC-005 check harness, AC-008
harness gap, AC-009 bundle v7 and 10-field screening rows). Instead:
- §0–§9 and §11–§13 are declared normative and carry the current values; §10 keeps its
  rationale as history. The reading rule is stated under the title and at the head of §10.
- Superseded entries are marked in their headings with "— superseded by D-xxx" or
  "— refined by D-xxx"; the five chains (budgets, chain marks, travel, nav symbols,
  film-page sort) are named at the head of §10 so a reader can follow one thread.
- Facts that drift (counts, sizes, test and component totals) are either dated at the point
  of measurement or replaced by a pointer to the check that produces them, rather than
  restated as if frozen. Bundle counts in particular are no longer quoted in §5.
- Resolved open questions keep their row with the resolving decision named; only genuinely
  open ones (posters licensing, CSP, LICENSE) remain unresolved.
- Harnesses that were planned but never built (`tests/ui/aria.py`, `tests/ui/network.py`,
  `tests/ui/visual.py`) are recorded as not built, with what actually covers them, instead
  of staying "planned" against completed phases.

Rejected: rewriting §10 into a deduplicated narrative (destroys the rationale and the dates
that code, tests and docs cite); renumbering decisions or phases so the sequence reads
cleanly (D/AC ids are referenced from `app.js`, `ratings.py`, `tests/ui/*.py`, `scripts/*.py`
and `docs/*`); deleting resolved open questions and superseded entries (the revisit
conditions and rejected options are the reason the log exists); re-measuring the bundle here
(`dist/` is a gitignored artifact, so §8 names its provenance instead).

Consequences: SPEC.md only — no code, test, script, token, bundle or data change, and every
pre-existing D-001..D-067 and AC-001..AC-081 id is still present. Verification: id inventory
compared before and after, fence/heading/table structure checked, and `check_tokens.py
--coverage` (47), `check_manifest.py` (31 components / 47 tokens) and `check_contrast.py`
(text pass, 4 border warnings) re-run to source the numbers quoted above.
Revisit when: the next change that touches budgets, counts or route inventory — update the
normative section and add the decision, rather than appending a contradicting fact.

### D-069 Mobile controls row: GPS button, compact chips and disclosed address/filters (2026-12-30)

Context: at 390px the filter bar and near bar were two stacked rows (48px each): a
horizontally scrolling chip/select strip that cut labels mid-word, and a card-wide address
input with a pill-shaped Near me button. The address field dominated a day screen, and the
pill looked like another filter chip rather than a location action.

Decision: both bars keep their own markup and hidden states, but on <640px a `.controls`
wrapper joins them into one wrapping flex row (`display: contents` on each bar). The order
is GPS locate button, address disclosure, filter chips, Filters disclosure, then the
disclosed full-width address form or 2-column select grid, then the status line. `#near-me`
becomes a 44px square accent icon button (crosshair, `aria-label`, `aria-pressed`) shared
with the square pin/sliders disclosure buttons, so it reads as a tool, not a chip. The
address field is closed by default on mobile and opens from `#near-toggle`; a GPS failure
or Clear opens it before moving focus to `#near-q`, and a typed lookup success collapses it
again, returning focus to the toggle. Filters keep the chip row visible (accessible
icon-only, IMAX, travel chip shortens to "In time"); the selects and Clear sit behind
`#filter-toggle` whose label carries the active-filter count. `S.filtersOpen` and
`S.nearOpen` survive renders. Desktop (>=641px) keeps chips and selects in one bar and the
address inline, with the square GPS button. Travel option labels shorten to "Within N min"
on both widths; cinema type options read All cinemas / Chains / Independent. The mobile
chip row no longer scrolls sideways (33px of chips + three 44px buttons fit at 320px).

Consequences: `cinemelb/web/{index.html,app.css,app.js}`, `components.json`, gallery notes,
AC-077/AC-081 wording untouched; supersedes D-058's single scrolling filter line and
D-059's pill Near me. AC-025/AC-077 check: 44px touch targets via `tests/ui/layout.py`
(opens both disclosures to measure); mobile UI suites open `#filter-toggle` before
selecting a filter; `tests/ui/offbeat.py` expects "In time". `scratch/verify_round3.py`'s
raw `#nearbar` box is void now that the bar is `display: contents` on phones.

### D-070 Film-centric Offbeat and a dedicated Retro section (2026-12-30)

Context: the Offbeat page was venue-first — one red-curtain card per independent
cinema with a seven-day programme, plus old-soul picks for films from 1901–2005 or
retrospective/classic seasons. Readers pick by film, and the retro picks were buried
inside a venue guide; the film rows also carried no year for most independent titles,
so the picks list was thin.

Decision: `#/offbeat` becomes film-centric. A compact `offbeat-rooms` panel (a few
rows of venue pills) previews every independent cinema — initials circle in its
`cine-*` tone, short name, count of upcoming films/sessions in the next 7 days, or
`Nothing in the next 7 days` — linking to `#/cinema/<venue>`; below it, a poster-tile
grid of every film with an independent screening in the next 7 days, ordered by next
session, showing year, next session time and venue (`N cinemas` when several). The
old-soul picks become their own `#/retro` page (nav item between Offbeat and IMAX,
`history` symbol): the same red-curtain hero and a poster-tile grid of every film with
the bundle's `retro` flag and upcoming screenings. Film rows grow to 16 fields with a
`retro` boolean (bundle `version` 9): catalog flag when present, else true for a
1901–2005 year or a `Retrospective`/`Classic` genre; the row's `year` falls back to
the catalog year so the badge can show it. `.offbeat-card/week/old` markup and CSS are
removed; `_validate` requires a boolean `retro`.

Consequences: AC-009, AC-073, AC-078, AC-081 updated, AC-082 added; bundle v9;
`cinemelb/export.py`, `cinemelb/web/{index.html,app.js,app.css}`, `components.json`,
gallery, `tests/test_export.py`, `tests/ui/{offbeat,layout,alias}.py`, docs. No token
change. Check `tests/ui/offbeat.py` (rooms, films, retro route) and full ladder.

### D-071 Verified poster reuse, legacy OMDb retry and catalog-year truth (2026-12-31)

Context: metadata audits found three stale-cache defects. Old exact-title covers
could disagree with a known rating id; fresh OMDb-only rows could still lack
Metacritic chips because caches predating OMDb were skipped; a stripped programme
prefix (`La Scala: ...`) could tie with an older namesake; and venue listing
years disagreed with canonical IMDb years.

Decision: when ratings names an accepted IMDb id, posters resolve through IMDb's
suggestion-by-id endpoint and accept only that id (no title lookalike fallback);
a cached cover with a different id is stale and re-resolved. Cache entries carry
`resolver_version` (currently 2); the refresh workflow runs
`posters --retry-misses --limit 120` so an older-resolver miss is rechecked once
inside the TTL and a current miss is retried after the TTL. Fresh high-confidence
rows with no `omdb` source, no Metacritic score and no review flag are retried
when an OMDb key exists. In the confidence gate, candidates whose raw IMDb title
matches the raw listing title (case/whitespace folded, prefixes kept) win before
vote sorting. Catalog build and export prefer the IMDb year over the venue year.

Rejected: keeping title-matched posters alongside a verified id (borrows a
remake's cover); accepting stale fresh caches until TTL (leaves chips missing);
stripping prefixes during the tie-break (reintroduces the La Scala namesake);
venue year first (mis-years recent films and can flip the Retro flag).

Consequences: AC-062 and `tests/test_{ratings,posters,export}.py`; `ratings.py`,
`posters.py`, `cli.py`, `export.py`, `scripts/build_catalog.py`, `data/catalog.json`,
and the refresh workflow's poster step; `data/ratings.json` and `data/posters.json`
are refreshed by the normal pipeline.
No bundle schema, UI or token change. Rollback reverts those modules and rebuilds
the cached ratings, posters and catalog.

### D-072 Committed metadata seeds overlay restored CI caches (2026-12-31)

Context: the deployed bundle after refresh run `52920080932` still had `rated: 0`
of 224 films and only 100 covers, while the local caches held 153 scored films and
174 resolved covers. The GitHub Actions state cache had filled with fresh
unresolved misses from earlier runs; export hides low-confidence rows and
unverified resolver covers, and the 60-lookup OMDb limit plus fresh-miss caching
kept the live site bare across days of green refresh runs.

Decision: commit the validated snapshots as `data/ratings.seed.json` and
`data/posters.seed.json` (the live `data/ratings.json`/`data/posters.json` stay
gitignored). `scripts/merge_metadata.py` overlays a seed onto the restored cache:
per key it keeps the entry with stronger resolved evidence — ratings count scores,
a known IMDb id, no review flag, confidence; posters prefer ok URLs, confidence,
ratings-id matches and newer resolver versions — with newer `fetched_at` breaking
ties; cache-only keys are preserved. `refresh.yml`, `availability.yml` and
`deploy.yml` run the merge after restoring the state cache and before enriching
or exporting, and the refresh job saves the merged caches onward.

Rejected: tracking the live cache files directly (a cache restore overwrites them
before export); merging only in the refresh job (the push deploy and hourly
availability exports could still publish the stale cache); a manual refresh
dispatch (slow, flaky coverage gate, and does not fix push deploys).

Consequences: AC-009 and AC-062; `scripts/merge_metadata.py`,
`tests/test_ci.py`, the three workflows, `docs/reference.md`, and the committed
seed files. No UI, bundle schema or token change. Rollback deletes the seed files
and workflow steps; the restored Actions cache continues to work as before.

## 11. Phase plan

| Phase | Scope (<=1 component or surface) | Acceptance check | Rollback boundary |
|---|---|---|---|
| 1 (complete 2026-11-26) | Substrate: `tokens.json`, `build_tokens.py`, `check_tokens.py`, `check_contrast.py`, `check_manifest.py`, `check_bundle.py`, `check_budget.py`, `components.json`, `gallery.html`, `window.CINEMELB`, `tests/ui/layout.py`, route focus + live counts, 44px mobile controls, rebuild `dist` | AC-001,002,003,006,007,009,010,016,018,019,020,022,024,028,029 green; gallery renders 13 live sections; 49 layout/DOM checks | Revert the commit. Generated block stripped leaves `app.css` byte-identical; no consumer changed |
| 2 (complete 2026-11-26) | `film-card` + `poster-tile` states (long title, no score, no cover, sold out, +N), score tokens, contrast fix for `--text-3` | AC-004,012,013,014,015 green via `tests/ui/states.py`; contrast >= 4.5:1 both themes | Revert `filmCard`/`posterTile` + manifest entries + token delta; no route change |
| 3 (complete 2026-11-26) | `view-bar`, `filter-bar`, `near-bar` controls (24/44px targets, `--focus-ring`, label association, pressed states) | AC-017,018,025,026 green via `tests/ui/layout.py`; 119 controls measured | Revert the three render functions and their CSS block; persisted localStorage keys unchanged |
| 4 (complete 2026-11-26) | Route/Chrome a11y remainder: announcement assertion for live counts, reduced-motion audit (focus, rail and 320px scroll already covered in phase 1) | AC-023,027 green via `tests/ui/layout.py` | Remove the focus/live-region calls; render output byte-identical otherwise |
| 5 (complete 2026-11-26) | `search-suggest` + search page states: option semantics, combobox keys, empty states, See-all row | AC-015,019,020,021 green via `tests/ui/states.py` + `tests/ui/search.py` | Revert `renderSuggest`/`renderSearch`; dropdown falls back to the current button options |
| 6 (complete 2026-11-26) | `film-hero` + `venue-block`/`session-pill` polish and film-page grouping persistence | AC-030 green via `tests/ui/film.py` (hero, safe score/venue links, three groupings, reload) | Revert `renderFilm`/`venueBlocks`; data path untouched |
| 7 (complete 2026-11-26) | Search refinement: match `aka`/programme prefix and loose title (D-016; bundle v3 adds `aliases`) | AC-039 green via `tests/ui/alias.py`; `check_bundle.py` validates aliases; 79 aliased films | Keep the v2 bundle and old `searchMatches`; `S.aliases` defaults to `{}` so the app tolerates an older bundle |
| 8 (complete 2026-11-26) | Security hardening: `sanitize.py`, map script/href/SRI, SPA `safeHref`, export marker/temp, `Host` allowlist, generic 500, ingestion + terminal strip, `tests/test_security.py`, `scripts/check_security.py`, `scripts/security_gate.py` | AC-031..AC-038, AC-040 green; gate ~1.1s; all review proofs flipped | Revert the per-file commits; UI render output is unchanged for benign data. Bundle v3 (phase 7) is orthogonal and validated separately |
| 9 (complete 2026-11-26) | Cinema-type filter (D-017) + RT resolver (D-018): derived `independent` tag, chain list narrowing, Wikidata P1258 join | AC-041 green via `tests/ui/states.py`; unit tests for tag derivation and P1258 batching; RT chips populated | Revert `_cinema_tags`/`cinemaKind` and the filter bar block; revert `_wikidata_rt_ids`; the bundle stays v3 and the cache keeps its old scores |
| 10 (complete 2026-11-26) | Film-page continuity (D-020): time-bucket scope, session table with a ticket cue, icon venue actions, Time/Distance cinema sort | AC-042,043,044 green via `tests/ui/film.py` + `states.py`; 320px table geometry; budgets hold | Revert `renderFilm`/`dayByTime`/`filmCard`/`venueBlocks`/`sessions`/`viewBar` and the session/venue CSS blocks; no data or bundle change |
| 11 (complete 2026-11-26) | Release gate (D-021): `scripts/release.py` with clean-tree refusal, full check ladder, pinned wrangler, push verification and live asset-hash poll; `--dry-run` | `--dry-run` green; full run pushes, deploys and verifies the production alias | Revert the script and its README/STATE/SPEC rows; no app or data change |
| 12 (complete 2026-11-26) | Ticket cue refinement (D-022): glyph-only cue, underlined time, accessible label retained | AC-044 green via `tests/ui/states.py`; 320px/film tests and live hash check | Revert `sessions()` and the `.st-buy`/`a.session .time` CSS; no data change |
| 13 (complete 2026-11-26) | Day-view efficiency (D-023): Starting soon module, dense cards with visible times/venue, granted-permission auto-locate | AC-045,046,047 green via `tests/ui/layout.py` + `states.py`; 320/390/1280; budgets hold | Revert `startingSoon`, `filmCard`, `autoLocate` and the day/soon CSS; persisted keys unchanged |
| 14 (complete 2026-12-05) | Dual travel estimate (D-025): car + PT pair with icons on five surfaces, Soonest · car / Soonest · PT sort, one `travelBits` helper | AC-045,046,048 green via `tests/ui/layout.py` + `states.py`; both sort modes order and persist; budgets hold | Revert `travelBits`, the transit constant, the two sort branches and the travel-chip CSS; meta copy returns to drive-only |
| 15 (complete 2026-12-05) | Venue index + chain marks (D-026, D-027, superseded by D-030/D-031): `#/cinemas` route with per-chain groups and independents last, `chainBadge` showing each chain's own inlined wordmark, header link, JS cap to 100 KB | AC-049,050 green via `tests/ui/layout.py` (390/1280); manifest 22 components / 25 tokens; budgets hold | Revert `renderCinemas`/`cinemaRow`/`chainBadge`/`CHAIN_LOGOS`, the `#/cinemas` route branch, the header link and the badge/index CSS; D-027 stays with the revert note |
| 16 (complete 2026-12-05) | Travel estimates link to Maps (D-029): each of the car/PT figures becomes an anchor to `/maps/dir/?api=1` in its own mode, coordinate destination, no origin, venue threaded through `nearestOf` and every `travelBits` call site | AC-048 green via `tests/ui/layout.py` (link target/mode/destination/name); `travel-line` manifest updated; budgets hold | Revert `travelBit`'s link branch and the `a.travel` CSS; the pair returns to spans with no route or data change |
| 17 (complete 2026-12-05) | Real chain wordmarks (D-030, D-031): Village, Hoyts, Reading and ACMI inlined as SVG path data in `CHAIN_LOGOS`, Palace's white-on-alpha PNG used as a CSS mask (`CHAIN_MASKS`), all drawn in `currentColor` at heading size, per-row badges dropped, invented `--brand-*` tokens deleted, `chainBadge` falls back to the chain name; JS cap to 100 KB | AC-050 green via `tests/ui/layout.py` (5 wordmarks, theme ink, no logo request); gallery shows mark + fallback; manifest 22 components / 25 tokens; budgets hold at 42.4/100 KB gz | Revert `CHAIN_LOGOS`/`CHAIN_MASKS` and the `chainBadge` body; D-030's token deletion and D-031's cap stay with the revert note |
| 18 (complete 2026-12-05) | Palace's mask cropped to its ink (D-034): 460x84 canvas → 459x62 at aspect 7.403, `.chain-badge.is-mask` width 82 → 111 px, so the serif caps draw at the same 15 px as the four vector wordmarks; `tests/ui/layout.py` now measures the drawn box (baseline height + Palace aspect), not just width | AC-050 green via `tests/ui/layout.py` (15px baseline for all five, Palace 111x15 at 7.4, both widths); manifest 23 components / 25 tokens; budgets hold at 48.3/100 KB gz | Restore the uncropped base64 in `CHAIN_MASKS` and `width: 82px`; D-034's test clause would then fail, which is the intended guard |
| 18 (complete 2026-12-05) | Popularity badges (D-032): `cinemelb/buzz.py` blends Flicks' Melbourne 10 with seven-day local demand into `trending`, and takes `new` from Flicks' new-week collection (chain dates only as a fallback when the page yields none); `release_date` persists through four adapters; bundle v4; `Trending #N` / `New` pills on day card, poster tile and film hero; `cinemelb buzz` and a redefined `cinemelb trending`; gallery + manifest entry | AC-051 green via `tests/ui/layout.py` (popularity-badges case); `tests/test_buzz.py` 17 tests; bundle v4 validates; budgets hold at 205.3/260 KB gz, 42.7/100, 8.7/12 | Revert `buzz.py`, the two bundle keys, the badge renderer and CSS, and the `release_date` column (the migration can stay — it is additive); `cinemelb trending` returns to `film_leaderboard` |
| 19 (complete 2026-12-05) | Venue name reads once (D-033): `venueNameHtml` splits a chain's brand from its branch for display, `suburbInName` hides the suburb when the name already says it; applied at index, day venue block, film venue blocks, Starting soon and the cinema-card title; `.vn-brand`/`.vn-branch` styling, no bundle, token or schema change | AC-052 green via `tests/ui/layout.py` (cinemas label measurements, 390/1280) and `tests/ui/film.py` (venue blocks, no branch/suburb repeat); AC-049 wording tightened; `states.py` independent names unchanged; budgets hold at 205.1/260 KB gz, 43.2/100, 8.9/12 | Revert `venueBranch`/`venueNameHtml`/`suburbInName` and the five call sites to `esc(c[0])` + unconditional suburb span; the `.vn-*` CSS and manifest state drop with them |
| 20 (complete 2026-12-26) | Upcoming-only search + opt-in history (D-038): default search excludes past-only films, `?history=1` includes them, film page renders static past screenings | AC-055,056 green via `tests/ui/search_history.py`; `search.py`/`alias.py` stay green | Revert `searchMatches`' third argument, `route.history`, the search toggle and the past-screening block; no data or bundle change |
| 21 (complete 2026-12-27) | Dogfood fixes (D-039–D-041): venue-scoped day route + cinema showtimes links, route-owned header search, IMAX CTA delegation, lazy film-schedule groups with sibling film link, bounded numeral search fallback, near-error place/Clear invariant, not-found title/h1 focus | AC-019,022,025,030,039,042,043,044,047,049,053,057,058 green via `layout.py`, `film.py`, `search.py`, `search_history.py`, `states.py`, `features.py`; all unit/static checks pass; budgets hold | Revert `renderRail`/`parseRoute` cinema query, `syncSearchInput`, `#main` click delegate, lazy film schedule/sibling card changes, numeral fallback, near status helper and not-found early returns; no data or bundle change |
| 22 (complete 2026-12-27) | Trending and stats routes (D-042): `#/trending` ranked/new/all-upcoming film cards, `#/stats` windowed session metrics and top lists, shared page nav below the header, hidden day chrome on both | AC-006,022,024,059,060 green via `layout.py`, `features.py`; manifest 27 components, tokens/contrast/static checks, export/budget/bundle gates and existing UI/unit suites pass | Revert D-042/AC-059/AC-060/phase 22, `app.js` parseRoute/render/syncNav/trending/stats helpers and exports, new CSS and `.rail[hidden]`, `index.html` page-nav/removed top-meta links, gallery sections/script, manifest entries and test additions; no data, bundle, schema, `buzz.py` or deployment change |
| 23 (complete 2026-12-27) | Genre filter + expanded trending + availability cue (D-032, D-037, D-043): `#/trending` ranks up to 15 with pills top five; bundle trending `limit=15`; collapsed day-card availability names earliest scarce venue/time; genre select in filter bar | AC-051, AC-054, AC-059, AC-061 green via `tests/ui/layout.py`, `features.py`, `test_buzz.py`, `test_export.py`; bundle validates v5 ranks 1..15; budgets hold; full unit suite (210 tests, 1 skipped) and all 7 UI suites pass | Revert export trending limit/validator, `renderTrending`/`filmBadges` rank cap, `filmCard` venue cue and `genre` filter state/select/handler/tests; docs and gallery revert with them; no data/schema or deployment change |
| 24 (complete 2026-12-27) | Metadata confidence and poster consistency (D-044): recent runtime tolerance; chosen-candidate runtime-mismatch review; stale review-row recheck; hidden-row export suppression; poster/rating IMDb-id consistency with venue exemption; cache repair and tests | AC-062 green via `tests.test_ratings`, `tests.test_posters`, `tests.test_export`, full unit suite (218 tests, 1 skipped), all 7 UI suites and metadata audit; bundle audit confirms corrected Minotaur/Hexed/Behemoth and no hidden scores or resolver posters | Revert `ratings.py`, `export.py`, `posters.py`, `cli.py`, the three metadata test modules and docs; restore `scratch/backups/metadata-fix-2026-12-27/` caches; no DB or bundle schema change |
| 25 (complete 2026-12-28) | Small features (D-045): cinema search results; IMAX flagship venue leads under IMAX filter; IMAX Premium seat remaining counts in availability badges | AC-054, AC-063, AC-064 green via `tests/ui/search.py`, `tests/ui/features.py`, `tests/test_features.py`; full checks pass | Revert `searchCinemaMatches`, `imaxLeadCinema`/`leadFirst`, `parse_imax_premium_remaining` and optional third availability row, `premiumSeatsText`, tests/docs/SPEC; no schema or deployment change |
| 26 (complete 2026-12-28) | Cinema suggestions and venue page (D-047): top-bar cinema options, `#/cinema/<venue>[/<iso>]` venue page, rail day switching, venue-page links from index/search | AC-065 green via `tests/ui/search.py` (cinema suggestion, venue page, rail day switch) and `tests/ui/layout.py`; full checks pass | Revert `renderCinema`/`openCinema` route, `.sug-cinema`, gallery section/script and manifest entry, CSS block and AC-063/065 wording; restore `cinemaRow` href to `#/day/<today ISO>?cinema=`; no bundle/data change |
| 27 (complete 2026-12-28) | Linked cinema names everywhere (D-048): `venueLinkHtml` on day cards, expanded venues, day-by-cinema headings, scoped banner, film page, stats, Starting soon and IMAX guide; `safeHref` cinema hashes | AC-066 green via `tests/ui/search.py` and `tests/ui/layout.py`; full checks pass | Revert `venueLinkHtml` call sites and `.venue-name-link` CSS; no bundle, data or route change |
| 28 (complete 2026-12-28) | Seating catalogue (D-050): `cinemelb/seating.py` derives 15 features from formats, badges and map types; bundle v6 `seating`; chips on cinema index, venue hero and day cinema cards; honest unknown fallback | AC-067 green via `tests/test_seating.py` (4 tests) and `tests/ui/features.py` (seating cases); full checks pass | Revert `seating.py`, export `seating`, chips helpers/CSS/tests/docs; no adapter or DB change |
| 29 (complete 2026-12-28) | In-site seat maps (D-049): compact Hoyts/IMAX layout+status in cache and bundle v6 `seat_maps`; session-table disclosure with labelled map, legend, accessible summary, token styling and internal mobile scroll; gzip cap raised to 500 KB | AC-068 green via `tests/test_features.py`, `tests/test_seating.py`, `tests/test_export.py` and `tests/ui/features.py`; maps render and toggle at 390/1280; budget holds | Restore 260 KB cap; revert `seat_maps` cache/export/UI/CSS/validation/tests/docs; keep availability counts untouched |
| 30 (complete 2026-12-28) | Film-page Sort select (Soonest / Soonest by car / Soonest by PT / Nearest, place-gated, `filmSort` persisted with legacy migration) and format-prefixed availability wording (`IMAX · Only accessible seats left`, distinct venue/time/format on collapsed cues) (D-051) | AC-043, AC-054 green via `tests/ui/film.py` and `tests/ui/features.py`; state/layout/search/alias suites pass | Revert `filmSortSelect`, `orderFilmVenues`, `sessionFormatText`, `.st-avail-fmt` CSS and updated tests/docs; bundle unchanged |
| 31 (complete 2026-12-28) | Film page hides global day rail (D-052); film Days/Cinemas/Times grouping is the single schedule navigation | AC-016, AC-030 green via `tests/ui/film.py` and `tests/ui/layout.py` at 320/390/1280 | Revert `route.name === 'film'` from rail hidden check and test/docs clauses |
| 32 (complete 2026-12-29) | Phone-first default screen (D-054) and raised budgets (D-055): collapsible Starting soon with remembered choice, compact 53px header, single-row page nav and near bar, slimmer rail/filters; Trending and Stats become icon links; JS/CSS/HTML caps 120/16/8 KB | AC-025, AC-028, AC-045 green via `tests/ui/layout.py` (collapsed default, toggle, reload persistence, desktop open; 320/390/1280 routes); dogfood rounds mobile+desktop | Revert D-054 markup/listeners/CSS/nav icons and D-055 caps; no bundle or data change |
| 33 (complete 2026-12-29) | Static SEO pages (D-056): pre-rendered `/`, `/cinemas/`, `/cinemas/<slug>/`, `/films/`, `/films/<key>/` with unique metadata, canonical URLs, OG/Twitter, JSON-LD, static main links and sessions; generated `sitemap.xml` + `robots.txt`; SPA path boot and root-absolute assets/data; SEO gate + tests | AC-069 green via `scripts/check_seo.py` (291 pages), `tests/test_seo.py` (6 tests), `tests/ui/layout.py` (path routes); full checks pass; HTML 4.9/8 KB gz | Revert `_seo_pages`/markers/path bits, generated sitemap and SEO checks/docs; keep hash SPA and bundle |
| 34 (complete 2026-12-29) | Offbeat guide, data freshness and GitHub usage (D-060): `#/offbeat` curated independent profiles + mini cards + old-soul picks; bundle v7 optional `usage` snapshot from committed `data/usage.json`; stats freshness bar and usage panel; footer credit and data timestamps; CSS budget per D-055 | AC-078–AC-080 green via `tests/ui/offbeat.py`, `tests/test_export.py`; full checks pass | Revert `renderOffbeat`/`freshnessBar`/`usagePanel` + footer credit + CSS, bundle v7 `usage` export/validator, `scripts/usage_snapshot.py` and `data/usage.json` |
| 35 (complete 2026-12-29) | Offbeat redesign (D-061): one red-curtain themed card per independent venue with a seven-day programme, `+N more` day links, blurbs/quotes/minis and `pine` removed, per-cinema `cine-*` tones added | AC-078 green via `tests/ui/offbeat.py`, `tests/ui/layout.py`; full checks pass | Revert Offbeat renderer/CSS/tests/docs and `cine-*`/`curtain-deep` tokens; restore `pine` |
| 36 (complete 2026-12-29) | Venue pages with nothing today (D-062): `cinemaFilmsHtml` shared card renderer, `Nothing showing today` plus all later-dated showings grouped by date, index-row prefix when the next session is later | AC-049/065 green via `tests/ui/search.py` (nothing-today venue and index card), `tests/ui/layout.py`; full checks pass | Revert `renderCinema`'s nothing-today branch, `cinemaFilmsHtml` extraction, index prefix and `.cinema-upcoming*` CSS; no bundle change |
| 37 (complete 2026-12-29) | Shared inline symbols + compact surfaces (D-063): `UI_ICONS`/`uiIcon` wired into page nav, chips (wheelchair), trending ranks/tabs, stats tabs/cards/sections, freshness and usage labels; icon-only GitHub links in footer and usage panel; tightened spacing, two-column trending (>=760px), two-column stats/usage grids from 320px | AC-080/AC-081 green via `tests/ui/offbeat.py`, `tests/ui/layout.py` (6 nav icons, 4 stat / 4 metric icons, 3 subnav icons, 0px overflow 320/390/1280); static, bundle, budget, security and 246 unit tests pass | Revert `UI_ICONS`/`uiIcon` and icon wiring, footer/usage label markup, spacing/grid CSS, gallery/manifest notes, and the icon tests; restore visible GitHub link text; no bundle change |
| 38 (complete 2026-12-30) | Symbol-only controls (D-064): Accessible screenings chip is icon-only (`chip-icon`, `aria-label`/`title`); stats and trending tabs become 44px symbol-only links with `aria-label`/`title`; tests read active tab names from `aria-label`; `states.py` no-score fixture uses a film with upcoming screenings | AC-059/060/081 green via `tests/ui/offbeat.py`, `tests/ui/features.py`, `tests/ui/layout.py`; all 8 UI suites, static, budget, security, bundle and 246 unit tests pass | Revert the chip/subnav markup, `chip-icon`/`.subnav a` CSS, test queries and fixture guard; no bundle or token change |
| 39 (complete 2026-12-30) | Symbols stay symbol-only everywhere (D-065): remove mobile nav label override, nav `::after` tooltip and `title` on symbol-only controls; phone nav shows six 44px symbols with `sr-only` names hidden; tests reject visible label text and hover titles | AC-059/060/073/081 green via `tests/ui/offbeat.py`; all 8 UI suites, static, budget, security, bundle and 246 unit tests pass | Revert mobile nav CSS, tooltip removal, title removal and test assertions; restore labels/tooltip rules; no bundle or token change |
| 40 (complete 2026-12-30) | Named nav sections keep labels (D-066): Today/Cinemas/Offbeat/IMAX render symbols + visible labels; Trending/Stats stay symbol-only 44px links without tooltips; static index and JS renderer match | AC-073/081 green via `tests/ui/offbeat.py` (four labelled sections, two symbol-only links, 44px targets, 0px page overflow), `tests/ui/layout.py`; all 8 UI suites, static, budget, security, bundle and 246 unit tests pass | Revert nav markup/CSS and test assertions; restore all-symbol nav; no bundle or token change |
| 41 (complete 2026-12-30) | Rename the `#/` top-level section label to **Films** (D-067): `pageNav` and static `index.html` show Films; internal `data-nav="today"`, route, calendar symbol and date badges unchanged | AC-073/081 green via `tests/ui/offbeat.py` (visible nav labels Films/Cinemas/Offbeat/IMAX), `tests/ui/layout.py`; all 8 UI suites, static, budget, security, bundle and 246 unit tests pass | Revert the two visible labels and test/doc assertions back to Today; no token, bundle, CSS or route change |
| 42 (complete 2026-12-30) | Mobile controls row (D-069): GPS symbol button, pin/address disclosure, compact chips ("In time"), Filters disclosure with 2-column selects; desktop unchanged | AC-025/077 green via `tests/ui/layout.py`; all UI suites, static, budget, security, bundle and unit tests pass | Revert `#controls` markup, disclosure JS/CSS, icons and test clicks; restore chip and inline address rows |
| 43 (complete 2026-12-30) | Film-centric Offbeat and Retro page (D-070): Offbeat shows a compact tone preview per independent venue then a poster grid of upcoming films; new `#/retro` page and Retro nav item; film rows carry catalog-backed year and `retro` flag (bundle v9) | AC-009/073/078/081/082 green via `tests/ui/offbeat.py`, `tests/ui/layout.py`, `tests/test_export.py`; full ladder passes | Revert Offbeat/Retro renderers, CSS, nav item, gallery/manifest entry, bundle `retro` flag/year fallback and tests; restore venue-card Offbeat |
| 44 (complete 2026-12-31) | Committed metadata seeds overlay restored CI caches (D-072): `ratings.seed.json` / `posters.seed.json` merged by `scripts/merge_metadata.py` in refresh, availability and deploy before enrich/export | AC-009/062 green via `tests/test_ci.py`, full unit suite, static checks, bundle/security/budget gates; live bundle `rated` and `posters` counts restored after deploy | Revert workflow merge steps and seed files; restored Actions cache resumes its old behavior |

Rules: no phase starts before its decision exists; phase 1 is the substrate; each phase
names its AC ids; budgets (`check_budget.py`) run in every phase, not at the end.

State 2026-12-31: phases 1–44 are all complete; no phase is open, and the next one is
appended together with its decision. Each row records the checks and budget figures **as
measured in that phase**, so the older numbers (260/100/12/6 KB caps, 22–27 components,
25 tokens) are history, not current values — §8, §9 and §13 carry those. Two numbering
quirks are kept as logged so earlier references still resolve: phase 18 was used twice
(D-034 Palace crop and D-032 popularity badges), and phase 19 (D-033) was appended after
phase 41; it is listed in numeric order here but keeps its number and date.

### `components.json` v1 example (excerpt; the live manifest is `components.json`)

```json
{
  "$schema": "./components.schema.json",
  "version": 1,
  "updated": "2026-11-26",
  "components": [
    {
      "id": "film-card",
      "name": "Film card",
      "status": "stable",
      "source": "cinemelb/web/app.js",
      "render": "window.CINEMELB.render.filmCard",
      "gallery": "cinemelb/web/gallery.html#film-card",
      "props": [
        {"name": "filmIdx", "type": "int", "required": true},
        {"name": "rows", "type": "int[]", "required": true, "description": "screening row indices"}
      ],
      "states": ["collapsed", "expanded", "soon", "overflow", "no-score", "long-title"],
      "tokens": ["--card", "--line", "--radius", "--text", "--text-2", "--text-3",
                 "--accent", "--accent-dim", "--score-imdb", "--score-rt", "--score-mc",
                 "--focus-ring"],
      "a11y": {"element": "details/summary", "heading": "h2", "labelledBy": "summary text",
               "focusVisible": true, "keyboard": "native disclosure"},
      "examples": ["gallery/film-card--collapsed", "gallery/film-card--expanded"],
      "since": "2026-11-26"
    },
    {
      "id": "poster-tile",
      "name": "Poster tile",
      "status": "stable",
      "source": "cinemelb/web/app.js",
      "render": "window.CINEMELB.render.posterTile",
      "gallery": "cinemelb/web/gallery.html#poster-tile",
      "props": [
        {"name": "film", "type": "filmRow", "required": true},
        {"name": "extra", "type": "string", "required": false, "default": ""}
      ],
      "states": ["cover", "fallback-initials", "broken-image"],
      "tokens": ["--bg-2", "--line", "--text-3", "--radius-sm"],
      "a11y": {"role": "img (decorative)", "alt": "", "fallbackAriaHidden": true},
      "examples": ["gallery/poster-tile--cover", "gallery/poster-tile--fallback"],
      "since": "2026-11-26"
    },
    {
      "id": "score-chip",
      "name": "Score chip",
      "status": "stable",
      "source": "cinemelb/web/app.js",
      "render": "window.CINEMELB.render.scoreChips",
      "gallery": "cinemelb/web/gallery.html#score-chip",
      "props": [{"name": "film", "type": "filmRow", "required": true}],
      "states": ["imdb-only", "metacritic-only", "all-sources", "none"],
      "tokens": ["--bg-2", "--line", "--text", "--score-imdb", "--score-rt", "--score-mc"],
      "a11y": {"element": "a", "labelPattern": "<source> <score> (opens <source>)",
               "rel": "noopener noreferrer", "target": "_blank"},
      "examples": ["gallery/score-chip--all", "gallery/score-chip--none"],
      "since": "2026-11-26"
    },
    {
      "id": "session-table",
      "name": "Session table",
      "status": "stable",
      "source": "cinemelb/web/app.js",
      "render": "window.CINEMELB.render.sessions",
      "gallery": "cinemelb/web/gallery.html#session-table",
      "props": [{"name": "rows", "type": "int[]", "required": true}],
      "states": ["linked", "glyph-cue", "no-url", "sold-out", "soon"],
      "tokens": ["--card", "--card-2", "--line", "--line-2", "--text", "--text-2",
                 "--text-3", "--accent", "--accent-2", "--accent-dim", "--warn",
                 "--focus-ring"],
      "a11y": {"element": "table", "caption": "Sessions at <venue> on <day>",
               "headers": "Time, Format & screen",
               "labelPattern": "Tickets for <time> at <venue>, <day>",
               "visibleCue": "underlined time + ticket glyph (no text label)",
               "soldOutLabel": "Sold out"},
      "examples": ["gallery/session-table--linked", "gallery/session-table--sold-out"],
      "since": "2026-11-26"
    },
    {
      "id": "day-rail",
      "name": "Day rail",
      "status": "stable",
      "source": "cinemelb/web/app.js",
      "render": "window.CINEMELB.render.rail",
      "gallery": "cinemelb/web/gallery.html#day-rail",
      "props": [{"name": "current", "type": "isoDate|null", "required": false, "default": null}],
      "states": ["idle", "hover", "focus-visible", "current"],
      "tokens": ["--panel", "--line", "--text-2", "--accent", "--accent-ink", "--radius-sm", "--tap"],
      "a11y": {"nav": "Choose a day", "current": "aria-current=date", "element": "a"},
      "examples": ["gallery/day-rail--today"],
      "since": "2026-11-26"
    },
    {
      "id": "search-suggest",
      "name": "Search suggestions",
      "status": "beta",
      "source": "cinemelb/web/app.js",
      "render": "window.CINEMELB.render.suggest",
      "gallery": "cinemelb/web/gallery.html#search-suggest",
      "props": [{"name": "query", "type": "string", "required": true}],
      "states": ["closed", "open", "no-match", "keyboard-selected"],
      "tokens": ["--card", "--card-2", "--line", "--text", "--text-3", "--accent-2",
                 "--shadow", "--radius"],
      "a11y": {"combobox": true, "listbox": "suggest", "activeDescendant": true,
               "keys": "ArrowDown ArrowUp Enter Escape"},
      "examples": ["gallery/search-suggest--open", "gallery/search-suggest--empty"],
      "since": "2026-11-26"
    }
  ]
}
```

The block above is an illustrative excerpt of six entries; `components.json` itself is the
manifest and now carries 31 components, all with real `render` paths, so none is left as
`status: planned`. `check_manifest.py` fails whenever the manifest lags the code.

## 12. Open questions

Open today: **5** (poster hotlinking), **6** (CSP) and **8** (LICENSE). Every other row was
closed by a later decision and is kept, with that decision named, so the question is not
asked again.

| # | Question | Owner | Blocks |
|---|---|---|---|
| 1 | Is the current `dist/data/bundle.json` the build every baseline uses, and must `check_bundle --against-db` run before any UI evidence? — **resolved:** yes, dist is rebuilt and the check is green (AC-029); counts are never frozen in this spec | maintainer | AC-029, all visual baselines |
| 2 | Should search match `aka`/programme prefixes ("BFF26", "Parky")? — **resolved:** bundle v3 `aliases` map (D-016), AC-039; "BFF26" finds the film and title matches still rank first | maintainer | Phase 7, AC-039 |
| 3 | Do the Playwright Python browser binaries install in this environment (`uv run playwright install chromium`)? - **resolved:** Chromium installs via the dev dependency and `tests/ui/layout.py` is green, so the T2 tier needs no npm | maintainer | AC-016..025 |
| 4 | Is `--text-3` allowed to stay below 4.5:1 for decorative 11px meta text, or does it become a AA token change? — **resolved:** text tokens now meet 4.5:1; border contrast deferred (D-010) | maintainer | AC-004, phase 2 |
| 5 | **Open.** Does hotlinking IMDb/venue poster images carry a licensing or reliability risk worth self-hosting the catalogue's covers? | maintainer | §4 licensing, `posterTile` |
| 6 | Should the app gain a CSP? **Open.** The last inline handler is gone (D-040 made `.film-open` a sibling anchor with no `onclick`), so the FOUC-guard theme script in `index.html` and the pre-rendered JSON-LD blocks (D-056) are what a policy would have to allow. External assets carry SRI (D-015); the map's inline JSON is escaped (D-012). Cloudflare Pages can serve the header through `_headers` (D-019) | maintainer | §4 CSP row, `docs/security-design.md` |
| 7 | Is the 15s geolocation watchdog + iOS copy still correct on iOS 18/26, or does `navigator.permissions.query` allow a cleaner path? — **resolved for auto-locate:** the permissions state decides whether to locate silently on load; the explicit Near me action keeps the 15s watchdog | maintainer | AC-047 |
| 8 | **Open.** Does the repo get a LICENSE (code) now that posters and scores carry third-party terms? | maintainer | §4 |
| 9 | Should the deploy be automated? — **resolved:** yes, in GitHub Actions, without moving to a git build. D-035 added the daily/weekend `refresh.yml` and hourly `availability.yml` (no-op skip), D-046 the push-to-`master` `deploy.yml`, and D-053 the fresher-cache pick; data stays artifact-based with only a status heartbeat committed. `scripts/release.py` remains the local gate (D-021) | maintainer | D-019 consequences, T5 |

## 13. Verification commands

| Tier | Command | Covers | Status |
|---|---|---|---|
| T0 | `node --check cinemelb/web/app.js` | app parses | green (verified exit 0) |
| T0 | `uv run python -c "import json;json.load(open('dist/data/bundle.json'))"` | bundle parses | green |
| T1 | `uv run python scripts/check_tokens.py` (`--coverage`, `--literals`, `--motion`) | token drift, orphan tokens, raw literals | green |
| T1 | `uv run python scripts/check_contrast.py` | WCAG ratios from tokens.json | green (text 4.5:1; borders warning D-010) |
| T1 | `uv run python scripts/check_manifest.py` | manifest <-> render fn <-> gallery <-> tokens | green (31 components / 47 tokens, 2026-12-30) |
| T1 | `uv run python scripts/check_bundle.py dist/data/bundle.json` (`--titles`, `--against-db`) | arity, indices, counts, prefixes, DB parity | green |
| T1 | `uv run python scripts/check_budget.py dist` | §8 gzip caps (bundle 500 / JS 120 / CSS 16 / HTML 8 KB) | green — bundle 214.0 and HTML 5.8 KB gz from the 2026-12-29 build; JS 72.0 and CSS 14.5 KB gz measured 2026-12-30 (§8) |
| T1 | `uv run python scripts/check_seo.py` | static pages, canonical, JSON-LD, sitemap, robots, internal links | green (291 pages, 58 cinemas, 230 films) |
| T1 | `uv run python scripts/security_gate.py` | secrets in worktree + every commit, ruff S-rules, JS sinks, invariants, lock, bundle | green (~1.2s, 2026-11-26) |
| T1 | `uv run python scripts/check_security.py` | output-context invariants, SRI, export guard, Host allowlist, 500 text (also run by the gate) | green (2026-11-26) |
| T2 | `uv run python tests/ui/layout.py` | aria snapshots, geometry, focus, target size, Starting soon window, granted-permission auto-locate and Clear opt-out at 320/390/1280 | green |
| T2 | `uv run python tests/ui/states.py` | card/tile states, card time pills, session table, poster fallback, filtered empty | green |
| T2 | `uv run python tests/ui/search.py` | combobox semantics, keys, See-all, zero/empty search | green |
| T2 | `uv run python tests/ui/film.py` | hero, icon actions, time-bucket scope, After carry, cinema sort, 320px table geometry | green |
| T2 | `uv run python tests/ui/alias.py` | bundle aliases, alias search, title ranking, "listed as" | green |
| T2 | `uv run python tests/ui/search_history.py` | upcoming-only default, history toggle, past-only film section, no ticket links | green (22 checks, 2026-12-26) |
| T2 | `uv run python tests/ui/features.py` | IMAX guide + filter, availability badges, genre filter, seating chips, seat-map disclosure, symbol-only tabs | green |
| T2 | `uv run python tests/ui/offbeat.py` | Offbeat room previews and film grid, Retro page, freshness bar, usage panel, nav labels vs symbol-only links | green |
| T2 | `uv run python scratch/verify_round3.py` | round-3 touch targets, close cleanup, near focus, search/skip routes, contrast, 320 meta | green (20 checks, 2026-12-29) |
| T2 | per-state gallery aria baselines (`tests/ui/aria.py`) | per-component aria snapshots | not built — route-level aria snapshots of `main` are taken by `tests/ui/layout.py` instead (D-011); the gap is recorded on AC-008 |
| T3 | `uv run python -m unittest discover -s tests` | data, titles, ratings, posters, adapters, security, gate adapters, static SEO | green (246 tests, 1 skipped, 2026-12-30) |
| T3 | `uv run python tests/ui/search.py` | search submit, combobox, empty states | green |
| T4 | visual diffs (`tests/ui/visual.py`) | focus ring, fallback tile | not built — appearance evidence is a single recorded capture in `scratch/visual/` with its verdict beside the AC (D-011 and the screenshot rule below) |
| T5 | `uv run python -m http.server 8801` then `/dist/` and `/cinemelb/web/gallery.html` | 320px/200% zoom, screen reader, both themes | manual, every phase |
| T5 | `uv run python scripts/release.py --dry-run` | clean tree + syntax/token/contrast/manifest/export/bundle/budget/security/unit/UI checks; no push/deploy | green (2026-11-26) |
| T5 | `uv run python scripts/release.py` | the gate + push + Pages deploy + live asset-hash poll | green (2026-11-26) |
| T5 | `uv run python -m cinemelb refresh && ...` then `uv run python scripts/release.py` | data refresh + full release | manual refresh; gate automated |

Dev preview note: `cinemelb/web/gallery.html` loads `./app.css`/`./app.js` directly and
fetches `/dist/data/bundle.json`, so it requires a prior `export` (which also proves the
bundle contract).

Screenshot rule (all five must hold): appearance question; T1/T2 already green; a stated
hypothesis and region; fixed capture (1280x800 + 360x800, DPR 1, one theme, reduced
motion); one artifact in `scratch/visual/<slug>-<hash>.png` with the verdict written next
to the AC. Never screenshot to discover structure.
