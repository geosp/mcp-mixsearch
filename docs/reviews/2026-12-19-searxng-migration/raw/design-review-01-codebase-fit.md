# Design review 01 — codebase fit

Plan: `docs/plans/2026-12-19-searxng-migration/plan.md`
Phase under review: `docs/plans/2026-12-19-searxng-migration/phases/01-searxng-backend.md`
Notes: `docs/plans/2026-12-19-searxng-migration/notes.md`
Repository revision reviewed: `d031379` (working tree had only the untracked plan/review files and `docker/prod/docker-compose.local-v2.yml`).

## Findings

### Major — ADR supersedence is asserted in Links but not carried by a Decision or task

**Location:** `plan.md`, Decisions D1/D2 (`plan.md:137-149`), Links (`plan.md:231-234`); `phases/01-searxng-backend.md`, Tasks 2.1 and 3.2 (`phases/01-searxng-backend.md:51-54`, `81-83`).

**What is wrong:** D1 removes the parallel-engine protocol, reciprocal-rank-fusion orchestration and browser fallback, and Task 2.1 deletes `engines.py` and `fusion.py`. That directly contradicts accepted ADR-0001, which decides parallel engines under `ENGINE_TIMEOUT_SECONDS`, RRF fusion, and browser fallback (ADR-0001:32-36), and contradicts ADR-0005 decision 3's explicit requirement that "Canonical duplicates continue to fuse via existing `normalize_url`/`engines` provenance" and decision 5's `primp`/`ddgs` log suppression (ADR-0005:31-36, 48-50). No later ADR names either as superseded, yet `plan.md` says `Open questions: None` (`plan.md:210-212`). The Links section calls ADR-0001 "superseded by this migration" and Task 3.2 says "close the plan with ADR review", but no Decision or task says to create the new ADR required by `docs/adrs/README.md:5` ("Never edit an accepted ADR. A changed decision gets a new ADR that supersedes it."). A builder can complete every task and leave ADR-0001 (and ADR-0005's fusion clause) accepted while the code no longer implements them.

**Evidence:** `docs/adrs/0001-fuse-parallel-engines-with-rrf.md:32-36` (parallel engines, RRF, browser fallback); `docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md:31-36` (`normalize_url`/`engines` provenance retained); `docs/adrs/README.md:5`; `plan.md:137-142` (D1 removes them); `phases/01-searxng-backend.md:51-53` (delete modules).

**Fix:** Add a Decision and a task that explicitly write a new ADR superseding ADR-0001 and either superseding or narrowly amending ADR-0005's fusion/provenance and `primp`/`ddgs` clauses (or record the deferral under Open questions). Do not rely on the closing ADR-review process as the only pointer.

### Major — Task order breaks the code between tasks and violates the "tests pass before ticking" rule

**Location:** `phases/01-searxng-backend.md`, Tasks 1.1, 1.3, 2.1, 2.2 (`phases/01-searxng-backend.md:25-58`).

**What is wrong:** The removals are scheduled before their remaining users are refactored or deleted:

- Task 1.1 removes `brave_api_key`, `ddgs_backend` and `engine_timeout_seconds` from `WebSearchConfig`, but `WebSearchService.__init__` and `_build_engines` still read all three (`service.py:190`, `228`, `231`). `WebSearchService()` — used by existing tests such as `tests/test_service.py:505-509` and by `server.py` — raises `AttributeError` until Task 1.4.
- Task 1.3 removes `ddgs_kwargs`, `brave_api_params`, `brave_web_params` and `ddg_html_params` from `filters.py:91-129`, while `engines.py` still calls them (`engines.py:118`, `220`, `292`, `401`) until Task 2.1.
- Task 2.1 deletes `engines.py` and `fusion.py` before Task 2.2 removes/adapts `tests/test_engines.py` and `tests/test_fusion.py` (both exist and import those modules), so `uv run pytest` cannot pass at the end of Task 2.1.

This conflicts with `AGENTS.md:24` ("Make small, reviewable commits per logical task. Tick a task only after its tests pass.") and means literal task-by-task execution cannot produce a green tree between tasks.

**Fix:** Move the config/filter deletions into the service refactor task, or keep compatibility shims until the dependent refactor lands; fold the test deletions/adaptations into the removal task (or order tests before module deletion) and include `uv run pytest` in each task's verification.

### Major — Canonical dedup and provenance merge are dropped with `fusion.py` without a surviving specification

**Location:** `plan.md` R1 (`plan.md:79-85`), D1 (`plan.md:137-142`); `phases/01-searxng-backend.md` Tasks 1.4 and 2.1 (`phases/01-searxng-backend.md:40-54`); `notes.md` Test disposition (`notes.md:105-108`).

**What is wrong:** The existing dedup behavior lives in `fusion.py`: `normalize_url` (`fusion.py:41-76`) canonicalizes scheme/host case, leading `www.`, default ports, fragments, tracking parameters, trailing slash and sorted query parameters; `fuse_results`/`_merge` (`fusion.py:95-149`) deduplicate by that key and merge `engines`, title, longest description and first `published_date`. Task 2.1 removes `fusion.py` wholesale. Task 1.4 only says "deduplicate resolved URLs preserving order/provenance" without naming the key or the metadata-merge rule, and R1 only says "after safety resolution/dedup". `notes.md:107-108` says to "retain URL normalization/dedupe checks" but no task says where `normalize_url` moves or that its behavior/merge semantics must continue. A builder can implement plain exact-string dedup and drop multi-row provenance/date/description merging (or leave duplicates after provider-wrapper resolution), while ADR-0005:31-36 explicitly says canonical duplicate fusion continues via `normalize_url`/`engines` provenance.

**Evidence:** `features/web_search/fusion.py:41-76` (`normalize_url`), `features/web_search/fusion.py:95-149` (`_merge`/`fuse_results`); `phases/01-searxng-backend.md:52` ("Remove `engines.py`, `fusion.py`..."); `phases/01-searxng-backend.md:41-42` ("deduplicate resolved URLs preserving order/provenance"); `docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md:31-36`.

**Fix:** State that `normalize_url` is moved to a surviving module (for example `row_validation.py`) before `fusion.py` is deleted, specify the duplicate-row merge rule (which title/description/date/`engines` survive), and require focused tests for canonical duplicates and merged provenance (the checks currently in `test_fusion.py`).

### Major — The "no increase in model instruction payload" guarantee has no measurable check

**Location:** `plan.md` R5 bullet 3 and R7 (`plan.md:117`, `133`); `phases/01-searxng-backend.md` Task 2.3 (`phases/01-searxng-backend.md:59-64`).

**What is wrong:** R5 requires "updated tool instructions ... without increasing model instruction payload", and Task 2.3 says "update `instructions*.md` concisely for SearXNG (no increase in instruction tokens)". Neither gives a baseline, a metric, or a test. The existing tests only check that the injected description is longer than 100 characters (`tests/test_discovery_contract.py:235`) and that it contains "summaries" (`tests/test_tools.py:147`); none compares the instruction text length before and after. Current files are `features/web_search/instructions.md` (5,194 bytes), `instructions_summaries.md` (4,399 bytes) and `instructions_single_page.md` (2,990 bytes). A rewritten provenance paragraph can grow the payload without any check failing.

**Guarantee at risk:** the model-visible tool instructions do not grow. **Plausible failure:** rewritten SearXNG provenance/filter text lengthens `instructions*.md`; the tool descriptions registered through `docstring_from`/`load_instruction` (`tool.py:46-48`) grow. **Why existing tests miss it:** `test_discovery_contract.py:235` only asserts a minimum length, and `test_tools.py:147` checks one word. **Smallest check:** record per-file byte/character baselines for the three instruction files and assert the new files (or rendered tool descriptions) are not larger, in Task 2.3's verification.

### Major — Language/country locale mapping is left formally unresolved and reuses DuckDuckGo-specific invalid mappings

**Location:** `plan.md` R2 bullet 3 (`plan.md:92`), Open questions (`plan.md:210-212`); `notes.md` d3 (`notes.md:56-60`); `phases/01-searxng-backend.md` Task 1.3 (`phases/01-searxng-backend.md:36-39`).

**What is wrong:** R2 requires a valid SearXNG `language` locale (`en`, `en-US`, `pt-BR`) and omission of invalid values, and Task 1.3 requires tests for language/country combinations. `notes.md` d3 is explicitly undecided: it asks "default language per country from existing mapping (fallback `en`, ... `jp`->`ja`? existing map used `jp`/`kr` as language values; normalize to `ja`/`ko`? Keep existing values; `ja`/`ko` are valid SearXNG locales)" — it literally leaves a question in the notes while `plan.md` says `Open questions: None`. The existing mapping is `filters.py:14-29`: `"jp": "jp"` and `"kr": "kr"`, which are not valid Japanese/Korean language tags (`ja`/`ko`), and the existing `region` property rewrites `gb` to `uk` (`filters.py:87`), which if reused as a locale region produces `en-UK` rather than `en-GB`. A builder cannot determine the expected values for JP/KR/GB tests from the plan.

**Evidence:** `features/web_search/filters.py:14-29` (`"jp": "jp"`, `"kr": "kr"`), `features/web_search/filters.py:83-89` (`uk` alias); `notes.md:56-60`; `plan.md:92`, `plan.md:210-212`.

**Fix:** Put an explicit locale mapping in the plan/notes (for example `jp`→`ja`, `kr`→`ko`, country `gb`→region `GB`/locale `en-GB`) and list concrete Given/When/Then cases for those countries in R2/Task 1.3; close the Open question.

### Minor — Malformed SearXNG payload exception/classification path is unspecified

**Location:** `plan.md` R3 bullet 4 (`plan.md:101`); `phases/01-searxng-backend.md` Tasks 1.2 and 1.4 (`phases/01-searxng-backend.md:29-35`, `40-47`).

**What is wrong:** Task 1.2 says to reject non-JSON/non-object/invalid-`results` payloads but does not say which exception to raise. Task 1.4 says to reuse "existing two-attempt retry/classification for endpoint failures". In the existing code, `classify_engine_error` only maps `httpx.HTTPStatusError` and the `SearchEngine*` exception hierarchy to `upstream_status`/specific codes (`service.py:120-156`); a plain `json.JSONDecodeError`/`ValueError` falls through to `_EngineErrorInfo("execution_failed", True)` (`service.py:156`), which is retryable and loses `observed upstream_status`, contradicting R3's "classified SearXNG outcome and observed `upstream_status`". Existing classification tests (`tests/test_search_reliability.py:96-134`) only use HTTPStatusError and SearchEngine exceptions.

**Fix:** Require `SearxngClient`/`parse_searxng_response` to raise `SearchEngineUnexpectedResponseError(..., upstream_status=response.status_code)` (or explicitly extend classification), and add a Task 1.4 check that malformed JSON with HTTP 200 yields `error_code="unexpected_response"`, `retryable=false`, `upstream_status=200`, one attempt.

### Minor — Notes' test disposition names a nonexistent test file and omits the contract-example test

**Location:** `notes.md` Test disposition (`notes.md:105-113`).

**What is wrong:** `notes.md:110` lists `test_configuration_docs.py` among tests to adapt, but `tests/` contains no such file (existing files include `test_contract_doc_examples.py`). The actual docs-example test, `tests/test_contract_doc_examples.py`, is omitted even though Task 2.3 updates `docs/tool-contract.md` and `docs/examples/tool-contract-examples.json` and relies on "contract/example tests pass" (`phases/01-searxng-backend.md:64`). Also `notes.md:112-113` lists `test_extraction_integrity.py` as "Keep untouched", but that file constructs `WebSearchService(..., engines=..., fallback_engine=None)` with a `FakeEngine` (`tests/test_extraction_integrity.py:24-41`, `191-197`, `247-253`, `296-302`), which will break once D1/Task 1.4 remove the engine seams; it must be adapted alongside the other service tests.

**Fix:** Correct the test list: adapt `tests/test_contract_doc_examples.py` and `tests/test_extraction_integrity.py` (and remove the nonexistent path), or explain how a compatibility seam avoids changing the latter.

### Minor — "Malformed rows skipped/counted" has no defined count destination

**Location:** `plan.md` R2 bullet 4 (`plan.md:93`); `phases/01-searxng-backend.md` Task 1.2 (`phases/01-searxng-backend.md:31-35`); `notes.md` d2 (`notes.md:43-45`).

**What is wrong:** R2 says malformed rows are "skipped/counted while valid rows survive", but the existing rejected-row count is produced only for rows that reach `validate_rows` (`service.py:645-661` logs `rejected_reasons`/`rejected_count`). If the new parser skips structurally malformed rows before constructing `SearchResult`, those rows never reach `validate_rows` and their count disappears from logs/outputs. The plan does not define a count field, log, or return value for skipped malformed rows, nor a test for the count.

**Fix:** Define where the count is exposed (for example `parse_searxng_response` returns `(results, skipped_count, unresponsive)` or the service logs it) and assert it in `tests/test_searxng.py`.

### Minor — "No stale DDGS/Brave/RRF claims" conflicts with historical records that must not be rewritten

**Location:** `phases/01-searxng-backend.md` Task 2.3 Verify (`phases/01-searxng-backend.md:64`); historical docs under `docs/demos/`, `docs/plans/`, `docs/adrs/`.

**What is wrong:** Task 2.3's verification says a doc checklist review "finds no stale DDGS/Brave/RRF claims". Existing historical records intentionally contain those claims: `docs/demos/2026-11-17-mix-engine-results-p1/README.md`, `docs/demos/2026-12-18-search-reliability-integrity/README.md`, closed plans under `docs/plans/`, and accepted ADRs (ADR-0001/0003/0004/0005). `docs/adrs/README.md:5` forbids editing accepted ADRs. A literal checklist either forces edits to historical records or produces a false failure.

**Fix:** Scope the checklist to current user-facing docs that Task 2.3 updates (`README.md`, `docker/README.md`, `docs/tool-contract.md`, the new migration section of `docs/compatibility.md`, `.env.example`, `CHANGELOG.md` Unreleased, `docs/decision-log.md`, and `instructions*.md`).

### Minor — Retry-bound and no-provider-retry guarantees are not explicitly verified on the SearXNG path

**Location:** `plan.md` R3 bullet 4 and D6 (`plan.md:101`, `170-174`); `phases/01-searxng-backend.md` Task 1.4 Verify (`phases/01-searxng-backend.md:45-47`); `notes.md` Test disposition (`notes.md:109-111`).

**What is wrong:** R3 requires "endpoint retries stay bounded to two non-timeout attempts and unresponsive providers are never retried or assigned invented status/count". Task 1.4's verification only names "endpoint timeout/HTTP status", not retry counts, timeout non-retry, `Retry-After` handling, or that unresponsive provider rows do not trigger extra SearXNG calls. Existing retry tests use `FakeEngine`s (`tests/test_search_reliability.py:590-635`, `856-875`) and are scheduled only for generic adaptation; nothing in the task requires preserving assertions such as `calls == 2` for retryable HTTP failures, `calls == 1` for timeouts, and one endpoint request when `unresponsive_engines` is non-empty.

**Fix:** Add Task 1.4 verification cases using a fake `SearxngClient` that assert the two-attempt bound, timeout non-retry, and single endpoint call with unresponsive providers mapped to error rows with `retryable=false`/`upstream_status=null`.

### Minor — Host-mode default `http://localhost:8080` does not match the private Compose setup

**Location:** `plan.md` D5 (`plan.md:164-168`), R6 (`plan.md:124`); `notes.md` d7 (`notes.md:100`); `docker/README.md:85`.

**What is wrong:** D5 sets `SEARXNG_BASE_URL` default to `http://localhost:8080` "for host runs; compose sets `http://searxng:8080`", while R6/notes require the Compose SearXNG service to publish no host port. `docker/README.md:85` tells developers to run `uv run mcp-mixsearch --mode http --no-auth` on the host. With only the shipped Compose stack running, that host run's default base URL has no SearXNG at `localhost:8080`. The docs task should say that host runs need an independent SearXNG on localhost:8080 or an explicit opt-in published/override port, while keeping permanent Compose private.

**Fix:** Document the host-run requirement (independent SearXNG or explicit port override) in `docker/README.md` and `README.md`.

## Nits

- `phases/01-searxng-backend.md` Task 1.1 (lines 25-28): verification omits the `SEARXNG_TIMEOUT_SECONDS > 0` rejection and the trailing-slash trimming required by `notes.md:90-91`; add those cases to the config tests.
- `plan.md` D2 / `phases/01-searxng-backend.md` Task 1.4: outcome ordering between the aggregate `SearXNG` row and unresponsive-provider error rows is unspecified; state it so snapshots/tests are deterministic.
- `phases/01-searxng-backend.md` Task 3.1: existing `tests/test_docker_publish.py:88-95` only checks the `mcp-mixsearch` service fields; no test asserts the new SearXNG digest, absence of published ports, or `${SEARXNG_SECRET:?...}` interpolation, leaving those R6 guarantees to manual inspection.
- `phases/01-searxng-backend.md` Task 3.1 verification omits the explicit non-world-writable/host-ownership permission check that `plan.md` Risks and R6 require.
- `phases/01-searxng-backend.md` Task 1.4: the refactor adds a separate unguarded SearXNG `httpx` client per D4, but no task mentions closing it in `WebSearchService.aclose` (`service.py:339-342` currently closes only `http_client` and `browser`); add the lifecycle check to avoid leaking the new client in tests/long-running service.
- `plan.md` Links (lines 224-234): the plan names issues #36 and #35 but no issue/PR closing target for this migration, while `AGENTS.md:36-39` requires issue tracking and closing keywords only for the resolved issue; name the migration issue or state the disposition for #36.
