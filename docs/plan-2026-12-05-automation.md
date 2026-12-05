# Plan — automated refresh + deploy on GitHub Actions (2026-12-05)

Status: revised after review pass 1 (see §10). Owner: maintainer. Repo:
`tkla1/cinemelb` (public).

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
| `scripts/refresh_status.py` | New. `gate` and `record` subcommands; stdlib only. |
| `tests/test_ratings.py` | The bulk gate skips the join and never touches the network. |
| `tests/test_security_gate.py` | `--env-keys` values are found in a scanned file; absent keys are ignored. |
| `tests/test_refresh_status.py` | New: gate arithmetic, exit code, JSON shape, change detection. |
| `SPEC.md` | D-032 (cadence + CI architecture), §12 #9 resolved. |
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
      min_ok_ratio:
        description: "Venue OK-ratio floor (raise above 1 to drill a gate failure)"
        type: string
        default: "0.8"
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
5. `uv run python -m cinemelb refresh`.
6. `uv run python scripts/refresh_status.py gate --out status.json --min-ok-ratio ${{ inputs.min_ok_ratio || '0.8' }}`
   — reads the `scrape_runs` rows written by step 5 (the rows with the latest
   `started_at` per venue), writes metrics, exits 2 when the OK ratio or this
   run's screening count fails. The file is written before the exit so step 10's
   `if: always()` upload keeps it either way.
7. `uv run python -m cinemelb ratings --limit 60` and
   `uv run python -m cinemelb posters --limit 40` with
   `CINEMELB_NO_IMDB_BULK: "1"`. `--limit` counts only new lookups
   (`cinemelb/ratings.py:2720-2725`), so a cold start costs 60 Wikidata lookups
   at the 2.5 s pace (~2.5 min) and converges over days.
8. `uv run python -m cinemelb export --out dist`.
9. The ladder in project order: `node --check cinemelb/web/app.js`,
   `check_tokens.py --coverage --literals --motion`, `check_contrast.py`,
   `check_manifest.py`, `check_bundle.py dist/data/bundle.json --titles --against-db`,
   `check_budget.py dist`, then
   `mkdir -p scratch && security_gate.py --env-keys OMDB_API_KEY --scan-file dist/data/bundle.json --scan-file status.json`,
   then `python -m unittest discover -s tests`. The gate's snapshot needs
   `scratch/` to exist (`scripts/security_gate.py:146`). `OMDB_API_KEY` is
   mapped on this step and on the ratings step, both step-scoped, because the
   verbatim scan can only look for a value that is in the environment; the gate
   reports key names and offsets, never values. Playwright is skipped: no UI
   source changes on a data run.
10. `actions/upload-artifact` for `dist/` and, with `if: always()`,
    `status.json`; `actions/cache/save` with `if: always()`.

Env for Python steps: `PYTHONUTF8: "1"`, `PYTHONIOENCODING: "utf-8"`,
`CINEMELB_NO_IMDB_BULK: "1"`. All steps run from the repo root, because
`data/ratings.json`, `data/posters.json` and `data/buzz.json` are opened by
relative path (`cinemelb/cli.py:987-1023`).

### Job 2 — `deploy`

`needs: build`, same environment, `permissions: { contents: read }`,
`timeout-minutes: 15`. Cloudflare secrets are mapped **on the deploy step only**,
never at job level.

1. Download `dist`.
2. `setup-node` 22, then `npm ci --ignore-scripts` in `deploy/` (committed
   lockfile; no registry resolution at run time).
3. `deploy/node_modules/.bin/wrangler --version` asserted to be 4.166.0 (the
   version `scripts/release.py` pins), then
   `wrangler pages deploy dist --project-name cinemelb --branch main`
   (`scripts/release.py:28-30`), one retry on failure like release.py. If
   `--ignore-scripts` ever breaks wrangler's Linux binary, drop the flag and
   record why; the lockfile stays.
4. Liveness: fetch `https://cinemelb.pages.dev/data/bundle.json?run=<run_id>`
   and compare its `generated` field and sha256 with `dist/data/bundle.json`.
   The asset-name check alone proves nothing on a data-only run: `app.js` and
   `app.css` are content-hashed but do not change when only the database did.
   Keep the asset check as a secondary assertion.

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
3. `python3 scripts/refresh_status.py record --from status.json --ok <build && deploy> --out data/refresh-status.json`.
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

For `dry_run`: `build` runs, `deploy` and `record` are skipped.

### State cache

`actions/cache/restore` + `actions/cache/save`, key
`cinemelb-state-v1-${{ github.run_id }}-${{ github.run_attempt }}`,
`restore-keys: cinemelb-state-v1-`. The attempt suffix lets a re-run save its
own copy. Paths, explicitly — never `data/` wholesale, which would restore an
older tracked registry over the checkout:

```
data/cinemelb.sqlite3
data/cinemelb.sqlite3-wal
data/cinemelb.sqlite3-shm
data/ratings.json
data/posters.json
data/buzz.json
```

The WAL files matter: `PRAGMA journal_mode=WAL` (`cinemelb/store.py:23`), and a
restore of the database alone can drop the last transactions. When the cache
misses, a guard step creates an empty database file so the path list is never
empty (a zero-byte file is the same as absent — the schema is `CREATE TABLE IF
NOT EXISTS`).

The cache is resilience, not correctness: `refresh` replaces each venue's rows
authoritatively and prunes past dates, so a cold start is safe. What the cache
buys is the documented failure path: a failed fetch keeps that venue's previous
rows (`cinemelb/scrape.py:232-240`). With the cache, a partial outage under the
20% gate still deploys those venues with yesterday's times; without it, they
would still deploy (the gate counts venues that returned data, and stale rows
do not count as OK), but the site would show the other 80% only. A Hoyts outage
is ~33/58 OK (57%), below the gate — that run deploys nothing, cache or not, and
that is intended: a chain-wide failure is a signal, not something to paper over
with a day-old programme.

Cache is written only by this workflow on `master`; PR refs never restore it.
The `v1` prefix is bumped on schema change.

### Failure policy

| Condition | Behaviour |
|---|---|
| < 80% venues OK, or this run recorded zero screenings | gate fails; no deploy; `status.json` still uploaded and recorded as `ok: false` |
| Export or a check fails | build fails; no deploy; last good site stays live; `record` writes `ok: false` |
| Deploy fails twice | Cloudflare keeps the previous deployment; `record` writes `ok: false` |
| Status push conflicts | rebase, 3 attempts, then exit 0 |
| Overlapping runs | one runs at a time; at most one waits, and a newer pending run replaces an older one |
| Cache miss | cold start, bounded by `--limit`; no bulk download |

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

`scripts/refresh_status.py` (~120 lines, stdlib):

- `gate --out PATH --min-ok-ratio F`: latest per-venue `scrape_runs` rows →
  `venues_ok`, `venues_total`, this run's screenings, store counts, failing
  adapters; exits 2 on failure, file always written.
- `record --from PATH --ok true|false --out PATH`: merges metrics, sets
  `deploy_ok`, prints `changed=true|false` by comparing `date` + `ok` with the
  file on disk.

## 6. Verification before this is called done

1. `uv run python scripts/security_gate.py` locally, including the two new tests.
2. `uvx zizmor@1.33.1 .github/workflows/refresh.yml`; record findings. Not wired
   into the offline gate in v1.
3. `gh workflow run refresh -f dry_run=true`: full scrape, no deploy, no commit.
   Read the venue table; this is the soak for GitHub runner IPs.
4. If the OK ratio is below 80%, raise `CINEMELB_DELAY` to `0.6` before the
   first real run and record which venues refuse datacenter IPs.
5. First real run: deploy succeeds; `data/refresh-status.json` appears on
   `master` with `ok: true`; the live `data/bundle.json` `generated` timestamp
   equals the artifact's.
6. Next scheduled run (07:15 or 16:00 Melbourne, not "the next day"): its
   restore step logs a hit on `cinemelb-state-v1-*`, and the scrape starts from
   the previous database.
7. Failure drill: `gh workflow run refresh -f dry_run=false -f min_ok_ratio=1.01`
   → the gate fails (no real venue set is 100%), no deploy, `record` commits
   `ok: false`, and the next success flips it back. This has to be a real run:
   `dry_run` skips `record`, so a dry run would not exercise the `ok: false`
   path.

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
| Venues block GitHub runner IPs | dry-run soak; 80% gate; `CINEMELB_DELAY`; failed venues keep previous rows when the cache is present |
| Cache loss | bounded `--limit`, Wikidata fallback, no bulk download |
| 60-day schedule disable | daily `record` commit; **unverified** that bot commits count as activity, so the recovery is documented: `gh workflow enable refresh`. Real pushes reset the clock. |
| Secret in logs or bundle | step-scoped env; gate scans `status.json` and the bundle for the actual `OMDB_API_KEY` value; gitleaks over worktree and every commit, in the same run; push protection on |
| Cache poisoning | no PR triggers; cache written only here, on `master` |
| Daily bot commits | one small file per day, suppressed when unchanged |
| npm supply chain | committed lockfile + `npm ci --ignore-scripts` |
| Actions pin drift | SHA pins with version comments, reviewed bumps |
| Old DB schema in cache | `v1` prefix, bump on schema change |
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
