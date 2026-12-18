---
phase: 2
title: Extraction integrity and content-type routing
status: draft
branch: null
base: null
delivers: [R5, R6, R7, R9]
design_review: { status: none, rounds: 0, last: null }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 02 · Extraction integrity and content-type routing

## Goal

Extraction reports blocked/challenge/consent/denied pages as stable errors, remembers partial search
results and legitimate short content, routes JSON/text/HTML by validated status/media type, preserves
truncation/word-count truth, logs stage durations, and updates the contract/docs/tests.

## Tasks

### 1. Classification and routing

- [ ] 2.1 Add extraction `error_code: "blocked"` with fixed sanitized message; update
  `EXTRACTION_ERROR_MESSAGES`, schema enum/boundary validation, docs and examples (R5, D4).
  Verify: schema/model tests reject inconsistent states and accept `blocked`.
- [ ] 2.2 Refactor HTTP extraction to inspect status and content type before parsing: JSON pretty
  printed as text, plain/markdown raw, HTML via trafilatura; map 401/403/429 and detected
  challenge/consent to `blocked`, other non-2xx to `fetch_failed`/`timeout`, malformed JSON to
  `extraction_failed`; no browser fallback after explicit denial/challenge (R5, R6, D4). Verify:
  fixtures for 403, 429, 202, 200 challenge/consent, malformed JSON, GitHub JSON, text, HTML.
- [ ] 2.3 Update browser extraction to detect challenge/consent/bot-wall content/DOM and never return
  it as success; accept legitimate short non-blocked content without length-only failure; retain
  empty state for no usable text (R5, D4). Verify: browser fakes for blocked/short/empty/article pages.
- [ ] 2.4 Update service extraction projection so failed items keep summaries and search success,
  stable code/message pairs are emitted, truncation marker and word count match returned content, and
  JSON never opens the browser or invokes trafilatura (R5, R6, D4). Verify: service tests with mock
  transport/browser page counters.

### 2. Logs, docs and deterministic coverage

- [ ] 2.5 Add extraction stage-duration logs (HTTP fetch, content-type parse, browser fetch when used,
  total) keyed by `request_id` with safe redacted URL identifiers and no exception/URL secrets (R7,
  D5). Verify: caplog assertions for stages/request_id/redaction.
- [ ] 2.6 Update `docs/tool-contract.md`, examples, `docs/compatibility.md` and `CHANGELOG.md` for
  blocked extraction and JSON/text representation; document truncation and date provenance
  limitations (R9, D4, D6, D7). Verify: contract doc-example tests pass.
- [ ] 2.7 Add deterministic fixtures/regression tests for every issue #30 extraction/content finding
  (403, 429, 202, 200 challenge/consent, legitimate short page, GitHub API JSON, malformed JSON,
  text/markdown, truncation/word count) and protocol compliance for new codes/representation in
  eager/dynamic stdio/HTTP modes (R5, R6, R9). Verify: targeted + protocol suites pass offline.

## Rollout

Same feature branch/PR release flow as plan Rollout; no separate rollout.

