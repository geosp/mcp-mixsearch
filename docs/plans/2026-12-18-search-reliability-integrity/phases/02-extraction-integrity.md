---
phase: 2
title: Extraction integrity and content-type routing
status: draft
branch: null
base: null
delivers: [R5, R6, R7, R9]
design_review: { status: passed, rounds: 1, last: 2026-12-18 }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 02 · Extraction integrity and content-type routing

## Goal

Extraction reports blocked/challenge/consent/denied pages as stable errors, preserves partial search
results and legitimate short HTML content, routes JSON/text/HTML by validated status/media type,
preserves truncation/word-count truth, adds extraction stage logs and single-page blocked handling,
and updates contract/docs/tests.

## Tasks

### 1. Classification and routing

- [ ] 2.1 Add extraction `error_code: "blocked"` with fixed sanitized message; add a shared block/consent
  marker module used by engines and extraction; update `EXTRACTION_ERROR_MESSAGES`, schema enum/boundary
  validation, docs and examples (R5, D4). Verify: schema/model tests reject inconsistent states and
  accept `blocked`.
- [ ] 2.2 Refactor HTTP extraction to inspect status and content type before parsing: JSON media types
  only (`application/json`, `*+json`) pretty-print to text; `text/plain`/`text/markdown` return raw text
  (no JSON sniffing/marker scan); HTML uses trafilatura; map 401/403/429 and challenge/consent HTML to
  `blocked`, 202/other non-2xx to `fetch_failed`, timeouts to `timeout`, malformed JSON to
  `extraction_failed`; skip browser after explicit denial/challenge (R5, R6, D4). Verify: fixtures for
  403, 429, 202, malformed JSON, GitHub JSON, plain/markdown, HTML.
- [ ] 2.3 Apply marker detection to HTML/browser content only (DOM selectors plus short visible text
  `< SHORT_PAGE_CHARS`; long-article exemption retained); never scan raw JSON/text bodies; reject
  200 challenge/consent pages and preserve legitimate short HTML pages without length-only failure;
  keep empty final content as `empty` (R5, D4). Verify: fixtures for 200 challenge/consent, long
  article mentioning bot words, JSON/text with `captcha`/`access denied`, legitimate short page.
- [ ] 2.4 Update browser extraction to use shared marker predicates before accepting rendered content;
  return legitimate short unblocked content and preserve empty state; keep browser page-open counters
  correct in tests (R5, D4). Verify: browser fakes for blocked/short/empty/article pages.

### 2. Service projection, logs and docs

- [ ] 2.5 Update service extraction projection so failed items keep search summaries and successful
  calls, stable code/message pairs are emitted, truncation marker/word count match returned content and
  JSON never opens browser or trafilatura; add domain blocked-extraction error and map single-page
  `get_single_web_page_content` to provider `error.code == "extraction_blocked"` with safe message and
  `details.request_id` (R5, R6, D4). Verify: service/tool tests with mock transport/browser counters and
  single-page blocked cases.
- [ ] 2.6 Add extraction stage-duration logs (HTTP fetch, content-type parse, browser fetch when used,
  total) keyed by `request_id` with safe URL identifiers and no exception/URL secrets; verify
  `primp` third-party INFO URL suppression/anonymization and document remaining limitations (R7, D5).
  Verify: caplog assertions for stages/request_id/redaction.
- [ ] 2.7 Update `docs/tool-contract.md`, examples, `docs/compatibility.md` and `CHANGELOG.md` for
  blocked extraction, `extraction_blocked`, JSON/text representation, truncation and date provenance;
  update existing tests whose expectations invert (short pages, 403 fallback, 202/429 engine/extraction
  codes, exact outcome dicts, protocol parity stripping `retrieved_at` and `request_id`)
  (R9, D4, D6, D7). Verify: contract doc-example/schema tests pass.
- [ ] 2.8 Add deterministic regression fixtures for every issue #30 extraction/content finding and
  protocol compliance for new codes/representation in eager/dynamic stdio/HTTP modes (R5, R6, R9).
  Verify: targeted + protocol suites pass offline.

## Rollout

Same feature branch/PR release flow as plan Rollout; no separate rollout.
