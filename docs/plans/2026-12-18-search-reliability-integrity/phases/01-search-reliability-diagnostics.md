---
phase: 1
title: Search reliability, diagnostics, URL integrity and request correlation
status: draft
branch: null
base: null
delivers: [R1, R2, R3, R4, R7, R8]
design_review: { status: none, rounds: 0, last: null }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 01 · Search reliability, diagnostics, URL integrity and request correlation

## Goal

Search tools return explicit safe engine diagnostics, retryability and fallback decisions; bound
retries/deadlines; validate/resolve/dedupe URLs and reject malformed rows; preserve date provenance;
and expose request IDs/stage timings plus diagnostics in text and structured output. Deterministic
fixtures and updated schema/docs/tests cover the phase.

## Tasks

### 1. Contract models, helpers and fixtures

- [ ] 1.1 Add `EngineErrorCode`, `SearchEngineRateLimitError`/response error status metadata, fallback
  decision model, request-id context helper and safe URL/log identifier helper (R1, R7, D1, D5).
  Verify: unit tests cover error-code enums, context isolation and safe identifiers.
- [ ] 1.2 Extend `EngineOutcome`/`EngineOutcomeItem` with required `error_code`, `retryable` and
  `upstream_status`; add required `fallback` decision to search responses and `request_id` to
  `SearchResponse`, `SummaryResponse` and `PageContent`; enforce consistency in boundary validators
  (R1, R7, D1, D5). Verify: schema/model tests reject missing/inconsistent fields.
- [ ] 1.3 Add URL integrity helpers: absolute http(s) validation, supported redirect unwrapping and
  bounded guarded relative-provider redirect resolution (max hops, URL guard per hop) plus conservative
  malformed/merged DDGS row validation (R3, D3). Verify: fixtures for `/go/v1/...` public target,
  `/l/?uddg=`, private hop, hop cap, merged row and valid rows.
- [ ] 1.4 Add date-provenance regression tests (inline snippet date stays null; explicit engine date is
  verbatim through conversion/fusion; missing remains null) (R4, D6). Verify: targeted unit tests pass.

### 2. Engine execution, retries and fallback decisions

- [ ] 2.1 Map engine exceptions and HTTP statuses to `error_code`/`retryable`/`upstream_status` with
  safe diagnostics only; update scraper/API engines to attach upstream status where known (R1, D1).
  Verify: parametrized tests for 429, 403, 202, 5xx, blocked, unexpected, timeout, DDGS/network errors.
- [ ] 2.2 Implement bounded retry/backoff honoring `Retry-After` within the per-engine deadline, no
  retry for non-retryable errors; keep primaries concurrent and compute the explicit fallback decision
  for all four statuses (R1, R2, D1, D2). Verify: deterministic fake-engine tests for attempts, delay
  bounds, deadline, shared-provider failures and every fallback status.
- [ ] 2.3 Apply URL validation/resolution and malformed-row rejection at the DDGS/scraper boundary
  before fusion so canonical duplicates fuse with provenance preserved; document shared-provider
  overlap and file/record the linked upstream `ddgs` issue (R3, D3). Verify: existing fusion/rank tests
  plus new duplicate/provenance/rejection tests pass.

### 3. Tool wiring, observability and contract docs

- [ ] 3.1 Wire `request_id` through tool/service/extraction/engine paths and log per-stage durations
  (tool, engine attempts/retries, fallback decision, total) with redacted identifiers; include
  `request_id` in success payloads and provider error details (R7, D5). Verify: caplog tests assert
  matching IDs, durations, concurrent isolation and no query/URL/secret/exception text.
- [ ] 3.2 Render safe diagnostics/request ID into provider error `content[0].text` while keeping
  success Markdown unchanged; update existing fake services/fixtures for new required fields (R8, D8).
  Verify: text-only-host regression for total failure shows code/message/reason/outcomes/fallback/id.
- [ ] 3.3 Update `docs/tool-contract.md`, `docs/examples/tool-contract-examples.json`,
  `docs/compatibility.md` (4.0.0 search-contract deltas), `CHANGELOG.md` Unreleased and affected
  docstrings/instructions (R9, D7). Verify: contract example/schema tests pass.
- [ ] 3.4 Add deterministic fixtures and protocol tests for total failure, partial failure, fallback
  decisions, relative redirects, duplicate URLs, merged snippets, unknown dates and direct/dynamic
  parity for new fields over stdio and HTTP (R9, D8). Verify: `uv run pytest -q` targeted suites.

## Rollout

Same feature branch/PR release flow as plan Rollout; no separate rollout.

