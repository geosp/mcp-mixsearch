---
phase: 1
title: Search reliability, diagnostics, URL integrity and request correlation
status: impl-reviewed
branch: feat/30-search-reliability-integrity
base: efe05db977049357dbd8a873fa2e740c552ce283
delivers: [R1, R2, R3, R4, R8]
design_review: { status: passed, rounds: 2, last: 2026-12-18 }
impl_review: { status: passed, rounds: 1, last: 2026-12-18 }
approved: 2026-12-18
---

# Phase 01 · Search reliability, diagnostics, URL integrity and request correlation

## Goal

Search tools return explicit safe engine diagnostics and fallback decisions; bound retries/deadlines;
resolve/validate/dedupe URLs with deterministic rejection and provenance; preserve engine-sourced date
provenance; and expose request IDs/stage timings plus diagnostics in text/structured output.
Deterministic fixtures and updated schema/docs/tests cover the phase.

## Tasks

### 1. Contract models, observability helpers and fixtures

- [x] 1.1 Add `EngineErrorCode`, `SearchEngineRateLimitError`/`SearchEngineTimeoutError` response
  metadata (`upstream_status`, `retry_after_seconds`), fallback decision model/precedence, request-id
  context/log helpers in new `observability.py`, and safe URL/log identifier helpers (R1, D1, D5).
  Verify: unit tests cover enums, non-error `retryable: false`, context isolation and safe identifiers.
- [x] 1.2 Extend `EngineOutcome`/`EngineOutcomeItem` with required `error_code`, `retryable` and
  `upstream_status`; add required `fallback` to search responses and `request_id` to `SearchResponse`,
  `SummaryResponse` and `PageContent`; extend `SearchExecutionError`/detail builder to carry fallback
  and request-id metadata; enforce consistency in boundary validators and update fake services
  (`tests/test_tools.py`, `test_discovery_contract.py`, etc.) (R1, R8, D1, D5). Verify: schema/model
  tests reject missing/inconsistent fields.
- [x] 1.3 Add `ProviderURLResolver` in `url_safety.py` (injected client/guard, own hop-timeout constant,
  service-scoped concurrency semaphore, streamed no-body GET probes, `follow_redirects=False`, explicit
  allowlists `/l/`→DuckDuckGo and `/go/v1/`→Brave) and row validation in new `row_validation.py`
  (multiple raw URLs, conservative merged-shape predicates; operates on converted `SearchResult`
  fields); integrate a separate 5 s resolution budget after `engine.search` preserving accepted rows
  and mapping all-malformed→`invalid_result` vs none-accepted-timeout→`timeout` (R3, D3).
  Verify: fixtures for `/go/v1/` public target, `/l/?uddg=`, unlisted relative path, private hop, hop
  cap, streamed probe request count/method, concurrency bound, merged row, valid separator title,
  residual shape documented, resolution-timeout outcome.
- [x] 1.4 Add date-provenance tests and map DDGS video `published`; verify inline snippet date stays
  null, explicit API/news/video dates persist verbatim by occurrence rank/config engine order and
  missing stays null (R4, D6). Verify: targeted unit tests pass.

### 2. Engine execution, retries and fallback decisions

- [x] 2.1 Map engine exceptions and HTTP statuses to `error_code`/`retryable`/`upstream_status`; include
  DDGS `TimeoutException`→timeout non-retryable, `RatelimitException`→rate_limited, and no-results
  `DDGSException` sentinel→empty without logging/exposing text; parse `Retry-After` seconds/HTTP-date
  into metadata (R1, D1, D2). Verify: parametrized tests for 429/403/202/5xx/blocked/unexpected/timeout,
  DDGS exception classes, no-results sentinel and Retry-After carriers.
- [x] 2.2 Implement bounded retry/backoff honoring `Retry-After` within the per-engine deadline; skip
  retry when delay leaves no deadline budget and preserve the last safe diagnostic (e.g. 429);
  never retry timeout/ddgs timeout (avoid second DDGS worker overlap); keep primaries concurrent and
  compute explicit fallback decisions for all statuses/precedence (R1, R2, D1, D2). Verify:
  deterministic fake-engine tests for attempts, delay bounds, deadline, large Retry-After, shared-provider
  failures and every fallback status/reason.
- [x] 2.3 Apply validation/resolution before fusion so canonical duplicates fuse with provenance via
  existing `engines`/RRF dedup; log safe `rejected_count` only; document shared-provider overlap and
  file/record the linked upstream `ddgs` issue (R3, D3). Verify: fusion/rank tests plus duplicate/
  provenance/rejection/outcome tests pass.

### 3. Tool wiring, observability and contract docs

- [x] 3.1 Wire `request_id` through tool/service/engine paths and provider logs with per-stage durations
  (tool, engine attempts/retries, validation/resolution summary, fallback decision, total); include
  `request_id` in success payloads and provider error details; configure `server.py` logging to
  suppress/anonymize `primp` and `ddgs`/`ddgs.*` URL-bearing INFO/exception logs (R8, D5). Verify:
  caplog tests confirm matching IDs, durations, concurrent isolation, redaction and absent/anonymized
  primp/ddgs URL lines.
- [x] 3.2 Add diagnostics footers to search success/partial/empty Markdown and render safe
  code/message/request ID/reason/outcomes/fallback in provider error text while keeping per-result lines
  unchanged; update fixtures and parity handling for unique `request_id` (R8, D8). Verify: text-only-host
  regressions for partial and total failure show status/outcomes/fallback/id; success keeps per-result
  lines.
- [x] 3.3 Update `docs/tool-contract.md`, `docs/examples/tool-contract-examples.json`,
  `docs/compatibility.md` (4.0.0 search deltas: fallback, request_id, result_count semantics,
  diagnostics footer, provider error codes), `CHANGELOG.md` Unreleased and affected
  instructions/docstrings (D7). Verify: contract example/schema tests pass.
- [x] 3.4 Add deterministic fixtures/protocol tests for total/partial failure, fallback decisions,
  relative redirects, duplicate URLs, merged-row rejection, unknown dates and direct/dynamic parity over
  stdio/HTTP (strip `retrieved_at` and `request_id`); update existing tests whose expectations invert
  (R8, D5). Verify: `uv run pytest -q` targeted suites.

## Rollout

Same feature branch/PR release flow as plan Rollout; no separate rollout.
