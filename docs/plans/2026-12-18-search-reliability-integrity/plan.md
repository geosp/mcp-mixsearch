---
title: Search reliability, result integrity and structured diagnostics
status: draft
created: 2026-12-18
updated: 2026-12-18
risk: rigorous
triggers: [public-contract, security, architecture, migration, concurrency]
design_review: { status: passed, rounds: 1, last: 2026-12-18 }
approved: null
adr_review: null
---

# Search reliability, result integrity and structured diagnostics

## Summary

Issue #30 showed search outages with no actionable detail, relative links, duplicate results, merged
snippets, false-success extraction of bot walls, JSON wrapped as Markdown, null publication dates where
only snippet dates were visible, and missing timing evidence. This plan adds stable per-engine error
codes, upstream status, retryability and an explicit fallback decision; bounded retries/deadlines with
`Retry-After`; safe redirect resolution and URL validation; blocked-page classification;
content-type-aware extraction; and request IDs with stage-duration logs. Diagnostic footers in search
text and provider error text make status, outcomes and fallback visible to text-only MCP hosts while
per-result Markdown and partial results are preserved. Because 3.0.0 consumers validate strict
schemas (`additionalProperties: false`), new required fields and enum values are **breaking**: the
contract ships as **4.0.0** with migration docs, deterministic offline fixtures and a manual live
repeat check.

```text
tool call (request_id) ─► engines+retries ─► raw rows ─► URL validate/resolve ─► RRF fuse
      └─► fallback decision (not_needed | attempted if below limit) ─► fallback when needed
      └─► extraction: status/content-type routing ─► blocked/fetch/empty/success ─► structured + text result + logs
```

## Why

The deployed stack on 2026-12-18 was `mcp-mixsearch` 3.0.0 (image digest in notes.md#d8), Service Kit
0.4.1, FastMCP 4.1.4 and the `ddgs` 9.16.1 library. In that session 5/11 searches were `partial`; one
total failure took 9.97 s with fallback executed but its diagnostics invisible to a text-only agent;
two Stack Overflow 403 pages became `fetch_status: "success"`; six links were relative `/go/v1/...`;
one DDGS row merged five titles/snippets; inline snippet dates did not populate `published_date` (the
contract keeps unknown dates null); and eight GitHub JSON fetches each triggered trafilatura errors
plus a browser round-trip (~1 s each). Current `engine_outcomes` has no error code/status/retryability
and fallback is absent unless attempted; extraction ignores response status/content type; logs lack
request correlation and structured stage durations beyond success-engine elapsed seconds. Detailed
evidence and root-cause/layer mapping are in [notes.md](notes.md) (notes.md#d8).

## What changes

- **BREAKING:** `engine_outcomes` adds required `error_code`, `retryable` and `upstream_status`; search responses add required `fallback` (`engine`, `status`, `reason`) and `request_id`; `PageContent` adds `request_id`; extraction `error_code` adds `blocked`; single-page blocked extraction maps to provider error `extraction_blocked`. Contract moves to 4.0.0 (supersedes ADR-0004 at close).
- Engine failures map to stable codes with safe diagnostics; retryable non-timeout failures get bounded
  backoff/`Retry-After` retries inside the per-engine deadline; fallback decisions are always reported;
  primaries still run concurrently for fusion quality.
- Search results validate/resolve supported provider redirects through explicit allowlisted origins and
  bounded guarded hops, drop unsafe/malformed/merged rows, and count/report rejection per D3; canonical
  duplicates fuse before RRF with provenance preserved.
- Extraction routes by HTTP status and content type: JSON/text as text in `full_content`, HTML via
  trafilatura; denials, 401/403/429 and challenge/consent HTML become errors; 202 becomes
  `fetch_failed`; legitimate short HTML pages stay valid; explicit truncation is preserved.
- Every tool call gets a `request_id` in success payloads and provider error details and in provider
  logs with per-stage durations; query/URL secrets and raw exception text stay out of output/logs;
  third-party `primp` INFO URL logs are suppressed/anonymized; search Markdown gains a diagnostics
  footer so partial/success status, outcomes and fallback are visible to text-only hosts.
- Deterministic mocks/fixtures cover every finding; docs/examples/compatibility/changelog and a manual
  live repeat record accompany release 4.0.0.

### Non-goals

- No bypassing provider access controls or anti-bot walls; no new search providers or provider APIs; no
  fork of `ddgs` (upstream issue linked instead).
- No cross-request circuit breaker/persistent telemetry; no cancelling primaries when another engine
  reaches the limit (RRF agreement/provenance retained).
- No new structured JSON field or `content_type` field in result items; `full_content` stays a string.
- No snippet-derived publication dates or video-specific extraction heuristics.

## Terms

- **MCP tools**: `full_web_search` (search + optional extraction), `get_web_search_summaries` (search summaries), `get_single_web_page_content` (single-page extraction). "Both search tools" means the first two.
- **Source**: requested result type `web | news | images | videos`; the browser fallback is eligible only for `web`.
- **Discovery modes**: `eager` advertises all three tools and allows direct `tools/call`; dynamic advertises `search_tools` and `call_tool`, which proxies a named tool; direct vs proxied calls must return equivalent payloads apart from per-call fields.
- **Provider error envelope**: `isError: true` with `structuredContent.error = {code, message, details?}` and human-readable text; `search_failed` uses `details.reason` (`all_engines_failed | no_applicable_engine`), `details.engine_outcomes`, `details.fallback` and `details.request_id`.
- **Search states**: `status` is `success | partial | empty`; `fetch_status` is `not_requested | success | empty | error`; extraction `error_code` is `url_not_allowed | fetch_failed | timeout | extraction_failed | blocked`.
- **request_id**: Opaque per-tool-call identifier (`secrets.token_hex(8)`) shared by response, provider error details and logs for that call.
- **Engine error code**: Stable enum `timeout | rate_limited | blocked | unexpected_response | http_error | network_error | execution_failed | invalid_result`; null unless outcome is error/timeout.
- **upstream_status**: Numeric HTTP status when an engine's upstream response supplied one; else null.
- **Retryable**: Whether the same engine call may succeed after backoff; false for `timeout` (deadline/worker overlap), blocked, malformed, unexpected or denied responses.
- **Fallback decision**: Required object `{engine, status, reason}` with status `not_configured | not_eligible | not_needed | attempted` and fixed reasons (`no_fallback_engine`, `source_not_web`, `fallback_unsupported_source`, `results_at_limit`, `results_below_limit`); precedence is D1/notes.md#d1.
- **Provider redirect**: Supported search-provider link wrapper (DuckDuckGo `/l/?uddg=`, relative `/go/v1/...`) resolved only through the allowlisted provider origin and bounded guarded hops.
- **URL guard**: Existing `URLGuard` in `features/web_search/url_safety.py`; checks scheme/public host on every fetch/redirect hop.
- **Blocked extraction**: Bot-wall, challenge, consent-only or explicit access-denied response mapped to `fetch_status: "error"` with stable code/message.
- **Content-type routing**: Choosing raw JSON/text or HTML extraction from validated media type before trafilatura or the browser; JSON is recognized only by JSON media types, not text sniffing.
- **Stage duration**: Provider log field (ms) per engine attempt/retry, fallback decision, extraction phase and tool total, correlated by `request_id`.
- **Text-only host**: MCP client/model that surfaces only `content[0].text`, not `structuredContent`.
- **Service Kit**: `mcp-service-kit` v0.4.1 dependency; supplies server lifecycle, dynamic discovery, framework error normalization and output-schema validation.
- **RRF**: Reciprocal rank fusion in `fusion.py`: each engine's list is deduplicated by normalized URL, scores `1/(60+rank)` sum per normalized URL, and labels merge in configured engine order.
- **Notes**: `notes.md` in this plan folder holds evidence, root-cause map and detailed mechanics referenced by section (e.g. notes.md#d1).

## Requirements

### R1 · Engine diagnostics and fallback decisions are explicit

Every configured primary and attempted fallback outcome carries `error_code`, `retryable` and `upstream_status`; both search responses and `search_failed.details` include the required `fallback` decision, chosen in precedence order `not_configured` (no engine) → `not_eligible` (`source_not_web` if non-web, else `fallback_unsupported_source`) → `not_needed` (`results_at_limit`) → `attempted` (`results_below_limit`), with no raw exception text.

- **Given** a failed engine returning HTTP 429, **when** a search completes, **then** its outcome has status `error`, `error_code: "rate_limited"`, `upstream_status: 429`, `retryable: true`.
- **Given** a blocked engine page or HTTP 403, **when** a search completes, **then** its outcome has `error_code: "blocked"`, `retryable: false` and safe text only.
- **Given** fused results meet the limit and a fallback engine exists for a web search, **when** the search finishes, **then** `fallback` is `{engine: "<label>", status: "not_needed", reason: "results_at_limit"}` and the fallback is not called.
- **Given** no fallback engine is configured, **when** any search runs, **then** `fallback` is `{engine: null, status: "not_configured", reason: "no_fallback_engine"}`.
- **Given** a non-web source or unsupported fallback source, **when** a search runs, **then** `fallback` is `not_eligible` with reason `source_not_web` or `fallback_unsupported_source` respectively.
- **Given** results are below the limit for an eligible fallback, **when** the search runs, **then** `fallback` is `{engine: "<label>", status: "attempted", reason: "results_below_limit"}` and its outcome is appended to `engine_outcomes`.
- **Given** direct and dynamic `call_tool` invocation, **when** the same search fails, **then** both return identical diagnostics and fallback fields apart from the unique `request_id`.

### R2 · Retries, deadlines and provider overlap are bounded

Engine attempts are bounded by retryable-only retries with capped backoff and `Retry-After` clipped by the per-engine deadline; timeout outcomes are never retried; primaries still complete for fusion quality; fallback stops at the limit; no circuit breaker is added.

- **Given** repeated retryable non-timeout failures (e.g. 429), **when** the engine runs, **then** attempts stop at the configured maximum or deadline and logs record safe diagnostics, attempt count and safe duration.
- **Given** a non-retryable blocked/unexpected error or a `timeout`, **when** the engine runs, **then** it is called once (no second DDGS worker overlap).
- **Given** DDGS and DuckDuckGo share a failing provider, **when** mocked deterministically, **then** both report their own status/code/retryability within the deadline and partial results survive.

### R3 · Advertised URLs are validated, resolved and canonicalized safely

Search results advertise only validated absolute http(s) URLs; supported redirects use explicit provider-origin allowlists and bounded guarded hops inside the engine deadline; malformed/merged rows are rejected with deterministic outcomes; canonical duplicates fuse with provenance.

- **Given** a relative `/go/v1/...` result whose allowlisted mocked redirect reaches a public canonical URL, **when** resolved, **then** the emitted URL is the absolute canonical target.
- **Given** a redirect to a private host, a non-allowlisted relative path, or the hop cap, **when** resolved, **then** the row is rejected and no unsafe/relative URL is advertised.
- **Given** two engines return canonical/equivalent URLs, **when** fused, **then** one result carries both engine labels in configured order without RRF double-counting.
- **Given** some invalid rows are dropped, **when** the engine finishes, **then** `status` is based on accepted rows and `result_count` is the accepted count; **given** all returned rows are invalid, **then** the outcome is `error` with `error_code: "invalid_result"` and `result_count: 0`; **given** an empty engine result, **then** `empty`.

### R4 · Publication dates remain honest

`published_date` is an explicit engine-provided date (verbatim) ordered by occurrence rank then configured engine order; it is null when absent and never inferred from snippets.

- **Given** a snippet/title containing an inline date with no engine field, **when** converted/fused, **then** `published_date` is null.
- **Given** engine date fields, **when** fused, **then** the first occurrence date by best rank then configured engine order is preserved; missing dates stay null.
- **Given** DDGS video rows exposing `published`, **when** converted, **then** `published_date` maps verbatim (or null when absent).

### R5 · Unusable or blocked extraction is never success

Blocked or non-content extraction responses are stable errors, never successful content; explicit statuses map deterministically (401/403/429 and challenge/consent HTML → `blocked`; 202 and other non-2xx → `fetch_failed`; timeouts → `timeout`; malformed JSON → `extraction_failed`); browser fallback is skipped after denial/challenge; legitimate short HTML stays success; searches/summaries remain.

- **Given** an HTTP 403 response, **when** extraction runs, **then** no browser fallback occurs and the item is `fetch_status: "error"`, `error_code: "blocked"`, fixed message.
- **Given** HTTP 200 challenge/consent HTML (`Enable JavaScript and cookies to continue` or consent wall), **when** extraction runs, **then** the item is `error`/`blocked`, never `success`.
- **Given** HTTP 202 or 429, **when** extraction runs, **then** the item is an error (`fetch_failed` for 202, `blocked` for 429) and never success.
- **Given** a legitimate short page such as Example Domain, **when** extracted, **then** `fetch_status: "success"` with non-empty content.
- **Given** a blocked/denied single-page extraction, **when** `get_single_web_page_content` returns, **then** `error.code == "extraction_blocked"`, fixed message and safe `details.request_id`.

### R6 · Content-type routing preserves JSON, text and explicit truncation

Extraction chooses representation from validated status and media type without adding result fields: JSON media types (`application/json`, `*+json`) pretty-print to text in `full_content` without trafilatura/browser; `text/plain`/`text/markdown` return raw text; HTML uses trafilatura; malformed JSON is `extraction_failed`; truncation marker and `word_count` match returned content.

- **Given** a 200 `application/json` GitHub API response, **when** extracted, **then** `full_content` is pretty JSON and the browser is not opened with no trafilatura parse error.
- **Given** `text/plain` containing JSON-looking text, **when** extracted, **then** it is returned raw without JSON pretty-printing or block-marker scanning.
- **Given** malformed JSON with a JSON media type, **when** extracted, **then** the item is `fetch_status: "error"`, `error_code: "extraction_failed"`.
- **Given** `max_content_length` truncation or an HTML article, **when** extracted, **then** the explicit truncation marker/`word_count` match and HTML markdown remains readable.

### R7 · Request IDs and stage durations correlate every call safely

Each tool call carries one unique `request_id` into success payloads and provider error details; provider-owned logs for tool, engine attempts/retries, fallback decision, extraction phases and final outcome carry the same `request_id` and durations; provider-owned logs never include raw queries, URL secrets, exception text or secrets, and third-party `primp` INFO URL logs are suppressed/anonymized.

- **Given** a tool call through eager or dynamic discovery, **when** it completes, **then** response `request_id` equals every provider-owned stage log's `request_id` and durations are non-negative.
- **Given** two concurrent calls, **when** logs are inspected, **then** each provider log line carries the matching request ID without cross-talk and third-party primp INFO URL lines are absent from provider logging.
- **Given** any provider error, **when** returned, **then** `details.request_id` is present and no raw query/URL/exception/secret appears in output or provider logs; extraction failures remain per-result items inside a successful search payload sharing the response request_id.

### R8 · Text diagnostics are visible on success, partial and error results

Search Markdown gains a diagnostics footer (`Status`, `Engine outcomes` with code/upstream/retryable, `Fallback`, `Request ID`) for success/partial/empty responses; provider error text includes code, safe message, request ID and search failure reason/outcomes/fallback; per-result lines remain unchanged.

- **Given** a partial search over a text-only MCP host, **when** Markdown is returned, **then** status, failed engine code/retryability, fallback decision and request ID are visible without parsing structuredContent.
- **Given** total search failure, **when** the tool returns, **then** `content[0].text` shows `search_failed`, reason, each engine's status/error_code/retryable, fallback and `request_id`, with no raw exception text.
- **Given** a successful search, **when** Markdown is produced, **then** existing per-result lines still render and the diagnostics footer is appended.

### R9 · Contract 4.0.0, deterministic fixtures and protocol tests are complete

Schema, examples, contract/compatibility docs, changelog and tests reflect 4.0.0; offline deterministic fixtures cover total/partial failure, fallback decisions, relative redirects, duplicates, merged snippets, blocked extraction, unknown dates, content-type routing and truncation; direct/dynamic stdio/HTTP calls validate the new contract; no kit defect is expected.

- **Given** documented examples, **when** validated, **then** they pass advertised schemas/envelopes including new fields/codes and `extraction_blocked`.
- **Given** eager/dynamic protocol clients over stdio and HTTP, **when** scenarios run, **then** structured diagnostics match (excluding per-call `request_id`) and equivalent text is returned with no secrets.
- **Given** a fresh locked sync, **when** inspected, **then** version is 4.0.0 and Service Kit is 0.4.1; if a kit defect is found, a linked issue explains the deviation.

### R10 · Live repeat check records before/after evidence without CI dependence

A manual check in `docs/demos/2026-12-18-search-reliability-integrity/README.md` records `Result`, `Machine`, `Versions` (commit, image digest/tag, dependencies, engine config without secrets), `Who ran it`, exact sanitized `Commands`, and `Observations` (before/after outcomes, latency, limitations/rate-limit caveats); CI stays offline/deterministic.

- **Given** the demo record, **when** reviewed, **then** it contains every required field, a verified build identity (commit + image digest/tag), safe repeated issue queries/sanitized equivalents with no secrets/private data, and before/after numbers.
- **Given** the default test run, **when** no live marker is selected, **then** no network calls are made.

## Decisions

### D1 · Structured outcomes and explicit fallback decision

Add required diagnostics to every outcome and a required `fallback` decision object to both search responses and `search_failed` details; extend `SearchExecutionError` to carry fallback/request id metadata; derive codes from exception types/HTTP statuses at the provider boundary. Rejected: bare statuses (cannot distinguish rate limit, block or unexpected page) or diagnostics only in logs. Details: notes.md#d1

### D2 · Bounded retry/fallback policy with retryable carriers

Retry only retryable non-timeout errors a bounded number of times (max 2 attempts total, base 0.5 s cap 5 s) with `Retry-After` parsed as delta-seconds/HTTP-date and clipped by deadline; `SearchEngineResponseError`/`_run_engine` classify transport errors; timeout outcomes are not retried (uncancellable DDGS `to_thread` work can overlap); primaries stay concurrent; fallback stops at limit. Rejected: retrying timeouts, aggressive retries, cancelling primaries, cross-request breaker state. Details: notes.md#d2

### D3 · Service-owned guarded URL resolver and deterministic row validation

Create `ProviderURLResolver` in `url_safety.py` injected into `WebSearchService` (client+guard) and run validation/resolution inside the engine attempt deadline with per-row isolation, per-hop timeout, concurrency cap and `follow_redirects=False`; resolve only explicit allowlisted provider origins (`/go/v1/` -> `https://search.brave.com`, `/l/?uddg=`), drop others; reject malformed/merged rows via conservative predicates (`title` >300 chars or 3+ title separators, `description` >4000 chars) and record rejected counts/outcome per R3; file upstream `ddgs` issue without changing default backend. Rejected: network I/O in sync parsers, path-only origin guessing, default backend change, fork. Details: notes.md#d3

### D4 · Extraction classification, shared block markers and content-type routing

Add extraction `error_code: "blocked"` and single-page provider error `extraction_blocked`; stop browser fallback on denial/challenge; use shared block/consent marker module for HTML/browser only (short visible text/DOM; never raw JSON/text; long-article caveat retained); deterministic status mapping per R5; JSON only by media type; `full_content` stays text. Rejected: mapping blocked to `extraction_failed`, adding `content_type`, length-only failure rules, sniffing JSON from text. Details: notes.md#d4

### D5 · Request IDs, stage durations and log redaction

Generate one request ID per tool call via context helper; include in success payloads and provider error details; log stage durations keyed by it with redacted identifiers; suppress/anonymize third-party `primp` INFO URL logs via logger config/filter and document remaining third-party limits. Rejected: logs-only (hosts cannot correlate failures), exposing durations in success payloads, pretending third-party logs obey provider log rules. Details: notes.md#d5

### D6 · Keep publication dates engine-sourced and ordered

Do not parse snippet/title dates; preserve explicit engine fields verbatim including DDGS video `published`, first available by occurrence rank/configured engine order, null otherwise. Rejected: heuristic snippet date parsing. Details: notes.md#d6

### D7 · Release as 4.0.0 with kit 0.4.1 and migration docs

New required fields/enums in strict schemas are breaking; bump to 4.0.0 with compatibility/migration docs, examples and changelog; keep Service Kit 0.4.1 after confirming error normalizer/output validation and dynamic proxy preserve provider results; open a linked kit issue only if a defect appears. Rejected: 3.1.0 (strict `additionalProperties: false` clients reject new fields), copying the kit normalizer. Details: notes.md#d7

### D8 · Surface diagnostics in both text and structured output

Render diagnostics footers on search success/partial/empty Markdown and safe code/message/request ID/reason/outcomes/fallback in provider error text while keeping per-result lines unchanged. Rejected: structured-only success/partial diagnostics (text-only agent missed them). Details: notes.md#d8

### D9 · Supersede ADR-0004 with ADR-0005 at plan close

ADR-0004 is accepted and fixes the previous outcome shape/extraction code list; this plan's contract changes are recorded in a new ADR-0005 that supersedes ADR-0004 at close, and ADR-0004 is never edited. Rejected: editing ADR-0004 or leaving supersession implicit. Details: notes.md#d7

## Assumptions

- 3.0.0 tag/image is the compatibility baseline; the owner tags 4.0.0 after merge (ADR-0002 still governs image publishing).
- Service Kit 0.4.1 preserves provider error `ToolResult` and dynamic proxy `structuredContent` unchanged (confirmed in installed source and protocol tests); if a concrete defect appears, open/link a kit issue.
- Supported relative redirects are limited to explicit provider-origin allowlist entries (observed `/go/v1/` -> `https://search.brave.com`); unknown relative paths are dropped rather than guessed, and live evidence may extend the explicit allowlist.
- Retry constants are provider-owned defaults (max 2 attempts total, base 0.5 s, cap 5 s); tests use fake engines/patched constants and no real waits; timeout outcomes are not retried.
- Legitimate short content is recognized by non-empty extraction plus absence of block/consent markers; JSON/text responses are never block-marker scanned.
- Sanitized synthetic fixtures recreate reported shapes; no raw user queries, tokens or opaque provider parameters are committed.

## Risks

- Breaking 3.0.0 consumers → major version 4.0.0, migration/compatibility table, schema-validated examples, direct/dynamic protocol tests.
- Retries and per-row redirect resolution add load/latency → bounded attempts, deadline-capped `Retry-After`, no timeout retries, per-hop timeout/concurrency cap, monitoring via stage logs.
- Redirect resolver creates SSRF/source mismatch risk → `URLGuard` per hop, explicit allowlist, http(s)-only, hop cap, per-row drop, mock private-host/unlisted-origin tests.
- Malformed-row predicate drops valid rows → conservative constants, fixture for valid titles with separators and merged row, upstream issue, safe rejected-count logs.
- Bot-wall markers misclassify legitimate pages → DOM/short-HTML marker scope, JSON/text exclusion, shared marker module, fixtures for short legitimate/long-article/JSON/text cases.
- Logs/response IDs leak query/URL/secrets → provider-owned safe fields only, third-party `primp` INFO suppression, redaction regression tests; demo limits documented.
- ADR conflict/migration misses → ADR-0005 supersedes ADR-0004 at close, decision-log entry, compatibility migration, consumer cache wording.

## Rollout & rollback

Deliver on one feature branch `feat/30-search-reliability-integrity` in three reviewed phases, with a single PR closing #30; the owner tags `v4.0.0` after merge. Consumers validating 3.0.0 strict schemas must not deploy 3.0.0-incompatible code against a 4.0.0 server; upgrade/migrate consumer schemas and models before or together with the 4.0.0 server deploy, or keep the pinned 3.0.0 image digest until ready. Merging moves the floating `:main`/`:latest` images before the `v4.0.0` tag exists (ADR-0002), so floating-tag users move to 4.0.0 on merge; pin immutable digests/tags and monitor added retry/redirect load via stage logs. Rollback redeploys the recorded 3.0.0 digest/tag together with rolling back consumers to 3.0.0 schema/models; discard consumer-side caches keyed to incompatible 4.0.0 schemas/error states (no server persistent data/caches exist beyond the in-memory URL guard cache). The manual live repeat records before (3.0.0) and after (4.0.0 build) observations and limitations.

## Open questions

- None.

## Impact

- Packages / directories: `features/web_search/` (`models.py`, `url_safety.py`, `engines.py`, `extraction.py`, `service.py`, `schemas.py`, `tool.py`, `fusion.py` as needed; shared block markers module), `config.py`, `tests/`, `docs/`, `docs/decision-log.md`, `docs/adrs/0005-*.md` (created at close), `docs/demos/`, `CHANGELOG.md`, `pyproject.toml`, `uv.lock`, `AGENTS.md` (status when plan closes).
- Data: none server-side; no database/persistent state; consumer caches invalidated in rollout.

## Links

- [Issue #30](https://github.com/geosp/mcp-mixsearch/issues/30) — reported reliability, integrity, extraction and observability findings.
- [notes.md](notes.md) — evidence, root-cause map and detailed mechanics (linked by section anchors).
- [ADR-0004](../adrs/0004-structured-search-failure-and-extraction-errors.md) — current 3.0.0 failure/extraction contract and redaction baseline, to be superseded by ADR-0005 at close.
- [docs/tool-contract.md](tool-contract.md) and [docs/compatibility.md](compatibility.md) — 3.0.0 contract and migration baseline to update.
- Previous plan: `2026-12-17-structured-search-failure-semantics` — added structured outcomes, engine outcomes, `search_failed`, extraction states and safe errors; this plan extends it.
- Upstream `ddgs` parser issue — to be filed during implementation with a sanitized fixture; link recorded in notes.md#d3.

## Phases

| Phase | Title | Status | Tasks |
| --- | --- | --- | --- |
| 01 | Search reliability, diagnostics, URL integrity and request correlation | draft | 0/11 |
| 02 | Extraction integrity and content-type routing | draft | 0/8 |
| 03 | Contract release 4.0.0, verification and live repeat research | draft | 0/6 |

## Decision log

<!-- Empty until a post-approval change. -->
