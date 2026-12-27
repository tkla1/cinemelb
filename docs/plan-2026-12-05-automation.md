# Plan — automated refresh + deploy on GitHub Actions (2026-12-05)

Status: revision 5 — 100% venue coverage, per-date baselines that only a deployed run may move (§14).
Owner: maintainer. Repo: `tkla1/cinemelb` (public).

## 1. How often does the session data really change?

Measured on 2026-12-05 against the 2026-11-26 snapshot
(`scratch/cadence/before.sqlite3`, `scratch/cadence/analyze2.py`).

**A date enters the published window roughly a week out.** For each date, of
the rows it has today, the share that already existed 9 days earlier:

| Date is now | Share of today's rows that existed 9 days earlier |
|---|---|
| 1–4 days out (Dec 6–9) | 1–8% |
| 5–8 days out (Dec 10–13) | 45–68% |
| 9–15 days out (Dec 14–20) | 84–92% for most dates |
| 16–22 days out (Dec 21–27) | 84% where a chain had opened the date (Dec 21–23), 5–12% where it had not |

Read it as a publication window, not a "settled percentage", and note that the
far-date rows are a *partial* set: Dec 16–20 hold 640–750 sessions each today,
against ~1,900 for a date inside the coming week. The 84% there means the
early-published anchor sessions for that date have not moved; it does not mean
the date is complete. The number that matters for cadence is the first row: a
date four days out had almost nothing nine days ago, so the coming week is
published inside the week, and a weekly run would miss it.

**What changes inside an existing window:**

- Over the 9 days, 395 rows genuinely disappeared from dates 8+ days out; the
  other 13,559 "misses" were dates that became past and were pruned by design
  (`cinemelb/scrape.py:264`).
- Among 3,689 persisting future rows: `ticket_url` 1,788 (mostly the committed
  Village `/order/tickets` → `/order/seats` fix), accessibility attributes 200,
  `sold_out` 55 (all on dates 10–20 Dec — the flag appears as a date
  approaches), format 34.
- Two consecutive `refresh --fresh` passes minutes apart produced an identical
  session set: 16,169 rows, 0 added, 0 removed, 0 field changes. A warm
  `refresh` (15-minute HTTP cache, `cinemelb/http.py`) finishes in 2.5 s; a cold
  one locally took 42 s.

Change across hours was not measured; it does not affect the decision:

**Answer: rebuild daily.** A weekly run would miss 92–99% of the coming week,
because those dates are outside the window when the run happens and are
published in the days after. Hourly adds nothing measurable and multiplies
politeness exposure. One run at 07:15 Melbourne covers the day; a second at
16:00 on Friday and Saturday catches same-day sold-out flags and late additions
for the busiest evenings. Nine deploys a week is ~39/month against Cloudflare's
500/month free quota, so no change detection is needed.

## 2. What ships

| File | Change |
|---|---|
| `.github/workflows/refresh.yml` | New. Jobs `build`, `deploy`, `record`. |
| `deploy/package.json`, `deploy/package-lock.json` | New. Wrangler 4.166.0 with a committed lockfile; `npm ci --ignore-scripts`. |
| `cinemelb/ratings.py` | `CINEMELB_NO_IMDB_BULK=1` returns `None` at the **top of `get_index()`**, after `index_state["loaded"] = True` (`cinemelb/ratings.py:2336-2338`), before `present = (...)`. Without it a cold cache downloads ~700 MB and parses a multi-GB index on the runner. |
| `scripts/security_gate.py` | `--env-keys KEY[,KEY...]` adds values from the process environment to the verbatim-value scan, and `--scan-file PATH` (repeatable) scans extra build outputs. CI has no `.env`, so today the bundle check has nothing to look for. |
| `cinemelb/adapters/base.py` | `AdapterOutput` gains `error: str = ""` ("this fetch did not produce a trustworthy answer") and `partial: bool = False` ("some day pages failed"). `note` stays a diagnostic. Only `error` decides `ok` in `scrape.py`. |
| `cinemelb/adapters/*.py` | The 13 adapter modules that signal failure through `note` move those assignments to `error`, including the assignment-style sites the first draft missed; notes that merely explain a partial or empty-but-valid scrape stay notes (per-adapter table in §5). |
| `cinemelb/store.py` | `scrape_runs` gains a `run_id TEXT` column (SCHEMA + `_migrate()`), set once per `refresh()` invocation and passed to every `log_run` call, so a run is a real group rather than a guessed timestamp. |
| `cinemelb/scrape.py` | `ok = not out.error` (an empty programme from a successful fetch is now `ok=1`). A successful empty fetch clears the venue's rows. A failed fetch keeps them. Adds `only_id` (exact-match filter, after the existing substring `--only`, with `--only-id` error-exiting on an unknown id), extends the orphan-prune guard to `if not only and not only_id and not sources:`, and accepts `run_id` from the caller (minting one only when absent) which every `log_run` call carries — the workflow passes one id to both the main and retry invocations. |
| `scripts/refresh_status.py` | New. `failures`, `gate`, `record` subcommands; stdlib only. The gate is a coverage gate plus a comparison against the last successful run. |
| `scripts/check_bundle.py` | `--coverage PATH` asserts, per active registry venue, either ≥1 exported screening or an explicit `ok_empty` mark in `status.json`. Today's count-only `--against-db` cannot fail on a dropped venue (the bundle lists every active cinema regardless), so the per-venue assertion is what actually enforces 100%. |
| `scripts/check_live.py` | New. Compares the deployed `data/bundle.json` (`generated` + sha256) with the built one, cache-busting each attempt; stdlib only, unit-tested with a stub server. |
| `cinemelb/cli.py` | `refresh --only-id ID` (repeatable) and `refresh --run-id ID`; `--only` unchanged. |
| `tests/test_adapters.py` | Each adapter, per the §5 inventory: `error` on an all-pages-fail fixture, only `note` on an empty-but-parsed fixture, `error == ""` on success. |
| `tests/test_ratings.py` | The bulk gate skips the join and never touches the network. |
| `tests/test_security_gate.py` | `--env-keys` values are found in a scanned file; absent keys are ignored. |
| `tests/test_refresh_status.py` | New: gate arithmetic, exit code, JSON shape, change detection, stale/missing/emptied/shrunk/aged split, per-venue counters. |
| `tests/test_check_live.py` | New: match, mismatch and timeout against a stub server. |
| `SPEC.md` | D-035 (cadence + CI architecture; D-032 is the existing Trending/New decision, D-033 and D-034 are also taken), §12 #9 resolved. |
| `docs/security-design.md` | New §10 "CI trust boundary". |
| `docs/reference.md` | "Automation" section: schedule, dispatch, state, rollback. |
| `STATE.md`, `README.md` | One row and one link. |

## 3. Workflow design

### Triggers

```yaml
on:
  schedule:
    - cron: "15 7 * * *"
      timezone: "Australia/Melbourne"
    - cron: "0 16 * * 5,6"
      timezone: "Australia/Melbourne"
  workflow_dispatch:
    inputs:
      dry_run:
        type: boolean
        default: false
      force_gate_failure:
        description: "Drill: make the coverage gate fail (test hook)"
        type: boolean
        default: false
concurrency:
  group: refresh
  cancel-in-progress: false
```

`timezone:` on schedule entries is supported in current workflow syntax
(docs.github.com, "Workflow syntax for GitHub Actions"; DST spring-forward
advances a skipped time to the next valid one, which cannot affect 07:15 or
16:00). No `pull_request`, `pull_request_target`, `issue_comment` or
`repository_dispatch`: fork code never runs here and no untrusted ref can reach
the `production` environment.

Top-level `permissions: {}`; each job opts in. Actions pinned to full SHAs:

| Action | Pin |
|---|---|
| `actions/checkout` | `3d3c42e5aac5ba805825da76410c181273ba90b1` (v7.0.1) |
| `astral-sh/setup-uv` | `36300bab3f61b84e19f32b6bd26b7897f3c7e951` (v10.4.2) |
| `actions/setup-node` | `a0853c24544627f65ddf259abe73b1d18a591444` (v5) |
| `actions/cache/restore`, `actions/cache/save` | `55cc8345863c7cc4c66a329aec7e433d2d1c52a9` (v6.1.0) |
| `actions/upload-artifact` | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` (v7.0.2) |
| `actions/download-artifact` | `9000827ccba6bdab643e8b6fd33ac0654aef8333` (v8.0.2) |

### Job 1 — `build`

`runs-on: ubuntu-latest`, `timeout-minutes: 45`, `environment: production`,
`permissions: { contents: read }`. Secret mapped: `OMDB_API_KEY` only.

1. Checkout with `fetch-depth: 0` (the gate scans every commit,
   `scripts/security_gate.py:194`) and `persist-credentials: false`.
2. `setup-uv`: Python 3.12, `uv sync --frozen --no-dev`. Playwright is a dev
   dependency and the UI suites do not run on a data-only run.
3. Gate tools, both pinned: gitleaks 8.30.1 linux_x64 tarball with
   `sha256sum -c` against `551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb`;
   `uv tool install ruff==0.17.6` (the gate's `tool_path()` finds
   `~/.local/bin/ruff`).
4. Restore the state cache (below).
5. Record the run start:
   `uv run python -c "from datetime import datetime, timezone; print(datetime.now(timezone.utc).isoformat())" > run-start.txt`.
   Every `scrape_runs` row this run writes has `started_at` after this instant,
   which is how the gate tells "attempted this run" from yesterday's rows. The
   gate parses both sides with `datetime.fromisoformat`, never as strings.
6. `uv run python -m cinemelb refresh --run-id "ci-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"`.
7. **Retry pass.** `uv run python scripts/refresh_status.py failures --since "$(cat run-start.txt)" --out failed-ids.txt`
   writes the active venues whose newest run row has `ok=0`, one id per line.
   Then, only when the file is non-empty:

   ```bash
   if [ -s failed-ids.txt ]; then
     uv run python -m cinemelb refresh --run-id "ci-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}" \
       $(sed 's/^/--only-id /' failed-ids.txt)
   fi
   ```

   The **same** `--run-id` on both invocations is deliberate: the retry is part
   of the same workflow run, so a venue that fails both attempts records one
   group, not two, and `attention` still means "three days", not "two".

   `--only-id` is a new exact-match flag (see §5): the existing `--only` is a
   substring match, so `--only sun` would also scrape Reading Sunbury and
   Village Sunshine. A transient 503 or a dropped connection is the common
   failure; one immediate retry is cheap. The retry is **one** `refresh`
   invocation carrying every failed id: the scraper groups them by source and
   calls each chain's `fetch_many` once, so twelve failed Hoyts venues cost one
   catalogue fetch, not twelve. `failed-ids.txt` is passed to the gate as
   `--retried`, so a venue that only works on the second attempt is still
   reported.
8. **Coverage gate.** `uv run python scripts/refresh_status.py gate --out status.json --since "$(cat run-start.txt)" --previous data/refresh-status.json --retried failed-ids.txt`
   (plus `--force-failure` when the dispatch input asks for the drill; the input
   is read as an env var, not interpolated into the command line).

   Exit 2 iff any of these holds — this list is the single definition, repeated
   nowhere else:

   1. `venues_attempted < venues_active`: no run row at or after `--since`, i.e.
      the refresh crashed or an adapter group never ran.
   2. `venues_missing > 0`: the newest run row is `ok=0` **and** the venue has
      no future screenings, so it has nothing to show.
   3. `run_screenings == 0`: every venue this run came back with no sessions,
      which is a total outage even when a warm cache would let it "pass"
      coverage.
   4. `emptied` is non-empty: a venue that has a trustworthy baseline and now
      reports `ok=1` with fewer future sessions than that baseline for dates the
      baseline itself described. Two things make this survive more than one run:

      - **The baseline is per date, not a total.** `data/refresh-status.json`
        stores, per venue, the count of future sessions for each date in
        `dates` (`{"2026-12-16": 12, ...}`), not one number. A chain's total
        future count falls every day as its published window rolls forward —
        Palace publishes through 23 Dec, so its total drops daily with nothing
        wrong. Comparing only dates present in **both** runs removes that
        effect: if 16 Dec had 12 sessions and now has 0, the programme for that
        date vanished; if 16 Dec is simply no longer published, it is absent
        from the new `dates` and is not compared.
      - **Only a deployed run may write the baseline.** `record` runs on build
        success *and* failure (it must, to keep the heartbeat), but it updates
        `dates`/`last_ok_count` only when its `--deployed true` flag says the
        deploy step succeeded. A gate-failed run therefore cannot lower the
        baseline, so the block repeats on the next run instead of clearing
        itself. The flag is the `deploy` job's outcome passed through
        `needs.deploy.result`; a dry run never reaches `record`.

      A venue with no baseline (first run, or new to the registry) is not
      compared; it is `new` in `status.json` and simply deploys. A recognised
      layout that genuinely lists nothing is `ok=1`/empty and stays shown; a
      *vanished* programme is a parser or upstream change and must be looked at,
      because deploying it would silently remove a venue's schedule. The escape
      hatch is deliberate: tag the venue `seasonal` or set `active: false` in
      `data/cinemas.json` (a one-line PR), not an exclusion list inside the
      workflow.

   The comparison in rule 4 reads `--previous data/refresh-status.json`, the file
   commit `record` wrote on the last **deployed** run, and compares only the
   dates common to both. Using the committed file rather than a snapshot inside
   the state cache is what survives a cache wipe *and* a gate-failed run: a
   snapshot in the cache would be overwritten by `actions/cache/save`, and a
   snapshot read back after a gate failure would be the eroded one. Since
   `record` refuses to write a baseline on a failed deploy, the file is a record
   of what the live site is actually showing.

   Not gate failures, all named in `status.json`:

   - `venues_stale`: newest run `ok=0`, but carried-over future rows exist. The
     site keeps showing the venue; the gate also emits each venue's
     `stale_streak` (how many consecutive **workflow** run groups have ended
     without an `ok=1` row for that venue), and `record` sets `attention` at 3.
   - `shrunk`: on the dates shared with the baseline, the venue lost ≥40% of its
     sessions and ≥10 in absolute terms — the classic partial-day-failure
     truncation (`imax.py:327`, `lumos.py:308`). Flagged, not blocked: a chain
     can genuinely cut a programme, and blocking every deploy on a 40% wobble is
     how the site stops updating. Shrinking **does** lower the baseline, but
     only on a deployed run, and rule 4's per-date test is what catches the
     final disappearance — a date that had 12 sessions and now has 0 is
     `emptied` no matter how gradually the earlier shrink was allowed to pass.
   - `partial`: adapters that scrape day by day and had some day pages fail
     (`AdapterOutput.partial`, §5). Visible, not blocked.
   - `aged`: `last_ok_at` older than 7 days. Same as stale but worse; escalates
     `attention` immediately.
   - `new`: a venue with no baseline, i.e. its first appearance or a registry
     addition. Deploys; `record` writes its baseline.

   The file is written before the exit so the `if: always()` upload keeps it
   either way.
9. `uv run python -m cinemelb ratings --limit 60` and
   `uv run python -m cinemelb posters --limit 40` with
   `CINEMELB_NO_IMDB_BULK: "1"`. `--limit` counts only new lookups
   (`cinemelb/ratings.py:2720-2725`), so a cold start costs 60 Wikidata lookups
   at the 2.5 s pace (~2.5 min) and converges over days.
10. `uv run python -m cinemelb export --out dist`.
11. The ladder in project order: `node --check cinemelb/web/app.js`,
    `check_tokens.py --coverage --literals --motion`, `check_contrast.py`,
    `check_manifest.py`,
    `check_bundle.py dist/data/bundle.json --titles --against-db --coverage status.json`
    (the new `--coverage` is the per-venue assertion, §5: `--against-db` alone
    compares counts with the same `store.cinemas()` list the bundle was built
    from, so it cannot detect a venue with no sessions),
    `check_budget.py dist`, then
    `mkdir -p scratch && security_gate.py --env-keys OMDB_API_KEY --scan-file dist/data/bundle.json --scan-file status.json`,
    then `python -m unittest discover -s tests`. The gate's snapshot needs
    `scratch/` to exist (`scripts/security_gate.py:146`). `OMDB_API_KEY` is
    mapped on this step and on the ratings step, both step-scoped, because the
    verbatim scan can only look for a value that is in the environment; the gate
    reports key names and offsets, never values. Playwright is skipped: no UI
    source changes on a data run.
12. `actions/upload-artifact` for `dist/` and, with `if: always()`,
    `status.json`; `actions/cache/save` with `if: always()`.

The gate runs before export, so a failed gate still writes `status.json` but
never builds a site; a gate that passes but whose export then drops a venue is
caught by `check_bundle --coverage` in step 11. Those are the only two ordering
facts that matter here: coverage of the *database* is decided before export,
coverage of the *bundle* after it.

Env for Python steps: `PYTHONUTF8: "1"`, `PYTHONIOENCODING: "utf-8"`,
`CINEMELB_NO_IMDB_BULK: "1"`. All steps run from the repo root, because
`data/ratings.json`, `data/posters.json` and `data/buzz.json` are opened by
relative path (`cinemelb/cli.py:987-1023`).

### Job 2 — `deploy`

`needs: build`, same environment, `permissions: { contents: read }`,
`timeout-minutes: 15`. Cloudflare secrets are mapped **on the deploy step only**,
never at job level.

1. Checkout `scripts/check_live.py` and `data/cinemas.json` only (sparse checkout
   or default; `persist-credentials: false`). The deploy job does not need the
   application source or its tests.
2. Download `dist`.
3. `setup-node` 22, then `npm ci --ignore-scripts` in `deploy/` (committed
   lockfile; no registry resolution at run time).
4. `deploy/node_modules/.bin/wrangler --version` asserted to be 4.166.0 (the
   version `scripts/release.py` pins), then
   `wrangler pages deploy dist --project-name cinemelb --branch main`
   (`scripts/release.py:28-30`), one retry on failure like release.py. If
   `--ignore-scripts` ever breaks wrangler's Linux binary, drop the flag and
   record why; the lockfile stays.
5. Liveness: `python3 scripts/check_live.py dist/data/bundle.json` fetches
   `https://cinemelb.pages.dev/data/bundle.json?run=<run_id>` and compares its
   `generated` field and sha256 with `dist/data/bundle.json`. It also checks the
   deployed cinema table has a row for every active registry venue, but it does
   **not** treat the cinema count as coverage: `build_bundle` emits a row for
   every active registry entry regardless of sessions, so per-venue *screening*
   coverage is enforced by `check_bundle --coverage` in the build (§5). The
   asset-name check
   alone proves nothing on a data-only run: `app.js` and `app.css` are
   content-hashed but do not change when only the database did. A committed
   script (not an inline heredoc) keeps it unindented and unit-testable.

Splitting the jobs keeps the token away from the scrapers: the job that parses
untrusted HTML never holds `CLOUDFLARE_API_TOKEN`, and the job that holds it
never holds `contents: write`.

### Job 3 — `record`

`needs: [build, deploy]`, `if: always() && inputs.dry_run != true`,
`permissions: { contents: write }`, no environment, no secrets.

1. Checkout `master` with `persist-credentials: true` — this job is the only
   one allowed to push, so its token is the only write-capable credential in the
   workflow.
2. Download `status.json` with `continue-on-error: true`; if absent, write a
   minimal `{"schema":1,"ok":false,"reason":"build produced no status"}`.
3. `python3 scripts/refresh_status.py record --from status.json --ok "$( [ "$BUILD_RESULT" = success ] && [ "$DEPLOY_RESULT" = success ] && echo true || echo false )" --deployed "$( [ "$DEPLOY_RESULT" = success ] && echo true || echo false )" --out data/refresh-status.json`,
   with `BUILD_RESULT: ${{ needs.build.result }}` and
   `DEPLOY_RESULT: ${{ needs.deploy.result }}` as step env vars. `--deployed` is
   what gates the baseline write: a run whose gate failed, whose deploy failed,
   or which was cancelled still commits its heartbeat and its streak counters,
   but never rewrites the per-date baseline the gate compares against (§3 rule
   4). `needs.deploy.result` is `skipped` when the gate failed, which is the
   correct value — nothing was published, so nothing may become the baseline.
   The runner's stdlib `python3` runs it: the script imports only `json`,
   `argparse`, `datetime`, `pathlib`, `sqlite3` and `sys`. No `setup-uv`, no
   `uv sync`, no PyPI in this job.
4. `git config user.name "github-actions[bot]"`, `user.email
   "41898282+github-actions[bot]@users.noreply.github.com"`; commit only when
   the script prints `changed=true`, then `git pull --rebase` and push, three
   attempts, then log and exit 0 (the next day retries).

Why a committed status file: GitHub disables scheduled workflows in a public
repo after 60 days without repository activity, and scheduled runs do not count.
A bot commit probably does — **unverified**, see §8. The file is also the
observability surface: one reviewable line per day with venue health.

For `dry_run`: `build` runs (`refresh` with `CINEMELB_RUN_TAG=dry`, so its rows
are tagged `dry-…` and excluded from streaks and baselines), `deploy` and
`record` are skipped, and the cache save step is skipped — a soak must not
persist a scratch-state database that a later real run would inherit.

### State cache

`actions/cache/restore` + `actions/cache/save`, key
`cinemelb-state-v2-${{ github.run_id }}-${{ github.run_attempt }}`,
`restore-keys: cinemelb-state-v2-`. The attempt suffix lets a re-run save its
own copy. There is no existing cache to conflict with (no workflow has run
yet), so the name only needs to be stable: `v2` marks the `scrape_runs.run_id`
schema addition and the `ok` semantics change, both of which land with this
workflow. Bump the prefix on any later schema change **or on any change to the
meaning of `scrape_runs.ok`**, because the gate compares `ok` values written by
different runs.

Paths, explicitly — never `data/` wholesale, which would restore an older
tracked registry over the checkout:

```
data/cinemelb.sqlite3
data/cinemelb.sqlite3-wal
data/cinemelb.sqlite3-shm
data/ratings.json
data/posters.json
data/buzz.json
data/availability.json
```

`data/availability.json` is generated and gitignored; the availability workflow
owns a second cache with prefix `cinemelb-avail-v1-` holding only that file.
Refresh restores the state cache first, then the availability cache so its
newer copy wins, and saves the state cache with all seven paths.

The WAL files matter: `PRAGMA journal_mode=WAL` (`cinemelb/store.py:23`), and a
restore of the database alone can drop the last transactions. When the cache
misses, a guard step creates an empty database file so the path list is never
empty (a zero-byte file is the same as absent — the schema is `CREATE TABLE IF
NOT EXISTS`).

The cache is resilience, not correctness: `refresh` replaces each venue's rows
authoritatively and prunes past dates, so a cold start is safe. What the cache
buys is the documented failure path: a failed fetch keeps that venue's previous
rows (`cinemelb/scrape.py:232-240`), which is exactly what lets a 100% coverage
gate pass on a day when one venue's site is down — the venue is shown with
yesterday's programme and flagged `stale` in `status.json`.

The cold-start case is the honest one: on a cache miss, a venue whose fetch
fails has no rows at all. Then the gate fails, nothing deploys, and the live
site keeps serving the last complete build. That is the correct trade — a new
database with a hole in it must never replace a complete one.

A chain-wide outage (Hoyts = 12 venues) is 12 stale venues, not a blocked
deploy, when the cache is warm; each is named in `status.json`, and if their
carried-over screenings age out before the chain recovers, the missing-venue
rule trips the gate. A 0.35 s/host delay and one retry pass are the politeness
budget; there is no per-venue exclusion list, because excluding a venue is how
coverage silently drops below 100%.

Cache is written only by this workflow on `master`; PR refs never restore it.
The prefix is `v2` now and is bumped on any schema change or on any change to
the meaning of `scrape_runs.ok`.

### Availability workflow

`.github/workflows/availability.yml` shares concurrency group `refresh`.
Schedule: hourly at minute 17, 11:17–23:17 Melbourne (`cron: "17 11-23 * * *"`,
`timezone: "Australia/Melbourne"`), plus `workflow_dispatch` with `dry_run`. The offset
avoids GitHub's top-of-hour scheduler load, which can delay or drop runs.
It restores the refresh state cache (`cinemelb-state-v2-`, read-only) and the
availability cache (`cinemelb-avail-v1-`, restore-keys `cinemelb-avail-v1-`),
runs `uv run python -m cinemelb availability` (which writes
`data/availability.json` even when some fetches fail, preserving prior values),
exports and checks, and saves `data/availability.json` under
`cinemelb-avail-v1-${{ github.run_id }}-${{ github.run_attempt }}` after every
non-dry-run invocation including fetch errors (`if: always() && inputs.dry_run != true && hashFiles('data/availability.json') != ''`).
Dry runs skip save and deploy. It never touches `data/refresh-status.json` or
the refresh state cache paths.

Checks run here: `node --check cinemelb/web/app.js`,
`check_tokens.py --coverage --literals`, `check_contrast.py`,
`check_manifest.py`, `check_bundle.py dist/data/bundle.json --titles --against-db`,
`check_budget.py dist`,
`security_gate.py --scan-file dist/data/bundle.json`, and
`python -m unittest discover -s tests`. Per-venue coverage
(`check_bundle --coverage status.json`) is **not** run here: this workflow
produces no refresh status; coverage stays owned by `refresh.yml`.

Deploy no-op: before deploying, fetch the live bundle and compare canonical
JSON — the bundle with top-level `generated` removed, keeping every other key
including availability `checked_at`. If equal, skip the deploy; if different
or the live fetch fails, deploy. After a deploy, `check_live.py` runs the
normal `generated` + sha256 liveness check.

### Failure policy

| Condition | Behaviour |
|---|---|
| A venue was not attempted this run, or has no future screenings and did not fetch successfully, or the run recorded zero screenings, or an `ok=1` venue's programme vanished (not tagged `seasonal`) | gate fails; no deploy; `status.json` still uploaded and recorded as `ok: false` |
| A venue failed but kept carried-over rows | deploy proceeds; venue is listed in `stale`; per-venue counter sets `attention` at 3 |
| A venue's per-date count on dates shared with the baseline fell below 40% (≥10 sessions lost) | deploy proceeds; venue listed in `shrunk`; `attention` after 3 |
| An adapter reported `partial` (some day pages failed) | deploy proceeds; venue listed in `partial` |
| A venue's last successful run is older than 7 days | deploy proceeds if it still has rows; venue listed in `aged`; `attention` immediately |
| Export or a check fails | build fails; no deploy; last good site stays live; `record` writes `ok: false` |
| Deploy fails twice | Cloudflare keeps the previous deployment; `record` writes `ok: false` |
| Gate fails on 3 consecutive runs | `attention: true`; the committed status file shows it, and the workflow run is red |
| Status push conflicts | rebase, 3 attempts, then exit 0 |
| Overlapping runs | one runs at a time; at most one waits, and a newer pending run replaces an older one |
| Cache miss | cold start: every venue must fetch, or the gate fails and the last complete site stays live. A transient failure recovers on the next run because the run writes its own cache; a venue that *cannot* be fetched from a runner (persistent block, changed layout) fails every run until its adapter or registry row is fixed, and escalates via `consecutive_gate_failures` at 3. §6 step 5 exists to discover that class before the workflow is trusted. |

## 4. Secrets setup (one time, maintainer)

```bash
gh api -X PUT repos/tkla1/cinemelb/environments/production \
  -F 'deployment_branch_policy[protected_branches]=false' \
  -F 'deployment_branch_policy[custom_branch_policies]=true'
gh api -X POST repos/tkla1/cinemelb/environments/production/deployment-branch-policies \
  -f name=master -f type=branch
gh secret set CLOUDFLARE_API_TOKEN --env production   # Account · Cloudflare Pages · Edit
gh secret set CLOUDFLARE_ACCOUNT_ID --env production
gh secret set OMDB_API_KEY --env production           # optional
```

`gh secret set` prompts for the value on stdin; no value ever appears in the
command line or in the repo. No required reviewers: that would stop scheduled
runs. The branch policy is the control — a workflow on any other ref cannot read
these secrets.

## 5. Code changes in detail

`cinemelb/ratings.py`, at the top of `get_index()`:

```python
if os.environ.get("CINEMELB_NO_IMDB_BULK") == "1":
    index_state["error"] = IMDbDatasetError(
        "bulk join disabled by CINEMELB_NO_IMDB_BULK")
    return None
```

`index_state["loaded"]` is already `True` one line above, so the guard can sit
before `present = (...)`. The `lookup()` path then uses a cached `imdb_id` or
Wikidata (`cinemelb/ratings.py:2414-2440`), which is what a daily delta needs.

`scripts/security_gate.py`: `--env-keys` extends `known_values` with
`os.environ[key]` when set and `len >= 8`; `--scan-file` adds paths to the
verbatim-value scan (the bundle scan stays). A test feeds a fake key value into
a temp file and asserts one finding.

`cinemelb/cli.py` + `cinemelb/scrape.py`: `refresh(..., only_id: list[str] | None = None)`
adds an exact-match filter on registry `id`. In `cinemelb/scrape.py:142-149`
the existing `only` filter stays untouched (it is a documented convenience for
humans); `only_id` filters `rows = [r for r in rows if r["id"] in set(only_id)]`
after it. The orphan-film prune guard becomes
`if not only and not only_id and not sources:` — a partial retry must never
delete films whose screenings belong to venues it did not fetch. The CLI flag is
`--only-id`, repeatable, and error-exits on an id that matches nothing in the
registry so a typo cannot silently shrink the retry set.

`cinemelb/store.py` + `cinemelb/scrape.py`: `scrape_runs` gains `run_id TEXT`.
The schema string cannot alter an existing table, so `_migrate()`
(`cinemelb/store.py:106-118`) also does
`ALTER TABLE scrape_runs ADD COLUMN run_id TEXT`, guarded by a
`PRAGMA table_info(scrape_runs)` check like the existing `release_date` one.
`refresh()` accepts `run_id: str | None = None` and uses the caller's value when
given, minting `uuid4().hex` only otherwise; every `log_run(...)` call inside it
carries that one value, and `log_run` gains the keyword with a `None` default so
existing call sites and tests keep working.

**The workflow passes one id to both invocations:** `refresh --run-id
"ci-${{ github.run_id }}-${{ github.run_attempt }}"` for the main pass and the
same value for the retry pass. Without that, a venue failing both attempts would
write two groups per workflow run and `attention` would fire after two scheduled
days instead of three. Grouping is then by workflow run, exactly as §3 and the
failure table state. `--run-id` is also what makes the drills in §6 able to
construct an exact history.

`stale_streak` is an exact per-venue count over `run_id` groups where **the
venue itself has a row**, ordered by `MIN(id)` of the group, not by
`started_at`: `log_run` stamps each venue separately
(`cinemelb/store.py:363-400`), and the three drill groups share one `started_at`,
so timestamps are not a usable order. Counting only groups where the venue has a
row also stops a global "run N had no venue X" reading from inflating the streak
when a drill or a partial registry omits the venue entirely.

Dry runs: the workflow passes `--run-id "dry-ci-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"`
and skips the cache save step, so the rows a soak writes live only in that
runner's ephemeral copy. Belt and braces, the gate also excludes any `dry-`
group from streak counting and from the baseline comparison, and records
`dry: true` in `status.json`. Without this, a soak (which scrapes for real)
would advance every venue's streak and could flip `attention` on live data.

Old databases have `run_id NULL` on their history. The gate ignores NULL rows
when counting streaks (it counts only runs it can identify) and reports
`streak_basis: "run_id"`; the first run after deploy starts a clear baseline.
Because this is a database schema change, the state cache key prefix becomes
`cinemelb-state-v2-`, so a database written before the migration is never
restored into a run that expects the column (it would work via `_migrate()`, but
a silent in-place migration of a cached file is exactly the kind of thing that
should happen once, visibly, on a fresh cache).

`scripts/check_live.py` (~50 lines, stdlib): fetches
`https://cinemelb.pages.dev/data/bundle.json?run=<GITHUB_RUN_ID>`, polls up to
120 s, succeeds when both `generated` and the sha256 match the local file, and
also asserts the deployed bundle's cinema table has a row for every active
registry venue (`python3` only, so the deploy job needs no uv). It is a script
rather than a heredoc so the deploy job can run it unindented and unit-test it
against a local stub server. It does **not** assert `counts.cinemas == active
count`: `build_bundle` emits a cinema row for every active registry entry
whether or not it has sessions (`cinemelb/export.py:199-265`,
`cinemelb/store.py:423-437`), so that comparison is tautological and can never
detect a venue that lost its programme. Per-venue *screening* coverage is
checked in the build by `check_bundle --coverage`; `check_live` only proves the
bytes that were published are the bytes that passed.

`scripts/check_bundle.py`: new `--coverage PATH` flag. For every active registry
id, at least one exported screening must reference that cinema index, unless
`status.json` records the venue as `ok_empty` (a successful fetch that returned
no sessions). This is the assertion that actually enforces 100%: `--against-db`
compares counts against `len(store.cinemas())`, which is the same list the
bundle was built from, so a venue with zero sessions still passes it.

`cinemelb/adapters/base.py` and every adapter: `AdapterOutput` gains
`error: str = ""` and `partial: bool = False`.

```python
@dataclass(slots=True)
class AdapterOutput:
    screenings: list[Screening] = field(default_factory=list)
    films: list[Film] = field(default_factory=list)
    note: str = ""      # diagnostic, never decides ok
    error: str = ""     # non-empty: this fetch is not trustworthy
    partial: bool = False  # some day pages failed; screenings are a subset
```

`cinemelb/scrape.py:218` becomes `ok = not out.error`. That is the whole point of
the change: today `ok = bool(out.screenings) or not out.note`, and every adapter
sets a note on an empty result (`generic_html.py:824-833`,
`hoyts.py:156-158`, `village.py:224-225`, `imax.py:322-327`,
`lumos.py:302-308`), so "fetched fine, nothing on" is indistinguishable from
"the site broke" and is logged `ok=0`. The local database already has five such
`ok=0, n_screenings=0` Moonlight runs; once its carried rows aged out the
current plan would have counted Australia's largest outdoor cinema as a missing
venue and blocked every deploy until November. With the split:

| Situation | `error` | `note` | `partial` | `ok` | rows |
|---|---|---|---|---|---|
| Sessions found | `""` | `""` | `false` | 1 | replaced |
| Sessions found, some days failed | `""` | reason | `true` | **1** | replaced (flagged `partial`) |
| Fetched fine, genuinely nothing on | `""` | explanation | `false` | **1** | cleared |
| No sessions **because fetches failed** | reason | `""` | — | **0** | kept |
| Fetch/parse failed outright | reason | `""` | — | **0** | kept |

The fourth row is the one the first draft of this table missed, and it is the
commonest failure shape in the code: a day-page loop that reads four of five
pages and finds nothing, or a catalogue fetch that throws. Today those sites are
written with `out.note = ...` **assignment** rather than an
`AdapterOutput(note=...)` constructor, so a mechanical find-and-replace on
constructors alone would leave them logging `ok=1` and clearing the venue.
Concretely, among the 13 adapter modules that carry failure strings:

| adapter | must become `error` | stays `note` (empty-but-valid) |
|---|---|---|
| `base.py` | `fetch_many` catch at `base.py:74` | — |
| `acmi.py` | `:237` unreadable payload, `:241` no rawOccurrences, `:290` no Film occurrences | — |
| `generic_html.py` | `:310` no Veezi token, `:456`/`:780` no website, `:829` no session times in server HTML (needs a browser), `:894` extractor failed, `:896` no strategy matched; the wp-cinema path `:535` when `errors` is non-empty | Veezi `:366`, wp-cinema `:535` with no errors, program page `:646` |
| `hoyts.py` | `:92` movies fetch, `:101` sessions fetch | `:158` feed parsed, no upcoming sessions |
| `imax.py` | `:207-213` OCAPI failed, `:322` no showtimes (payload read, nothing scheduled), `:327` some days failed | — |
| `indy.py` | `:137`/`:141` no id/website, `:153` GraphQL unavailable, `:159` non-JSON, `:162` unexpected payload, `:169` GraphQL error | `:174`/`:224` returned showings, all past or unpublished |
| `lumos.py` | `:130`/`:136` no id/website, `:141` `__NEXT_DATA__` unreadable, `:150-159` OCAPI failed, `:302` no showtimes, `:308` days failed | — |
| `movingstory.py` | `:90` no website, `:101` date page fetch failed | `:124` date pages parsed, no sessions |
| `nova.py` | `:61` home page unavailable, `:64` no date links | `:136` date pages parsed, no sessions |
| `palace.py` | `:71` no slug | `:149` payload parsed, no sessions |
| `reading.py` | `:146`/`:154` API unavailable, `:190` no id | `:264` films feed parsed, no sessions |
| `sun.py` | `:136` could not read any day page | `:138` day pages parsed, no bookable sessions |
| `village.py` | `:174` no id, `:179` session query failed | `:225` index parsed, no sessions |
| `waverley.py` | `:112` no website, `:117` feed unavailable, `:122` feed returned no films | `:184` films carried no session times |

The rule that makes this decidable without arguing over each site: **`note`
requires positive evidence that a complete page was parsed and was genuinely
empty.** "I read nothing" is `error`, because a wrong `error` costs a stale flag
(safe, reversible, visible), while a wrong `note` clears a venue's programme
(unsafe, silent). `partial=True` is set only where an adapter can distinguish
"this day failed" from "this day had nothing" — imax and lumos already count
`failures`, sun counts `pages_read`; the rest set `partial` only if it is free.

The per-adapter tests in `tests/test_adapters.py` assert this inventory: every
adapter has an all-pages-fail fixture that sets `error` (imax, lumos, sun,
wp-cinema), an empty-but-parsed fixture that sets only `note` (Veezi, program
page, indy, movingstory, nova, palace, reading, village, waverley), and a
success fixture with `error == ""`. An adapter that regresses to "note means
failure", or to the reverse, fails the suite rather than blocking or silently
emptying the site. The count in §2 is 13 adapter modules, not 11.

`scripts/refresh_status.py` (~200 lines, stdlib):

- `failures --since ISO --out PATH [--db PATH] [--registry PATH]`: for each
  active registry row, the **newest** `scrape_runs` row at or after `--since`;
  writes the ids whose newest row is `ok=0`, one per line. An empty file means
  nothing to retry.
- `gate --out PATH --since ISO [--previous PATH] [--db PATH] [--registry PATH] [--retried PATH] [--force-failure]`:
  reads `data/cinemas.json` (active rows) and `data/cinemelb.sqlite3` directly
  with `sqlite3`; the path flags exist so the drills in §6 can run against
  scratch copies without touching the real database. `--retried` names venues
  that needed the retry pass; `--force-failure` makes the gate exit 2 after
  writing a complete status file, and is only reachable from the
  `force_gate_failure` dispatch input.

  Metrics: `venues_active`, `venues_attempted` (a run row at or after
  `--since`), `venues_ok`, `venues_stale`, `venues_missing`, `venues_ok_empty`,
  `stale`, `missing`, `ok_empty`, `emptied`, `shrunk`, `partial`, `aged`, `new`
  (id lists), `run_screenings` (sum of this run's `n_screenings`), store and
  future screening totals, per-venue `future_count`, `dates` (per-date future
  counts, the baseline rule 4 compares), `last_ok_at`, `last_ok_count`,
  `last_future_date`, `stale_streak` (trailing **workflow** run groups in which
  the venue has a row and no `ok=1`), `dry`, plus failing adapters with a
  sanitised one-line reason. Exit 2 on the four conditions listed in §3 step 8
  and nowhere else; the file is always written before exit.

- `record --from PATH --ok true|false --deployed true|false --out PATH [--now ISO]`:
  merges the metrics into the committed status document, sets `deploy_ok`, and
  writes per-venue state **only when `--deployed true`** — that is the rule that
  keeps a gate-failed run from lowering the baseline the gate compares against
  (§3 rule 4). On a deployed run it updates `dates` (per-date future counts),
  `last_ok_at`, `last_ok_count`, `last_future_date`; on any run it updates the
  streak-derived fields that must reflect reality (`stale_streak`,
  `consecutive_gate_failures`, `attention`). `attention` is set when any venue's
  `stale_streak` reaches 3, any venue's `last_ok_at` is older than 7 days, or
  `consecutive_gate_failures` reaches 3. It prints `changed=true|false` by
  comparing the new content with the file on disk. `consecutive_gate_failures`
  lives here because the gate's own outcome has no database row.

  `gate --previous` treats a missing file, or a venue absent from it, as "no
  baseline": rules 4 and `shrunk` are skipped for that venue, which is listed
  as `new`. That is the first-run path, and it is also what makes the committed
  file safe to delete (recovery restarts baselines rather than blocking).

  The per-venue streak is computed by the **gate**, which is the only job that
  reads `scrape_runs`: it reports, per venue, how many consecutive workflow runs
  contained a row for that venue with no `ok=1` row, grouped by the `run_id`
  column (§5, `cinemelb/store.py`) and ordered by the group's smallest `id`.
  `record` only copies that number into the committed file. That keeps the
  record job stdlib-only with no database and makes the number immune to a
  missed status push — the database is the ledger, the file is a mirror. A dry
  run writes no committed status: `record` is skipped, so a soak cannot touch
  the live file or its baselines.

- A venue that fetches successfully and returns **no sessions** is `ok=1` and
  `ok_empty` (after the adapter change above). Moonlight is a summer outdoor
  cinema; between seasons it has no programme, and the site should show the
  venue with nothing on rather than vanish or freeze the pipeline. The bundle
  still carries it because `build_bundle` lists every active cinema.
- A retry does not mask a real adapter bug: `status.json` keeps
  `first_attempt_failed: true` for any venue that needed the retry, so a venue
  that only works on the second try every day is still visible in the daily
  committed file.

The registry is the source of "active": the script never hardcodes 58, so a
venue added to `data/cinemas.json` raises the coverage requirement on the next
run without a workflow change.

## 6. Verification before this is called done

1. `uv run python scripts/security_gate.py` locally, including the new tests.
2. `uvx zizmor@1.33.1 .github/workflows/refresh.yml`; record findings. Not wired
   into the offline gate in v1.
3. **Adapter semantics first, because everything else depends on it**:
   `uv run python -m unittest tests.test_adapters` proves each adapter returns
   `error == ""` on an empty-but-successful fixture and `error != ""` on a
   failing one. Then run `uv run python -m cinemelb refresh` locally and check
   `scrape_runs` for Moonlight: it must be `ok=1, n_screenings=0` while empty,
   not `ok=0`.
4. `gh workflow run refresh -f dry_run=true`: full scrape, no deploy, no commit.
   Read the venue table; every one of the 58 active venues must appear as
   attempted, and `status.json` must show `venues_attempted: 58`,
   `venues_missing: 0`. This is the soak for GitHub runner IPs.
5. If `stale` is non-empty after the retry pass, raise `CINEMELB_DELAY` to `0.6`
   and re-dispatch the dry run; record which venues refuse datacenter IPs. A
   venue that still fails with no carried-over rows on a warm cache is a real
   coverage bug in its adapter, not a scheduling problem. If a cold-start venue
   cannot be fetched from a runner at all, the fix is a registry/adapter change
   (§12), not an exclusion in the workflow.
6. First real run: deploy succeeds; `data/refresh-status.json` appears on
   `master` with `ok: true` and `venues_active == venues_attempted`; the live
   `data/bundle.json` `generated` timestamp equals the artifact's.
7. Next scheduled run (07:15 or 16:00 Melbourne, not "the next day"): its
   restore step logs a hit on `cinemelb-state-v2-*`, and the scrape starts from
   the previous database.
8. Failure drill: dispatch `gh workflow run refresh -f force_gate_failure=true`
   → the gate fails by construction, no deploy, `record` commits `ok: false`
   and `consecutive_gate_failures` increments; the next success flips it back
   and resets the counter. The hook is a dispatch-only input, never set by a
   schedule.
9. **Stale drill** (proves the whole escalation path, not just the gate).
   Two rules make this reproducible: the gate orders groups by `MIN(id)`, so
   the three drill groups are ordered regardless of their shared timestamp, and
   a venue is counted only in groups where it has a row, so the baseline group
   must contain an Astor row (`ok=1`) or it would be skipped, not counted.
   ```bash
   mkdir -p scratch/drill-data
   cp -r data/overrides scratch/drill-data/ 2>/dev/null || true
   cp data/cinemas.json data/cinemelb.sqlite3 scratch/drill-data/
   uv run python - <<'PY'
   import sqlite3, datetime
   c = sqlite3.connect("scratch/drill-data/cinemelb.sqlite3")
   now = datetime.datetime.now(datetime.timezone.utc).isoformat()
   # Baseline: every active venue succeeds in this group, with sessions.
   for cid, n in c.execute(
       "select cinema_id, count(*) from screenings where local_date >= date('now') group by cinema_id"
   ).fetchall():
       c.execute("insert into scrape_runs (run_id,started_at,finished_at,source,"
                 "cinema_id,ok,detail,n_screenings) values (?,?,?,?,?,1,'drill: baseline',?)",
                 ("drill-baseline", now, now, "drill", cid, n))
   c.commit()
   PY
   for i in 1 2 3; do
     # One failing group per iteration: the streak must be 1, then 2, then 3.
     uv run python -c "
   import sqlite3, datetime, sys
   c = sqlite3.connect('scratch/drill-data/cinemelb.sqlite3')
   now = datetime.datetime.now(datetime.timezone.utc).isoformat()
   c.execute('''insert into scrape_runs (run_id,started_at,finished_at,source,
                cinema_id,ok,detail,n_screenings) values (?,?,?,?,?,0,'drill: forced failure',0)''',
             ('drill-' + sys.argv[1], now, now, 'drill', 'astor-theatre-st-kilda'))
   c.commit()" "$i"
     uv run python scripts/refresh_status.py gate --since <iso> \
       --db scratch/drill-data/cinemelb.sqlite3 \
       --registry scratch/drill-data/cinemas.json \
       --previous scratch/drill-data/refresh-status.json \
       --out scratch/drill-data/status.json
     uv run python scripts/refresh_status.py record --from scratch/drill-data/status.json \
       --ok false --deployed false --out scratch/drill-data/refresh-status.json
     python3 -c "import json;print(json.load(open('scratch/drill-data/refresh-status.json'))['attention'])"
   done
   ```
   The loop reads `attention` after each `record`: `false`, `false`, `true`.
   Astor is in `stale` with `stale_streak` 1, 2, 3; the gate exits 0 throughout
   because Astor still has carried-over screenings. `--previous` starts absent,
   which exercises the "no baseline" path in the same drill. `<iso>` must be at
   or before `now`; the baseline rows carry `n_screenings > 0` so rule 3
   (`run_screenings == 0`) is not triggered by the drill's own rows.
10. **Missing-venue drill** (proves the gate blocks):
    ```bash
    cp -r scratch/drill-data scratch/drill-missing
    uv run python - <<'PY'
    import sqlite3
    c = sqlite3.connect("scratch/drill-missing/cinemelb.sqlite3")
    c.execute("delete from screenings where cinema_id='astor-theatre-st-kilda'")
    c.commit()
    PY
    uv run python scripts/refresh_status.py gate --since <iso> \
      --db scratch/drill-missing/cinemelb.sqlite3 \
      --registry scratch/drill-missing/cinemas.json \
      --out scratch/drill-missing/status.json; echo "exit=$?"
    ```
    Expect exit 2 and Astor in `missing`.
11. **Emptied-programme drill** (proves G-202's blocking rule and, crucially,
    that it survives a second run — the G-301 regression test). In a scratch
    copy, set a venue's screenings to zero, insert an `ok=1, n_screenings=0` row
    for it in a new group, and write a `--previous` file whose `dates` contains
    that venue with `{"<some future date>": 20}`. Then:
    - gate run 1 → exit 2, venue in `emptied`;
    - `record --ok false --deployed false` → the previous file's baseline is
      **unchanged**;
    - gate run 2 against the same database and previous file → still exit 2.
      This is the assertion that fails if `record` ever starts writing the
      baseline on a failed run.
    Repeat with the venue tagged `seasonal` in the scratch registry: exit 0 and
    the venue in `ok_empty`. Repeat with `--deployed true` on a *passing* run
    and confirm the baseline *does* move (so the guard is not a permanent veto).
12. **Retry drill**: `refresh` has no `--registry` flag — it reads
    `CINEMELB_DATA/cinemas.json`. Copy `data/` to `scratch/drill-data-retry`,
    point one `generic_html` venue's `website` at an unroutable host, then run
    with `CINEMELB_DATA=scratch/drill-data-retry`:
    `failures --since "$(cat run-start.txt)" --db scratch/drill-data-retry/cinemelb.sqlite3 --registry scratch/drill-data-retry/cinemas.json --out failed-ids.txt`,
    then `refresh --only-id <that id>` with the same `CINEMELB_DATA`, then
    `gate --retried failed-ids.txt` against the same scratch `--db` and
    `--registry`, and assert the venue appears with `first_attempt_failed: true`
    in that run's status. Passing `--db`/`--registry` explicitly is mandatory:
    without them `refresh_status.py` reads the real database, and the drill
    would pass while proving nothing.

## 7. Out of scope

- Playwright in CI; UI changes or budgets.
- Caching the IMDb bulk datasets (1.3 GB).
- Moving hosting off Cloudflare Pages Direct Upload.
- Deploy-only-when-changed optimisation (~39 deploys/month).
- Committing the database or `dist/`.
- Dependabot, `actionlint`/`zizmor` in the offline gate, branch protection.

## 8. Risks

| Risk | Mitigation |
|---|---|
| Venues block GitHub runner IPs | dry-run soak; coverage gate; `CINEMELB_DELAY`; failed venues keep previous rows when the cache is present and are flagged `stale` |
| Cache loss | bounded `--limit`, Wikidata fallback, no bulk download |
| 60-day schedule disable | daily `record` commit; **unverified** that bot commits count as activity, so the recovery is documented: `gh workflow enable refresh`. Real pushes reset the clock. |
| Secret in logs or bundle | step-scoped env; gate scans `status.json` and the bundle for the actual `OMDB_API_KEY` value; gitleaks over worktree and every commit, in the same run; push protection on |
| Cache poisoning | no PR triggers; cache written only here, on `master` |
| Third-party error text committed to a public file | `status.json` stores ids, error **classes** and a sanitised ≤160-char reason with query strings stripped; the full string stays in the run artifact (90-day retention) |
| Daily bot commits | one small file per day, suppressed when unchanged |
| npm supply chain | committed lockfile + `npm ci --ignore-scripts` |
| Actions pin drift | SHA pins with version comments, reviewed bumps |
| Old DB schema in cache | `v2` prefix, bump on schema change |
| Gate history budget (20 s) with growing history | measured 1.2 s over 54 commits; failure is loud (exit 2), not silent |

## 9. Cost

About one day of implementation. Per run: scrape 42 s cold locally, plus
enrich (≤ 2.5 min cold), export, checks and tests — well inside the 45-minute
timeout. GitHub-hosted standard runners are free for public repositories.
Cache: DB 8.3 MB + ratings 174 KB + posters 182 KB + buzz < 1 KB ≈ 9 MB.
Deploys: ~39/month against 500.

## 10. Pass-1 dispositions

| id | severity | disposition | change |
|---|---|---|---|
| G-001 | major | fixed | §1 rewritten: publication window, correct retention reading, `--fresh` measurement stated, hours-apart gap admitted |
| G-002 | major | fixed | §3 deploy step 4 compares `bundle.json` `generated` + sha256, keeps asset check |
| G-003 | major | fixed | `--env-keys`/`--scan-file` in the gate; §8 claim corrected |
| G-004 | major | fixed | `record` uses stdlib `python3`, states git identity, credentials, missing-status fallback |
| G-005 | major | fixed | `deploy/` lockfile + `npm ci --ignore-scripts`; Cloudflare secrets step-scoped |
| G-006 | minor | fixed | gate uses this run's `scrape_runs`, `status.json` uploaded with `if: always()`, resilience claim narrowed to partial outages |
| G-007 | minor | fixed | verification steps 3, 6, 7 cover cache restore and the `ok: false` drill |
| G-008 | minor | fixed | key adds `github.run_attempt`; cost lists the cached paths |
| G-009 | minor | fixed | line refs `987-1023`/`1119`, `--motion` added, guard placement stated exactly |
| G-010 | info | fixed | concurrency wording now says newer pending runs replace older ones |

## 11. Pass-2 dispositions

| id | severity | disposition | change |
|---|---|---|---|
| G-001 | major → wording | fixed | §1 no longer calls the far-date table "final rows"/"eventual programme"; the far-date set is stated as partial (640–750/day vs ~1,900 inside a week), and the cadence argument now rests on the 1–4-day row |
| G-101 | minor | fixed | `workflow_dispatch` gains a `min_ok_ratio` string input (default `0.8`); §6 step 7 drills the gate with `1.01` on a real run, noting a dry run skips `record` |

## 12. Revision 3 — 100% venue coverage

The first two review passes gated the deploy on "at least 80% of venues OK".
That is wrong for this site: a venue disappearing is a product failure whether
it is one venue or twelve. Revision 3 replaced the ratio gate with a coverage
gate, per the maintainer's directive (m00766). Revision 4 keeps the policy and
fixes the mechanism the third review broke.

- **Every active venue must be attempted every run.** The registry's
  `active: true` rows are the definition; 58 today, and the number is read from
  `data/cinemas.json`, never hardcoded.
- **Every active venue must still be accounted for.** A failed fetch is
  allowed *only* if the venue's previous rows are still in the store, which is
  the documented no-wipe behaviour (`cinemelb/scrape.py:232-240`). Those venues
  are `stale` in `status.json`. A failed fetch with no rows is `venues_missing`
  and blocks the deploy.
- **"Successful" has to be a fact, not an inference.** Revision 3 said an empty
  successful fetch is `ok=1`, but `scrape.py:218` computed `ok` from the
  presence of a note, and every adapter sets a note on an empty result. That is
  the blocker the third review found: off-season Moonlight would have been
  `ok=0`, then `missing`, then blocked every deploy. Revision 4 adds
  `AdapterOutput.error` and makes `ok = not out.error`, so an empty-but-valid
  programme is distinguishable from a broken fetch in the data itself.
- **A vanished programme is a failure; a shrinking one is not.** `emptied`
  (a date the baseline described had sessions, this run has none for that date,
  `ok=1`, not tagged `seasonal`) blocks, because it means a parser or upstream
  change ate a venue's schedule. `shrunk` (dates shared with the baseline lost
  ≥40% and ≥10 sessions) and `partial` (some day pages failed) are flagged and
  escalate through `attention`, not blocked: real programmes do change size, and
  blocking on every wobble is how a daily pipeline stops shipping.
- **One retry pass before the gate.** `failures --since` lists the venues whose
  newest run failed; a single `refresh --only-id …` invocation re-fetches
  exactly those (grouped by chain adapter, so one catalogue fetch per platform).
  The retry set is recorded so a venue that always needs two tries stays
  visible.
- **Escalation, not silence.** The gate computes each venue's `stale_streak`
  from `scrape_runs` and `record` sets `attention: true` at 3; `aged` (no
  successful run for 7 days) escalates immediately, and 3 consecutive gate
  failures escalate too.
- **The 5 inactive registry rows are not coverage.** They are documented
  non-cinemas or dormant venues (`scripts/mark_dormant.py`: rooftop, forum,
  capitol, thornbury, la-trobe). They are never scraped and never counted.
  Reactivating one is a one-line registry change, and the next run must cover
  it.
- **The escape hatch is the registry, not the workflow.** A seasonal venue is
  tagged `seasonal`; a closed venue is `active: false`. Both are reviewable
  one-line data changes. There is no exclusion list in CI, because that is how
  coverage silently drops below 100%.

Consequences for the earlier review record: the 80% threshold, the
`min_ok_ratio` dispatch input and the "Hoyts outage blocks the deploy" claim are
superseded. §10/§11 keep the pass-1/pass-2 history as it happened; §12 is the
current policy.

## 13. Revision-4 review — pass-1 dispositions

Third review (revision 3, frozen `cbc05626…c5db2`): 1 blocker, 6 majors, 1 info.

| id | severity | disposition | change |
|---|---|---|---|
| G-201 | blocker | fixed | `AdapterOutput.error` + `ok = not out.error`; the situation table in §5 (five rows after G-302); per-adapter tests. The false Moonlight claim is replaced by the mechanism that makes it true |
| G-202 | major | fixed | Gate compares each venue's per-date future counts with the committed baseline: `emptied` blocks (and, after G-301, survives a second run), `shrunk` and `partial` are flagged and escalate |
| G-203 | major | fixed | `check_bundle --coverage status.json` is the per-venue assertion; the tautological cinema-count claim is removed from §3, §5 and `check_live`; step order stated explicitly |
| G-204 | major | fixed | Cold start documented: the run writes its own cache, so coverage recovers next run; gate failures escalate via `consecutive_gate_failures` at 3; no exclusion list |
| G-205 | major | fixed | `status.json` records per-venue `last_ok_at`, `last_ok_count`, `last_future_date`; `stale_streak` is per venue; `aged` escalates at 7 days; dry runs do not touch counters |
| G-206 | major | fixed | Single gate definition in §3 step 8 (`run_screenings == 0`), referenced from §5 and the failure table; `venues_attempted` is re-described as catching a crashed/partial refresh |
| G-207 | major | fixed | Drills now run `record` for the attention flip, use `CINEMELB_DATA` for a scratch tree (there is no `--registry` on `refresh`), and add a missing-venue drill that asserts exit 2 |
| G-208 | info | fixed | `status.json` keeps ids, error classes and a sanitised ≤160-char reason with query strings stripped; full strings stay in the artifact |

Verification pass (revision 4, frozen `0e959906…a8c94a`): 7 of 8 fixed, G-202
still open through G-301 below, plus G-302..G-305. That verdict is FAIL, so the
plan is revision 5.

## 14. Revision-5 review — verification dispositions

Verification of revision 4 (frozen `0e959906…a8c94a`, 774 lines): 1 blocker,
1 major, 3 minors. All five introduced by revision 4.

| id | severity | disposition | change |
|---|---|---|---|
| G-301 | blocker | fixed | Rule 4 no longer compares against one per-venue total that a failed run can overwrite. `record` writes `--deployed true` only when the deploy job succeeded, so a gate-failed run cannot lower the baseline; and the baseline is now **per future date** (`dates: {"2026-12-16": 12}`), compared only on dates present in both runs. That also removes the rolling-window false positive (a chain's total drops daily as its window advances) and makes gradual erosion end at zero, not at a sub-threshold number. §6 drill 11 now runs the gate twice on the same data and asserts the second run still exits 2 |
| G-302 | major | fixed | The adapter table gains the missing fifth row ("no sessions because fetches failed" → `error`, rows kept) and the rule that makes it decidable: `note` requires positive evidence that a complete page was parsed and was genuinely empty. §5 now carries a per-adapter inventory of the assignment-style sites the constructor-level description missed, including `base.py:74`, `hoyts.py:92/101`, `reading.py:146/154`, `imax.py:322/327`, `lumos.py:302/308`, `sun.py:136`, `generic_html.py:535/829`; the count is corrected to 13 modules |
| G-303 | minor | fixed | One workflow-level id: `refresh --run-id "ci-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"` on both the main and retry invocations, so the retry joins the same group and 3 means 3 days. Dry runs pass a `dry-ci-…` id, skip the cache save, and are excluded from streaks/baselines by the gate. Streak is defined once (groups where the venue has a row, ordered by `MIN(id)`), and the contradictory §3 sentence is gone |
| G-304 | minor | fixed | Drill 9 now inserts a real baseline group with `n_screenings > 0`, loops gate+record three times printing `attention` (false,false,true), and states that grouping is by `MIN(id)` not `started_at`. Drill 12 passes explicit `--db`/`--registry` for every script and runs `gate --retried`. §5 states that a missing `--previous` file (or venue) means "no baseline" and is listed `new` |
| G-305 | minor | fixed | The stale `v1` sentence now says `v2`; the cache-miss row says a transient failure recovers next run but a venue that cannot be fetched from a runner blocks until its adapter/registry is fixed and escalates at 3 |

Verification pass: none left — the budget is two passes and both are used.
Remaining risk is recorded in §8 and the two unverified items (bot commits and
runner-IP blocking) are what §6's soak exists to settle.

## 15. Runner-IP blocking resolved — Australian egress proxy (2026-12-27)

The first real run (52026070204, cold cache) failed the coverage gate:
14 Village venues (`403` Cloudflare HTML from
`villagecinemas.com.au/api/algolia/sessions/hits`) and 7 Reading venues (`403`
`{"message":"Forbidden"}` from `prod-api.readingcinemas.com.au/settings/1`).
A probe workflow on the runner confirmed both block every header/UA variant
(and even the Village home page) while an Australian IP gets 200; GeoNode
proxies confirmed the block is geo-based (AU datacenter allowed, US rejected).

Fix: `egress/` is a Cloudflare Worker (`cinemelb-egress`) with a Durable
Object pinned by `locationHint: "oc"`, which executes in a Melbourne colo
regardless of caller location. It requires `X-Egress-Key`, accepts GET only,
and forwards only to Reading. `cinemelb/http.py` rewrites that host when
`CINEMELB_EGRESS_URL` (production environment variable) and
`CINEMELB_EGRESS_KEY` (production secret, mapped only on fetch steps) are set,
so local runs are unchanged. The temporary probe workflow and probe workers
(`cinemelb-alarm-test`, `cinemelb-us-caller`, `cinemelb-geo-probe`) and the
probe variable `CINEMELB_ALARM_TEST_URL` were removed.

### 15.1 Reading fixed by proxy; Village falls back to Flicks (2026-12-27)

The first CI dry run through the proxy showed Reading recovered while all 14
Village venues still got 403: the DO did run in a Melbourne colo (`cf.colo` =
`MEL`), but Village's WAF judges the visitor country from the caller, and
neither a US caller with a visitor-country header nor a no-visitor fetch from
the DO passed (TLS/403 failures). Village was dropped from the egress allowlist.

Instead, `VillageAdapter` keeps the Algolia index as its primary source and,
when that query fails and the venue has a `flicks_slug` (all 14 Village venues
do), reads Flicks' public timetable
(`https://www.flicks.com.au/cinema/sessions/<flicks_slug>/<date>/`, 14 days
from today). Flicks pages carry the same sessions, format labels (Gold Class,
Vmax, Vpremium, Drive-In, …) and Village ticket links, plus film title, rating,
director and poster; they lack captions/audio-description labels and sold-out
flags, so those stay unknown on the fallback path. A failed day page marks the
venue `partial`; all days failing is a venue error. A probe from a GitHub
runner confirmed Flicks returns 200 directly (no egress proxy needed); its
session pages are robots-allowed while `/api/*` and `/share/session/*` are not
used.
