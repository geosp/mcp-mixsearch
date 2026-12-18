---
title: Structured search failure semantics and extraction states
status: closed
created: 2026-12-17
updated: 2026-12-17
risk: rigorous
triggers: [public-contract, migration, architecture, security]
design_review: { status: passed, rounds: 2, last: 2026-12-17 }
approved: 2026-12-17
adr_review: 2026-12-17
---

# Structured search failure semantics and extraction states

## Summary

Automated consumers cannot currently tell a search outage from a valid no-match result, or skipped extraction from successful extraction. This plan records each configured primary engine and the attempted fallback engine outcome, including unsupported engines that are never called, returns a structured `search_failed` error when no applicable engine succeeds, and emits explicit `success`, `partial` and `empty` statuses. Full-search extraction uses the `not_requested`/`success`/`empty`/`error` enum in the advertised JSON Schema, with cross-field consistency enforced when the boundary model is built, while per-result extraction errors stay verbatim. Provider errors get distinct safe codes and `url_not_allowed` keeps only the URL guard's safe domain reason; Service Kit v0.4.1 supplies framework error envelopes, so the provider adds no parallel handler. The protocol fixture becomes deterministic and drives a real service. The contract change is breaking, versions as 3.0.0 and ships migration guidance; no current consumer adapter exists.

```text
engine outcomes ──► all applicable failed/no applicable ──► error search_failed (details: outcomes)
                 ├─► some applicable failed, ≥1 succeeded  ──► status partial + results + outcomes
                 └─► all applicable succeeded ──► status empty (0 results) | success (results)
full search ──► extraction not_requested | success | empty | error ──► schema-validated result item
```

## Why

Issue #28 reproduces five gaps left by PR #27: all-engine failure returns `status: "success"` with zero results; the tool maps response-building bugs to `search_failed` and echoes raw exception text; `status` and `fetch_status` are unrestricted strings; `include_content=False` reports `fetch_status: "success"`; and the protocol fixture has a port race and fixed teardown sleeps. `mx-knowledge` must not cache an outage as a negative result or treat skipped extraction as fetched. Framework-level failures (invalid arguments, unknown tool, unhandled exceptions) also lacked structured codes and leaked text; Service Kit v0.4.1 adds that normalization, which this plan reuses instead of duplicating.

## What changes

- The three tools (`full_web_search`, `get_web_search_summaries`, `get_single_web_page_content`) keep their existing names and discovery behavior. The two search tools add required response `status`/`engine_outcomes`; `full_web_search` adds schema-enforced extraction states and the single-page tool keeps its content contract.
- Each configured primary engine is recorded in `engine_outcomes` with `role: "primary"` in configured order; an attempted fallback is recorded with `role: "fallback"` after the primaries. An engine that does not support the requested source is recorded `unsupported` without calling it and is not counted as a successful or failed search. `result_count` is `0` for every non-success status and the raw engine result count for `success`.
- `full_web_search` and `get_web_search_summaries` return `isError` with `error.code = "search_failed"`, a safe message and `details.reason`/`details.engine_outcomes` when no applicable engine succeeds. Genuine no-match is `status: "empty"`; failed/timed-out engines with at least one successful/empty applicable engine are `status: "partial"` and keep available results.
- Full-search results carry schema-enforced `fetch_status` values `not_requested | success | empty | error`; the model enforces each state's content/preview/word-count/error combination and preserves the actual per-result extraction error string for `error`.
- **BREAKING**: response `status` and `fetch_status` vocabularies, required `engine_outcomes` fields, all-engine failure becoming `search_failed`, and framework error envelopes from Service Kit v0.4.1 change the contract. Provider errors keep `{error: {code, message, details?}}` and are not validated against the success schema; version **3.0.0** and migration notes cover each change.
- Service raises a domain `SearchExecutionError` for search execution failure; the tool maps only that to `search_failed`, maps other service/build/format failures to safe `internal_error`, keeps `url_not_allowed` with the URL guard's safe domain reason, and logs tool, code and exception class names without raw exception text or traceback.
- The protocol fixture uses pre-bound owned sockets, daemon server threads, bounded joins and startup-failure reporting; protocol support drives a real `WebSearchService` with controlled engines and a controlled extractor assigned to `service.extractor` after construction.

### Non-goals

- No changes to RRF scoring, URL normalization, engine request parameters, extraction heuristics or the shipped discovery default/eager opt-out. URL safety policy and host checks stay unchanged; only the `UnsafeURLError` message for DNS resolution drops the underlying `OSError` text.
- No changes to search engines' live APIs or `mx-knowledge` code; consumer migration is documented here and in `docs/compatibility.md`.
- No local reimplementation of Service Kit framework error normalization, validation or discovery.

## Terms

- **Tools**: the two search tools are `full_web_search` and `get_web_search_summaries`; the third is `get_single_web_page_content` (single-page extraction). "Both search tools" means the first two.
- **WebSearchService**: the `features/web_search/service.py` class that runs configured engines in parallel, fuses ranked results with RRF, optionally extracts content, and returns service dictionaries to the tools.
- **FastMCP**: the Python MCP server framework the Service Kit builds on. The kit's `BaseMCPServer.create_mcp_app` registers the tools and installs `ErrorNormalizationMiddleware` outermost and `OutputValidationMiddleware` innermost in the middleware chain.
- **URL guard**: `URLGuard` in `features/web_search/url_safety.py`; it validates the scheme and public host (and redirects) before a fetch and raises `UnsafeURLError` with a domain reason.
- **Response models**: `SearchResponse` and `SummaryResponse` in `features/web_search/schemas.py`; they advertise the wire schema. `total_results` is the number of returned results, `full_web_search(include_content=True|False)` controls extraction, and `Markdown output` is the unchanged human text in `content[0].text` while `structuredContent` carries the typed object and `outputSchema` advertises it.
- **Service Kit**: `mcp-service-kit`, pinned as a git dependency; v0.4.1 adds framework error normalization.
- **Engine outcome**: one engine attempt's `{engine, role, status, result_count}` record.
- **Applicable engine**: a configured or attempted engine that supports the requested source.
- **Primary / fallback**: primaries are the configured engines queried in parallel; the fallback is attempted only for a `web` source when fused results are below `limit`, and appended after primary outcomes.
- **RRF**: reciprocal rank fusion in `fusion.py` (score `1/(60 + rank)` per engine occurrence, sorted by descending score then best rank then configured engine order).
- **Search execution failure**: no applicable engine succeeded (all failed/timed out, or none applies).
- **Internal implementation error**: unexpected exception in service code, response formatting or boundary-model construction, distinct from search execution failure.
- **Extraction state**: the `fetch_status` of a full-search result: not requested, succeeded, empty or failed.
- **Boundary model**: the pydantic model advertised as `outputSchema` and serialized as `structuredContent`; construction enforces cross-field consistency the JSON Schema enum cannot express.
- **Framework error**: raised by FastMCP/middleware (invalid arguments, unknown tool, unhandled exception); normalized by Service Kit v0.4.1 into structured codes.
- **Discovery modes**: dynamic (the shipped default: `tools/list` exposes only `search_tools` and `call_tool`, invoked by exact name via `call_tool`) and eager (`MCP_TOOL_DISCOVERY=eager`: all three tools appear directly in `tools/list`). A direct call is `tools/call` of a tool's own name; a proxied call is `call_tool` with `{name, arguments}`.
- **Error envelope**: `isError: true` with `structuredContent.error = {code, message, details?}`; provider errors and kit framework errors use this shape, and output validation failure adds `details.structured_content`.
- **mx-knowledge**: the downstream knowledge-ingestion repository (`geosp/mx-knowledge#9`) that consumes this provider; its provider adapters are not implemented yet.
- **Protocol fixture**: the test harness that starts uvicorn servers and stdio subprocesses for wire-level contract tests (stdio and Streamable HTTP).

## Requirements

### R1 · Engine attempts and outcomes are preserved

Every configured primary engine appears once in `engine_outcomes` with `role: "primary"` in configured order, and an attempted fallback appears once with `role: "fallback"` after the primaries. `result_count` is `0` for non-success statuses and the raw engine result count for `success`; the fallback is attempted only for a `web` source when fused results are below `limit`.

- **Given** a web search with three primaries and an attempted fallback, **when** it finishes, **then** four outcomes appear with roles and statuses `success|empty|error|timeout|unsupported`.
- **Given** an engine that does not support the requested source, **when** the search runs, **then** its outcome is `unsupported`, its `search` is not called, and it is not counted as success/failure.

### R2 · Total failure is a structured tool error

When no applicable engine succeeds, both search tools return `isError: true` with `structuredContent.error.code == "search_failed"`, a safe message without raw exception text, and `details.reason` plus `details.engine_outcomes`.

- **Given** every applicable primary and attempted fallback raise or time out, **when** either tool runs, **then** the result is `search_failed` with `reason == "all_engines_failed"`.
- **Given** no engine supports the requested source, **when** either tool runs, **then** the result is `search_failed` with `reason == "no_applicable_engine"` and no engine was called.

### R3 · Empty success and partial success are distinguishable

A non-error search response has `status` in `success|partial|empty`, `engine_outcomes`, and the available fused results; `partial` is used when any applicable engine failed or timed out.

- **Given** every applicable engine succeeds and returns no matches, **when** either tool runs, **then** `isError` is false, `status == "empty"`, `total_results == 0`, and `results == []`.
- **Given** at least one applicable engine succeeds and another fails or times out, **when** either tool runs, **then** `isError` is false, `status == "partial"`, outcomes show both, and fused results are still returned.
- **Given** fallback succeeds after primary failures, **when** either tool runs, **then** its result is included and the response is `partial` with the fallback outcome present.

### R4 · Extraction states are explicit and schema-enforced

Full-search items have `fetch_status` in `not_requested|success|empty|error`; the advertised JSON Schema requires the field and encodes that enum, rejecting any other value. Boundary-model construction enforces each state's consistent content/preview/word-count/error combination before serialization; the builder only normalizes a missing internal service value to `not_requested` before emitting the required field.

- **Given** `include_content=False`, **when** full search returns items, **then** each item has `fetch_status == "not_requested"`, null `full_content`/`content_preview`/`error`, and 0 words.
- **Given** extraction returns usable text, **when** full search returns, **then** `fetch_status == "success"` and `full_content`/`content_preview` are non-null with `error == null`.
- **Given** extraction completes with no usable text, **when** full search returns, **then** `fetch_status == "empty"` with null content/preview, 0 words and null error.
- **Given** extraction raises, **when** full search returns, **then** `fetch_status == "error"`, the result's actual extraction error text is preserved, content is null and the call stays successful.

### R5 · Failure classifications are distinct and redacted

Search execution failures map to `search_failed`; unexpected service, formatting or boundary-model errors map to `internal_error`; disallowed single-page URLs map to `url_not_allowed` with the URL guard's fixed safe domain reason; framework errors use Service Kit v0.4.1 envelopes. Provider error content, structured errors and diagnostic logs omit raw exception text, tracebacks, upstream bodies and secrets, beyond the per-result extraction `error` text preserved by R4; logs record tool, code and exception class names only.

- **Given** the service raises the domain `SearchExecutionError`, **when** a tool catches it, **then** `error.code == "search_failed"` with `details.reason` and `details.engine_outcomes`.
- **Given** the service raises an unexpected exception or response formatting/model building raises, **when** a tool returns, **then** `error.code == "internal_error"` with a fixed safe message that omits the exception text, traceback and secrets.
- **Given** the URL guard rejects a single-page request, **when** the tool returns, **then** `error.code == "url_not_allowed"` with a safe domain reason and no underlying resolver/OS error text.
- **Given** invalid arguments or an unknown tool, **when** called over the wire in either discovery mode, **then** the Service Kit emits `invalid_arguments` or `unknown_tool` with a safe envelope.

### R6 · Existing search and contract behavior is preserved

Ranking, fusion, provenance, engine dates, URL safety policy and checks, discovery default/eager opt-out and successful Markdown output remain unchanged.

- **Given** the same engine results, **when** a search runs, **then** result order, merged `engines` provenance, engine dates and Markdown text match the pre-change behavior.
- **Given** no `MCP_TOOL_DISCOVERY` setting, **when** the server starts, **then** dynamic discovery remains the default and `MCP_TOOL_DISCOVERY=eager` still opts out.

### R7 · Service Kit v0.4.1 is pinned and reused

`pyproject.toml` and `uv.lock` pin `mcp-service-kit` v0.4.1; framework error normalization comes from the kit's outermost `ErrorNormalizationMiddleware`, not provider code.

- **Given** a fresh locked sync, **when** the server starts, **then** installed Service Kit is v0.4.1, `ErrorNormalizationMiddleware` is first/outermost and `OutputValidationMiddleware` last/innermost in the kit app middleware chain, and framework errors carry its structured codes.
- **Given** a tool returns a provider error result, **when** the kit normalizer sees it, **then** its code and structured content pass through unchanged.

### R8 · Protocol fixture is deterministic and covers the contract

The protocol tests drive real `WebSearchService` output with controlled engines/extractor across eager and dynamic modes over stdio and Streamable HTTP, validating output against the advertised schemas and branching only on `isError` and `error.code`; startup/teardown is deterministic.

- **Given** a failing server startup (including uvicorn's `SystemExit`) or test teardown, **when** the fixture runs, **then** sockets are pre-bound and owned before serving, server threads are daemonized and joined with a bounded wait, sockets are closed on every path, and startup failures propagate to the test.
- **Given** each success/empty/partial/search-failure/extraction/malformed-search/internal/framework scenario, **when** exercised over both transports and modes, **then** the advertised schema/code contract holds and no raw exception text appears.

### R9 · Breaking contract changes are versioned and documented

Version **3.0.0**, the changelog, contract examples, `docs/tool-contract.md` and `docs/compatibility.md` document every schema/behavior change and consumer migration step.

- **Given** a consumer built against 2.0.0, **when** it reads `docs/compatibility.md`, **then** it finds the new status/extraction vocabularies, required fields, all-failure error and framework codes.
- **Given** documented success/error examples, **when** tests validate them, **then** they match the advertised schemas and envelope shape.

## Decisions

### D1 · Record outcomes internally and expose them on the wire

Add an `EngineOutcome` dataclass and make `supported_sources` the single engine capability declaration (real engines' `search` guards derive from it; test engines default to all sources). `_run_engine` returns its outcome and fusion still receives configured-order lists so RRF ordering/tie-breaks are unchanged. Known limitation: `asyncio.wait_for` stops awaiting a timed-out DDGS thread but cannot cancel the worker thread itself; this is recorded in notes.md#d1. Rejected: inferring failure from an empty list (loses timeout/unsupported distinctions). Details: notes.md#d1

### D2 · Use explicit status and outcome vocabulary

`SearchResponse`/`SummaryResponse` gain required `engine_outcomes` and `status: success|partial|empty`; service raises `SearchExecutionError(reason, outcomes)` for `all_engines_failed` or `no_applicable_engine`, mapped to `search_failed` with details. Rejected: keeping `status: success` always (cannot distinguish empty from outage); a bare boolean (loses machine-readable reasons).

### D3 · Model extraction as four consistent states

`fetch_status` is required in the advertised JSON Schema and is `not_requested|success|empty|error`; `include_content=False` leaves `not_requested`; extraction sets `success` for usable text, `empty` for blank text, `error` for a raised exception with its text preserved. The boundary builder normalizes a missing internal service value to `not_requested` before emitting the required field, never `success`, and boundary validation enforces each state's content/preview/word-count/error combination. Rejected: mapping blank or skipped extraction to `success` (the reported defect) or folding blank into `success` with null content.

### D4 · Split execution failures, internal bugs and framework errors

The service raises only the domain `SearchExecutionError` for search execution failure; the tool maps that to `search_failed`, maps other service/internal failures or response-building bugs to safe `internal_error`, keeps `url_not_allowed` with the guard's safe reason, and leaves framework errors to Service Kit v0.4.1's normalizer. Provider logs in service, extraction and tool record engine/tool name, code and exception class names only; all current raw `{e!r}`, `{e}` and `logger.exception` sites are changed. Rejected: one broad `except Exception` (misclassified bugs and leaked raw text) or a local framework normalizer (duplicates the kit).

### D5 · Version as 3.0.0 with explicit migration

Version 3.0.0, dated changelog entry, updated examples and contract guide; note that `mx-knowledge` has no MixSearch adapter code yet and document the required adoption steps. Since no adapter is deployed, the provider ships 3.0.0 as the contract new adapters must target; a consumer built against the merged 2.0.0 contract keeps a pinned pre-merge artifact (the recorded pre-merge `main` image digest/commit, or a `v2.0.0` tag if the owner publishes one before merge) until it migrates. Rejected: 2.1.0 (status/fetch_status changes and all-failure semantics break pinned clients).

### D6 · Deterministic protocol harness with real service

Use pre-bound sockets passed to `uvicorn.Server.run`, daemon server threads catching `BaseException`/`SystemExit` for startup failures with bounded joins, and a real `WebSearchService` backed by controlled engines and an extractor assigned on the service instance. Query-driven scenarios exercise success/empty/partial/failure/extraction/`malformed` (invalid `fetch_status` causing boundary-model failure)/internal cases without network. Rejected: ephemeral free-port race and fixed sleeps (reported flake risk); non-daemon threads (can keep pytest alive); preconstructed result dictionaries alone (acceptance requires actual service projection).

## Assumptions

- `risk: rigorous` covers the public contract, migration, security and architecture triggers.
- 2.0.0 has no published git tag (latest release is v1.1.0), but its merged contract on `main` is treated as the baseline so the follow-up still ships as a breaking major release 3.0.0.
- `mx-knowledge` main has no MixSearch adapter source yet (issue #9 open); no other repository is modified and migration is documentation-only.
- Per-result extraction error strings are intentionally preserved; redaction applies to tool-level exception messages and diagnostic logs. `url_not_allowed` keeps the URL guard's safe domain reason (scheme/host), with resolver OSError text removed from that message.
- Test engines without `supported_sources` support every source, preserving existing test fakes.

## Risks

- Clients built against 2.0.0 break on changed vocabularies or required fields → major version 3.0.0, compatibility/migration tables, schema-validated examples, and the concrete pre-merge sha/digest (or v2.0.0 tag) rollback artifact named in Rollout.
- Skipping unsupported engines could alter RRF tie-break order → keep configured-order empty lists in fusion and add ranking/fusion regression tests.
- Removing raw error text hides debugging detail → structured codes/details, outcome statuses and redacted class-name diagnostics.
- Strict boundary models could turn malformed internal rows into errors → real-service regression tests for all projection/fallback/extraction cases, plus safe `internal_error` mapping.
- Protocol fixture can still hang on startup/shutdown → pre-bound owned sockets, daemon threads catching `BaseException`/`SystemExit`, bounded joins and socket cleanup on every path.

## Rollout & rollback

Deliver as one PR on a feature branch, version 3.0.0; owner tags after review. The Service Kit v0.4.1 pin and app are baked into the Docker image from `uv.lock`; CI's Docker build/smoke path validates the image before publish. Merging to `main` moves the floating `:main` and `:latest` images (and a sha tag) because `.github/workflows/docker-publish.yml` publishes on every push to `main`, before the owner's `v3.0.0` tag exists. Floating-tag users therefore move to the breaking contract on merge; pin an immutable sha/digest or wait for the semver tag. No MixSearch consumer adapter is deployed (`mx-knowledge#9` has no adapter code), so there is no live old adapter to preserve. A consumer built against the merged 2.0.0 contract must pin a pre-merge artifact: before merge the owner can tag current `main` `v2.0.0` and/or record that commit's sha/digest; the latest existing release `v1.1.0` predates structured output and is not a 2.0.0 rollback target. A 3.0.0 consumer must target the new schema and codes; do not point it at a 2.0.0 server. Rollback redeploys the recorded pre-merge sha digest (or published `v2.0.0` tag) together with the matching consumer version; a 3.0-aware client must tolerate missing `engine_outcomes`/new statuses only if it also rolls back. No data migration exists; if a future consumer cached 2.0.0 empty-outage successes, discard those provider-keyed cache entries.

## Open questions

- None.

## Impact

- Packages / directories: `features/web_search/` (`models.py`, `service.py`, `schemas.py`, `tool.py`, `engines.py`, `extraction.py`, `url_safety.py`), `tests/` including `_protocol_support.py`/`test_protocol_compliance.py`, `pyproject.toml`, `uv.lock`, `docs/`, `CHANGELOG.md`, `AGENTS.md`.
- Data: none.
- Jobs / APIs: the three MCP tools' output contract and error codes.

## Links

- [Issue #28](https://github.com/geosp/mcp-mixsearch/issues/28) — structured search failure handling and result semantics.
- [PR #27](https://github.com/geosp/mcp-mixsearch/pull/27) — typed structured output baseline.
- [geosp/mcp-service-kit#5](https://github.com/geosp/mcp-service-kit/issues/5) — framework error normalization shipped in kit v0.4.1.
- [geosp/mx-knowledge#9](https://github.com/geosp/mx-knowledge/issues/9) — downstream provider integration plan (no MixSearch adapter code yet).
- [notes.md](notes.md) — reproduction evidence, outcome mechanics, wire shape and protocol-fixture mechanics referenced by D1–D6.

## Phases

| Phase | Title | Status | Tasks |
| --- | --- | --- | --- |
| 01 | Failure semantics, extraction states and contract release | done | 10/10 |

## Decision log

<!-- Empty until a post-approval change. -->
