---
phase: 2
title: Typed output schemas and structuredContent
status: in-progress
branch: feat/26-typed-structured-output
base: c55d475dadf36ca6453619c139f8c6cec6bff22b
delivers: [R1, R2, R3, R4, R5, R8]
design_review: { status: passed, rounds: 2, last: 2026-12-16 }
impl_review: { status: passed, rounds: 2, last: 2026-12-16 }
approved: 2026-12-16
---

# Phase 02 · Typed output schemas and structuredContent

## Goal

All three tools advertise an `outputSchema`, return schema-valid `structuredContent` beside the unchanged
Markdown, split publication from retrieval time, report tool failures on any tool as structured error
results, and the shipped discovery default flips to dynamic in the same change that lands the benefit.

## Tasks

### 1. Carry dates and declare boundary models

- [x] 1.1 Add `published_date: Optional[str] = None` to `SearchResult`; have the Brave and DDGS engines set
      it from the raw `age`/`date` they already receive (null when absent) instead of folding it into
      `timestamp`; and forward `published_date` through `search_summaries` so summary items can carry it (it is
      currently dropped in that projection). Keep search/fusion logic unchanged. (R4, D3) Verify: a fixture
      engine result with `age`/`date` yields `published_date` in both the full and summary projections; one
      without yields null.
- [x] 1.2 Add the pydantic boundary models (`SearchResultItem`, `SearchResponse`, `SummaryItem`,
      `SummaryResponse`, `PageContent`) in a new `features/web_search/schemas.py` (keep `models.py` wire-free),
      matching `notes.md#fields`, and a builder mapping a service dict to the model, setting `retrieved_at`
      with `utc_now_iso()` and mapping empty `full_content`/`content_preview` to the field's defined null/empty
      form consistently. (R1, R4, D1, D3) Verify: each model's `model_json_schema()` is non-empty; the builder
      maps a fixture dict with no invented values.
- [x] 1.3 Add a small `error_envelope(code, message, details=None) -> ToolResult` helper returning
      `ToolResult(is_error=True, content=[TextContent(text=message)], structured_content={"error": {code,
      message, details?}})`, so the three tools share one shape. (R5, D4) Verify: the helper yields `isError`
      with the envelope and a human-readable `content[0].text`.

### 2. Wire each tool to output_schema= + ToolResult

- [x] 2.1 `full_web_search`: `@mcp.tool(output_schema=SearchResponse.model_json_schema())`, annotate
      `-> ToolResult`, return `ToolResult(content=[TextContent(text=existing markdown)],
      structured_content=model.model_dump(mode="json"))`; wrap unexpected failures from the search call with
      `error_envelope("search_failed", ...)`. The Markdown builder is unchanged code. (R2, R3, R5, D2, D4)
      Verify: pre-change text assertion passes; structured validates; a raised search error returns `isError`
      with `search_failed` and a human message in `content`.
- [x] 2.2 `get_web_search_summaries`: same pattern with the summary model; unexpected failures →
      `search_failed`. (R2, R3, R5, D2, D4) Verify: text byte-for-byte unchanged and structured validates for a
      multi-engine result and a result with no `engines` (defaults `[]`), and `published_date` is carried.
- [x] 2.3 `get_single_web_page_content`: success returns a `ToolResult` with the existing page Markdown **and**
      the `PageContent` dump; `UnsafeURLError` → `error_envelope("url_not_allowed", message)` with `message`
      equal to the current "URL not allowed: …" text so the existing
      `test_single_page_unsafe_url_is_a_tool_error` prose assertion stays green; any other extract failure →
      `error_envelope("internal_error", ...)`. (R2, R3, R5, D2, D4) Verify: success keeps current text and
      validates; unsafe URL returns `isError` + `url_not_allowed`; a forced extract error returns `isError` +
      `internal_error`.
- [x] 2.4 Flip the shipped discovery default from the phase-01 eager pin to **dynamic** (D5), in this change
      that lands `structuredContent`. Update `docs/decision-log.md`. (R8, D5) Verify: a default-initialized
      server now advertises `search_tools`/`call_tool`/`get_instructions`; eager override still works.

### 3. Cover the contract with tests

- [x] 3.1 Add tests for schema discovery, serialization, multi-engine results, missing optional metadata, empty
      results, per-result extraction failure, tool-level errors on each tool (including the `internal_error`
      path), and error-envelope codes; validate **real `WebSearchService` output** (not only fixtures) against
      each advertised schema in eager and dynamic modes via the kit-server harness, and assert the dynamic
      proxied result is unwrapped and equals the direct call. (R1, R2, R5, R6) Verify: `uv run pytest` covers
      each case and both-mode parity assertions pass.

### 4. Record

- [x] 4.1 Add a `CHANGELOG.md` `Unreleased` entry for the structured-output feature and the dynamic-default flip
      (this is the release PR), and a `docs/decision-log.md` line for the D3 engine date-field change. Verify:
      both entries present; the rest of the `AGENTS.md` checks pass.
