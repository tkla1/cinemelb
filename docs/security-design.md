# Security design — cinemelb

Companion to `SPEC.md` and `docs/security-review-2026-11-26.md`. This is the durable
design: the invariants that make the app safe to extend, where they are enforced, and the
check that fails when someone removes them. Read this before adding a renderer, an adapter,
or a new output format.

## 1. What is trusted

| Input | Trust | Why |
|---|---|---|
| Scraped cinema/film/session text and URLs | **untrusted** | any third-party site, any listing, can say anything |
| Poster and rating APIs (OMDb/TMDB/IMDb datasets) | semi-trusted | values still validated by type/range before export |
| Operator arguments (`--out`, `--db`, `--host`, `--near`) | trusted for intent, untrusted for safety | a typo must not delete a directory or expose a port |
| `.env` keys | secret | never logged, never exported, never sent to the browser |
| The app's own generated HTML/JSON | trusted structure | but it embeds the untrusted values above |

Deployment: single-user CLI; a loopback-only read-only HTTP UI; a static SPA and a
single-file map that may be **hosted or shared**. A defect that only exposes public
showtime data on loopback is low; a defect that executes script in a shared artefact, or
deletes the operator's files, is not.

## 2. The four output contexts

Every security defect in the 2026 review was one of these four going wrong. There are no
other sinks.

| Context | Control | Enforced by | Test |
|---|---|---|---|
| Terminal / table | strip C0+C1, no rich markup from data | `sanitize.clean_text`, `Text(...)`, `markup_escape` | `tests/test_security.py::TestCliOutput` |
| HTML text and attributes | `html.escape(..., quote=True)` | `serve._esc`, `mapview` `esc()` | existing server XSS test |
| `href` / `src` | scheme allowlist `http(s)` only | `sanitize.safe_href` at **export** and in `mapview`/`app.js` | `TestSanitize`, `TestMapExport` |
| Inline `<script>` JSON | escape `<`, `>`, `&`, U+2028/9 | `sanitize.json_for_script` | `TestMapExport` |

Rule: a value may enter a context only through that context's helper. `json.dumps` is not
an HTML escaper; `esc()` is not a URL validator; stripping HTML tags is not sanitisation.

## 3. Invariants

| id | Invariant | Where | Check |
|---|---|---|---|
| INV-1 | Scraped text cannot carry control characters into any output | `models.__post_init__` (ingest) + `cli._cells`/`_safe` (render) | `test_scraped_control_characters_never_enter_the_model`, `test_scraped_escapes_do_not_reach_the_terminal` |
| INV-2 | No scraped string closes the map's inline script | `mapview.render` via `json_for_script` | `test_render_escapes_the_inline_payload`, `check_security.py` |
| INV-3 | Only `http(s)` URLs enter the bundle or an `href`/`src` | `export.build_bundle`, `mapview._venue_payload`, `app.js safeHref` | `test_safe_href_scheme_allowlist`, `test_render_drops_javascript_ticket_urls`, `prove_bundle.py` |
| INV-4 | `export` never deletes a directory it did not create | `export._guard_out` + marker + temp rename | `TestExportGuard` (4 cases) |
| INV-5 | The loopback server answers only loopback `Host` names | `serve._Server.allowed_hosts` | `TestServer` (421/200) |
| INV-6 | No exception text, path or SQL reaches a browser | `serve._Handler.do_GET` (ref + stderr) | `test_500_does_not_echo_the_exception` |
| INV-7 | Every external asset is version-pinned with SRI | `mapview` template | `test_cdn_assets_have_integrity`, `sri.js` browser check |
| INV-8 | Secrets never enter the repo, bundle, logs or URLs | `.gitignore`, `scripts/security_gate.py` (gitleaks), `scripts/audit_secrets.py` | `security_gate.py` (worktree + every commit) |
| INV-9 | The server is read-only and GET-only | `serve._App.handle` routes | `TestServer` (POST 501, no write route) |
| INV-10 | All SQL values are parameters | `store`/`query` | code review; `scripts/check_security.py` does not cover it |

## 4. Trust boundaries and the rules that cross them

**Scrape → store.** Adapters hand `Cinema`/`Film`/`Screening` objects. Their
`__post_init__` strips control characters; nothing downstream sees raw ESC/BEL/CR. Length
and type validation stays in the adapters and in `export._validate`.

**Store → HTML.** Two servers of HTML: `serve.py` (escaped, scheme-checked, read-only) and
`mapview.py` (script JSON). They deliberately share `sanitize`, so a fix lands once.

**Store → bundle → browser.** `build_bundle` is the boundary: URLs are filtered there, so a
missed renderer cannot reintroduce a `javascript:` link. The SPA still filters again
(`safeHref`), because bundles can be edited by hand.

**Browser → Maps.** The travel ETA links are the one href the browser synthesizes itself: a
fixed `https://www.google.com/maps/dir/?api=1` template with a numeric destination
(`cinemas[i][6], [7]`) and a literal mode, then `safeHref`. No bundle string is interpolated
into it, and no origin is carried.

**Process → filesystem.** Reads: registry, SQLite, caches. Writes: scrape cache, ratings,
posters, `export` output, `map` output. The only destructive operation is `export`'s
replacement of `--out`, now guarded by a marker, a root/ancestor refusal, a temp build and
`--force`.

**Process → network.** Literal hosts only (cinema sites, OMDb/TMDB, Nominatim, unpkg for the
map). No user-supplied URL is fetched. `verify=False` is banned.

**Browser → localhost.** Loopback bind by default, `Host` allowlist on loopback, GET-only,
no credentials, no state change. A hostile page that rebinds gets 421.

## 5. Adding a new renderer or output format

1. Name the context: terminal, HTML text/attribute, URL, or inline script.
2. Use the corresponding helper; do not hand-roll an escape.
3. If it is a new context (CSV, PDF, header, log), add a helper to `sanitize.py` **and** a
   test in `tests/test_security.py` first.
4. If it emits a new file, decide whether that file is shared. If yes, it gets the same
   URL/script treatment as the map and is added to `CHECKS` in `scripts/check_security.py`.
5. Run `uv run python scripts/security_gate.py`; it fails on the old patterns, leaked
   secrets, and the Python/JS sinks.

Exported static pages (D-056) use this rule: bundle text is escaped with
`html.escape` for HTML text/attributes (`_esc`), JSON-LD is serialised with
`json_for_script`, and external URLs are filtered through `safe_href` (`_safe_url`).
They are public generated files, not per-user output; `tests/test_seo.py` carries the
hostile-text and unsafe-URL fixture, and `check_security.py` requires the helpers to
remain in `export.py`.

## 6. Adding a new adapter

- Return model objects; do not write SQL or HTML.
- Validate types, ranges and lengths before returning (the store trusts the model layer).
- Never fetch a URL taken from the page being parsed without an allowlist; prefer literal
  hosts and path templates.
- Cap response size and time (`Http` does timeout/retry; add a content-length cap when the
  platform allows).
- Add a fixture with hostile title/URL text to `tests/test_adapters.py` where the parser is
  non-trivial.

## 7. Verification

```text
uv run python scripts/security_gate.py          # one offline gate (about 1s)
uv run python -m unittest tests.test_security -v # behavioural invariants
node --check cinemelb/web/app.js
uv run python tests/ui/layout.py
uv run python scripts/check_bundle.py --against-db
```

The gate runs gitleaks (worktree and every commit), ruff's S-rules, the three reviewed JS
sinks, the static invariants below, the lock contract and the exported bundle. It exits 2
rather than pass when a scanner cannot run.

The review's executable witnesses remain in `scratch/review/prove_*.py` and flip from fail
to pass; they are scratch, not a CI dependency.

## 8. Residual risks (accepted or open)

- **No CSP** on the generated map or the SPA. The map is a single inline-script document;
  adding a hash/nonce is a build change with its own decision. The SPA's Cloudflare
  `_headers` sets nosniff and referrer policy only.
- **Poster images** are third-party; a hostile image is a browser-parser risk, not a script
  risk in an `<img>`, and `referrerpolicy="no-referrer"` is set in the SPA.
- **Localhost UI has no authentication.** Accepted: it serves public data and changes
  nothing. Do not bind it to a LAN without understanding that.
- **`scratch/` is gitignored** and may contain live proof data; never publish it.
- **First-party scraping** is a legal/ToS question tracked in `docs/api-reference/`, not a
  security control.
- **The ratings pickle cache** is written by this process and read with `pickle.load`; it is
  trusted local state, not untrusted input (annotated `S301`). Moving it to JSON would remove
  the sink if the cache ever becomes shareable.
- **Dependency CVEs are not in the offline gate.** Advisory lookups need current data from
  OSV/PyPI; run `uvx pip-audit` or an OSV scan as the online companion. The gate stays
  deterministic and quick.

## 9. The security gate

One command, offline, about a second:

```text
uv run python scripts/security_gate.py
```

| Layer | Tool | Why this one |
|---|---|---|
| Secrets, worktree | `gitleaks dir` over a snapshot of publishable files | maintained rules and entropy checks, redacted output |
| Secrets, history | `gitleaks git` plus a verbatim `.env` value check | every reachable commit; local values cannot be a generic rule |
| Python SAST | `ruff check --select S102,S301,S307,S501,S506,S602,S605,S608` | the flake8-bandit rules in a fast Rust binary |
| JS sinks | `eval`, `new Function`, `document.write` | semgrep's Windows build fails on the system certificate store; these are the three JS sinks the review found |
| Project invariants | `check_security.py` | no off-the-shelf rule knows the map/href/SRI/export/Host controls |
| Supply chain | structural `uv.lock` check | deterministic; advisory lookups need network |

Rejected: hand-maintained secret regexes (gitleaks is broader and updated); bandit as a
project dependency (the venv binary hung here; ruff implements the same S-rules); semgrep
CLI (TLS failure); pip-audit/OSV inside the fast gate (network, non-deterministic);
pre-commit only (bypassable).

Prerequisites: gitleaks 8.28+ (the `dir` command) and ruff, installed as persistent tools.
gitleaks scans every reachable commit; `scripts/audit_secrets.py` remains the deeper audit
for unreachable objects and local ignored files. The gate checks the operator's `.env`
values verbatim in the worktree and in every object, which no generic rule can do.

## 10. CI trust boundary (2026-12-26, D-035)

**Untrusted inputs.** Scraped venue pages, ratings sources, seat-map responses and
Flicks chart pages are untrusted data that become SQLite rows and then bundle JSON. They
are parsed by adapters (sanitized at the sink as in §2–§5), validated again by
`export._validate` / `check_bundle.py`, and never interpolated into shell commands or
workflow expressions. Availability seat counts are integers from known ticket hosts; a
malformed response counts as unknown and never changes a ticket link.

**Workflow trust.** GitHub Actions runs repository code on hosted `ubuntu-latest`
runners. `refresh.yml`, `availability.yml` and `deploy.yml` start from
`permissions: {}`, grant
`contents: read` to build/deploy jobs and `contents: write` only to `record`; they use the
`refresh` `concurrency` group so only one refresh-class run mutates caches/deploys, and
pin every external action to a full commit SHA. The Cloudflare API token and account id
are step-scoped secrets mapped only on the deploy step — not exported to scrape, test or
record steps. `deploy.yml` runs on pushes to `master` only: it restores cached state
read-only, fails when `data/cinemelb.sqlite3` is absent, exports and runs the T1 checks
before its deploy job; it never runs `cinemelb refresh` or `cinemelb availability`,
coverage gates or status/cache writes. Third-party scanners (`gitleaks`, `ruff`) are
version-pinned release binaries/wheels, installed outside the app venv. `GITHUB_OUTPUT`
is written only with fixed keys and computed/escaped values; no untrusted page text
reaches it.

**Egress proxy (2026-12-27; FoMo allowlisted 2026-12-31).** To reach Reading
and FoMo's API, which 403 non-Australian IPs, `cinemelb/http.py` rewrites those
hosts through `egress/` (`cinemelb-egress`, a Worker with a Durable Object
pinned to Oceania). The worker requires `X-Egress-Key` (Cloudflare secret
`EGRESS_KEY`), accepts GET only, forwards only to the fixed Reading and FoMo
origins, and returns the upstream status/body. The matching GitHub secret
`CINEMELB_EGRESS_KEY` is mapped only on the refresh and availability fetch
steps (the URL is the non-secret `CINEMELB_EGRESS_URL` environment variable);
it is not exported to deploy, test or record steps, and the proxy cannot reach
any other host. Village is not proxied: its WAF still 403s the worker because
the visitor-country signal follows the caller. The Village adapter instead
falls back to Flicks' public timetable on a direct, unauthenticated GET
(`https://www.flicks.com.au/cinema/sessions/<slug>/<date>/`, robots-allowed
path), which carries no user data and needs no new secret.

**Caches.** GitHub Actions caches are keyed by a committed schema prefix and run identity
(`cinemelb-state-v2-<run_id>-<attempt>`, `cinemelb-avail-v1-<run_id>-<attempt>`) with
newest-first restore keys, and are restored only by the same-repository workflows. The hourly availability workflow restores
the refresh state with an exact restore key and restores/updates only
`data/availability.json`; it never writes `data/refresh-status.json` or the refresh state
cache. `deploy.yml` restores both caches read-only and never saves a cache; it selects
the fresher restored `data/availability.json` (the state cache's copy or the dedicated
availability cache's copy) with the repository's `scripts/pick_availability.py`, then
fails without a cached scrape database, and its deploy job still requires its build
job's T1 checks. Caches can speed a rebuild but cannot bypass the bundle validation,
security gate, budget check or unit suite — every deploy job depends on them.

**Deploy integrity.** Deploys go through pinned Wrangler 4.166.0 only from `main` and only
after the security gate, `check_bundle.py`, budget and unit checks pass. The deploy-only
`.github/workflows/deploy.yml` publishes code from cached scrape state without running
`refresh` or `availability`, and uses the same pinned Wrangler and production-scoped
Cloudflare secrets; both deploy paths run `scripts/check_live.py`. The hourly job
runs `scripts/check_noop.py` (canonical bundle minus top-level `generated`) and skips the
deploy when nothing changed; after a deploy, `scripts/check_live.py` verifies the live
hashed assets before the job succeeds. A failed coverage gate (an active venue not
attempted, a missing programme without an `ok_empty` note, zero scraped sessions, or an
emptied programme) blocks deploy, and `check_bundle.py --coverage` re-checks that every
active venue is present in the exported bundle.
