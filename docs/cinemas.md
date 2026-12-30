# Cinemas in the registry

**67 venues in greater Melbourne, 62 active, and all 62 return live session
data.** The five inactive rows are not public cinemas, are live-music venues, or
are dormant; they are kept with evidence so they are not re-added by mistake.

For the current count, run `uv run python -m cinemelb cinemas --detail` or
`uv run python -m cinemelb stats`. The registry itself is `data/cinemas.json`.

## Hoyts (12)

- Hoyts Broadmeadows — Broadmeadows
- Hoyts Chadstone — Chadstone (`imax`, `large-format`)
- Hoyts Docklands — Docklands
- Hoyts Eastland Ringwood — Ringwood
- Hoyts Forest Hill — Forest Hill
- Hoyts Frankston — Frankston
- Hoyts Greensborough — Greensborough
- Hoyts Highpoint (and IMAX) — Maribyrnong (`imax`, `large-format`)
- Hoyts Melbourne Central — Melbourne
- Hoyts Northland — Preston
- Hoyts Victoria Gardens — Richmond
- Hoyts Water Gardens — Taylors Lakes

## Village (14)

- Village Airport West — Airport West
- Village Century City — Glen Waverley
- Village Coburg Drive-In — Coburg (`drive-in`, `outdoor`)
- Village Crown — Southbank (`gold-class`)
- Village Doncaster — Doncaster
- Village Fountain Gate — Narre Warren (`imax`, `large-format`)
- Village Karingal — Frankston
- Village Knox — Wantirna South
- Village M-City Clayton — Clayton
- Village Plenty Valley — Mill Park
- Village Rivoli — East Hawthorn
- Village Southland — Cheltenham
- Village Sunshine — Sunshine
- Village Werribee — Werribee

## Reading (7)

- Reading Burwood Brickworks — Burwood East
- Reading Chirnside Park — Chirnside Park
- Reading Dandenong — Dandenong
- Reading Epping — Epping
- Reading Melton — Melton
- Reading Millers Junction — Altona North
- Reading Sunbury — Sunbury

## Palace (7)

- Palace Balwyn — Balwyn
- Palace Brighton Bay — Brighton
- Palace Church Street — Brighton (`arthouse`)
- Palace Cinema Como — South Yarra (`arthouse`, `platinum`)
- Palace Kino Cinemas — Melbourne
- Palace Penny Lane — Moonee Ponds
- Palace Westgarth — Northcote

## IMAX (1)

- IMAX Melbourne — Carlton (`imax`, `large-format`)

## ACMI (1)

- ACMI (Australia Centre for the Moving Image) — Melbourne
  (`arthouse`, `festival`, `free-sessions`)

## Independent and art-house (20)

- Astor Theatre St Kilda — St Kilda
  (`35mm`, `70mm`, `arthouse`, `heritage`, `repertory`, `single-screen`)
- Brunswick Picture House — Brunswick (`arthouse`, `independent`, `single-screen`)
- Cameo Cinemas — Belgrave (`arthouse`, `independent`, `outdoor`)
- Chinatown Cinema Melbourne — Melbourne (`arthouse`, `chinese-language`)
- Cinema Nova Melbourne — Carlton (`arthouse`, `independent`)
- Classic Elsternwick — Elsternwick (`arthouse`, `independent`, `repertory`)
- Dromana Drive-In — Dromana (`drive-in`, `independent`, `outdoor`)
- Eclipse Cinema — Collingwood (`arthouse`, `independent`, `single-screen`)
- FoMo Cinemas East Brunswick — Brunswick East (`boutique`, `independent`, `single-screen`)
- Lido Cinemas Hawthorn — Hawthorn (`arthouse`, `independent`, `rooftop`)
- Metro Boronia — Boronia (`independent`)
- Moonlight Cinema Melbourne — South Yarra (`outdoor`, `seasonal`)
- Peninsula Cinemas Rosebud — Rosebud (`independent`)
- Pentridge Cinema — Coburg (`arthouse`, `boutique`)
- Sun Theatre Yarraville — Yarraville (`arthouse`, `heritage`, `independent`)
- Thornbury Picture House — Thornbury (`arthouse`, `independent`, `single-screen`)
- United Craigieburn — Craigieburn (`independent`)
- Waverley Cinemas — Mount Waverley (`independent`)
- Yarra Ranges Cinema Healesville — Healesville (`arthouse`, `independent`)
- Yarra Ranges Cinema Warburton — Warburton (`arthouse`, `independent`)

The Astor and Pentridge book through Palace's platform; United runs on the same
Vista/Lumos back end as some chains but is an independent brand. On the site,
"independent" means not one of the five big brands (Hoyts, Village, Reading,
Palace, IMAX), so ACMI, the Astor and Pentridge sit on the independent side of
the filter even though their booking platforms are chain-run.

## Inactive registry rows (5)

Not scraped, and excluded from query results:

| Venue | Why |
|---|---|
| `rooftop-cinema` | Dormant: stale WordPress site with no film programme, booking links or what's-on page. Re-check in summer. |
| `forum-theatre` | Not a cinema: the venue is Forum Melbourne, a live-music venue. |
| `capitol-theatre` | Not a cinema: the URL is the Sydney Capitol; the Melbourne Capitol is a retail arcade. |
| `thornbury-theatre` | Not a cinema: live-music venue, no film programme. |
| `la-trobe-university-cinema` | Not a public cinema: the site advertises no public film programme. |

Each row carries the evidence in its `notes` field.

## Coverage and sources

The tool covers greater Melbourne only. Regional Victorian cinemas (Ballarat,
Bendigo, Geelong, Gippsland) are out of scope. Event Cinemas has no Victorian
venues beyond the outdoor Moonlight site, so its absence as a chain is correct.

The four outer venues added on 2026-12-30 (Dromana, Rosebud, Healesville and
Warburton) sit outside Flicks' four main Melbourne region pages. They were
found by checking Flicks' Mornington Peninsula and South Eastern Victoria
listings and are inside the expanded Greater Melbourne bounds. The clear
boundary is Greater Melbourne's official extent: Wonthaggi, Kyneton, Geelong
and Wodonga are not added merely because Flicks groups them with country
Victoria.

Verified against the venues' own pages by an independent auditor
(`_recon/audit.py`): 40 randomly sampled sessions across Hoyts, Village, Palace
and Moving Story all matched the venue's real listing for film, venue and
advertised local date/time, with no timezone or day-of-week drift. Moving
Story's coverage was reconciled against its date-keyed pages at 743/744
sessions present.

## Booking platforms

`cinemelb/adapters/` holds one module per booking **platform**, not per venue.
Adding a new cinema that runs on an existing platform is usually a registry
entry, not code.

| Platform | Venues | How |
|---|---|---|
| Hoyts | 12 | JSON API — `/api/sessions` returns the whole chain in one ~9 MB request |
| Village | 14 | same-origin `/api/algolia/sessions/hits?f.c=<cinemaId>` proxy (one call per venue); when blocked (CI), falls back to Flicks' `/cinema/sessions/<flicks_slug>/<date>/` timetable (14 days) |
| Palace (incl. The Astor, The Kino, Pentridge) | 9 | per-venue Next.js data payload |
| Reading | 7 | SPA API at `prod-api.readingcinemas.com.au` — anonymous token from `/settings/1`, then Bearer auth |
| Moving Story (Lido, Classic Elsternwick, Cameo Belgrave) | 3 | server-rendered HTML, date-addressed `/now-showing/<date>` pages |
| Cinema Nova | 1 | `/films-by-date-<epoch>` server-rendered pages |
| Sun Theatre Yarraville | 1 | WordPress pages with `?wp-cinema-day=N` |
| ACMI | 1 | Nuxt `window.__NUXT__` payload |
| IMAX Melbourne | 1 | Lumos SPA → Vista Connect OCAPI (`/film-screening-dates`, `/showtimes/by-business-date`) |
| Indy-systems (Brunswick, Thornbury Picture House) | 2 | GraphQL `POST /graphql` |
| Lumos/Vista (United Craigieburn) | 1 | `gasapi` business-date endpoint |
| Waverley Cinemas | 1 | `/api/movie/playing-now` JSON |
| Flicks timetable (Dromana, Peninsula Rosebud, Yarra Ranges Healesville/Warburton) | 4 | Flicks' public per-date `/cinema/sessions/<flicks_slug>/<date>/` pages (14 days) |
| Small independents | 5 | `generic_html` strategies (Veezi, JSON APIs, WordPress, HTML); 5 more registry rows on this adapter are inactive |

## Limitations

A showtimes tool that hides its gaps sends you to a cinema for a session that
does not exist, so these are stated plainly.

- **Seasonal venues** (Moonlight, outdoor screens) legitimately return nothing
  out of season.
- **Title spelling varies by chain.** The same film can be listed as "Hexed" at
  Village and "Disney's Hexed" at Palace/Moving Story. Queries resolve one title
  string per film; `--fuzzy` widens a search when a title looks fragmented.
  Curly-vs-straight apostrophes and en-dashes are normalised to one key, and
  listing programme prefixes ("BFF26 Parky", "JIFF: …", "Cult Classix: …",
  "Astor: …") are stripped before the key is built, with the published title
  kept in `aka`.
- **Village on CI lacks accessibility and sold-out data.** GitHub runners are
  403 from Village's index, so the adapter falls back to Flicks' timetable.
  That path has sessions, times, formats and ticket links, but not captions,
  audio description or sold-out flags (the local/AU index path carries them).
- **Upstream sites change.** These are scrapers against undocumented endpoints;
  a redesign breaks an adapter. `uv run python -m cinemelb doctor` and
  `uv run python scripts/verify.py` exist to make that failure loud rather than
  silent.

The IMAX venue, once thought unscrapable, is reachable through the Vista Connect
OCAPI behind its marketing site (`digital-api.imaxmelbourne.com.au`), which
answers plain HTTP with the bearer token in the page's hydration blob. The
deprecated `/v2/experiences` route stays Cloudflare-403. IMAX rate-limits
aggressively (Cloudflare 1015 after ~40 rapid requests), so the adapter crawls
business days through the project's throttled HTTP client and reports a 429 as
a failed day, not "no sessions".
