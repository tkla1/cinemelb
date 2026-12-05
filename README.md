# cinemelb

Every film session at every cinema in Melbourne — the multiplexes and the
independents — in one place.

**Website: <https://cinemelb.pages.dev>**

The site is a static page: it fetches one data file, then answers every question
in memory, with no server round trip. What is on today, by film, by cinema or by
time of day, with filters for chains and independents, accessible screenings,
starting time and drive time; a film page with every remaining session; and
search that understands both real titles and the odd names festivals print.
Films carry **Trending #1–5** and **New** pills: trending blends how widely a
film is booked across Melbourne over the next week with the Flicks Melbourne top
ten, and new marks this week's openings.

There is also a command line for the same questions:

```bash
uv run python -m cinemelb film "the odyssey" --date fri --near brunswick
uv run python -m cinemelb at 20:00 --date fri --near "melbourne cbd"
uv run python -m cinemelb now --near 3000 --hours 3
```

## Why this exists

Melbourne has 58 active cinema venues across a dozen different booking
platforms. There is no public API that covers them. Flicks aggregates some;
Google covers the chains; none of them will answer *"what arthouse film starts
between 7 and 9pm within 3 km of me"* against the full set. This tool scrapes
each platform into one normalised database and answers those questions.

## How it works

```
venue registry  ->  data/cinemas.json        (63 venues: names, addresses, coordinates, platform)
scrape          ->  data/cinemelb.sqlite3    (one row per screening, in Melbourne local time)
build           ->  dist/data/bundle.json    (a compact index the website reads once)
query           ->  your answer              (CLI or static site)
```

- **One adapter per booking platform, not per cinema.** Hoyts, Village, Palace,
  Reading, Moving Story, IMAX and the small independents each publish session
  times differently; a module per platform turns each into the same
  `Cinema` / `Film` / `Screening` shape. Adding a cinema on an existing platform
  is a registry entry, not code.
- **Local time is the source of truth.** Cinemas advertise Melbourne wall-clock
  times, so those are stored as given; a UTC instant is derived for ordering.
- **A refresh is authoritative per venue.** Whatever a venue says is live
  replaces its future screenings, so cancellations disappear — but a platform
  that fails keeps its previous rows instead of blanking them.
- **The website is pre-built, not a server.** `cinemelb export` bakes the
  database into a single JSON bundle (about 205 KB gzipped for ~16,400
  screenings) plus the page, stylesheet and script. No API keys reach the
  browser, and the only outbound request the page makes is an OpenStreetMap
  address lookup when you type a place.

## Coverage

**63 venues, 58 active, and all 58 return live session data.** The five inactive
rows are venues that are not cinemas, are dormant, or have no public programme;
each carries evidence. Seasonal outdoor screens legitimately return nothing out
of season. The last build held 16,397 sessions and 366 films, through
11 August 2027.

The full venue list is in **[docs/cinemas.md](docs/cinemas.md)**, grouped by
chain and by independent, with the booking platform behind each group.

The same list is browsable on the website:
<https://cinemelb.pages.dev/#/cinemas>.

## Quick start

```bash
uv sync                                     # requests, typer, rich, tzdata
uv run python -m cinemelb refresh           # scrape session times
uv run python -m cinemelb trending          # sanity check
uv run python -m cinemelb --help
```

`data/cinemas.json` is committed, so a fresh clone goes straight to `refresh`.
Rebuild it only when the venue list changes:

```bash
uv run python scripts/harvest_registry.py   # rebuild data/cinemas.json
uv run python scripts/enrich_registry.py    # attach platform IDs
```

Or skip the terminal and open **https://cinemelb.pages.dev**.

## Documentation

| Document | What it covers |
|---|---|
| [docs/reference.md](docs/reference.md) | every command, setup, ratings, posters, adding a venue, time zones, verification |
| [docs/cinemas.md](docs/cinemas.md) | the venue list, booking platforms, inactive rows, limitations |
| [docs/site.md](docs/site.md) | the static site: bundle shape, filters, travel times, build and deploy |
| [SPEC.md](SPEC.md) | the authoritative UI spec: contracts, states, acceptance criteria, decisions |
| [STATE.md](STATE.md) | current build state and handoff notes |
| [docs/api-reference/](docs/api-reference/index.md) | terms and matching rules for each external source |

## Limits, stated plainly

- Showtimes reflect the last `refresh`; the site is rebuilt on a manual release.
- These are scrapers against undocumented endpoints, so a venue redesign can
  break an adapter. `uv run python -m cinemelb doctor` and
  `uv run python scripts/verify.py` make that failure loud.
- Coverage is greater Melbourne. Regional Victorian cinemas are out of scope.
- Rotten Tomatoes and Metacritic collection is opt-in because their terms
  forbid automated collection; missing scores are omitted, never guessed.

## Notes

- **No secrets, no accounts, no headless browser.** Only public pages and public
  JSON endpoints.
- **Politeness.** Requests are cached and throttled per host; a chain that
  serves all its venues in one response is fetched once.
- **Tests.** `uv run python -m unittest discover -s tests` for the data layer;
  `uv run python scripts/release.py --dry-run` for the full gate.
