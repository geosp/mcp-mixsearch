---
title: Search reliability, result integrity and structured diagnostics
status: draft
created: 2026-12-18
updated: 2026-12-18
risk: rigorous
triggers: [public-contract, security, architecture, migration, concurrency]
design_review: { status: none, rounds: 0, last: null }
approved: null
adr_review: null
---

# Search reliability, result integrity and structured diagnostics

## Summary

Issue #30 showed search outages with no actionable detail, relative links, duplicate results, merged
snippets, false-success extraction of bot walls, JSON wrapped as Markdown, null dates and no timing
evidence. This plan adds stable per-engine error codes, upstream status, retryability and an explicit
fallback decision; bounded retries/deadlines; safe redirect resolution and URL validation; blocked-page
classification; content-type-aware extraction; and request IDs with stage-duration logs. Error text
also exposes safe diagnostics to text-only MCP hosts while successful Markdown and partial results are
preserved. The typed contract change ships as **4.0.0** with migration docs, deterministic offline
fixtures and a manual live repeat check.

```text
tool call (request_id) ─► engines+retries ─► outcomes+fallback decision ─► URL validate/resolve
                                                                                └► RRF dedup/fuse
      └─► extraction: status/content-type ─► blocked/fetch/empty/success ─► structured + text result
```

## Why

The deployed stack on 2026-12-18 was `mcp-mixsearch` 3.0.0 (digest in notes.md#d8), Service Kit 0.4.1,
FastMCP 4.1.4 and ddgs 9.16.1. In that session 5/11 searches were `partial`; one total failure took
9.97 s with fallback executed but its diagnostics invisible to a text-only agent; two Stack Overflow
403 pages became `fetch_status: "success"`; six links were relative `/go/v1/...`; one row merged five
titles/snippets; and eight GitHub JSON fetches each triggered trafilatura errors plus a browser
round-trip (~1 s each). Current `engine_outcomes` has no error code/status/retryability and fallback is
absent unless attempted; extraction ignores response status/content type; logs have no request ID or
stage timings. Root causes and layer mapping are in notes.md#d8.

## What changes

- **BREAKING:** `engine_outcomes` adds required `error_code`, `retryable` and `upstream_status`; search
  responses add required `fallback` (`engine`, `status`, `reason`) and `request_id`; `PageContent` adds
  `request_id`; extraction `error_code` adds `blocked`. Contract moves to 4.0.0.
- Engine failures map to stable codes with safe diagnostics; retryable failures get bounded
  backoff/Retry-After retries inside the per-engine deadline; fallback decisions are always reported;
  primaries still run concurrently for fusion quality.
- Search results validate/resolve supported provider redirects through bounded guarded hops, drop
  unsafe/malformed/merged rows and canonicalize duplicates before RRF while preserving provenance.
- Extraction routes by HTTP status and content type: JSON/text as text in `full_content`, HTML via
  trafilatura; denials/challenge/consent pages become errors; legitimate short pages stay valid;
  explicit truncation is preserved.
- Every tool call gets a `request_id` in structured output/provider error details and in logs with
  per-stage durations; query/URL secrets and raw exception text stay out of output/logs; provider
  error text renders safe diagnostics for text-only hosts.
- Deterministic mocks/fixtures cover every finding; docs/examples/compatibility/changelog and a manual
  live repeat record accompany release 4.0.0.

### Non-goals

- No bypassing provider access controls or anti-bot walls; no new search providers or provider APIs; no
  fork of `ddgs` (upstream issue linked instead).
- No cross-request circuit breaker/persistent telemetry; no cancelling primaries when another engine
  reaches the limit (RRF agreement/provenance retained).
- No new structured JSON field or `content_type` field in result items; `full_content` stays a string.
- No snippet-derived publication dates; no live-network deterministic CI tests.

## Terms

- **request_id**: Opaque per-tool-call identifier (`secrets.token_hex(8)`) shared by response, provider error details and logs for that call.
- **Engine error code**: Stable enum `timeout | rate_limited | blocked | unexpected_response | http_error | network_error | execution_failed | invalid_result`; null unless outcome is error/timeout.
- **upstream_status**: Numeric HTTP status when an engine's upstream response supplied one; else null.
- **Retryable**: Whether the same engine call may succeed after backoff; false for blocked, malformed, unexpected or denied responses.
- **Fallback decision**: Required object `{engine, status, reason}` with status `not_configured | not_eligible | not_needed | attempted` and a fixed safe reason string.
- **Provider redirect**: Supported search-provider link wrapper (DuckDuckGo `/l/?uddg=`, relative `/go/v1/...` redirect) resolved by bounded guarded hops.
- **URL guard**: Existing `URLGuard` in `features/web_search/url_safety.py`; checks scheme/public host on every fetch/redirect hop.
- **Blocked extraction**: Bot-wall/challenge/consent-only/access-denied response mapped to `fetch_status: "error"` with a stable extraction code and fixed message.
- **Content-type routing**: Choosing raw JSON/text or HTML extraction from validated media type/body before trafilatura or the browser.
- **Stage duration**: Server log field (ms) per engine attempt/retry, fallback decision, extraction phase and tool total, correlated by `request_id`.
- **Text-only host**: MCP client/model that surfaces only `content[0].text`, not `structuredContent`.

## Requirements

### R1 · Engine diagnostics and fallback decisions are explicit

Every configured primary and attempted fallback outcome carries `error_code`, `retryable` and `upstream_status`; both search responses always include the required `fallback` object; failure details mirror the same diagnostics with no raw exception text.

- **Given** a failed engine returning HTTP 429, **when** a search completes, **then** its outcome has status `error`, `error_code: "rate_limited"`, `upstream_status: 429`, `retryable: true`.
- **Given** a blocked engine page or HTTP 403, **when** a search completes, **then** its outcome has `error_code: "blocked"`, `retryable: false` and safe text only.
- **Given** fused results meet the limit, **when** a web search finishes, **then** `fallback` is `{engine: "<label>", status: "not_needed", reason: "results_at_limit"}` and the fallback is not called; **given** non-web/unsupported source, **then** `not_eligible`; **given** no fallback engine, **then** `not_configured`; **given** short results, **then** `attempted` with the outcome appended.
- **Given** direct and dynamic `call_tool` invocation, **when** the same search fails, **then** both return identical diagnostics and fallback fields.

### R2 · Retries, deadlines and provider overlap are bounded

Retryable engine failures get bounded retries with backoff honoring `Retry-After` inside the per-engine
deadline; non-retryable failures are not retried; primaries still complete for fusion quality and
fallback is skipped once the limit is met; no circuit breaker is added.

- **Given** repeated retryable failures, **when** the engine runs, **then** attempts stop at the max or deadline and logs record safe diagnostics and attempt count.
- **Given** a non-retryable blocked/unexpected error, **when** the engine runs, **then** it is called once.
- **Given** DDGS and DuckDuckGo share a failing provider, **when** mocked deterministically, **then** both report their own status/code/retryability within the deadline and partial results survive.

### R3 · Advertised URLs are absolute, canonical and provenance-safe

Search results never expose relative, malformed or non-http(s) URLs; supported provider redirects are
resolved through bounded URL-guard-checked hops; canonical duplicates fuse with merged `engines`
provenance; unresolvable/unsafe/malformed rows are dropped safely.

- **Given** a relative `/go/v1/...` result whose mocked redirect reaches a public canonical URL, **when** resolved, **then** the emitted URL is the absolute canonical target.
- **Given** a redirect to a private host or more than the hop cap, **when** resolved, **then** the row is dropped and no unsafe/relative URL is advertised.
- **Given** relative and canonical forms of the same page from two engines, **when** fused, **then** one result carries both engine labels in configured order.
- **Given** a DDGS row merging several titles/snippets into one URL, **when** validated, **then** the row is rejected and only a safe diagnostic is logged.

### R4 · Publication dates remain honest

`published_date` is only an explicit engine-provided date (verbatim) and null when absent; it is never
inferred from snippets, titles or descriptions.

- **Given** a snippet/title containing an inline date with no engine date field, **when** converted, **then** `published_date` is null.
- **Given** an engine date field, **when** fused, **then** the first available engine date is preserved and a missing date stays null.

### R5 · Unusable or blocked extraction is never success

Explicit 401/403/429/202 responses and detected challenge/consent/bot-wall pages (HTTP or browser)
produce `fetch_status: "error"` with a stable `error_code` and fixed message; browser fallback does not
run after explicit denial/challenge; legitimate short pages stay successful; searches/summaries remain.

- **Given** an HTTP 403 response, **when** extraction runs, **then** no browser fallback occurs and the item reports `fetch_status: "error"`, `error_code: "blocked"`, fixed message.
- **Given** HTTP 200 challenge/consent content (`Enable JavaScript and cookies to continue` or consent wall), **when** extraction runs, **then** the item is `error`/`blocked`, never `success`.
- **Given** HTTP 202 or 429, **when** extraction runs, **then** the item is an error (`fetch_failed` or `blocked`) and never success.
- **Given** a legitimate short page such as Example Domain, **when** extraction runs, **then** `fetch_status: "success"` with non-empty content.

### R6 · Content-type routing preserves JSON, text and explicit truncation

Extraction inspects validated response status/media type/body: JSON is pretty-printed as text in `full_content` and never sent to trafilatura or the browser; `text/plain`/`text/markdown` return raw text; HTML uses trafilatura; truncation notes and `word_count` match; no result schema field is added.

- **Given** a 200 `application/json` GitHub API response, **when** extracted, **then** `full_content` is pretty JSON text, the browser is not opened and trafilatura logs no parse error.
- **Given** malformed JSON with a JSON media type, **when** extracted, **then** the item is a safe `extraction_failed` error.
- **Given** `max_content_length`, **when** content is truncated, **then** the explicit marker is present and `word_count` describes returned content.
- **Given** an HTML article, **when** extracted, **then** readable markdown is unchanged.

### R7 · Request IDs and stage durations correlate every call safely

Each tool call generates a unique `request_id` included in success payloads and provider error details; logs for tool, engine attempts/retries, fallback decision, extraction phases and final outcome carry the same `request_id` and per-stage durations; raw queries, URL query/path secrets, exception text and secrets are never logged.

- **Given** a tool call through eager or dynamic discovery, **when** it completes, **then** response `request_id` equals every stage log's `request_id` and durations are non-negative numbers.
- **Given** two concurrent calls, **when** their logs are inspected, **then** each log line carries the matching request ID without cross-talk.
- **Given** any provider error, **when** returned, **then** `details.request_id` is present and no raw query/URL/exception/secret appears in output or logs.

### R8 · Error text exposes safe diagnostics to text-only hosts

Provider error `content[0].text` includes the error code, safe message, request ID and (for search
failures) reason, engine outcome diagnostics and fallback decision; successful Markdown stays unchanged.

- **Given** total search failure over a text-only MCP host, **when** the tool returns, **then** `content[0].text` shows `search_failed`, reason, each engine's status/`error_code`/`retryable` and `request_id`, with no raw exception text.
- **Given** a successful search, **when** Markdown is produced, **then** existing result format is unchanged apart from newly documented states.

### R9 · Contract 4.0.0, deterministic fixtures and protocol tests are complete

Schema, examples, contract/compatibility docs, changelog and tests reflect 4.0.0; offline deterministic
fixtures cover total/partial failure, fallback decisions, relative redirects, duplicates, merged
snippets, blocked extraction, unknown dates, content-type routing and truncation; direct and dynamic
stdio/HTTP calls validate the new contract; no kit defect is expected.

- **Given** documented examples, **when** validated, **then** they pass advertised schemas and error-envelope checks including new fields/codes.
- **Given** eager and dynamic protocol clients over stdio and HTTP, **when** each scenario runs, **then** structured diagnostics match and equivalent text is returned with no secrets.
- **Given** a fresh locked sync, **when** the package is inspected, **then** version is 4.0.0 and Service Kit stays 0.4.1 (or a linked kit issue explains any required change).

### R10 · Live repeat check records before/after evidence without CI dependence

A manual check records machine, deployed digest/version, engine configuration, commands, repeated
original queries where safe, before/after outcomes/latency and limitations, with no secrets; CI stays
offline/deterministic.

- **Given** the manual check record, **when** a reviewer reads it, **then** it states build versions/config, before/after observations with numbers, rate-limit caveats and the verified build link.
- **Given** the default test run, **when** no live marker is selected, **then** no network calls are made.

## Decisions

### D1 · Extend outcomes and always report the fallback decision

Add required diagnostics to every outcome and a required `fallback` decision object to both search
responses and `search_failed` details; derive codes from exception types/HTTP statuses at the provider
boundary. Rejected: bare statuses (cannot distinguish rate limit, block or unexpected page) or
diagnostics only in logs. Details: notes.md#d1

### D2 · Bounded retry/backoff within a deadline; no circuit breaker

Retry only retryable engine errors a bounded number of times with capped exponential backoff and
`Retry-After` clipped by the deadline; keep primaries concurrent and fallback skipped at the limit.
Rejected: aggressive retries (worsen 429s), cancelling primaries (loses RRF agreement), cross-request
breaker state (not requested, adds shared state). Details: notes.md#d2

### D3 · Provider-side URL/parser validation and safe redirect resolution

Accept only absolute http(s) URLs; unwrap known provider redirects and resolve supported relative
redirects through guarded bounded hops before fusion; reject merged/malformed rows; file an upstream
`ddgs` issue without changing default backend. Rejected: changing default backend list, forking `ddgs`,
advertising relative/unchecked links. Details: notes.md#d3

### D4 · Classify blocked extraction and route JSON/text by content type

Add extraction `error_code: "blocked"` for denials/challenge/consent pages, stop browser fallback on
explicit denial/challenge, accept legitimate short content, and return JSON/text as text in
`full_content` without new fields. Rejected: mapping blocked to `extraction_failed`, adding a
`content_type` field, length-only failure rules. Details: notes.md#d4

### D5 · Request ID in structured responses; durations in logs

Generate one request ID per tool call, include it in success payloads and provider error details, and
log stage durations keyed by it with redacted identifiers. Rejected: logs-only (hosts cannot correlate
reported failures), including all durations in success payloads (expands contract/leaks internals).
Details: notes.md#d5

### D6 · Keep publication dates engine-sourced only

Do not parse snippet/title dates; preserve explicit engine fields verbatim and return null otherwise.
Rejected: heuristic snippet date parsing (invented/inconsistent dates). Details: notes.md#d6

### D7 · Release as 4.0.0 with kit 0.4.1 and migration docs

New required fields/enums in strict schemas are breaking; bump to 4.0.0, update docs/examples/
compatibility/changelog, and keep Service Kit 0.4.1 after confirming error normalizer/output validation
and dynamic proxy preserve the contract. Rejected: 3.1.0 (strict `additionalProperties: false` clients
reject new fields), copying the kit normalizer. Details: notes.md#d7

### D8 · Surface safe diagnostics in error text as well as structured content

Render code/message/request ID/reason/outcomes/fallback in error Markdown text while keeping successful
Markdown unchanged. Rejected: structured-only diagnostics (the observed text-only agent missed them).
Details: notes.md#d8

## Assumptions

- 3.0.0 tag/image is the compatibility baseline; the owner tags 4.0.0 after merge.
- Service Kit 0.4.1 preserves provider error `ToolResult` and dynamic proxy `structuredContent` unchanged (confirmed in installed source and protocol tests); no kit change is expected unless a concrete defect appears.
- Relative `/go/v1/...` redirects originate from supported Brave-provider output and map to that provider origin; if live evidence shows another supported origin, update the mapping rather than fetching arbitrary relative targets.
- Retry limits/backoff constants are provider-owned defaults (no new required config); tests use deterministic clocks/fakes.
- Legitimate short content is recognizable by non-empty extraction plus absence of block/consent markers, not a length threshold alone.
- Sanitized synthetic fixtures recreate reported shapes; no raw user queries, tokens or opaque provider parameters are committed.

## Risks

- Breaking 3.0.0 consumers → major version 4.0.0, migration table, schema-validated examples, direct/dynamic protocol tests.
- Retries worsen rate limits/latency → only retryable errors, bounded attempts, deadline-capped `Retry-After`, no retry for blocked/denied, deterministic tests.
- Redirect resolver creates SSRF risk → reuse `URLGuard` on every hop, http(s)-only, hop cap, drop unsafe/unresolvable rows, mock private-host tests.
- Malformed-row heuristic drops valid results → conservative validation with explicit fixture and upstream issue; log only safe code.
- Bot-wall markers misclassify legitimate pages → marker/DOM-based classification, fixtures for short legitimate pages and long articles mentioning bot words.
- Logs/response IDs leak query/URL/secrets → safe fields only and redaction regression tests.

## Rollout & rollback

Deliver on one feature branch `feat/30-search-reliability-integrity` in three reviewed phases, with a
single PR closing #30; the owner tags `v4.0.0` after merge. Merging moves the floating `:main`/`:latest`
images before the tag; pin immutable digests/tags. Rollback redeploys the recorded 3.0.0 digest/tag
(image digest in notes.md#d8) with a 3.0.0-aware consumer; discard caches keyed to incompatible
schemas/error states. No database migration exists; Service Kit remains 0.4.1. The manual live repeat
records before (3.0.0) and after (4.0.0 build) observations.

## Open questions

- None.

## Impact

- Packages / directories: `features/web_search/` (`models.py`, `engines.py`, `extraction.py`, `service.py`, `url_safety.py`, `schemas.py`, `tool.py`, `fusion.py` as needed), `config.py`, `tests/`, `docs/`, `CHANGELOG.md`, `pyproject.toml`, `uv.lock`, `AGENTS.md` (status when plan closes).
- Data: none; no persistent state/database; in-memory URL guard cache only.
- Jobs / APIs: three MCP tool success/error contracts, search-provider HTTP calls/redirects, extraction HTTP/browser routes, log schema, container release.

## Links

- [Issue #30](https://github.com/geosp/mcp-mixsearch/issues/30) — reported reliability, integrity, extraction and observability findings.
- [ADR-0004](../adrs/0004-structured-search-failure-and-extraction-errors.md) — current 3.0.0 failure/extraction contract and redaction baseline.
- [docs/tool-contract.md](tool-contract.md) and [docs/compatibility.md](compatibility.md) — 3.0.0 contract and migration baseline to update.
- Previous plan `2026-12-17-structured-search-failure-semantics` — added structured outcomes, `search_failed`, extraction states and safe errors; this plan extends it.
- Upstream `ddgs` parser issue — to be filed during implementation with a sanitized fixture; link recorded in notes.md#d3.

## Phases

| Phase | Title | Status | Tasks |
| --- | --- | --- | --- |
| 01 | Search reliability, diagnostics, URL integrity and request correlation | draft | 0/11 |
| 02 | Extraction integrity and content-type routing | draft | 0/7 |
| 03 | Contract release 4.0.0, verification and live repeat research | draft | 0/5 |

## Decision log

<!-- Empty until a post-approval change. -->
