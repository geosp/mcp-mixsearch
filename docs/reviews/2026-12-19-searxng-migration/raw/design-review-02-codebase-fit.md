# Design review 02 — codebase fit

Plan: `docs/plans/2026-12-19-searxng-migration/plan.md`
Phase under review: `docs/plans/2026-12-19-searxng-migration/phases/01-searxng-backend.md`
Notes: `docs/plans/2026-12-19-searxng-migration/notes.md`
Repository revision reviewed: `d031379` (plus the untracked plan/review files).

## Findings

### Major — R3's zero-result/unresponsive scenarios and all-malformed timeout branch are mutually inconsistent

**Location:** `plan.md`, R3, lines 109–111.

**What is wrong:** R3 states:

- with usable results and non-empty `unresponsive_engines`, `status="partial"`, but "with no usable results, then `status="partial"` with zero results and error rows";
- and separately, "Given raw result rows that all fail parsing/validation/safety, when none is accepted, then the SearXNG outcome is `error`/`invalid_result` (or `error`/`timeout` if resolution timed out with valid rows)".

The timeout parenthetical is impossible under the stated condition: if every raw row failed parsing/validation/safety, there are no valid rows that can time out during resolution. More importantly, a response with non-empty `unresponsive_engines` and raw rows that all fail parsing/validation/safety satisfies both the "partial with zero results and error rows" branch and the "no success/empty outcome -> `search_failed`" branch, yet the plan gives no precedence. The existing status rules take the opposite branch from an invalid-result SearXNG outcome (`service.py:400-406`) and the response schema allows `partial` with zero results (`schemas.py:149-157`), so a builder can implement two different public status/error envelopes without contradicting the written scenario.

**Evidence:** `plan.md:109-111`; `notes.md:45-50` (top-level status rule: "no success/empty -> `search_failed`"; raw result rows with no accepted rows -> `invalid_result` or `timeout`); `features/web_search/service.py:400-406`; `features/web_search/schemas.py:149-157`.

**Fix:** Split the scenarios explicitly: zero raw results + unresponsive -> SearXNG `empty` outcome plus provider errors and `partial`; valid rows + resolution timeout -> `error`/`timeout`; all raw rows rejected with no unresponsive engines -> `error`/`invalid_result`; all rows rejected with unresponsive engines -> state whether `search_failed` wins (per notes.md:45-50) or `partial` wins, and make the Given/When/Then match that precedence.

### Minor — D2's "all carry `retryable=false`, `upstream_status=null`" is ambiguous about the primary SearXNG outcome

**Location:** `plan.md`, D2, lines 159–165; R3 line 111; R7 line 141.

**What is wrong:** D2 says "Emit one primary `SearXNG` outcome plus one error outcome per `unresponsive_engines` entry ...; all carry `retryable=false`, `upstream_status=null`". The antecedent of "all" can be read as including the primary `SearXNG` outcome, but R3/D6/R7 keep observed `upstream_status` and endpoint retryability for endpoint failures; the existing classifier returns `retryable=true`/observed status for `httpx` HTTP 5xx, 408, 429 and network errors (`service.py:120-156`). A builder following D2 literally would record false/null for the primary endpoint-failure outcome and contradict R3/R7 and the existing retry contract.

**Evidence:** `plan.md:162-165`; `plan.md:111`; `plan.md:141`; `features/web_search/service.py:120-156`; `docs/tool-contract.md:56-58,86-97`.

**Fix:** State explicitly that "all carry `retryable=false`, `upstream_status=null`" applies only to unresponsive-provider error rows, while a primary `SearXNG` endpoint failure keeps `classify_engine_error`'s observed `error_code`/`upstream_status` and retryability after bounded retries.

### Minor — Task 1.1 references a nonexistent task 1.3

**Location:** `phases/01-searxng-backend.md`, Task 1.1, lines 25–28.

**What is wrong:** Task 1.1 says "keep legacy config fields until task 1.3". The phase has no task 1.3; tasks are 1.1, 1.2, 2.1, 2.2, 3.1, 3.2, 4.1, 5.1. Legacy config removal is actually in Task 2.2 (`phases/01-searxng-backend.md:52-54`). The dangling reference makes the intended green-tree sequencing unclear.

**Evidence:** `phases/01-searxng-backend.md:27`, `:46-61`; only task list headings at lines 25, 29, 41, 46, 65, 68, 78.

**Fix:** Change the reference to Task 2.2 (or remove the reference and state that legacy fields remain until the atomic removal task).

### Minor — Task 2.2 and notes omit `tests/_protocol_support.py`, where the protocol engine fixtures actually live

**Location:** `phases/01-searxng-backend.md`, Task 2.2, lines 55–61; `notes.md`, lines 140–146.

**What is wrong:** Task 2.2 lists `test_protocol_compliance.py` among files to adapt, but that test obtains its service from `tests/_protocol_support.py`, which builds `WebSearchService(... engines=[_ProtocolEngine(...)], fallback_engine=...)` (`tests/_protocol_support.py:146-156`, `:43-108`). Notes says "Keep ... `test_protocol_compliance.py` (adapt fixtures if service injection changes)" but does not name `_protocol_support.py` (or the `protocol_stdio_*.py` entry points). Removing the engine/fallback injection without updating `_protocol_support.py` breaks the protocol tests and spawned stdio servers immediately.

**Evidence:** `tests/_protocol_support.py:43-108,146-156`; `tests/protocol_stdio_eager.py:7`; `tests/protocol_stdio_dynamic.py:7`; `phases/01-searxng-backend.md:55-58`; `notes.md:140-146`.

**Fix:** Add `tests/_protocol_support.py` (and note the stdio wrappers) to Task 2.2's adaptation list and the notes test disposition; state the replacement test seam for controlled SearXNG responses.

### Minor — R5's "config help" requirement is not assigned to any documentation task, leaving `config.py`'s legacy environment help stale

**Location:** `plan.md`, R5, line 128; `phases/01-searxng-backend.md`, Task 3.2, lines 68–74.

**What is wrong:** R5 requires "README, `.env.example`, config help, changelog and compatibility" to explain migration, but Task 3.2 lists only `docs/tool-contract.md`, `docs/compatibility.md`, examples, `README.md`, `.env.example`, `CHANGELOG.md` and `docs/decision-log.md`. `WebSearchConfig` itself still documents the removed variables in its docstring and Field descriptions (`config.py:20-21` lists `BRAVE_API_KEY`, `DDGS_BACKEND`, `ENGINE_TIMEOUT_SECONDS`; `:26-42` describes Brave/ddgs/parallel timeout). Removing the fields in Task 2.2 does not by itself remove stale config help.

**Evidence:** `config.py:20-21,26-42`; `plan.md:128`; `phases/01-searxng-backend.md:68-74`; `notes.md:99-107`.

**Fix:** Add `config.py`'s `WebSearchConfig` docstring and Field descriptions to Task 1.1/Task 3.2 and verify no legacy env names remain in config help.

### Minor — Task 3.2's stale-claim checklist does not exempt historical changelog/compatibility/decision-log entries

**Location:** `phases/01-searxng-backend.md`, Task 3.2, lines 72–74.

**What is wrong:** The verify step says "current user-facing docs have no stale DDGS/Brave/RRF claims (historical accepted ADRs/plans/demos remain untouched)". Historical sections of files Task 3.2 itself edits legitimately contain those terms: `CHANGELOG.md:147-165,177` (1.1.0/1.0.0 entries), `docs/compatibility.md:42-45,107` (4.0.0/3.0.0 history), and `docs/decision-log.md:19` (2026-11-17 fused-engine decision). A literal grep over those "current user-facing docs" either fails or invites rewriting release history, while the exception names only accepted ADRs, plans and demos.

**Evidence:** `CHANGELOG.md:147-165`; `docs/compatibility.md:26-45,107`; `docs/decision-log.md:19`; `phases/01-searxng-backend.md:72-74`.

**Fix:** Scope the check to current sections and explicitly exempt historical entries in `CHANGELOG.md`, `docs/compatibility.md` and `docs/decision-log.md`, in addition to accepted ADRs/plans/demos.

### Minor — Task 4.1's automated Compose assertions omit healthcheck, dependency readiness, bounded logging and no-Valkey guarantees

**Location:** `phases/01-searxng-backend.md`, Task 4.1, lines 78–89; `plan.md`, R6, lines 133–136.

**What is wrong:** Task 4.1's action includes `healthcheck /healthz`, `depends_on: service_healthy`, logging limits and no Valkey (R6), but its automated test list asserts only digest, no ports, secret interpolation, endpoint env, JSON format, inactive flags, no UWSGI, caps and non-world-writable files. The existing Compose test (`tests/test_docker_publish.py:88-95`) only checks that `mcp-mixsearch` has no `command`, `volumes` or `working_dir`. A builder could omit the healthcheck, `depends_on`, logging limits or add an extra datastore and still satisfy the listed automated checks; the "live effective-config inspection" is manual and not specified as checking these invariants.

**Evidence:** `plan.md:133-135`; `phases/01-searxng-backend.md:84-89`; `tests/test_docker_publish.py:88-95`; `notes.md:131-135`.

**Fix:** Add explicit YAML assertions for `/healthz` healthcheck, `depends_on: searxng: condition: service_healthy`, `logging` options bounded (e.g. `max-size`/`max-file`), and no Valkey/Redis service or volume; include them in the Task 4.1 verify list.

### Minor — Base URL validation scenarios in Task 1.1 do not cover optional path prefixes or userinfo/query/fragment

**Location:** `phases/01-searxng-backend.md`, Task 1.1, lines 25–28; `plan.md`, D5, lines 185–189; `notes.md`, lines 101–104.

**What is wrong:** D5 requires an http/https base with no userinfo/query/fragment, trailing-slash trimming and an optional path prefix; Task 1.1's verification names defaults, override, trailing slash, invalid URL and zero timeout, but not acceptance of a path-prefix base or rejection of userinfo/query/fragment. The existing config tests only cover the old timeout/allow-private fields (`tests/test_service.py:505-516`); no existing test exercises the new URL validator. A validator that rejects path prefixes or accepts query/userinfo can pass the listed tests.

**Evidence:** `plan.md:185-189`; `notes.md:101-104`; `phases/01-searxng-backend.md:25-28`; `tests/test_service.py:505-516`.

**Fix:** Add env/config cases for `http://searxng:8080/searxng/` (assert trimmed base + `/search`), userinfo, query, fragment, non-http scheme and missing host; assert request URL keeps the path prefix.

### Minor — Rollout sets `SEARXNG_SECRET` after starting SearXNG, but Compose requires it before interpolation

**Location:** `plan.md`, Rollout & rollback, lines 242–246; `phases/01-searxng-backend.md`, Rollout, lines 104–106 and Task 4.1, line 83.

**What is wrong:** Compose interpolation in Task 4.1 is `SEARXNG_SECRET=${SEARXNG_SECRET:?set a deployment secret}`, which fails when `SEARXNG_SECRET` is unset. Both rollout sections say to start SearXNG (`docker compose up -d searxng`) and wait for `/healthz` before setting `SEARXNG_SECRET`; following that literal order fails before the container starts. The secret is needed for the SearXNG container, not only for MixSearch.

**Evidence:** `phases/01-searxng-backend.md:83`; `plan.md:242-246`; `phases/01-searxng-backend.md:104-106`.

**Fix:** Set/export `SEARXNG_SECRET` before `docker compose up -d searxng`; keep `SEARXNG_BASE_URL` as the MixSearch deployment setting after SearXNG is healthy.

### Minor — `result_count` semantics change from pre-limit to post-limit is not stated in the plan or assigned to a test/doc update

**Location:** `notes.md`, d2/d3, lines 47–48 and 77–78; `plan.md`, R3, line 108; `phases/01-searxng-backend.md`, Task 2.2, lines 46–61.

**What is wrong:** Notes say the SearXNG outcome "counts accepted resolved unique results returned after limit" and "accepted count reports returned rows" (post-truncation), while the existing test `test_results_are_limited` expects `result_count` to be the pre-limit accepted count (8 with limit 3) (`tests/test_service.py:272-289`) and `docs/tool-contract.md:55` only says "Accepted resolved results for `success`". R3 says "the SearXNG outcome has accepted count" without resolving the meaning; Task 2.2 mentions "limit truncation" and adapting tests but never names this semantic change. A builder can implement either count and adapt the test/documentation inconsistently.

**Evidence:** `notes.md:47-48,77-78`; `tests/test_service.py:272-289`; `docs/tool-contract.md:55`; `plan.md:108`; `phases/01-searxng-backend.md:46-61`.

**Fix:** State the exact `result_count` definition (pre- or post-limit/unique) in R3, update `docs/tool-contract.md` and compatibility if it changes, and name the test assertion that pins it.

### Minor — No release version or version-bump decision is given for a breaking config/behavior migration

**Location:** `plan.md`, R7/Rollout/task 3.2; `docs/compatibility.md`, lines 9–14; `tests/test_discovery_contract.py`, lines 325–328.

**What is wrong:** The plan marks the migration **BREAKING (deployment/config)** and changes visible behavior (engine labels, fallback always `not_configured`, unresponsive `retryable=false`), but no section or task states the target release version or whether `pyproject.toml`, `docs/tool-contract.md` and the `compatibility.md` release table should stay at 4.0.0 or move to a new version. Existing tests pin `mcp-mixsearch` version `4.0.0` and the `tool-contract.md` "Version **4.0.0**" heading (`tests/test_discovery_contract.py:325-328`), and previous breaking plans explicitly chose and bumped their release version (see `docs/plans/2026-12-18-search-reliability-integrity/phases/03-contract-release-verification.md:25-27`). Without a decision, the compatibility doc and version assertions have no clear target.

**Evidence:** `plan.md:47-53,128,141`; `docs/compatibility.md:7-14`; `tests/test_discovery_contract.py:325-328`; `docs/plans/2026-12-18-search-reliability-integrity/plan.md:225-227`.

**Fix:** Add a Decision/task stating whether this ships as a specific new major version (with version bump/assertion updates) or remains under `Unreleased` at 4.0.0, and update `docs/compatibility.md` accordingly.

### Minor — Redirect response classification has no focused verification beyond "redirects not followed"

**Location:** `plan.md`, R4, line 119; `phases/01-searxng-backend.md`, Task 1.2, lines 29–37; `notes.md`, lines 84–95.

**What is wrong:** R4 requires a redirect response to be "classified as an endpoint failure and never followed". Task 1.2's verification says only "redirects not followed". The existing retry/classification helper does not classify a 3xx `httpx.Response` as an error unless the client explicitly rejects redirect/non-2xx status or the body fails JSON parsing (`service.py:120-156`); a 302 with a JSON body could be accepted as a successful result by a client that only checks `follow_redirects=False` and parses JSON. No existing SearXNG test covers this (only legacy engine tests exist for DuckDuckGo HTML).

**Evidence:** `plan.md:119`; `notes.md:88-94`; `phases/01-searxng-backend.md:35-37`; `features/web_search/service.py:120-156`.

**Fix:** Add a MockTransport test returning 302 with a `Location` header and a JSON result body; assert exactly one request, outcome `error`/`unexpected_response` (non-retryable) with observed `upstream_status=302` (or whichever documented endpoint failure code the plan chooses), and no request to `Location`.

## Nits

- `notes.md:136` says the existing `mcp-mixsearch` runs on port `302`, but the checked-in env files use `MCP_HOST_PORT=3002` (`docker/mcp/.env:1`, `docker/prod/.env:1`); correct the evidence wording.
- `pyproject.toml:4` and `features/web_search/__init__.py:4` still describe "multi-engine support"; update with the SearXNG docs task so package metadata/docstrings do not contradict the new single-backend design.
- `docs/tool-contract.md:99-101` says `no_applicable_engine` arises only when a custom engine configuration exposes no engine; after engine injection is removed and SearXNG handles all four sources, clarify that the enum is retained for compatibility and is no longer reachable in the shipped service.
- `features/web_search/block_markers.py:1`, `service.py:5` and `browser.py:3` docstrings still describe search scraping/parallel fusion; clean them up in Task 2.2.
- `plan.md:136` (R6 bullet 4) says starting local/prod Compose leaves existing running services untouched, but both Compose files use fixed `name: mcp-mixsearch` and `container_name: mcp-mixsearch` (`docker/mcp/docker-compose.yml:2,10`, `docker/prod/docker-compose.yml:2,8`) and the new env/`depends_on` recreate MixSearch; restrict the "untouched" guarantee to the separate live-verification project.
