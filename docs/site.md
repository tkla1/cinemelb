# The static site

`python -m cinemelb export` writes a self-contained static site — pre-rendered
HTML pages, two content-hashed assets, `data/bundle.json`, `sitemap.xml` and
`robots.txt` — that answers the same questions as the CLI with no server at all.
It is live at **https://melb.mov** (custom domain, canonical host) and
**https://cinemelb.pages.dev** (the Pages project address).

`dist/` is generated, not committed: the bundle is a build artifact of whatever
is in `data/cinemelb.sqlite3` at the time. `cinemelb/web/` is the source shell
(`index.html`, `app.css`, `app.js`, `_headers`, `tokens.json`, `gallery.html`);
`components.json` is the component manifest at the repo root. UI work is
governed by `SPEC.md`, which is authoritative for contracts, states and
acceptance criteria; this page explains what the shipped site does.

## Build and deploy

```bash
python -m cinemelb refresh
python -m cinemelb ratings --scrape-rt-mc   # RT is opt-in; see docs/reference.md
python -m cinemelb posters
uv run python scripts/build_tokens.py --check
python -m cinemelb export --out dist
uv run python scripts/check_bundle.py --titles --against-db
npx wrangler pages deploy dist --project-name cinemelb --branch main
```

`refresh` also warms `data/buzz.json` (the Flicks Melbourne chart and this
week's openings) when the network allows; without it the build still ranks
films on local demand and falls back to chain release dates for `New`.

To publish a code change from GitHub Actions without refreshing data, push it
to `master`: **Deploy site** (`.github/workflows/deploy.yml`) runs automatically.
It restores the latest scheduled scrape state and availability cache read-only
(failing clearly if no state cache exists), re-exports the site, runs the T1
checks, uploads `dist`, deploys with pinned Wrangler and verifies the live asset
hashes. It never runs `cinemelb refresh` or `cinemelb availability`; those stay
in the scheduled periodic workflows.

The local deterministic gate remains available as a verification/fallback path:

```bash
uv run python scripts/release.py --dry-run   # every check, no push/deploy
uv run python scripts/release.py             # check -> push -> deploy -> live hash check
```

It refuses a dirty tree, runs the syntax/token/contrast/manifest/bundle/budget/
security/unit/UI checks, rebuilds `dist`, pushes the current branch, deploys with
a pinned wrangler to the Pages project, and polls `https://cinemelb.pages.dev`
until the live hashed asset names match the build. `--dry-run` stops after the
checks. The data refresh above remains a manual pre-step because it needs network
and the ratings/posters rights.

`_headers` gives the hashed assets a one-year immutable cache and the bundle
five minutes with revalidation. A `404.html` is deliberately absent: Cloudflare
Pages answers unknown paths with `index.html`, and the app checks the data
file's `Content-Type` before parsing it so a misconfigured deploy fails loudly
instead of "parsing" an HTML error page as JSON.

## Search and static pages

The public content is pre-rendered into crawlable paths at export time, while the
same shell boots the interactive SPA over it:

| Path | Content |
|---|---|
| `/` | Home: today's films, all cinemas, links to both indexes |
| `/cinemas/` | Every venue, sorted by name |
| `/cinemas/<slug>/` | One venue: address, website, upcoming film links and sessions for the next 14 days |
| `/films/` | Every film in the bundle |
| `/films/<key>/` | One film: facts, ratings, poster, and its upcoming sessions (capped at 400) by day |

Every page has a unique `<title>` and meta description, `<link rel="canonical">`
on `https://melb.mov`, Open Graph/Twitter tags, one `h1`, and valid schema.org
JSON-LD (`WebSite`, `CollectionPage`, `MovieTheater`, `Movie`, and
`BreadcrumbList` as appropriate). The static `main` contains real internal links to
other canonical paths; it is replaced by the SPA once the bundle loads. Asset and
bundle URLs are root-absolute, and `pathRoute()` in `app.js` maps a clean path to
its hash equivalent (`/cinemas/<slug>/` → `#/cinema/<name>`,
`/films/<key>/` → `#/film/<key>`); unknown paths fall back to the day view.

`robots.txt` allows crawling and points to `sitemap.xml`. The sitemap lists exactly
the generated HTML pages, never `#/...` hash routes, `/data/bundle.json`, or assets.
Thin combinatorial pages (per-session, per-day, per-filter, search results) are
intentionally not generated. Venue slugs are derived from the venue name with `-2`,
`-3` suffixing for collisions; film keys are URL-quoted in their paths.

All bundle-derived text goes through `html.escape` in HTML text/attribute context and
`json_for_script` inside JSON-LD; external/booking/poster URLs pass through `safe_href`
(via `_safe_url`), so `javascript:` and other unsafe schemes are dropped. The
adversarial coverage lives in `tests/test_seo.py`; an exported `dist/` is audited by
`uv run python scripts/check_seo.py` (page count, canonicals, titles, JSON-LD,
sitemap/robots, static links, no hash links in static mains).

## Bundle shape

The bundle is index-table shaped. A screening is ten integers pointing into
shared tables (date, film, minute, cinema, format, attribute set, sold-out,
ticket URL, screen, availability slot), and the whole ~16.7k-screening dataset
is about 1.67 MB raw, or roughly 195 KB gzipped over the wire (500 KB cap,
D-049). Attribute spellings are canonicalised
(`Closed Captioning Available` → `CC`), synopses are capped at 200 characters,
and rows are sorted by date then minute so a day is a contiguous slice.

The contract is versioned rather than back-compatible: a field change bumps
`version`. `build_bundle` validates arity, indices, counts, aliases, badges,
seat-map layouts/refs, seating indices and ranges before writing; a failure
aborts the export rather than shipping a half-valid deploy. Current version is
v7: v4 added `trending` (film key → rank 1..15) and `new` (film keys opening
this week), both precomputed by `cinemelb/buzz.py` so the browser carries no
ranking code; v5 appended each screening's availability slot and
`availability.rows` (D-037); v6 adds compact `seat_maps` (`layouts` plus
`session key → [layout index, status]`) from Hoyts/IMAX published maps (D-049)
and a derived `seating` feature table (`features`, one feature-index row per
cinema) from formats, badges and map seat types (D-050); v7 adds an optional
`usage` snapshot (repository views/clones, stars and commit activity) read from
the committed `data/usage.json` (D-060). `SPEC.md` §5 is the authoritative
field contract.

The UI reads that one file once and then works in memory: a day by day rail,
accessible-screening, cinema-type and chain filters, per-film pages with every
remaining session, and title search with suggestions. Routing is hash-based, so
a deep link never asks the host for a path.

## Day view

**Grouping.** A day holds ~1,900 sessions, so the listing can be pivoted three
ways without ever rendering 1,900 rows:

| Group by | Shape |
|---|---|
| **By film** (default) | one card per film, with a relevant venue, distance and next times |
| **By cinema** | one expandable card per venue, listing its films and sessions |
| **By time** | the same film cards, split into morning / afternoon / evening / late night |

**Today, at a glance.** Before the grouping, the current day opens with
**Starting soon**: up to five films with a catchable session in the next two
hours, ordered by start time (or by leave-by time once a place is set). Each row
shows the time, venue, suburb (only when the venue's own name does not already
say it) and distance, with the time as the ticket link and the title as the
film-page link. The list below is denser than the old card: a
36x54 cover, a relevant venue (`Cinema Nova +2`, nearest when a place is set),
scores, distance/drive and up to three start times — all of them when the film
has three or fewer. Times are not hidden on a phone, and a session in the next
hour is highlighted.

**Trending and New.** A film in the build's top five carries a **Trending #N**
pill beside its title; the export also ranks up to 15 films for the Trending
page (`#/trending` lists all ranked cards, but only ranks 1..5 show pills on day
cards, poster tiles and film pages). A film that opened this week carries **New**.
Both are precomputed at export (bundle v4/v5) from `cinemelb/buzz.py`: the rank is 75%
Melbourne demand — venue breadth and session density over the next seven days,
at three or more venues — and 25% the Flicks Melbourne top ten; *New* is Flicks'
hand-curated weekly new collection. Chain release dates fill in only when that
page yields no collection: a chain's booking date is when a season opens, so it
would otherwise tag Christmas revivals as new. The
pills appear on day cards, poster tiles and the film page, and a film with
neither shows no gap. With no cached Flicks data the rank falls back to local
demand alone.

A film page offers the same pivot: **by day** (day → venue), **by cinema**
(venue → day), or **by time** (time of day → day → venue). The choice is a view
preference, so it is remembered in `localStorage` and survives a reload. The
global 14-day rail is hidden on a film page, so the page's own day rows are the
only day strip; the filter bar still narrows the film's sessions. Opening
a film from a day's time section carries that section into the page
(`#/film/<key>?time=late-night`): only those times are listed, the heading names
the section, and **Show all times** clears the range. Venues default to
next-session order. Once a place is set, a **Sort** menu adds **Soonest by car**,
**Soonest by PT** and **Nearest**, reorders venues by leave-by time or distance,
and is remembered as `filmSort` with the other view preferences. Without a place
the menu offers only **Soonest**.

The time-of-day sections collapse: click a heading to fold that part of the day
away, which makes "what is on after work" readable without scrolling past the
morning. A film card opened from a section keeps that section's range when its
arrow opens the film page. And a session after midnight belongs to the
**previous** listing day — the 00:31 on the 27th is the 26th's Late night, still
shown as `12:31am` — so a Friday evening out does not lose its midnight session
to Saturday's page.

**Sorting.** Beside the grouping control is a **Sort** menu: *Soonest* (the
schedule), *Top rated*, *Title A–Z*, and *Nearest* once a location is set. Top
rated averages whichever scores a film has, normalised to 0–1, so a film with
only a Metascore still ranks sensibly; unrated films sort last. The choice is
remembered too.

**Poster grid and search.** A layout button beside Sort flips the day between
the list and a responsive poster grid: three columns on a phone, up to eight on
desktop. Each tile carries the cover, its scores and the next session, and opens
the film page; grid/list is remembered with the grouping. Enter in the header
search opens a full results page (`#/search/<query>`) instead of jumping to the
first title: every match becomes a poster tile, ranked by match, with
**Best match / Top rated / Title A–Z** sorting. The dropdown remains a six-item
shortcut and ends with a **See all N results** row into the same grid. Search
also matches the published listing title: `BFF26` finds *500 Miles*, and the
suggestion says "listed as BFF26 500 Miles"; a real title match still ranks
first. Those strings ship in the bundle's `aliases` map (bundle v3). Typing a
venue name also lists matching cinemas beneath the film matches, with the
result count splitting films and cinemas (for example `0 films · 1 cinema`); the
dropdown suggestions stay film-only. An empty results page says
"Search films or cinemas".

**Filters.** Beyond accessible screenings, the bar separates the big chains
from the independents: **Cinema chains** covers Hoyts, Village, Reading, Palace
and IMAX, and **Independent cinemas** covers every other venue (including the
suburban Metro and United brands). The chain dropdown narrows to the brands in
the chosen half, so the two controls cannot contradict each other. The split is
a derived `independent` tag baked into the bundle by the exporter, not a list
duplicated in the browser. Two session-level filters cut the list down further:

- **After** a time of day — `After 7pm` keeps only sessions that start at or
  after 19:00, on whichever day you are looking at.
- **Within** a drive time — `Within 30 min drive` keeps only sessions at venues
  reachable in that many minutes by car, and only appears once a location is
  set. It stays a car ceiling even when the PT estimate is shown, because a
  second ceiling would double the control for one decision.
- **Genre** — a native select sourced from the genres already in the bundle's
  film rows (case-insensitive exact match); it composes with the other filters
  and Clear resets it to All genres.

"Leaves time to get there" becomes travel-aware when a place is set: it hides
sessions starting sooner than the drive to the venue plus 20 minutes, not a flat
20 minutes. Filters are in memory only; grouping and sort are persisted.

**Ticket availability and seat maps.** Popular films and IMAX sessions carry live
seat cues in the bundle. Every badge is prefixed with that session's format (or
`Standard` when no format is listed; IMAX sessions always read `IMAX`), for example
`IMAX · Only 3 seats left`, `LUX · Only 1 seat left` or
`IMAX · Only accessible seats left`. The wording is specific: `Only N seats left`
(or `Limited seats left` when the exact count is unknown), `Only front-row seats
left`, `Only accessible seats left`, and `Sold out`; IMAX sessions also call out how
many Premium seats remain (`1 premium seat left`), alongside the ordinary badge and
never on a sold out show. A collapsed day card names the earliest scarce session's
format, exact venue and time (earliest front-only/accessible-only, otherwise earliest
limited), so its badge matches that venue's expanded session row instead of showing
the globally fewest seats or crossing formats at a different screening.

Hoyts and IMAX sessions with a cached published seat map get a **Seat map** button
in their session-table notes cell on film, cinema and day views. Opening it expands
a labelled grid inside that table row: seat shapes distinguish standard, recliner,
premium, daybed, DBOX, wheelchair, companion and other seats, while fill/stroke
shows available, unavailable, partly available (groups) and gaps; a legend and a
counts summary sit above it. The grid itself is a single `role="img"` with a text
summary for screen readers; individual seats carry hover titles rather than
hundreds of tab stops. On a phone it scrolls horizontally inside its own region
without widening the page. Closed by default and filled on first open from the
already-loaded bundle (no extra request); a session with no published or still-fresh
cached map has no button.

**Seating features.** Each venue carries a small derived list of seating features
from published evidence only — session formats (`Gold Class`, `LUX`, `Premium`,
`Titan Luxe`, `Vpremium`, `4DX`, `DBOX`), canonical attribute badges (recliner,
daybed, lounge, deluxe, boutique recliner, mobility/wheelchair, companion, …) and
published seat-map seat types. The chips group as premium (Gold Class, LUX, Premium
seating, Titan Luxe, Vpremium), seating (Recliner seats, Daybed seating, Lounge
seating, Deluxe seating, Boutique recliners, Standard seats), special (DBOX motion
seats, 4DX motion seats) and access (Wheelchair & mobility, Companion seats). They
appear on `#/cinemas` rows, the venue page hero, and the day view's venue cards
(where `Live seat map` is appended for venues with a mapped session). Formats that
describe screens or events (`Vmax`, `GMAX`, `IMAX`, `4K`, `35mm`, `Drive-in`,
`Gold Sneak`) do not create a seating chip; venues with no match say
`No seating details published`.

## Location and travel time

**"Near me"** takes either a typed suburb or address, or the browser's own
location (`navigator.geolocation`, which needs HTTPS and your permission), then
shows `1.6 km` with both estimates — `~4 min drive` and `~7 min PT` — on each
film and next to every venue. Sort offers **Soonest by car** and **Soonest by
PT** once a place is set, ordering films by the minute you would have to leave
by under that mode; the two can disagree, because a tram is slower per kilometre
but a better-connected venue can win. If location permission was already
granted, the page reads a position on load without prompting, so distances
appear immediately; a first-time visitor can tap **Near me** and gets the normal
permission prompt. **Clear** opts out of the silent reacquire until you ask for a
place again.

Suburbs and landmarks resolve from a gazetteer shipped in the bundle; anything
else is looked up through OpenStreetMap's Nominatim, which is the only request
the page makes to a third party. Distances are great-circle; drive time divides
by 22 km/h and PT by 18 km/h plus a 5-minute wait/egress allowance, matching
`cinemelb.geo.SPEED_KMH` so the page and the CLI agree. Either estimate is also
a link: tapping `~4 min drive` opens Google Maps directions to that venue by
car, `~7 min PT` opens the same trip by transit, both in a new tab. The URL
carries the venue's coordinates and no starting point, so Maps uses the
reader's own location and the typed place never lands in a shared link. Typed
places are remembered in `localStorage`; coordinates from the browser's location
are kept in memory only and never written to disk.

## Film pages and venues

A film card expands to times and venues in place, and carries a small arrow to
its own page. A venue line reads the chain's brand first and its branch beside it
in a lighter weight and quieter ink (**Hoyts** Frankston), and shows the suburb
only when the name does not already contain it; independents keep their whole
name as one phrase. The line ends with the distance and both travel estimates
(a car and a tram icon, then `~N min drive` / `~M min PT`, each one a Maps
directions link for that mode), with
circular icon buttons for Directions, Tickets, Website and phone; the full
street address is kept for the day-by-cinema card, where each venue appears
once. Sessions are a two-column timetable — **Time | Format & screen** — and the
time is the ticket link: its text is underlined and a ticket glyph sits beside
it, so the action is visible before hovering. A session with no URL shows "At
venue" instead of a dead button.

## The cinemas index

`#/cinemas`, linked as **Cinemas** in the header, is the venue directory: every
venue in the build grouped by chain (Village, Hoyts, Palace, Reading, IMAX,
ACMI, Metro, United) with the fourteen independents last, one card per venue
carrying the venue and its suburb once (the suburb is omitted when the name
already says it), street address, up to four tags, the icon actions and the next
session it sells. The day filters and the near bar hide there because they
describe sessions, not venues. A venue's name (on the index, in search results
and in the top-bar suggestions) opens its own page at `#/cinema/<venue>`: the
venue's details, contact actions and tags, then every film it screens on the
selected day with full session tables. When today has no sessions at all, the page
says `Nothing showing today` and lists every upcoming showing grouped by date, while
the cinema index row prefixes its next-session line with `Nothing showing today · `.
The day rail stays on that page and
switches days inside the venue (`#/cinema/<venue>/<iso>`). Cinema names are
links to that page wherever they appear: day film cards, expanded venue rows,
day-by-cinema headings, the venue-scoped day banner, film pages, stats top
venues, Starting soon rows and IMAX guide headings.

Each group heading shows the chain's own wordmark, drawn in `currentColor` so
one asset serves both themes. Village, Hoyts, Reading and ACMI publish vector
marks, inlined as path data in `app.js`; Palace's white-on-alpha PNG is used as
a CSS mask, which tints it the same way — cropped to its ink first, since the
published canvas is mostly padding and the uncropped mask drew the serif caps at
half height. IMAX Melbourne and United sit behind
Cloudflare bot protection with no vector mark, and Metro's logo is full-colour
raster, so those three show their name as text instead of an invented badge.
No logo file is requested, bundled or hotlinked.

## Ratings and covers

**Ratings.** IMDb, Rotten Tomatoes and Metacritic chips come from
`data/ratings.json`, baked in at export time by `python -m cinemelb ratings`;
the browser never calls a ratings API and holds no key. Only high-confidence
rows without `needs_review` are exported: review and low-confidence rows
contribute no score, source link or IMDb id, so a wrong guess stays hidden even
if an older cache held one. The matcher uses a ±10-minute runtime window for
2025+ releases (±5 for older titles), prefers a compatible recent release over
an older vote leader, and marks a vote-leading candidate with a mismatched known
runtime for review. When the listing keeps a programme prefix such as
`La Scala:`, a candidate whose raw IMDb title matches the raw listing title
wins before vote sorting, so a short older namesake cannot take its place. A
fresh cached row that predates OMDb enrichment (`source` lacks `omdb`, no
Metacritic score, no review flag) is retried when an OMDb key is available. Scores are printed on the collapsed film card
(`IMDb 7.5 · RT 83% · MC 55`) as well as in its expanded body and on the film
page, so the Top rated sort has something visible to order by. A missing score
is not rendered — never a dash or a zero — and each chip links to its source.
See `docs/api-reference/` for the matching rules and the terms behind each
source.

**Covers.** Posters are resolved at build time by `python -m cinemelb posters`
and cached in `data/posters.json`. Venue feeds were the original source, but
Palace answers every `/poster/<name>` request with the same Palace Cinemas logo,
so a third of the catalogue was wearing the house advert as a cover. When the
accepted rating names an IMDb id, the resolver asks IMDb's suggestion endpoint
for that exact id and accepts only it; if that id has no result, no title
lookalike stands in. Without a rating id, it accepts only an exact normalised
title match or a near-exact match with a year within one. A cached cover whose
id disagrees with the accepted rating is stale and re-resolved; a hidden rating
never exposes a resolver cover. A film with no confident match keeps its venue
poster when that poster is real (venue posters are exempt from the rating-id
check), and otherwise gets a typographic tile in the UI. The image is requested
at 300×444, so a cover costs ~16 KB and the full-size original is never
downloaded.

## Offbeat, freshness and repository activity

**Offbeat (`#/offbeat`)** is a film-centric guide to independent cinema, derived
from the bundle's `independent` tag (D-070). A compact rooms panel previews every
independent venue exactly once with its initials mark, short name, `cine-*` tone
and a count of upcoming films/sessions in the next seven days (or `Nothing in the
next 7 days`), linking to the venue page. Below it, a poster-tile grid lists every
film with an independent screening in the next seven days, ordered by next
session, each with year badge, next session time and venue (`N cinemas` when
several). It hides the day rail.

**Retro (`#/retro`)** is the dedicated home for the old-soul picks. A poster-tile
grid lists every film with the bundle's `retro` flag and upcoming screenings,
ordered by next session, with year badge, next session time and venue; the flag
is the catalog override when set, otherwise true for a 1901–2005 year or a
`Retrospective`/`Classic` genre. Catalog years come from IMDb when matched and
take precedence over venue listing years; film rows fall back to the catalog
year, and the bundle is version 9. Retro has its own labelled nav item between Offbeat
and IMAX and hides the day rail.

**Data freshness** appears in two places. The footer meta names `sessions
updated <time>` and either `availability updated <time>` or `no availability
snapshot in this build`. `#/stats` starts with a `freshness-bar` listing the
session bundle's `generated` time and `availability.generated_at` in
Australia/Melbourne time. A missing availability snapshot is stated explicitly,
never rendered as an invented timestamp.

**GitHub activity** on `#/stats` reads the optional `usage` object in the bundle,
which `export` copies from the committed `data/usage.json` snapshot. The panel
shows 14-day repository views (unique viewers), clones (unique cloners), stars
and commits in the last 30 days (active days), with the snapshot fetch time and
a link to the repository. The snapshot is refreshed manually or from a
privileged GitHub token with `uv run python scripts/usage_snapshot.py` (GitHub's
traffic API needs push access, so the deploy workflow's read-only token cannot
fetch it). No analytics, cookie or runtime GitHub request is added; without the
snapshot the stats page simply omits the panel. The footer credit `Made by Tom ·`
ends in an icon-only GitHub link with the accessible name `tkla1/cinemelb on GitHub`;
the usage panel uses the same mark and name. Both open the repository in a new tab.

## Design system

`SPEC.md` is the authoritative UI spec: constraints, data contracts, required
states, acceptance criteria, decision log and phase plan. Visual values live in
`cinemelb/web/tokens.json`; `scripts/build_tokens.py` writes the generated
block at the top of `app.css` (run with `--check` to fail on drift).
`components.json` is the component manifest; `cinemelb/web/gallery.html`
renders those components by calling the app's own render functions through
`window.CINEMELB.render` (serve the repo root and open
`/cinemelb/web/gallery.html`). The verification ladder is
`scripts/check_tokens.py --coverage --literals --motion`,
`check_contrast.py`, `check_manifest.py`,
`check_bundle.py --titles --against-db`, `check_budget.py dist`,
`security_gate.py` (gitleaks + ruff + project invariants), then the unit suite.
Structural questions use DOM/aria checks; screenshots are only for appearance
questions. Shared UI symbols are inline SVGs from `UI_ICONS`/`uiIcon` in `app.js`
(`ui-icon`, `aria-hidden`, `currentColor`, no icon font or network request): page
navigation (Films, Cinemas, Offbeat, Retro and IMAX pair their symbol with a
visible label; Trending and Stats stay symbol-only), filter chips (the icon-only wheelchair
button for Accessible screenings), trending ranks and symbol-only tabs, stats
symbol-only tabs plus cards/sections, freshness and usage labels, and icon-only
GitHub links. Symbol-only controls stay visual symbols at every width and never
reveal text on hover or focus; their names live in `aria-label`/`sr-only`. Primary
surfaces stay dense: 10px main top padding, two-column stats/usage
grids from 320px, and two-column trending cards at >=760px.
