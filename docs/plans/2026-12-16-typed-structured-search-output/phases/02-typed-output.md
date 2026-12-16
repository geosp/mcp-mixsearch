---
phase: 2
title: Typed output schemas and structuredContent
status: draft
branch: null
base: null
delivers: [R1, R2, R3, R4, R5]
design_review: { status: changes-requested, rounds: 2, last: 2026-12-16 }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 02 · Typed output schemas and structuredContent

## Goal

All three tools advertise an `outputSchema`, return schema-valid `structuredContent` beside the unchanged
Markdown, split publication from retrieval time, and report tool failures on any tool as structured error
results — all rendered from one boundary model per call.

## Tasks

### 1. Carry dates and declare boundary models

- [ ] 1.1 Add a `published_date: Optional[str] = None` field to `SearchResult`; have the Brave and DDGS engines
      set it from the raw `age`/`date` they already receive (null when absent) instead of folding that value into
      `timestamp`. Keep the search/fusion logic and existing `timestamp` behavior otherwise. (R4, D3) Verify:
      a fixture engine result with `age`/`date` yields `published_date`; one without yields null.
- [ ] 1.2 Add the pydantic boundary models (`SearchResultItem`, `SearchResponse`, `SummaryItem`,
      `SummaryResponse`, `PageContent`, `ErrorDetail`) matching `notes.md#fields`, and a builder that maps a
      service dict to the model, setting `retrieved_at` with `utc_now_iso()` and mapping an empty
      `full_content`/`content_preview` to the field's defined null/empty form consistently. (R1, R4, D1, D3)
      Verify: each model's `model_json_schema()` is non-empty; the builder maps a fixture dict with no invented
      values.

### 2. Wire each tool to output_schema= + ToolResult

- [ ] 2.1 `full_web_search`: `@mcp.tool(output_schema=SearchResponse.model_json_schema())`, annotate
      `-> ToolResult`, return `ToolResult(content=[TextContent(existing markdown)], structured_content=model
      .model_dump(mode="json"))`; wrap any unexpected failure from the search call in
      `ToolResult(is_error=True, structured_content={"error": {"code": "search_failed", ...}})`. The Markdown
      builder is unchanged code. (R2, R3, R5, D2, D4) Verify: pre-change text assertion passes; structured
      validates; a raised search error returns `isError` with code `search_failed`.
- [ ] 2.2 `get_web_search_summaries`: same pattern with the summary model; no content/extraction fields;
      unexpected failures → `search_failed`. (R2, R3, R5, D2, D4) Verify: text byte-for-byte unchanged and
      structured validates for a multi-engine result and a result with no `engines` (defaults to `[]`).
- [ ] 2.3 `get_single_web_page_content`: `output_schema=PageContent...`, success returns a `ToolResult` with the
      existing page Markdown **and** the `PageContent` dump; on `UnsafeURLError`, return
      `ToolResult(is_error=True, structured_content={"error": {"code": "url_not_allowed", ...}})`.
      (R2, R3, R5, D2, D4) Verify: success keeps the current text and validates; the unsafe-URL call returns
      `isError` with `url_not_allowed`.

### 3. Cover the contract with tests

- [ ] 3.1 Add tests for schema discovery, serialization, multi-engine results, missing optional metadata, empty
      results, per-result extraction failure, tool-level errors on each tool, and error-envelope codes; validate
      **real `WebSearchService` output** (not only fixtures) against each advertised schema in eager and dynamic
      modes via the kit-server harness, and assert the dynamic proxied result is unwrapped and equals the direct
      call. (R1, R2, R5, R6) Verify: `uv run pytest` covers each case and both-mode parity assertions pass.

### 4. Record

- [ ] 4.1 Add a `CHANGELOG.md` `Unreleased` entry for the structured-output feature (this is the PR that changes
      tool output) and a `docs/decision-log.md` line for the D3 engine date-field change. (AGENTS rule) Verify:
      both entries present; `uv run .agents/sync_agents.py --check` and the rest of the checks pass.
