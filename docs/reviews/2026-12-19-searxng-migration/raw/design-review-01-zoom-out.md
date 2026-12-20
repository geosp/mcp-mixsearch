# Design review · 2026-12-19-searxng-migration (phase 01, zoom-out)

Reviewed inputs: `plan.md`, `phases/01-searxng-backend.md`, `notes.md`, ADR-0001 through
ADR-0005, and the relevant current code (`config.py`, `features/web_search/*`,
`server.py`, Dockerfiles/Compose files, tests). Review is against the plan as written; findings
are rated by risk, not certainty.

## Direct answers

1. **Root cause.** Yes. The stated cause is two parallel search architectures (native engines plus
   RRF/browser fallback, duplicated provider handling and maintenance). Removing that stack and
   making SearXNG the sole backend addresses the cause rather than a symptom.

2. **Simplicity.** The overall shape is appropriately small: one async SearXNG client, filter mapping
   in `filters.py`, reuse of the existing schemas, resolver, row validation and extraction, and no
   new datastore or provider-health subsystem. The unresponsive-provider error rows are justified by
   R3/D2 rather than a future feature. Verification is mostly at the right layers (client parsing
   tests, filter unit tests, service tests), but there are important verification gaps and missing
   cases listed below (all-malformed rows, malformed-payload classification, dedup merge rules,
   localized/unusual `unresponsive_engines`, timeout wiring, and Compose/settings guarantees).
   No material duplicate testing or wrong-layer test was found in the planned layering itself.

3. **Placement.** New SearXNG code belongs beside the existing web-search modules in
   `features/web_search/searxng.py`; filter mapping belongs in `filters.py`; orchestration belongs in
   `service.py`; URL resolution/validation and extraction reuse `url_safety.py` and `row_validation.py`.
   One placement gap is that `normalize_url` currently lives in `fusion.py`, which the plan removes;
   the plan does not say where URL normalization and duplicate-merge logic go.

4. **Failure modes / data volumes.** Several gaps are listed below: all-malformed rows can become
   `empty`; malformed payload classification/retry is unspecified; duplicate merge semantics are
   missing; the unguarded SearXNG client has no stated redirect or lifecycle policy; resolving every
   raw SearXNG row (the trial saw 29–45) is not bounded before the requested limit; and there is no
   health/readiness handling for the single SearXNG service. The GET-based search step itself is
   idempotent and safe to repeat, and there is no datastore or backfill.

5. **Rollout.** The plan states no data migration and rollback to an older image, but "Deploy SearXNG
   first (Compose provides both)" is contradictory/underspecified, no readiness ordering is given,
   rollback does not say to restore legacy environment settings, and the live-Compose check can
   collide with the existing fixed-name service. Details are in the findings.

---

## Findings

### F1 · Major · All-malformed rows can be reported as legitimate `empty`

- **Location:** `plan.md:93` (R2), `plan.md:101` (R3), `phases/01-searxng-backend.md:29-35`
  (task 1.2), `phases/01-searxng-backend.md:40-47` (task 1.4), `notes.md:43-45`,
  `features/web_search/row_validation.py:37-52`, `features/web_search/service.py:686-703`.
- **Requirement / decision:** R2, R3, D1, D2.
- **Failure scenario:** SearXNG returns HTTP 200 with
  `{"results": [{"url": 123, "title": null, "content": ""}]}` (all rows structurally malformed).
  Task 1.2 says the parser should "skip malformed rows"; the parser therefore returns `results=[]`.
  The service receives no rows and treats this as a legitimate no-match: SearXNG outcome `empty`,
  `status="empty"`, successful response. R3 requires an all-invalid-rows failure to produce
  `isError` `search_failed` with a classified SearXNG outcome. A client can cache the outage as a
  no-match. If valid rows coexist with malformed rows, the skipped/malformed count is also not
  available to report.
- **Evidence:** Task 1.2 says "skip malformed rows"; R3 says "a SearXNG
  timeout/HTTP/malformed/all-invalid-rows failure ... tool returns `isError` `search_failed`";
  notes d2 says "raw rows with no accepted rows map to `error/invalid_result`". The existing
  `validate_rows` only sees `SearchResult` objects (`row_validation.py:37-52`), and the service
  checks `if results:` before choosing `empty` (`service.py:686-703`); once the parser has dropped
  malformed rows, service cannot distinguish "payload had rows but all were invalid" from a genuine
  empty result list.
- **How to expose:** Add a parser/service test with an HTTP 200 payload containing malformed rows
  and no valid row, asserting `search_failed` / SearXNG `error/invalid_result` rather than
  `status="empty"`; add a mixed payload asserting valid rows survive and the skipped count is
  observable. The parser must return a raw-row/skipped count or leave row validation to
  `validate_rows` instead of discarding all malformed rows without metadata.

### F2 · Major · Malformed SearXNG payloads have no specified classification, status, or retry behavior

- **Location:** `plan.md:93` (R2), `plan.md:101` (R3), `phases/01-searxng-backend.md:29-35` and
  `40-47` (tasks 1.2 and 1.4), `features/web_search/service.py:146-156`.
- **Requirement / decision:** R3, D6.
- **Failure scenario:** SearXNG returns HTTP 200 with a non-JSON body (for example a proxy/login
  page), or JSON such as `{"results": "not-a-list"}`. Task 1.2 says to reject these payloads, but
  does not say the client must raise a domain `SearchEngineUnexpectedResponseError` (or equivalent)
  carrying `upstream_status=200`. If `response.json()` raises `ValueError` or the client raises a
  generic exception, `_run_engine` catches it, `classify_engine_error` returns
  `execution_failed, retryable=True` (`service.py:156`), and the service retries the deterministic
  malformed response up to two attempts with no observed `upstream_status`. That contradicts R3's
  "classified SearXNG outcome and observed `upstream_status`" and produces misleading diagnostics
  and unnecessary retry traffic.
- **Evidence:** R2 requires non-JSON/non-object/invalid-`results` payloads to fail the response;
  R3 requires a classified outcome and observed upstream status; existing classification only maps
  `SearchEngineUnexpectedResponseError` to non-retryable `unexpected_response`
  (`service.py:146-147`), while arbitrary exceptions fall through to retryable `execution_failed`
  (`service.py:156`). The planned service verification names "endpoint timeout/HTTP status", but not
  malformed-payload classification.
- **How to expose:** Mock HTTP 200 non-JSON and HTTP 200 `{"results": "bad"}`. Assert the outcome
  is `error/unexpected_response`, `retryable=false`, `upstream_status=200`, the tool returns
  `search_failed`, and only one request is made. Specify the client exception contract and test it
  in `tests/test_searxng.py` or the service tests.

### F3 · Major · Country/language locale mapping is contradictory and leaves `jp`/`kr` (and `gb`) unresolved

- **Location:** `notes.md:54-60`, `features/web_search/filters.py:13-29` and `82-89`,
  `plan.md:92` (R2), `phases/01-searxng-backend.md:36-39` (task 1.3).
- **Requirement / decision:** R2, D3.
- **Failure scenario:** A caller passes `country="jp"` with no `language`. The existing map uses
  `"jp": "jp"` and `"kr": "kr"` as language values; notes d3 literally asks whether to normalize
  them to `ja`/`ko` and then says "Keep existing values". If the implementer keeps `jp`/`kr`,
  MixSearch sends invalid/unrecognized language codes rather than Japanese/Korean (SearXNG's
  language handling expects `ja`/`ko` among its language codes), yielding wrong or missing results.
  Similarly, reusing the old `region` logic (`gb` becomes `uk`, producing `uk-en`) can send
  `uk`-region locales instead of a valid `en-GB` locale. The plan says "invalid values are omitted"
  but does not define which country defaults are valid/normalized, and lists no open questions.
- **Evidence:** `notes.md:58-60` contains the unresolved "normalize to `ja`/`ko`? Keep existing
  values" discussion; `filters.py:20-21` maps `jp`/`kr` to themselves; `filters.py:87` rewrites `gb`
  to `uk`; R2 promises a valid locale such as `en`, `en-US`, `pt-BR` and omission of invalid
  values.
- **How to expose:** Parameterize task 1.3 tests over every country in `_DEFAULT_REGION_LANGUAGE`
  plus `gb`, `jp`, `kr`, an unknown country, and explicit language+country combinations; assert the
  exact SearXNG `language` parameter or omission. Resolve and record the chosen mapping in the plan
  (for example `jp -> ja`, `kr -> ko`, `gb -> en-GB`) rather than leaving it to implementation.

### F4 · Major · Deduplicating resolved URLs loses documented merge/provenance rules; `normalize_url` has no new home

- **Location:** `plan.md:84` (R1), `phases/01-searxng-backend.md:41-43` (task 1.4) and `51-54`
  (task 2.1), `notes.md:107-108`, `docs/tool-contract.md:112-113`, `docs/decision-log.md:10`,
  `features/web_search/fusion.py:41-76` and `95-111`.
- **Requirement / decision:** R1, R5, D1.
- **Failure scenario:** SearXNG returns two rows that resolve to the same canonical URL, for example
  one with `https://www.example.com/a/?utm_source=x` (engines `["A"]`, no date) and one with
  `https://example.com/a` (engines `["B"]`, `published_date="2026-01-01"`). If the new dedup step
  simply keeps the first row and drops later duplicates (a common simplest implementation), the
  result loses engine `B` from `engines` and loses the supplied date. The public contract says
  `engines` lists the engines that contributed and `published_date` is the first date any supplied;
  the current `fusion._merge` implements title/description/date selection and merges engine
  provenance (`fusion.py:95-111`). That merge code is in `fusion.py`, which task 2.1 removes, and
  the plan does not state the replacement rule or where `normalize_url` lives; notes only says to
  retain normalization/dedupe checks in focused tests.
- **Evidence:** Task 1.4 says "deduplicate resolved URLs preserving order/provenance" without
  defining which fields win and how `engines`/`published_date` merge; task 2.1 removes `fusion.py`;
  `normalize_url` exists only in `fusion.py:41-76`; `tool-contract.md:112-113` and
  `docs/decision-log.md:10` state the provenance/date guarantees.
- **How to expose:** Add a service test with two SearXNG rows that resolve to the same canonical
  URL, distinct `engines` and one supplied date; assert one result, unioned/ordered provenance, and
  the first supplied date. State the dedup/merge rule and move or explicitly replace `normalize_url`
  in the plan (for example to `row_validation.py` or `searxng.py`).

### F5 · Major · Unguarded SearXNG client has no stated redirect policy or lifecycle; SSRF/leak risk

- **Location:** `plan.md:158-162` (D4), `plan.md:104-110` (R4),
  `phases/01-searxng-backend.md:29-35` and `40-47`, `features/web_search/service.py:197-202`
  and `339-342`.
- **Requirement / decision:** R4, D4.
- **Failure scenario:** The plan requires a separate unguarded `httpx` client for
  `SEARXNG_BASE_URL` but does not say whether redirects are followed. The existing guarded client
  is constructed with `follow_redirects=True` (`service.py:198-202`); copying that pattern for the
  unguarded SearXNG client means a redirect from the configured SearXNG endpoint to
  `http://169.254.169.254/latest/meta-data/` or a private service is followed without `URLGuard`.
  That creates an SSRF path from a misconfigured/compromised/proxied SearXNG endpoint, contrary to
  R4's safety guarantee. Also, `aclose()` currently closes only `self.http_client` and the browser
  (`service.py:339-342`); the plan has no lifecycle or injection rule for a new unguarded client,
  so it can be leaked or left open at shutdown, and tests have no stated seam for a fake transport.
- **Evidence:** D4 explicitly says "separate unguarded `httpx` client"; the current client uses
  `follow_redirects=True` and a guard hook; no task mentions `follow_redirects=False`, redirect
  validation, injection, or closing the new client; R4 says URL safety must not weaken.
- **How to expose:** Add a mock-SearXNG test where a 302 points at a private/loopback/metadata host;
  assert no second request is made and the outcome is a classified failure, not fetched content.
  Specify `follow_redirects=False` (or a guarded redirect policy) and a client ownership/`aclose`
  rule, and test injection of a mock transport without real network calls.

### F6 · Major · Single SearXNG availability has no working mitigation, readiness, or health behavior

- **Location:** `plan.md:201` (Risks), `plan.md:120-126` (R6),
  `phases/01-searxng-backend.md:68-76` (task 3.1), `plan.md:203-208` (Rollout), current
  `docker/mcp/docker-compose.yml`, `docker/prod/docker-compose.yml`, `server.py:49-58`.
- **Requirement / decision:** R6, Risks item 5, Rollout.
- **Failure scenario:** `docker compose up -d` starts `mcp-mixsearch` and `searxng` together; the
  app's `/health` endpoint always returns `{"status":"healthy"}` without checking SearXNG
  (`server.py:49-58`), and the plan adds no SearXNG healthcheck, `depends_on: service_healthy`,
  restart policy, or readiness gate. During startup or a SearXNG crash, MixSearch keeps answering
  healthy and every search returns `search_failed`; orchestrators keep routing traffic. The Risk
  mitigation "diagnostics/health + rollback" does not provide availability, and "Deploy SearXNG
  first (Compose provides both)" is not an executable ordering in a single Compose start.
- **Evidence:** Risk line 201 says "SearXNG availability is a single point of failure -> diagnostics/health +
  rollback"; R6 lists no healthcheck/depends_on; task 3.1 does not add one; the health handler has
  no dependency check; current Compose files have no SearXNG service or health configuration yet.
- **How to expose:** Inspect effective Compose for a SearXNG healthcheck/readiness dependency and
  restart policy; test startup with SearXNG unavailable (or delayed) and assert MixSearch does not
  claim readiness/healthy before searches can work. Specify a concrete rollout command order and
  document that a SearXNG outage yields `search_failed` until recovered (or define the intended
  health semantics).

### F7 · Major · Resolving every raw SearXNG row before `limit` materially increases production load/latency

- **Location:** `notes.md:8`, `phases/01-searxng-backend.md:40-47` (task 1.4),
  `plan.md:195-197` (Risks), `features/web_search/service.py:437-482` and `647-649`.
- **Requirement / decision:** R1, R4; production-volume failure mode.
- **Failure scenario:** The trial recorded 29–45 raw SearXNG results versus a requested limit of at
  most 10 (`notes.md:8`). Task 1.4 orders validation/resolution before deduplication and only then
  applies `filters.limit`. With `limit=1` and 40 distinct public URLs, the service selects and
  resolves all valid rows (direct-URL guard checks are not limited by the existing
  `probe_budget=[filters.limit]`, which only bounds network probes), creating dozens of concurrent
  DNS/guard operations per search and exposing searches to the shared 5 s resolution timeout. Under
  concurrent MCP requests this multiplies outbound resolution work; slow DNS can cancel rows that
  were actually needed, reducing results even though early ranked rows were valid. The Risks item
  only mentions rejected/duplicate rows reducing results and connecting to SearXNG later.
- **Evidence:** `notes.md:8` gives the raw count; task 1.4 says resolve then deduplicate then
  `filters.limit`; current `_resolve_rows` selects all rows (`service.py:442-457`) and the probe
  budget only counts relative network probes (`service.py:447-451`, `647-649`).
- **How to expose:** Add a service test with 30–45 valid rows and `limit=5`, instrument the
  resolver/DNS calls, and assert a defined bound or lookahead (resolve enough accepted unique rows
  to satisfy the limit, with a documented cap) rather than resolving the whole page. The plan should
  choose and test that policy, including behavior when early rows are unsafe/duplicates.

### F8 · Minor · `SEARXNG_TIMEOUT_SECONDS` is not tied to the new HTTP client's timeout

- **Location:** `plan.md:166-167` (D5), `plan.md:170-174` (D6),
  `phases/01-searxng-backend.md:25-35` and `40-47`, `features/web_search/service.py:57` and
  `197-202`.
- **Requirement / decision:** D5, D6.
- **Failure scenario:** An operator sets `SEARXNG_TIMEOUT_SECONDS=30` to allow a slow SearXNG, but
  the new unguarded `httpx` client uses the library default (or the existing 15 s constant) rather
  than the configured value; requests abort at 5/15 s before the service deadline, so the setting
  is not honored. Conversely, if only the service `asyncio.wait_for` is configured, the HTTP
  client's own timeout remains a hidden second limit. Task 1.1 verifies config defaults/override and
  URL validation but task 1.2 does not state how the client receives the timeout.
- **Evidence:** The plan adds `SEARXNG_TIMEOUT_SECONDS` but no task says to pass it to
  `SearxngClient`/httpx; current code has a separate `HTTP_TIMEOUT_SECONDS = 15.0` for the guarded
  client (`service.py:57`, `198-202`) and a separate engine deadline (`service.py:190`).
- **How to expose:** Mock an HTTP handler that sleeps and assert a small configured timeout aborts
  the request and a larger configured timeout is actually honored; assert the client receives the
  configured timeout (or document that the service deadline is the sole limit and set the client
  timeout accordingly).

### F9 · Minor · `retryable=false` on unresponsive-provider rows conflicts with the existing contract table

- **Location:** `docs/tool-contract.md:86-97`, `plan.md:99` (R3), `plan.md:144-150` (D2),
  `notes.md:29-42`, `phases/01-searxng-backend.md:43-45`.
- **Requirement / decision:** R3, D2.
- **Failure scenario:** SearXNG reports `unresponsive_engines=[["google", "too many requests"]]`;
  D2/R3 require an error outcome with `error_code="rate_limited"` and `retryable=false` (because
  SearXNG supplies no retryability). The existing public contract says `rate_limited` is retryable
  and that `execution_failed`, `network_error`, and retryable `http_error` are true. A consumer
  branching on `retryable` may treat this row inconsistently, and if docs/examples are not updated
  the advertised semantic table contradicts the new payloads. The schema validator permits
  `rate_limited` + `retryable=false`, so tests may pass while docs remain stale.
- **Evidence:** `tool-contract.md:90-97` lists retryable semantics by error code; D2/R3 and
  notes d2 explicitly say all unresponsive-provider rows get `retryable=false`; task 2.3 asks for
  compatibility docs updates but does not call out this changed semantic rule.
- **How to expose:** Add a service/schema test asserting the mapped outcome for a rate-limited
  unresponsive provider (`rate_limited`, `retryable=false`, `upstream_status=null`), update the
  `tool-contract.md` table/examples and `compatibility.md` to state that SearXNG upstream rows do
  not assert retryability, and update any consumer guidance.

### F10 · Minor · Localized `unresponsive_engines` reasons make the English-only mapping fall through to `execution_failed`

- **Location:** `notes.md:22-25`, `29-39`, `plan.md:186-187` (Assumptions), `plan.md:99` (R3).
- **Requirement / decision:** R3, D2.
- **Failure scenario:** SearXNG localizes unresponsive reason buckets (notes d1 says they are
  localized fixed buckets). If a request/instance locale produces, for example, French
  "délai dépassé" or German "zu viele Anfragen", the lowercased substring mapping in notes d2
  matches none of the English patterns and classifies every such provider as `execution_failed`
  instead of `timeout`/`rate_limited`/`blocked`. Search results may still be usable, but the
  diagnostics consumers rely on are misleading for non-English locales. The plan acknowledges
  best-effort/default classification, so this is a documented limitation rather than a data
  corruption risk, but the plan should state whether non-English reasons are expected and test a
  localized example or explicitly document the degradation.
- **Evidence:** Notes d1: "reasons are localized fixed buckets" and notes d2 maps only English
  strings; Assumptions say mapping is best-effort and defaults to `execution_failed`.
- **How to expose:** Add a test with a non-English/localized reason and either map known
  translated buckets/key names or assert the documented `execution_failed` fallback; update
  docs/diagnostics guidance for non-English instances.

### F11 · Minor · Malformed `unresponsive_engines` shapes are not specified

- **Location:** `plan.md:93` (R2), `plan.md:101` (R3),
  `phases/01-searxng-backend.md:29-35` (task 1.2), `notes.md:13-14`.
- **Requirement / decision:** R2, R3.
- **Failure scenario:** SearXNG returns valid results with a malformed optional field such as
  `{"results": [...], "unresponsive_engines": "oops"}` or an entry `["engine-only"]` instead of a
  two-element pair. A naive `for engine, reason in data.get("unresponsive_engines", [])` raises
  `ValueError`; depending on where the exception is caught, the search either loses valid results
  or is classified as an endpoint failure/`internal_error` instead of handling the optional field
  according to the contract. R2 only defines malformed rows and non-object/invalid-`results`
  payloads; it does not define malformed/unresponsive metadata behavior.
- **Evidence:** Task 1.2 says to reject non-JSON/non-object/invalid-`results` payloads and expose
  `unresponsive_engines` pairs, but no requirement or test covers wrong types, missing fields, or
  malformed entries in `unresponsive_engines`; notes d1 documents the expected pair shape from the
  pinned image only.
- **How to expose:** Add tests for `unresponsive_engines` as `null`, string, dict, and malformed
  entries. Define whether a malformed optional field is ignored/skipped (preserving valid results)
  or fails the whole response with a classified `unexpected_response`; ensure no uncaught
  `ValueError` can become `internal_error`.

### F12 · Minor · Live Compose verification can disturb existing services despite R6's "untouched" guarantee

- **Location:** `phases/01-searxng-backend.md:74-76` (task 3.1), `notes.md:102-103`,
  `docker/mcp/docker-compose.yml:1-17`, `docker/prod/docker-compose.yml:1-15`, `plan.md:126` (R6).
- **Requirement / decision:** R6.
- **Failure scenario:** Both Compose files use fixed `name: mcp-mixsearch`, fixed
  `container_name: mcp-mixsearch`, and default host port 3000. Running the live verification from
  the repository as written can collide with an already-running production `mcp-mixsearch`
  container (name/port conflict) or recreate/stop the existing service. Notes d7 recommends an
  override container name/port and a separate Compose project, but task 3.1 does not require or
  describe that override, while its verification text says "live Compose starts without touching
  existing services".
- **Evidence:** Compose files lines 1-2 and `container_name`/ports; notes d7 lines 102-103:
  "Live check must avoid existing `mcp-mixsearch` container on host port 3002: use an override
  container name/port and a separate compose project." Task 3.1 does not mention using it.
- **How to expose:** Make the verification procedure explicitly use a separate project and
  unique container name/port (and any override file), and verify the existing container is not
  recreated; add that requirement to task 3.1 or its verification notes.

### F13 · Minor · Rollout/rollback does not say to restore legacy env settings or give a concrete deploy order

- **Location:** `plan.md:203-208` (Rollout & rollback), `plan.md:46-48` (What changes),
  `plan.md:164-168` (D5), `phases/01-searxng-backend.md:85-88`.
- **Requirement / decision:** R5/R6 rollout, D5.
- **Failure scenario:** The rollout says to set `SEARXNG_BASE_URL`/`SEARXNG_SECRET` and remove
  legacy settings; rollback says "older releases use legacy engines" but does not say to restore
  `BRAVE_API_KEY`, `DDGS_BACKEND`, or `ENGINE_TIMEOUT_SECONDS`. An operator rolling back to the
  previous image with only the new env leaves the old release using default DDGS and no Brave API
  key/custom engine timeout, silently changing behavior. "Deploy SearXNG first (Compose provides
  both)" also gives no command or sequence for starting/verifying SearXNG before switching
  MixSearch, and rollback does not state whether to remove the new Compose service/env.
- **Evidence:** Plan lines 205-208 say "remove legacy settings" then "rollback reverts the
  PR/image/Compose; older releases use legacy engines"; no rollback env restoration or concrete
  two-step deploy sequence is recorded. No data migration/backfill is correctly stated.
- **How to expose:** Add a short rollout procedure: retain old env values until rollback window
  closes (or restore them on rollback), start SearXNG and verify it, then deploy/restart MixSearch,
  and rollback in the reverse order including Compose/env. Verify a rollback with only the new env
  is not the documented path.

### F14 · Minor · R6 Compose/settings guarantees have no automated checks; only manual inspection is planned

- **Location:** `phases/01-searxng-backend.md:68-76`, `plan.md:120-126` (R6),
  `tests/test_docker_publish.py:88-95`.
- **Requirement / decision:** R6, R7.
- **Failure scenario:** A later change removes the digest pin, publishes a SearXNG host port,
  drops `cap_drop`/`cap_add` or the required `${SEARXNG_SECRET:?}` expansion, changes the JSON
  settings, adds a `UWSGI_*` variable, or makes the bind-mounted config world-writable. Task 3.1's
  verification is "inspect effective config" and a live run; the live run may still pass searches
  while violating privacy/pinning boundaries, and the existing `test_docker_publish.py` checks only
  that `mcp-mixsearch` has no command/volumes/working_dir. Nothing automated protects the R6
  guarantees.
- **Evidence:** `tests/test_docker_publish.py:88-95` only inspects
  `services["mcp-mixsearch"]` for absent command/volumes/working_dir; the plan adds no Compose or
  settings test, and its verification relies on manual inspect/live Compose. The plan does ask to
  add `docker/searxng/settings.yml` with specific content (JSON API, inactive flags, Granian env,
  no UWSGI, digest, no published port, secret).
- **How to expose:** Add a repository test that parses both Compose files and
  `docker/searxng/settings.yml`, asserting the pinned image digest, no `ports`/host publication for
  SearXNG, required secret expression, mcp's `SEARXNG_BASE_URL=http://searxng:8080`, JSON format,
  required `inactive:false` entries, absence of `UWSGI_*`, cap settings, and non-world-writable
  config permissions. Keep the live smoke as an additional check, not the only one.

### F15 · Minor · The "no increase in instruction tokens" guarantee has no meaningful check

- **Location:** `plan.md:117` (R5), `phases/01-searxng-backend.md:59-64` (task 2.3),
  `tests/test_discovery_contract.py:234-235`.
- **Requirement / decision:** R5.
- **Failure scenario:** Task 2.3 changes `instructions*.md` to describe SearXNG and promises "no
  increase in model instruction payload"; the only verification is a documentation checklist, and
  the sole relevant existing assertion is `len(entry["description"]) > 100`
  (`test_discovery_contract.py:234-235`). A longer instruction set can ship unnoticed, increasing
  model payload and token cost. This is a low-severity documentation/UX guarantee, but the plan
  should make it measurable rather than relying on review prose.
- **Evidence:** R5 line 117 states the guarantee; task 2.3 verify says contract/example tests pass
  and doc checklist finds no stale claims; no test compares instruction lengths/tokens.
- **How to expose:** Add a test comparing the current `instructions*.md` sizes/token estimates
  against a recorded baseline (or `<=` previous committed lengths) and fail if the payload grows;
  alternatively remove the guarantee if not essential.

---

## Nits (one line each)

- `notes.md:109-111` — Test disposition lists `tests/test_configuration_docs.py` for adaptation,
  but no such test file exists in `tests/`; the implementer may chase a nonexistent file or miss the
  actual config-doc coverage.
- `phases/01-searxng-backend.md:78-80` vs `docs/demos/README.md:5-14` — the task requires the demo
  to include "the PR link", but the demo record schema lists no PR-link field; add the field or
  clarify where the link lives.
- `plan.md:231-232` and `phases/01-searxng-backend.md:80` — the plan calls ADR-0001 superseded and
  lists `docs/adrs/` in Impact, but no task explicitly updates ADR status/README or writes the
  replacement ADR; make the ADR deliverable explicit if the project requires one.
- `notes.md:89-91` and `plan.md:25` — `SEARXNG_BASE_URL` validation says origin/base URL but only
  mentions scheme/host/no query/fragment; it does not state whether userinfo or non-root paths are
  rejected, so an input like `http://user:pass@host/base/` is not clearly defined.
- `plan.md:84` and `plan.md:184-185` — `publishedDate`/`pubdate` "verbatim or null" does not define
  empty-string or non-string values; specify fallback/null/malformed-row behavior and add a fixture.
- `plan.md:166-167` vs `plan.md:124-126` — the default `SEARXNG_BASE_URL=http://localhost:8080` is
  not reachable from a host-run MixSearch to the shipped no-host-port Compose SearXNG service;
  document that host runs need their own SearXNG or a port/network arrangement.
