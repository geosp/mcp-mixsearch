---
phase: 1
title: Search reliability, diagnostics, URL integrity and request correlation
status: draft
branch: null
base: null
delivers: [R1, R2, R3, R4, R8]
design_review: { status: passed, rounds: 1, last: 2026-12-18 }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 01 · Search reliability, diagnostics, URL integrity and request correlation

## Goal

Search tools return explicit safe engine diagnostics and fallback decisions; bound retries/deadlines;
validate/resolve/dedupe URLs and reject malformed rows; preserve date provenance; and expose request
IDs/structured stage timings plus diagnostics in text/structured output. Deterministic fixtures and
updated schema/docs/tests cover the phase.

## Tasks

### 1. Contract models, helpers and fixtures

- [ ] 1.1 Add `EngineErrorCode`, `SearchEngineRateLimitError`/response error metadata
  (`upstream_status`, `retry_after_seconds`), fallback decision model/precedence, request-id context
  helper and safe URL/log identifier helper (R1, D1, D5). Verify: unit tests cover enums, context
  isolation, safe identifiers and fallback precedence.
- [ ] 1.2 Extend `EngineOutcome`/`EngineOutcomeItem` with required `error_code`, `retryable` and
  `upstream_status`; add required `fallback` to search responses and `request_id` to `SearchResponse`,
  `SummaryResponse` and `PageContent`; extend `SearchExecutionError`/detail builder to carry fallback
  and request-id metadata; enforce consistency and update fake services (R1, R8, D1, D5). Verify:
  schema/model tests reject missing/inconsistent fields.
- [ ] 1.3 Add `ProviderURLResolver` in `url_safety.py` (injected client/guard) with explicit provider
  origin allowlists, bounded guarded hops, per-hop timeout, concurrency cap, `follow_redirects=False`,
  per-row isolation, URL validation/unwrapping and conservative malformed/merged DDGS row predicates
  (R3, D3). Verify: fixtures for `/go/v1/...` public target, `/l/?uddg=`, unlisted relative path,
  private hop, hop cap, merged row and valid separator title.
- [ ] 1.4 Add date-provenance tests and map DDGS video `published`; verify inline snippet date stays
  null, explicit API/news/video dates are verbatim through conversion/fusion and missing stays null
  (R4, D6). Verify: targeted unit tests pass.

### 2. Engine execution, retries and fallback decisions

- [ ] 2.1 Map engine exceptions and HTTP statuses to `error_code`/`retryable`/`upstream_status`; parse
  `Retry-After` seconds/HTTP-date into metadata; scraper/API engines attach observed statuses
  (R1, D1, D2). Verify: parametrized tests for 429, 403, 202, 5xx, blocked, unexpected, timeout,
  DDGS/network errors and Retry-After carriers.
- [ ] 2.2 Implement bounded retry/backoff honoring `Retry-After` within the per-engine deadline; do not
  retry `timeout` (avoid second DDGS worker overlap); keep primaries concurrent and compute explicit
  fallback decisions for all four statuses/precedence (R1, R2, D1, D2). Verify: deterministic
  fake-engine tests for attempts, delay bounds, deadline, shared-provider failures and fallback statuses.
- [ ] 2.3 Apply validation/resolution inside the engine attempt before fusion so canonical duplicates
  fuse with provenance preserved and rejection outcomes follow accepted-count/all-rejected semantics;
  document shared-provider overlap and file/record the linked upstream `ddgs` issue (R3, D3).
  Verify: fusion/rank tests plus new duplicate/provenance/rejection/outcome tests pass.

### 3. Tool wiring, observability and contract docs

- [ ] 3.1 Wire `request_id` through tool/service/engine paths and provider logs with per-stage durations
  (tool, engine attempts/retries, validation/resolution summary, fallback decision, total) and redacted
  identifiers; include `request_id` in success payloads and provider error details; suppress/anonymize
  third-party `primp` INFO URL logs (R1, R8, D5). Verify: caplog tests confirm matching IDs, durations,
  concurrent isolation, redaction and no primp INFO URL lines.
- [ ] 3.2 Add diagnostics footers to search success/partial/empty Markdown and render safe
  code/message/request ID/reason/outcomes/fallback in provider error text while keeping per-result
  lines unchanged; update fake services/fixtures and parity handling for unique `request_id` (R8, D8).
  Verify: tests confirm relevant footers and error text render safely and never include secrets.
- [ ] 3.3 Update `docs/tool-contract.md`, `docs/examples/tool-contract-examples.json`,
  `docs/compatibility.md` (4.0.0 search-contract deltas including fallback, request_id, result_count
  semantics and diagnostics footer), `CHANGELOG.md` Unreleased and affected instructions/docstrings
  (R9, D7). Verify: contract example/schema tests pass.
- [ ] 3.4 Add deterministic fixtures and protocol tests for total failure, partial failure, fallback
  decisions, relative redirects, duplicate URLs, merged-row rejection, unknown dates and direct/dynamic
  parity for new fields over stdio and HTTP; update existing tests whose expectations invert
  (R9, R8, D5). Verify: `uv run pytest -q` targeted suites.

## Rollout

Same feature branch/PR release flow as plan Rollout; no separate rollout.
