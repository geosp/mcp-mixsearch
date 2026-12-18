---
title: Search reliability, result integrity and structured diagnostics
status: closed
created: 2026-12-18
updated: 2026-12-18
risk: rigorous
triggers: [public-contract, security, architecture, migration, concurrency]
design_review: { status: passed, rounds: 2, last: 2026-12-18 }
approved: 2026-12-18
adr_review: 2026-12-18
---

# Search reliability, result integrity and structured diagnostics

## Summary

Issue #30 showed search outages with no actionable detail, relative links, duplicate results, merged
snippets, false-success extraction of bot walls, JSON wrapped as Markdown, null publication dates
(where only non-authoritative snippet dates were visible), and missing timing evidence. This plan adds
stable per-engine error codes, upstream status, retryability and an explicit fallback decision;
bounded retries/deadlines with `Retry-After`; guarded redirect/URL validation and canonical dedup;
rejection of malformed/merged rows; blocked-page classification; content-type-aware extraction;
request IDs with stage logs; and diagnostics footers in search/error text for text-only MCP hosts.
Publication dates remain engine-sourced (null when absent, never inferred from snippets). Provider
logs redact queries/URL secrets and suppress/anonymize third-party URL-bearing INFO logs. Because
3.0.0 consumers validate strict schemas (`additionalProperties: false`), new required fields/enums are
**breaking**: the contract ships as **4.0.0** with migration docs, offline fixtures and a manual live
repeat check.

```text
tool call (request_id) ─► engines+retries ─► rows ─► validate/resolve (allowlisted, guarded) ─► RRF fuse
      └─► fallback decision: not_configured | not_eligible | not_needed | attempted ─► fallback if needed
      └─► extraction: status/media-type routing ─► error(blocked/fetch_failed/timeout/...) | empty | success
      └─► structured result + text footer/error diagnostics + provider stage logs
```

## Why

The deployed stack on 2026-12-18 was `mcp-mixsearch` 3.0.0 (image digest
`sha256:9639…c045de`, engine config and logs are in [notes.md](notes.md) section d8), Service Kit 0.4.1,
FastMCP 4.1.4 and `ddgs` 9.16.1. In that session 5/11 searches were `partial`; one total failure took 9.97 s with
fallback executed but its diagnostics invisible to a text-only agent; two Stack Overflow 403 pages
became `fetch_status: "success"`; six links were relative `/go/v1/...`; one DDGS row merged five
titles/snippets; inline snippet dates left `published_date` null (correctly, because no engine date
was supplied); and eight GitHub JSON fetches each triggered trafilatura errors plus a browser
round-trip (~1 s each). Current `engine_outcomes` lacks error code/status/retryability, fallback is
absent unless attempted, extraction ignores status/content type, and logs lack request correlation and
structured stage durations beyond success-engine elapsed seconds.

## What changes

- **BREAKING:** `engine_outcomes` adds required `error_code`, `retryable` and `upstream_status`;
  search responses add required `fallback` and `request_id`; `PageContent` adds `request_id`;
  extraction adds `blocked`; single-page extraction adds provider error codes (`extraction_blocked`,
  `fetch_failed`, `timeout`, `extraction_failed`). Contract moves to 4.0.0 (ADR-0005 supersedes
  ADR-0004 at close).
- Engine failures map to stable codes; retryable non-timeout failures get bounded retries/backoff
  inside the per-engine deadline; timeout outcomes are never retried; fallback decisions are always
  reported; primaries stay concurrent for RRF quality.
- Results are validated/resolved before fusion: only allowlisted relative provider redirects are
  probed through bounded guarded streamed hops; unsafe/malformed/merged rows are rejected; accepted
  rows determine `result_count`; canonical duplicates fuse using the existing `engines` provenance
  list.
- Extraction routes by status/media type: JSON media types pretty-print as text, text/XML returns raw
  text, HTML uses trafilatura, binary/unknown types become `extraction_failed`; denials/challenge/
  consent become `blocked`, 202/other non-2xx become `fetch_failed`; browser navigation status and
  markers are checked; short legitimate HTML stays valid; truncation stays explicit.
- Every tool call has a `request_id` in success payloads/provider error details and in provider logs
  with per-result (`result_index`) extraction-stage durations; queries/URL secrets/exceptions never
  appear in provider logs; third-party `primp`/`ddgs` URL-bearing INFO logs are suppressed or
  anonymized; search Markdown gains a diagnostics footer.
- Deterministic mocks/fixtures cover every finding; docs/examples/compatibility/changelog and a manual
  live repeat record accompany release 4.0.0.

### Non-goals

- No bypassing provider access controls; no new search providers/APIs; no fork of `ddgs` (upstream
  issue draft recorded in notes.md#d3, not yet filed; rejected merged rows reduce results until
  fixed there).
- No cross-request circuit breaker/persistent telemetry; no cancelling primaries early (RRF
  agreement/provenance retained).
- No structured JSON/content-type field in result items; `full_content` stays text.
- No snippet-derived publication dates or video-specific extraction heuristics.

## Terms

- **MCP tools**: `full_web_search` (search + optional extraction), `get_web_search_summaries` (search summaries), `get_single_web_page_content` (single-page extraction).
- **Search tools / responses**: "both search tools" are `full_web_search` and `get_web_search_summaries`; their `SearchResponse`/`SummaryResponse` payloads are the "search responses".
- **Source**: requested result type `web | news | images | videos`; primaries are the configured engines queried concurrently; the fallback is the optional configured engine (Brave browser) attempted only for `web` when fused results are below the limit.
- **limit**: clamped requested result count `1–10` (`limit`/`top_n` arg); **per-engine deadline**: configured `ENGINE_TIMEOUT_SECONDS` (default 10 s) limiting each engine's `search` call; fallback uses its own 30 s timeout.
- **Discovery modes**: eager advertises all three tools for direct `tools/call`; dynamic advertises `search_tools`/`call_tool` which proxies a named tool; direct and proxied results must match apart from per-call fields (`request_id`, clocks).
- **Provider error envelope**: `isError: true` with `structuredContent.error={code,message,details?}` and text content; `search_failed` details use reason `all_engines_failed` (every applicable engine failed/timed out) or `no_applicable_engine` (no engine supports source), outcomes, fallback and request_id.
- **Search states**: `status` `success | partial | empty`; `fetch_status` `not_requested | success | empty | error`; extraction `error_code` `url_not_allowed | fetch_failed | timeout | extraction_failed | blocked`.
- **request_id**: per-call opaque identifier (`secrets.token_hex(8)`) in success payloads and provider error `details.request_id`, shared with provider logs.
- **Engine error code**: `timeout | rate_limited | blocked | unexpected_response | http_error | network_error | execution_failed | invalid_result`; null unless status is `error`/`timeout`; `retryable` is false for success/empty/unsupported and for timeout/blocked/unexpected/invalid_result.
- **upstream_status**: numeric HTTP status when an upstream response supplied one; else null.
- **Fallback decision**: required `{engine,status,reason}`; statuses `not_configured | not_eligible | not_needed | attempted`; reasons `no_fallback_engine | source_not_web | fallback_unsupported_source | results_at_limit | results_below_limit`. Precedence: `not_configured` if no fallback engine; else `not_eligible` if source is not web (`source_not_web`) or fallback lacks web (`fallback_unsupported_source`, custom configs only); else `not_needed` at/above limit (`results_at_limit`); else `attempted` below limit (`results_below_limit`) with the fallback outcome appended.
- **Occurrence rank / provenance / normalized URL**: rank is a 1-based position in an engine's list after per-engine URL dedup; provenance is the existing result `engines` label list; normalized URL is `fusion.normalize_url` (lowercase scheme/host, drop `www.`, default port, fragment, tracking params, trailing slash, sort query) applied after redirect resolution.
- **Provider redirect / URL guard**: supported wrappers resolved only via explicit allowlisted origins (DuckDuckGo `/l/?uddg=` → `https://duckduckgo.com`, observed `/go/v1/...` → `https://search.brave.com`) and bounded hops; `URLGuard` checks scheme/public host per hop (DNS rebinding between check/connect remains unprevented as documented in `url_safety.py`).
- **Blocked extraction**: bot-wall, challenge, consent-only or explicit access-denied response mapped to error state with stable code/message.
- **Provider-owned logs / URL secrets**: records emitted by this server's loggers (`features.web_search`, `server`); URL secrets include query strings, fragments, userinfo, opaque tokens and path parameters; safe log identifier is scheme+host or short hash; third-party `primp` and `ddgs`/`ddgs.*` URL-bearing INFO logs are suppressed/anonymized.
- **Stage duration / result_index**: provider log duration in ms tagged with `request_id`; extraction logs add 1-based `result_index` within the response result list (no URLs needed).
- **Text-only host**: MCP client/model that surfaces only `content[0].text`.
- **Service Kit**: `mcp-service-kit` v0.4.1 dependency supplying lifecycle, discovery, framework error normalization and output-schema validation.
- **Components**: `ddgs` is the metasearch library run via `asyncio.to_thread` (sync, uncancellable); `primp` is its HTTP client; `trafilatura` extracts HTML main content; `_run_engine` wraps per-engine timeout/outcome; `SearchExecutionError` carries search-failure details; `SearchEngineResponseError` is the base for engine page errors.
- **RRF**: reciprocal rank fusion in `fusion.py`: each engine list is deduped by normalized URL, scores `1/(60+rank)` sum per URL, and labels merge in configured engine order from contributing engine indices.
- **ADR constraints**: ADR-0002 says images hold the app and `:main`/`:latest` move on main pushes; ADR-0004 is the current 3.0.0 failure/extraction contract; ADR-0005 supersedes ADR-0004 at close.
- **Notes**: `notes.md` holds evidence, root-cause map and mechanics referenced by section anchors (e.g. notes.md#d1).

## Requirements

### R1 · Engine diagnostics and fallback decisions are explicit

Every engine outcome and search response reports safe diagnostics and an explicit fallback decision.

- **Given** a failed engine returning HTTP 429, **when** a search completes, **then** its outcome has status `error`, `error_code: "rate_limited"`, `upstream_status: 429`, `retryable: true`.
- **Given** a blocked engine page or HTTP 403, **when** a search completes, **then** its outcome has `error_code: "blocked"`, `retryable: false` and safe text only.
- **Given** fused results meet the limit, **when** a web search finishes, **then** `fallback` is `{engine: "<label>", status: "not_needed", reason: "results_at_limit"}` (no fallback call).
- **Given** no fallback engine is configured, **when** any search runs, **then** `fallback` is `{engine: null, status: "not_configured", reason: "no_fallback_engine"}`.
- **Given** a non-web source, **when** a search runs, **then** `fallback` is `not_eligible` with reason `source_not_web`.
- **Given** a custom fallback without web support, **when** a search runs, **then** `fallback` is `not_eligible` with reason `fallback_unsupported_source`.
- **Given** results below the limit, **when** an eligible fallback exists, **then** `fallback` is `attempted` with reason `results_below_limit` and its outcome is appended.
- **Given** direct and dynamic `call_tool` invocation, **when** the same failure occurs, **then** both return identical diagnostics/fallback fields apart from their unique `request_id`.

### R2 · Retries, deadlines and provider overlap are bounded

Engine attempts retry only retryable non-timeout errors within the per-engine deadline; timeouts are never retried; fallback stops at the limit; no circuit breaker is added.

- **Given** repeated retryable non-timeout failures, **when** the engine runs, **then** attempts stop at max 2 attempts or deadline and logs record safe attempt count/duration.
- **Given** a non-retryable error, `timeout`, or `Retry-After` larger than remaining deadline, **when** the engine runs, **then** no retry is scheduled and the last safe diagnostic (e.g. `rate_limited`, 429) is preserved.
- **Given** DDGS and DuckDuckGo share a failing provider, **when** mocked deterministically, **then** both report their own status/code/retryability within the deadline and partial results survive.

### R3 · Advertised URLs are validated, resolved and canonicalized safely

Search results advertise only validated absolute http(s) URLs; supported redirects resolve through explicit origin allowlists and bounded guarded hop probes; rejected rows follow deterministic outcome rules; canonical duplicates fuse with provenance.

- **Given** a relative `/go/v1/...` result whose allowlisted mocked redirect reaches a public canonical URL, **when** resolved, **then** the emitted URL is the absolute canonical target.
- **Given** a private hop, non-allowlisted relative path, malformed merged row, or hop cap, **when** resolved/validated, **then** the row is rejected and no unsafe/relative URL is advertised.
- **Given** two engines return canonical/equivalent URLs, **when** fused, **then** one result carries both labels from `engines` in configured order without RRF double-counting.
- **Given** some rows are rejected and at least one accepted, **when** the engine finishes, **then** `status` follows accepted rows and `result_count` is accepted count; **given** all engine-returned rows rejected as malformed/unsafe, **then** outcome is `error` with `error_code: "invalid_result"`, `result_count: 0`; **given** all unresolved due to resolution timeout, **then** `error_code: "timeout"`; **given** empty engine result, **then** `empty`.

### R4 · Publication dates remain honest

`published_date` is an explicit engine-provided date (verbatim) ordered by occurrence rank then configured engine order; it is null when absent and never guessed from snippets.

- **Given** a snippet/title containing an inline date with no engine field, **when** converted/fused, **then** `published_date` is null.
- **Given** engine date fields, **when** fused, **then** the first occurrence by best rank then configured engine order is preserved; missing dates stay null.
- **Given** DDGS video rows exposing `published`, **when** converted, **then** that explicit value maps verbatim (or null when absent).

### R5 · Unusable or blocked extraction is never success

Blocked or non-content extraction returns stable errors, never successful content; extraction failures keep search calls successful and summaries available.

- **Given** HTTP 401/403/429, **when** extraction runs, **then** no browser fallback occurs and the item is `error`/`blocked` with fixed message.
- **Given** HTTP 200 challenge/consent HTML, **when** extraction runs, **then** the item is `error`/`blocked`; **given** HTTP 202 or other non-2xx, **then** `error`/`fetch_failed`; timeout → `timeout`; malformed JSON → `extraction_failed`.
- **Given** a legitimate short HTML page, **when** extracted, **then** `fetch_status: "success"`; **given** an extraction error, **then** the search call remains successful with results/summaries and the per-result error pair.
- **Given** a blocked/denied/failed single-page extraction, **when** `get_single_web_page_content` returns, **then** provider error code is `extraction_blocked`/`fetch_failed`/`timeout`/`extraction_failed` respectively, with fixed message and safe `details.request_id` (URL guard keeps `url_not_allowed`, unexpected stays `internal_error`).

### R6 · Content-type routing preserves JSON, text and explicit truncation

Extraction selects text representation from validated status/media type without adding result fields.

- **Given** 200 `application/json` GitHub API body, **when** extracted, **then** `full_content` is pretty JSON and neither trafilatura nor browser runs.
- **Given** `text/plain` containing JSON-looking text or `application/xml`, **when** extracted, **then** decoded raw text returns without JSON pretty-printing or block-marker scanning; **given** JSON media type with malformed body, **then** `error/extraction_failed`.
- **Given** binary/unknown media type (`application/pdf`, `image/*`, `application/octet-stream`), **when** extracted, **then** `error/extraction_failed` with no browser fallback; **given** 204 or 200 empty body, **then** `fetch_status: "empty"`.
- **Given** missing/unparseable Content-Type, **when** body decodes as HTML-like markup, **then** HTML extraction runs, else `extraction_failed`; **given** truncated HTML or article, **then** truncation marker/`word_count` match and markdown remains readable.

### R7 · Request IDs and stage durations correlate every call safely

Each tool call returns one unique `request_id` in success payloads and provider error details; provider-owned logs for tool/engine/fallback/extraction stages (with `result_index`) carry the same id and durations; provider logs redact queries/URL secrets/exceptions; third-party `primp`/`ddgs` URL-bearing INFO logs are suppressed or anonymized.

- **Given** eager/dynamic invocation, **when** it completes, **then** response `request_id` matches provider stage logs and durations are non-negative.
- **Given** two concurrent calls, **when** logs are inspected, **then** provider log lines carry matching ids with no cross-talk and no primp/ddgs URL-bearing INFO lines.
- **Given** any provider error, **when** returned, **then** `details.request_id` exists and output/provider logs contain no raw query, URL beyond scheme+host/hash, exception text or secret; extraction failures remain per-result items sharing the search response id.

### R8 · Text diagnostics are visible on success, partial and error results

Search Markdown gains a diagnostics footer (`Status`, `Engine outcomes` with code/upstream/retryable, `Fallback`, `Request ID`) for success/partial/empty; provider error text includes code/message/request ID/reason/outcomes/fallback; per-result lines stay unchanged.

- **Given** a partial search over a text-only host, **when** Markdown is returned, **then** status, failed engine code/retryability, fallback and request ID are visible.
- **Given** total search failure, **when** the tool returns, **then** `content[0].text` shows `search_failed`, reason, each engine's status/code/retryable, fallback and `request_id` with no raw exception text.
- **Given** a successful search, **when** Markdown is produced, **then** existing per-result lines still render and the diagnostics footer is appended.

### R9 · Contract 4.0.0, deterministic fixtures and protocol tests

Schema, examples, contract/compatibility docs, changelog and tests reflect 4.0.0; offline deterministic fixtures cover every finding/state; direct/dynamic stdio/HTTP calls validate the contract; kit remains 0.4.1 unless a linked kit issue explains a defect.

- **Given** documented examples, **when** validated, **then** they pass schemas/envelopes including new fields/codes.
- **Given** eager/dynamic protocol clients over stdio/HTTP, **when** scenarios run, **then** structured diagnostics match (excluding per-call fields) and equivalent text is returned with no secrets.
- **Given** fresh locked sync, **when** inspected, **then** version is 4.0.0 and Service Kit is 0.4.1.

### R10 · Live repeat check records before/after evidence without CI dependence

A manual check in `docs/demos/2026-12-18-search-reliability-integrity/README.md` records `Result`, `Machine`, `Versions` (commit, image digest/tag, dependencies, engine config without secrets), `Who ran it`, exact sanitized `Commands`, and `Observations` from issue-recorded queries repeated verbatim where safe or sanitized equivalents when needed; CI stays offline.

- **Given** the demo record, **when** reviewed, **then** it contains every required field, verified build identity, safe queries, and before/after outcomes/latency/rate-limit caveats.
- **Given** default test run, **when** no live marker is selected, **then** no network calls occur.

## Decisions

### D1 · Structured outcomes, diagnostics and fallback decision

Add required `error_code`/`retryable`/`upstream_status` to outcomes and required `fallback` to search responses and `search_failed` details; `SearchExecutionError` carries fallback/request-id metadata; codes map from domain exceptions/HTTP statuses (429 rate_limited, 403 blocked, 202 unexpected/rate_limit per engine, 5xx http_error, timeouts timeout, DDGS classes per notes.md#d1). Rejected: bare statuses or log-only diagnostics. Details: notes.md#d1

### D2 · Bounded retry policy and carriers

Retry max 2 attempts total with base 0.5 s cap 5 s only for retryable non-timeout errors. Parse `Retry-After` delta-seconds/HTTP-date from domain metadata or `httpx.HTTPStatusError`. Skip retry when delay leaves no deadline budget and return the last diagnostic. Never retry timeout. Primaries stay concurrent; fallback runs only below limit; no breaker. Rejected: retrying timeouts/stalling, aggressive retries, cancelling primaries, breaker state. Details: notes.md#d2

### D3 · Guarded URL resolver, row validator and canonical dedup

`ProviderURLResolver` lives in `url_safety.py` with injected client/guard, its own hop-timeout constant, a service-scoped concurrency semaphore, streamed no-body GET probes, `follow_redirects=False`/max 5 hops and URLGuard per hop. It validates/resolves rows after engine search under a separate 5 s resolution deadline and probes only allowlisted origins (`/l/`→DuckDuckGo, `/go/v1/`→Brave). Row predicates live in `row_validation.py` on converted `SearchResult` fields; they reject multiple raw URLs, title >300 chars or 4+ separator segments with repeated/long shape, and description >4000 chars. Accepted count determines `result_count`; rejection is logged safely only. All malformed/unsafe rows → `invalid_result`; resolution timeout with none accepted → `timeout`; duplicates use existing `normalize_url`/RRF dedup. Rejected: network I/O in sync parsers, path-only origin guessing, default backend change, fork. Details: notes.md#d3

### D4 · Extraction classification, shared markers and URL/router rules

Add extraction `blocked` and single-page provider error codes (`extraction_blocked`, `fetch_failed`, `timeout`, `extraction_failed`; URL guard keeps `url_not_allowed`, unexpected stays `internal_error`). Use a shared marker module for HTML/browser DOM plus short visible text only; never scan JSON/text/XML, and retain the long-article exemption. Apply deterministic status/media-type mapping per R5/R6, inspect browser navigation status, and skip browser after denial/block. `full_content` stays text. Rejected: mapping blocked to `extraction_failed`, new `content_type` field, length-only rules, JSON sniffing. Details: notes.md#d4

### D5 · Request IDs, stage logs, redaction and third-party suppression

`request_id` uses a context helper in new `observability.py` and appears in success models and provider error details. Provider logs include stage durations and extraction `result_index`; queries/URL secrets are redacted to scheme+host or hash. Suppress or anonymize `primp` and `ddgs`/`ddgs.*` INFO URL/exception logs via server logging config. Rejected: logs-only, durations in success payloads, ignoring third-party logs. Details: notes.md#d5

### D6 · Engine-sourced publication dates

Only explicit engine fields populate `published_date` (Brave `age`, DDGS news `date`, DDGS video `published`), ordered by occurrence rank/configured engine order; snippet dates never parsed; null when unknown. Rejected: snippet inference. Details: notes.md#d6

### D7 · Release 4.0.0 with kit 0.4.1, migration docs and ADR-0005

New required fields/enums break strict 3.0.0 clients; release 4.0.0 with `docs/compatibility.md` migration, schema-validated examples, changelog, decision-log entry, and ADR-0005 superseding ADR-0004 at close (never edit ADR-0004); keep kit 0.4.1, open linked kit issue only on concrete defect; update explicit inverted tests/fakes. Rejected: 3.1.0, copying kit normalizer, editing ADR-0004. Details: notes.md#d7

### D8 · Text diagnostics on success, partial and errors

Append diagnostics footer (`Status`, `Engine outcomes` with code/upstream/retryable, `Fallback`, `Request ID`) to search Markdown and render code/message/request ID/reason/outcomes/fallback in provider error text while preserving per-result lines. Rejected: structured-only diagnostics. Details: notes.md#d8

### D9 · Rollout/rollback order and ADR supersession

Server 4.0.0 deploys first or with a dual-shape/tolerant consumer schema; strict-4.0 consumers never precede the server; pin 3.0.0 digests until ready. Rollout/rollback includes added-load bound/trigger and consumer-server paired rollback; ADR-0005 supersedes ADR-0004 at close. Rejected: strict consumer-first order, implicit ADR change.

## Assumptions

- 3.0.0 tag/image is the baseline; owner tags 4.0.0 after merge; ADR-0002 image publishing stays unchanged.
- Service Kit 0.4.1 preserves provider error `ToolResult`/dynamic `structuredContent`; if a defect appears, open/link a kit issue.
- Explicit provider-origin allowlist starts with `/l/`→`https://duckduckgo.com` and `/go/v1/`→`https://search.brave.com`; unknown relative paths are rejected, not guessed; live evidence may extend the allowlist.
- Retry constants are provider defaults (max 2 attempts, base 0.5 s, cap 5 s); resolution budget 5 s, max 5 hops, service-scoped concurrency cap; tests patch constants/fake engines without real waits.
- Legitimate short HTML is non-empty extraction without block/consent markers; JSON/text/XML are never marker-scanned; DNS rebinding between URLGuard check/connect remains unprevented.
- Sanitized synthetic fixtures recreate shapes; no raw user queries, tokens or opaque provider parameters are committed.

## Risks

- Breaking consumers → 4.0.0 migration/docs/examples, direct/dynamic protocol parity, server-first/tolerant rollout.
- Retry/redirect load → bounded attempts, skip retries without deadline budget, no timeout retries, streamed bodyless probes, allowlisted origins only, service-scoped concurrency cap, worst-case bound ≈ `10 rows × 5 hops` per search; monitor stage logs and roll back pinned digest if provider load spikes.
- SSRF/source mismatch → URLGuard per hop, allowlist origins, hop cap, http(s)-only; DNS-rebinding caveat documented; private/unlisted tests.
- Merged-row heuristic limits → structural signals, conservative predicates, boundary fixtures (valid multi-separator title, merged fixture, documented residual short-merge shape), result-loss caveat and upstream ddgs issue.
- Bot-wall false positives/negatives → HTML/DOM/short-text marker scope, JSON/text excluded, shared marker module, browser navigation status, fixtures.
- Log/response secrets → provider-owned safe fields only, `primp`/`ddgs` INFO suppression, redaction tests, demo sanitization.
- ADR/migration gaps → ADR-0005, decision log, compatibility migration, consumer cache/rollback wording.

## Rollout & rollback

Deliver on `feat/30-search-reliability-integrity` in three reviewed phases with one PR closing #30; owner tags `v4.0.0` after merge. Deploy 4.0.0 server first, or together with a dual-shape/tolerant consumer schema; strict-4.0.0 consumers must not validate against a 3.0.0 server. Legacy consumers pin the recorded 3.0.0 image digest (notes.md section d8) until migrated. Merging moves `:main`/`:latest` before the tag (ADR-0002); pin immutable digests/tags and monitor retry/redirect load via stage logs. Rollback trigger: provider rate-limit/error growth or latency regression → restore the pinned 3.0.0 digest. Rollback: switch consumers to a 3.0-compatible/tolerant schema, then redeploy 3.0.0 server (or simultaneously); never point a strict-4.0 consumer at 3.0. Discard consumer-side caches keyed to 4.0.0 schemas/error states; no server persistent data exists beyond the in-memory URL guard cache. The manual repeat records before/after observations.

## Open questions

- None.

## Impact

- Packages / directories: `features/web_search/` (`models.py`, `url_safety.py`, `row_validation.py`, `observability.py`, `block_markers.py`, `engines.py`, `extraction.py`, `service.py`, `schemas.py`, `tool.py`, `fusion.py` as needed), `server.py` (logging config), `tests/`, `docs/`, `docs/decision-log.md`, `docs/adrs/0005-*.md`, `docs/demos/`, `CHANGELOG.md`, `pyproject.toml`, `uv.lock`, `AGENTS.md` (status).
- Data: no server persistent data; consumer-side caches invalidated per rollout.

## Links

- [Issue #30](https://github.com/geosp/mcp-mixsearch/issues/30) — reported reliability, integrity, extraction and observability findings.
- [Notes](notes.md) — evidence, root-cause map and detailed mechanics.
- [ADR-0004](../../adrs/0004-structured-search-failure-and-extraction-errors.md) — current 3.0.0 failure/extraction contract, superseded by ADR-0005 at close.
- [Tool contract](../../tool-contract.md) and [compatibility](../../compatibility.md) — 3.0.0 baseline to update for 4.0.0.
- Previous plan `2026-12-17-structured-search-failure-semantics` — added structured terms/outcomes/states; this plan extends it.
- Upstream `ddgs` parser issue — sanitized fixture and draft issue body recorded in notes.md#d3; owner to file upstream (not yet filed).

## Phases

| Phase | Title | Status | Tasks |
| --- | --- | --- | --- |
| 01 | Search reliability, diagnostics, URL integrity and request correlation | done | 11/11 |
| 02 | Extraction integrity and content-type routing | done | 8/8 |
| 03 | Contract release 4.0.0, verification and live repeat research | done | 6/6 |

## Decision log

- 2026-12-18 · Final PR #31 review remediation (F1-F6): reject malformed URLs per row without
  terminating searches; make `ProviderURLResolver` the authoritative DuckDuckGo/provider redirect
  validator (verify target with URLGuard, stop at external Location without destination requests);
  per-engine probe budgets; consent-only blocking with legitimate content+banner success and
  provider-specific search-engine marker selectors separated from webpage selectors; Playwright and
  DDGS-wrapped timeouts classified non-retryable; third-party `httpx`/`httpcore` logs suppressed and
  exception tracebacks URL-redacted. Contract stays 4.0.0; Service Kit stays 0.4.1.
- 2026-12-18 · Post-review hardening: reject control/IDNA-invalid URLs at guard/resolver boundaries; resolve nested provider wrappers and reject unresolved provider 2xx; guard direct private result URLs; treat XHTML as HTML and image/svg+xml as binary; ignore noscript markers when content exists; wrap browser parser failures; case-insensitive URL traceback redaction; docs/tests updated. Contract remains 4.0.0.
