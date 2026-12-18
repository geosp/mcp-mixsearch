---
phase: 2
title: Extraction integrity and content-type routing
status: impl-reviewed
branch: feat/30-search-reliability-integrity
base: 3f878446b39c138eb2aeddc153738d2b3cd60f21
delivers: [R5, R6, R7]
design_review: { status: passed, rounds: 2, last: 2026-12-18 }
impl_review: { status: passed, rounds: 1, last: 2026-12-18 }
approved: 2026-12-18
---

# Phase 02 · Extraction integrity and content-type routing

## Goal

Extraction reports denied/challenge/consent/binary pages as stable errors, keeps search results and
summaries available, routes JSON/text/XML/HTML by validated status/media type, checks browser navigation
status and markers, preserves truncation/word-count truth, adds per-result extraction stage logs, maps
single-page extraction errors consistently, and updates contract/docs/tests.

## Tasks

### 1. Classification, routing and shared markers

- [x] 2.1 Add extraction `error_code: "blocked"` with fixed sanitized message; add shared block/consent
  marker module (`block_markers.py`) used by engines and extraction; update `EXTRACTION_ERROR_MESSAGES`,
  schema enum/boundary validation, docs and examples (R5, D4). Verify: schema/model tests reject
  inconsistent states and accept `blocked`.
- [x] 2.2 Refactor HTTP extraction status/media-type routing: JSON media types only
  (`application/json`, `*+json`) pretty-print to text (malformed→`extraction_failed`); `text/plain`,
  `text/markdown`, other non-HTML `text/*`, `application/xml`/`text/xml` return raw decoded text;
  `text/html`/`application/xhtml+xml` use trafilatura; binary/unknown types (`application/pdf`,
  `application/octet-stream`, `image/*`, etc.)→`extraction_failed`; missing/unparseable Content-Type
  uses HTML extraction only for HTML-like markup else `extraction_failed`; 204/200 empty body→`empty`;
  401/403/429 and challenge/consent HTML→`blocked`; 202/other non-2xx→`fetch_failed`; timeout→`timeout`;
  skip browser after explicit denial/challenge (R5, R6, D4). Verify: fixtures for all status/media-type
  cases and no-browser assertions.
- [x] 2.3 Apply marker detection to HTML only (DOM selectors plus short visible text
  `< SHORT_PAGE_CHARS`; long-article exemption retained); never scan raw JSON/text/XML bodies; reject
  200 challenge/consent pages and accept legitimate short HTML without length-only failure; empty final
  content remains `empty` (R5, D4). Verify: fixtures for challenge/consent, long article mentioning bot
  words, JSON/text/XML with `captcha`/`access denied`, legitimate short page.
- [x] 2.4 Update browser extraction to inspect `page.goto`/main-frame response status and map
  401/403/429→`blocked`, other non-2xx→`fetch_failed`; run shared marker predicates only for accepted 2xx
  rendered content; keep legitimate short content and empty state correct (R5, D4). Verify: browser
  fakes for 403/500, blocked markers, short, empty, article pages with page-open counters.

### 2. Service projection, logs and docs

- [x] 2.5 Update service extraction projection so failed items keep search summaries and successful
  calls, stable code/message pairs are emitted, truncation marker/word count match returned content,
  JSON never opens browser/trafilatura; add domain `ExtractionError` and map single-page
  `get_single_web_page_content` to provider codes `extraction_blocked`, `fetch_failed`, `timeout`,
  `extraction_failed` with fixed messages, safe `details.request_id` and `details.upstream_status` when
  known (URL guard keeps `url_not_allowed`, unexpected stays `internal_error`) (R5, R6, D4). Verify:
  service/tool tests with mock transport/browser counters and all single-page error codes.
- [x] 2.6 Add extraction stage-duration logs for HTTP fetch, content-type parse, browser fetch when
  used, truncation/word count and total, tagged with `request_id` and 1-based `result_index`, with safe
  URL identifiers and no exception/URL secrets; verify `primp` and `ddgs`/`ddgs.*` third-party INFO URL/
  exception suppression/anonymization and document remaining limits (R7, D5). Verify: caplog assertions
  for stages/request_id/result_index/redaction.
- [x] 2.7 Update `docs/tool-contract.md`, `docs/examples/tool-contract-examples.json`,
  `docs/compatibility.md` and `CHANGELOG.md` for blocked extraction, single-page provider codes,
  JSON/text/XML/binary/missing media-type rules, truncation and date provenance; update existing tests
  whose expectations invert (`tests/test_extraction.py`, `test_service.py`, `test_tools.py`,
  `test_structured_output.py`, `test_engines.py` 202/429, `test_protocol_compliance.py` parity stripping
  `retrieved_at`/`request_id`) (D4, D6, D7). Verify: contract doc-example/schema tests pass.
- [x] 2.8 Add deterministic regression fixtures for every issue #30 extraction/content finding and
  protocol compliance for new extraction states/codes in eager/dynamic modes (R5, R6)
  Verify: targeted + protocol suites pass offline.

## Rollout

Same feature branch/PR release flow as plan Rollout; no separate rollout.
