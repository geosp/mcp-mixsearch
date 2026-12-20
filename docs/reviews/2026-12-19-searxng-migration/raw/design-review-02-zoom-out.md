# Design review 02 — zoom out

Plan: `docs/plans/2026-12-19-searxng-migration/plan.md`
Phase: `docs/plans/2026-12-19-searxng-migration/phases/01-searxng-backend.md`
Notes: `docs/plans/2026-12-19-searxng-migration/notes.md`
Repository revision reviewed: `d031379` (plus untracked plan files).

## Direct answers

1. **Root cause.** Yes. The stated cause is two parallel search architectures: MixSearch's engine
   protocol, parallel queries, RRF fusion, browser fallback and DDGS wrapper handling duplicate
   provider integration, aggregation, deduplication and health that SearXNG already owns. Replacing
   that stack with one SearXNG client fixes the cause rather than a symptom. No finding.

2. **Simplicity.** The overall shape is appropriately small: one HTTP client, filter mapping in
   `filters.py`, reuse of `schemas.py`, `row_validation.py`, `url_safety.py` and extraction, and no
   new datastore or health-state subsystem. The bounded lookahead (D8) is a justified production-load
   control, not a future feature. Verification is mostly at the right layer, but several checks are
   missing for public-contract ambiguities and deployment/ownership guarantees (findings below).
   No material duplicate or wrong-layer test was found, except that the proposed repository test for
   “non-world-writable files” cannot observe the declared UID-977/container ownership invariant.

3. **Placement.** Matches the existing codebase: `features/web_search/searxng.py` beside the existing
   web-search modules; filter mapping in `filters.py`; orchestration in `service.py`; canonical URL
   normalization/duplicate merge moving from `fusion.py` to `row_validation.py`; extraction, resolver
   and guard unchanged. One omission is `tests/_protocol_support.py`, which owns the protocol test
   engine fixtures and is not in the adaptation list (see finding).

4. **Failure modes / data volumes.** The GET search request is idempotent and safe to retry; endpoint
   retries are bounded; timeouts are not retried; the `limit + 10` resolution window addresses the
   29–45 raw rows seen in the trial; shared-client concurrent calls are safe. Unresolved gaps:
   R3/D2 status and retryability precedence for degraded responses is ambiguous (findings), and the
   Compose config ownership mitigation can mutate the host checkout or fail (finding). No datastore
   or backfill is introduced, so overlapping runs have no shared mutable state.

5. **Rollout.** The rollout now has a deploy order, legacy-env retention/restoration, rollback and
   no-data-migration statement, and pinned-image note. It still tells operators to start SearXNG
   before setting `SEARXNG_SECRET`, which Compose requires for interpolation (finding), and the
   config-ownership/mount mechanism is unspecified (finding). A target release/version decision for
   the breaking deployment/config migration is also missing (finding).

## Findings

### Major — R3 status rules still contradict themselves for all-invalid rows with unresponsive engines, and the timeout parenthetical is impossible as written

- **Location:** `plan.md:109-111` (R3), `notes.md:43-51` (d2), `notes.md:73-80` (d3).
- **Requirement / decision:** R3, D2, D8.
- **Failure scenario:** R3 bullet 2 says that with non-empty `unresponsive_engines` and “no usable
  results” the response is `status="partial"` with zero results and error rows. R3 bullet 3 says that
  when raw result rows all fail parsing/validation/safety, the SearXNG outcome is
  `error`/`invalid_result` (or `error`/`timeout` if resolution timed out) and, with no success/empty
  outcome, the tool returns `isError` `search_failed` with `details.reason="all_engines_failed"`.
  A payload with malformed/all-rejected result rows plus non-empty `unresponsive_engines` satisfies
  both branches, so an implementer cannot tell whether the public result is a successful `partial`
  response with zero results or an `isError` `search_failed`. The `timeout` parenthetical is also
  impossible under the condition “all fail parsing/validation/safety”: there are no valid rows left
  to time out during resolution; that branch belongs to valid rows that time out.
- **Evidence:** `plan.md:109-111`; `notes.md:45-50` gives the intended precedence (“no success/empty
  -> `search_failed`”), and `notes.md:77-80` separates resolution timeout with valid rows from
  all-invalid rows. Existing status code in `features/web_search/service.py:400-406` requires a
  success/empty outcome before it will return `partial`; `schemas.py:149-157` permits `partial` with
  zero results. Existing tests do not pin the SearXNG-specific combination:
  `tests/test_search_reliability.py:566-577` covers all-rejected rows without unresponsive engines,
  and `tests/_protocol_support.py:43-108` uses fake engines with no unresponsive-provider rows.
- **Fix / smallest check:** Split the scenarios explicitly in R3: zero raw result rows + unresponsive
  entries -> SearXNG outcome `empty` + provider error rows -> `partial` with zero results; all raw
  rows rejected (with or without unresponsive entries) -> SearXNG `error/invalid_result` and
  `search_failed`; valid rows + resolution timeout with none accepted -> SearXNG `error/timeout` and
  `search_failed`. Add a service test covering malformed rows plus a non-empty `unresponsive_engines`
  list and assert the resulting status/envelope, plus a valid-rows resolution-timeout case.

### Major — R6's UID-977 ownership guarantee is not achievable from a committed file, and the stated mitigation can chown the host checkout

- **Location:** `plan.md:133-136` (R6), `plan.md:234-235` (Risks), `notes.md:127-136` (d7),
  `phases/01-searxng-backend.md:78-89` (task 4.1).
- **Requirement / decision:** R6, D7, Risks item 3.
- **Failure scenario:** R6 requires “config files are owned by searxng (UID 977) and not
  world-writable.” `docker/searxng/settings.yml` is committed to Git, which cannot store a UID or
  owner; a checkout file is owned by the developer/deployment user. The notes describe the container
  entrypoint chowning `/etc/searxng` to `searxng:searxng` when running as root with `CHOWN`. If the
  committed directory/file is bind-mounted into `/etc/searxng`, that chown changes ownership on the
  host checkout to UID 977 (making the repository file uneditable by the checkout user), or fails if
  the bind mount is read-only/rootless. Conversely, if the file is not bind-mounted, the committed
  settings are not used. The proposed repository test asserting “non-world-writable files” can only
  see Git checkout mode bits (and those depend on the host umask); it cannot observe UID 977 or the
  bind-mount behavior. Task 4.1 does not state how `settings.yml` reaches `/etc/searxng` or whether
  the container runs as root or as `searxng`.
- **Evidence:** `plan.md:135` declares the ownership invariant; `notes.md:127-130` describes the
  entrypoint chown and the `CHOWN/SETGID/SETUID` capabilities; `phases/01-searxng-backend.md:84-89`
  lists only “non-world-writable config” and an automated file-mode test plus a live inspection, with
  no mount mode or ownership handling described. `tests/test_docker_publish.py:88-95` currently checks
  only the `mcp-mixsearch` service fields.
- **Fix / smallest check:** Specify the exact delivery mechanism and ownership model in task 4.1 —
  for example, mount a read-only single config file (or Compose config) with non-writable mode and
  run as the image's `searxng` user so no chown occurs, or copy into a named volume at container
  startup — and explicitly state that the host checkout must remain writable/owned by the deployer.
  Keep the live check inside the container for the effective file owner/mode; make the repository
  test assert the chosen mount/read-only/user configuration rather than relying on checkout mode bits.

### Minor — D2's “all carry `retryable=false`, `upstream_status=null`” is ambiguous about the primary `SearXNG` outcome

- **Location:** `plan.md:157-166` (D2), `plan.md:111` (R3), `notes.md:32-44` (d2).
- **What is wrong / risk:** D2 says to emit one primary `SearXNG` outcome plus one error outcome per
  `unresponsive_engines` entry, then says “all carry `retryable=false`, `upstream_status=null`.”
  “All” can be read as including the primary `SearXNG` outcome, but R3/R7 and the existing
  `classify_engine_error` path require a primary endpoint failure to preserve observed
  `upstream_status` and retryability (e.g. HTTP 5xx/408/429 are retryable, 403 is not; see
  `features/web_search/service.py:120-156`). A literal implementation can emit wrong public
  diagnostics for endpoint failures while `tests/test_search_reliability.py:101-133` still passes
  because it does not inspect SearXNG-mapped unresponsive rows.
- **Fix:** State explicitly that `retryable=false`/`upstream_status=null` applies only to
  SearXNG-reported upstream provider rows, while the primary `SearXNG` endpoint outcome keeps
  `classify_engine_error`'s observed status and retryability after bounded retries. Add one assertion
  for an endpoint 503 and one for a `rate_limited` unresponsive provider row.

### Minor — Rollout starts SearXNG before setting the required `SEARXNG_SECRET`

- **Location:** `plan.md:240-246` (Rollout & rollback), `phases/01-searxng-backend.md:104-106`,
  `phases/01-searxng-backend.md:83` (task 4.1).
- **What is wrong / risk:** Compose interpolates
  `SEARXNG_SECRET=${SEARXNG_SECRET:?set a deployment secret}`, which fails `docker compose up -d
  searxng` when the variable is unset. The rollout tells operators to start SearXNG and wait for
  `/healthz` first, then set `SEARXNG_BASE_URL` and `SEARXNG_SECRET`. Following the documented order
  fails before the container starts; the secret is needed by the SearXNG service, not only by
  MixSearch.
- **Fix:** Say to export/generate `SEARXNG_SECRET` before starting SearXNG, verify `/healthz`, and
  only then set MixSearch's `SEARXNG_BASE_URL` and restart MixSearch. Keep the rollback step to
  restore legacy env before redeploying the previous image.

### Minor — `result_count` post-limit semantics are not stated in R3 and conflict with the existing test/contract

- **Location:** `notes.md:47-48` (d2), `notes.md:77-78` (d3), `plan.md:108` (R3),
  `phases/01-searxng-backend.md:46-61` (task 2.2), `tests/test_service.py:272-289`.
- **What is wrong / risk:** Notes say the `SearXNG` outcome counts “accepted resolved unique results
  returned after limit” (post-truncation), while the existing `test_results_are_limited` asserts
  `result_count == 8` with `limit=3` (pre-limit accepted count). R3 only says “the SearXNG outcome
  has accepted count”; `docs/tool-contract.md` says “Accepted resolved results for `success`.”
  Two implementers can produce different public `result_count` values and face contradictory tests
  and docs; task 2.2 names adapting tests but not which semantic wins.
- **Fix:** Define `result_count` precisely in R3 (returned unique rows after limit, or pre-limit
  accepted rows), update `docs/tool-contract.md`/compatibility if it changes, and pin it with a
  service test using more accepted rows than `limit`.

### Minor — Base-URL validation verification omits path-prefix acceptance and userinfo/query/fragment rejection

- **Location:** `phases/01-searxng-backend.md:25-28` (task 1.1), `plan.md:183-189` (D5),
  `notes.md:101-106` (d5).
- **What is wrong / risk:** D5 requires an http/https base without userinfo/query/fragment, trailing
  slash trimming, and an optional path prefix. Task 1.1's verification lists only defaults, override,
  trailing slash, invalid URL and zero timeout. A validator that rejects `http://host/searxng/` or
  accepts `http://user:pass@host/` can pass all listed cases, producing a base URL that either
  breaks behind a path-prefix proxy or leaks credentials in configuration/requests. Existing config
  tests (`tests/test_service.py:505-516`) cover only the old timeout/allow-private fields.
- **Fix:** Add config tests for `http://searxng:8080/searxng/` (trimmed base plus `/search` retained),
  userinfo, query string, fragment, non-http scheme and missing host; assert the request URL in the
  SearXNG client test includes the path prefix.

### Minor — Task 2.2 omits `tests/_protocol_support.py` and the stdio protocol fixtures from the adaptation list

- **Location:** `phases/01-searxng-backend.md:55-61` (task 2.2), `notes.md:138-154` test
  disposition; `tests/_protocol_support.py:43-108,146-156`.
- **What is wrong / risk:** `test_protocol_compliance.py` imports `_protocol_support.py`, which
  constructs `WebSearchService(..., engines=[...], fallback_engine=...)` and builds the protocol
  scenarios. Removing the engine/fallback injection and adapting only `test_protocol_compliance.py`
  leaves the protocol tests and spawned stdio servers (`tests/protocol_stdio_eager.py`,
  `tests/protocol_stdio_dynamic.py`) broken at the same time as the atomic task; task 2.2's
  verification says `uv run pytest` must pass. The implementer must discover the omitted file rather
  than following the plan's list.
- **Fix:** Add `tests/_protocol_support.py` (and note the stdio wrappers) to the task 2.2 adaptation
  list and the notes test disposition, and state the replacement controlled-seam approach for fake
  SearXNG responses.

### Minor — Task 4.1's automated Compose assertions omit healthcheck, dependency readiness, logging bounds and no-Valkey checks

- **Location:** `phases/01-searxng-backend.md:78-89` (task 4.1), `plan.md:133-135` (R6),
  `tests/test_docker_publish.py:88-95`.
- **What is wrong / risk:** The task action adds `/healthz`, `depends_on: service_healthy`, logging
  limits and “no Valkey,” but the automated test list asserts only digest, no SearXNG ports, secret
  interpolation, endpoint env, JSON format, inactive flags, no UWSGI, caps and file mode. A later
  edit can remove the healthcheck or dependency condition, leave logging unbounded, or add a
  Redis/Valkey service while every listed automated check and the live smoke test still pass. The
  live run only observes a healthy stack and cannot prove the readiness/logging invariants.
- **Fix:** Extend the automated Compose/settings assertions to cover the SearXNG healthcheck command
  and `/healthz`, `depends_on: searxng: condition: service_healthy`, bounded logging options, and the
  absence of a Valkey/Redis service or volume; keep the live inspection for effective runtime state.

### Minor — Redirect responses are required to be classified as endpoint failures, but task 1.2 verification only says “redirects not followed”

- **Location:** `plan.md:119` (R4), `notes.md:84-95` (d4),
  `phases/01-searxng-backend.md:29-37` (task 1.2), `features/web_search/service.py:120-156`.
- **What is wrong / risk:** With `follow_redirects=False`, a 302 response is returned to the client;
  unless the client rejects non-2xx status or classifies it, a 302 with a JSON body can be parsed as a
  successful search. The plan requires the redirect to be “classified as an endpoint failure and
  never followed,” but the task 1.2 verification only names “redirects not followed.” Existing
  classification tests (`tests/test_search_reliability.py:101-133`) cover only 4xx/5xx statuses and
  `tests/test_search_reliability.py:317-360` cover resolver redirects, not the SearXNG endpoint.
- **Fix:** Add a client/service test returning 302 with `Location` and a JSON result body, asserting
  exactly one request, no request to `Location`, and outcome `error`/`unexpected_response` (or the
  documented endpoint failure code) with observed `upstream_status=302`.

### Minor — No target release version is decided for the breaking deployment/config migration

- **Location:** `plan.md:47-53` (What changes), `plan.md:128` (R5), `plan.md:141` (R7),
  `phases/01-searxng-backend.md:68-74` (task 3.2); `docs/compatibility.md:7-14`;
  `tests/test_discovery_contract.py:325-328`.
- **What is wrong / risk:** The plan marks configuration and behavior as breaking (removed env vars,
  always `not_configured` fallback, changed `engines` labels, unresponsive `retryable=false`), but no
  plan section or task says whether this ships as `4.0.1`, `4.1.0`, `5.0.0`, or under `Unreleased`
  without a bump. Existing tests pin `mcp-mixsearch` version `4.0.0` and
  `docs/tool-contract.md` heading `Version **4.0.0**`; `docs/compatibility.md` has a release-pairing
  table. Without a decision, docs, changelog, compatibility and version assertions can be left
  contradicting the breaking migration.
- **Fix:** Add a Decision/task recording the target version (or explicitly keeping the release
  unreleased at a named version), update `pyproject.toml`, compatibility table and version
  assertions in task 3.2/5.1.

## Nits (one line each)

- `phases/01-searxng-backend.md:27` — Task 1.1 says “keep legacy config fields until task 1.3,” but there is no task 1.3; legacy removal is in Task 2.2.
- `notes.md:136` — says the existing `mcp-mixsearch` runs on port `302`, but checked-in `.env` files use `MCP_HOST_PORT=3002`.
- `plan.md:136` — R6 says starting local/prod Compose leaves existing running services untouched, but both Compose files have fixed project/container names and the new `depends_on`/env will recreate MixSearch; scope that guarantee to the separate live-verification project.
