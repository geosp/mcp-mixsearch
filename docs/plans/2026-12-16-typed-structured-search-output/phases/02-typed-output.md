---
phase: 2
title: Typed output schemas and structuredContent
status: draft
branch: null
base: null
delivers: [R1, R2, R3, R4, R5]
design_review: { status: none, rounds: 0, last: null }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 02 · Typed output schemas and structuredContent

## Goal

All three tools advertise an `outputSchema`, return schema-valid `structuredContent` beside the unchanged
Markdown, split publication from retrieval time, and report tool failures as structured error results —
generated from one result object per call.

## Tasks

### 1. Boundary models

- [ ] 1.1 Add pydantic boundary models (`SearchResultItem`, `SearchResponse`, `SummaryItem`,
      `SummaryResponse`, `PageContent`) and a shared error detail model, built from the service dicts and
      `SearchResult`; add `retrieved_at` and nullable `published_date` and keep today's `fetch_status`
      strings. (R1, R4, D1, D3) Verify: each model has a non-empty `model_json_schema()` and a builder maps a
      fixture service dict to it with no invented values.

### 2. Wire each tool to ToolResult

- [ ] 2.1 `full_web_search`: annotate `-> SearchResponse`, return
      `ToolResult(content=[TextContent(existing markdown)], structured_content=model.model_dump(mode="json"))`;
      the Markdown builder stays the same code. (R1, R2, R3, D2) Verify: pre-change text assertion passes and
      `structured_content` validates against the advertised schema.
- [ ] 2.2 `get_web_search_summaries`: same pattern with the summary model; no content/extraction fields.
      (R1, R2, R3, D2) Verify: text byte-for-byte unchanged and structured validates for a multi-engine result
      and a result with no `engines`.
- [ ] 2.3 `get_single_web_page_content`: return `PageContent` on success and, on `UnsafeURLError`,
      `ToolResult(is_error=True, structured_content={"error": {"code": "url_not_allowed", ...}})`.
      (R2, R5, D2, D4) Verify: success structured validates; the unsafe-URL call returns `isError` with that
      code and no prose parsing needed.

### 3. Date mapping on the read path

- [ ] 3.1 Populate `published_date` from an engine-provided date/age when present, else null, and set
      `retrieved_at` when building the response; do not change engines or fusion. (R4, D3) Verify: a fixture
      with a Brave `age`/DDGS `date` yields `published_date`; one without yields null and a set
      `retrieved_at`.

### 4. Contract tests

- [ ] 4.1 Add tests for schema discovery, serialization, multi-engine results, missing optional metadata,
      empty results, per-result extraction failure, and tool-level errors; validate real and fixture
      `structured_content` against each advertised schema in both discovery modes. (R1, R2, R5, R6) Verify:
      `uv run pytest` covers each case and both-mode parity assertions pass.
