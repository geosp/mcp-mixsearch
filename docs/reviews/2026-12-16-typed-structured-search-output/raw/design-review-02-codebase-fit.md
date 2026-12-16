## Review · codebase fit · round 2

Fresh-context review against the code in this repository. Read-only except this report. Kit-v0.4.0 behaviors (dynamic discovery default, `get_instructions`, reserved-name refusal, server-side output validation, `CONTRACT.md`) are sourced from the kit release notes / `docs/CONTRACT.md` and re-verified in phase 01; per the review scope and already-decided F6, their absence from this pinned v0.2.1 checkout is not counted as a finding.

### Verdict

The plan is well-grounded in the actual code. Every existing file/function/type/config key the plan, phases and notes name exists and behaves as described, including the two FastMCP-4.1.4 claims in `notes.md#d2` and the field inventory in `notes.md#fields`. The phase-02 changes the prompt called out are all present: a `CHANGELOG`/decision-log task (phase 02 §4), error envelopes on all three tools (2.1/2.2/2.3), `output_schema=` + `-> ToolResult` (D2, 2.x), and the engine `published_date` field (1.1). Findings below: one Major, five Nits. No new Blocker.

### Findings

**Major — phase 02 §2.3 (D4) changes the unsafe-URL result shape but does not reconcile it with the existing green assertion.**
- Where: `phases/02-typed-output.md` task 2.3 / `plan.md` D4, against `tests/test_tools.py:165-170` (`test_single_page_unsafe_url_is_a_tool_error`).
- What is wrong: today `get_single_web_page_content` raises `ToolError(f"URL not allowed: {e}")` (`features/web_search/tool.py:138-140`), and the existing test asserts the prose substring `"URL not allowed: scheme 'file' is not allowed" in result.content[0].text`. Task 2.3 replaces this with `ToolResult(is_error=True, structured_content={"error": {"code": "url_not_allowed", ...}})` and the snippets for the error paths omit an explicit `content`. When a `ToolResult` is built with only `structured_content`, `__init__` reuses that dict as `content` and serializes it via `default_serializer` to JSON text (`fastmcp/tools/base.py:124-127,140`), which drops the exact prose the existing test asserts. No phase-02 task says whether the old assertion is updated, removed, or whether the human message must be preserved in `content` (or in `error.message`). R3's byte-for-byte clause only covers *successful* calls, so it does not protect this error assertion.
- Evidence: `tests/test_tools.py:165-170`; `features/web_search/tool.py:138-140`; `fastmcp/tools/base.py:122-127,140`.
- Ask: state explicitly that the error `ToolResult` keeps the human-readable message in `content` (and/or `error.message`) so the existing prose assertion stays green, or record in phase 02 that `test_single_page_unsafe_url_is_a_tool_error` is updated to the new envelope. This is the one place a currently-passing test is silently in scope.

**Nit — D2 / phase 02 snippet `TextContent(markdown)` is positional; `TextContent` is a keyword-only pydantic model.**
- Where: `plan.md` D2, `notes.md#d2` (line 51-53), `phases/02-typed-output.md` 2.1.
- `TextContent` extends `MCPModel(BaseModel)` (`mcp_types/_types.py:45,1150-1154`) with `type` defaulted and `text` required; pydantic rejects a positional argument. Correct form is `TextContent(text=markdown)` (see FastMCP's own construction `fastmcp/tools/base.py:604`). Wrapping in a `TextContent` is the right instinct — `content=[markdown_string]` (a bare string in a list) would hit `_convert_to_content`'s aggregate branch and JSON-serialize the list into the text (`base.py:600-604`), breaking R3 — but the snippet's arity is wrong. Low severity: it is pseudocode and N1 already assigns import/typing to the implementer; flagged only because the wrong simplification (`[markdown]`) is an R3 byte-for-byte trap.

**Nit — notes attribute the unwrapped `structuredContent` to the `x-fastmcp-wrap-result` branch, but a returned `ToolResult` never reaches that branch.**
- Where: `notes.md#d2` lines 40-43 / `plan.md` D2.
- `Tool.convert_result` returns a returned `ToolResult` untouched at the top (`fastmcp/tools/base.py:374-375`); the wrap logic it cites (`base.py:437-442`) runs only for non-`ToolResult` raw values. The conclusion (object model → unwrapped payload) is correct — and the empirical probe in `notes.md` line 52 confirms it — but the stated mechanism is the wrong code path. Purely explanatory; no behavioral impact.

**Nit — phase 03 §1.1 uses `jsonschema.validate` but `jsonschema` is not declared in `pyproject.toml`.**
- Where: `phases/03-contract-docs.md` task 1.1; `pyproject.toml:25-49` (no `jsonschema` in deps or `dev`).
- It is present only transitively (installed 4.26.0, pulled through `fastmcp`; `uv.lock` references it under another package). The compliance test is a required deliverable, so importing an undeclared package relies on the transitive pin surviving a `fastmcp` change within its `<4.3` cap. Fix: add `jsonschema` to the `dev` group (the kit's `examples/contract_client.py` this adapts uses it directly), or reuse FastMCP's own schema utilities. Low practical break risk under `uv sync --locked`; raised for dependency hygiene per AGENTS.

**Nit — `internal_error` is a documented code with no producer in any phase.**
- Where: `plan.md` D4 and `notes.md#fields` list codes `url_not_allowed`, `search_failed`, `internal_error`; phase 02 tasks 2.1/2.2 wire `search_failed`, 2.3 wires `url_not_allowed`. No task emits `internal_error`, and phase 03 §2 documents "its codes" including it.
- Either name the path that returns `internal_error` (e.g. an unexpected non-search exception in `get_single_web_page_content`'s extract step) so the documented enum is real and tested, or drop it from the documented set. As written it is an unreferenced value clients may code against.

**Nit — phase 01 §1.1 pairs "confirm `/health` responds" with a stdio import-check command.**
- Where: `phases/01-kit-upgrade.md` task 1.1.
- `/health` is registered as an HTTP-only `custom_route` (`server.py:47-56`), so it is not reachable in the listed `uv run mcp-mixsearch --mode stdio` check. `tests/test_server.py:10-16` already covers `/health` over the HTTP app; state that the health confirmation runs in http mode (or via that test), not stdio.

### Verified (claims that hold against the code)

- Tools are `-> str` and hand-build Markdown only: `tool.py:55,100,130`. Markdown builders are inline; "unchanged code" + `content=[TextContent(...)]` is viable.
- `@mcp.tool(output_schema=...)` is supported (`fastmcp/server/server.py:1849,1870,1890`) and an explicit `output_schema` overrides the return-annotation-derived schema (`fastmcp/tools/function_tool.py:389-393`), so D2's "annotation drives mypy, not the schema" is accurate; the annotation/return mismatch is not cross-checked. The provided schema must be an object schema (`function_tool.py:395-399`) — satisfied by `Model.model_json_schema()` for pydantic `BaseModel`s.
- `output_validation` does not run server-side in FastMCP 4.1.4 (no server-side `structured_content` validation found); it is the kit's v0.4.0 job and is skipped on `isError` results per `notes.md` line 90 — consistent with D4/R5 (re-confirm in phase 01, per F6).
- `notes.md#d3` engine claims match exactly: `engines.py:74` `timestamp=item.get("age") or utc_now_iso()` (Brave) and `engines.py:88` `item.get("date") or utc_now_iso()` (DDGS news). `SearchResult` currently has no `published_date` (`models.py:15-28`); `utc_now_iso()` exists (`models.py:10-12`).
- `notes.md#fields` shapes match the real service output: `search_and_extract` returns `query/total_results/status/results[]` (`service.py:113-118`) and `search_summaries` returns `title/url/description/timestamp/engines` (`service.py:126-140`); the existing `FakeService` summary fixture has a no-`engines` item (`test_tools.py:59-64`) that the "defaults to `[]`" builder rule covers. `fetch_status` values are `"success"`/`"error"` (`service.py:228-231`, `models.py:26`).
- `max_content_length` is a real config key and tool arg (`config.py:28`, `tool.py:49`), so the Risks claim that it bounds the double-serialized payload holds.
- `MixSearchServer(...).create_mcp_app()` exists and is the kit-server harness pattern (`test_server.py:21`), as phase 01/02 tests use; `/health` custom route exists (`server.py:47`).
- Instruction files exist: `features/web_search/instructions.md`, `instructions_summaries.md`, `instructions_single_page.md`; `docstring_from`→`inject_docstring`/`load_instruction` is the current description source (`tool.py:12,23-25,44,91,127`). `CHANGELOG.md` and `docs/decision-log.md` exist; `.agents/sync_agents.py` exists.

### Reuse

- The plan correctly reuses FastMCP's `output_schema=`/`ToolResult` passthrough rather than hand-rolling schema or envelope handling, matching `notes.md`'s contract reference and the kit example. Good.
- Pattern to follow that the plan partly misses: the existing error path uses `content[0].text` prose and an `is_error` result (`tool.py:138-140`, `test_tools.py:165-170`). The new error envelopes should keep that human `content` alongside `structured_content.error` (see Major) rather than drop it — the codebase already demonstrates the text-plus-error pattern.

### Project rules (AGENTS.md)

- CHANGELOG `Unreleased` per behavior-changing PR: satisfied — phase 01 §3.1 (BREAKING discovery), phase 02 §4.1 (structured output feature + decision-log line), phase 03 §3.2 dates the section. (This was the round-1 gap; now present.)
- PR-only to `main`, branch naming, owner-only tags: consistent with Rollout ("each behind its own PR", owner tags).
- Strict mypy: D2's `-> ToolResult` + explicit `output_schema=` is the mypy-safe design; new boundary models land under `features/` which is in `mypy` `files` (`pyproject.toml:80-82`) — fine under strict.
- Verify library behavior / never fabricate: notes cite installed 4.1.4 sources for D1/D2/D3 and source v0.4.0 behaviors to the kit (re-verified phase 01). Compliant.

### ADRs

- ADR-0001 (RRF fusion, engine labels as contract): D3's `published_date` is a field addition on the read path, not a fusion/ranking change and not an engine-label change, and phase 02 §1.1 explicitly keeps fusion logic. No contradiction, so no note required.
- ADR-0002 (image/`uv.lock` pin, http entrypoint): the kit pin/`uv.lock` change is exactly the dependency-bump flow ADR-0002 sanctions, and the plan changes neither entrypoint nor transport. No contradiction.

### Tasks build order / testability

- Order builds: 01 (upgrade, Markdown only, both modes re-checked) → 02 (schemas/envelopes) → 03 (protocol test + docs + release), matching the isolated-risk rationale.
- `delivers` coverage: phase 01 {R7,R8} (1.1, 1.2, 1.3, 2.1, 3.1); phase 02 {R1,R2,R3,R4,R5} (1.1-1.2 models/field, 2.1-2.3 wiring, 3.1 coverage, 4.1 record); phase 03 {R6,R7} (1.1, 2.1, 3.1-3.2). Each requirement maps to at least one task; R6 parity is layered across 01/02/03.
- Given/When/Then are testable as written against `list_tools().outputSchema`, `result.content[0].text`, `result.structured_content`, `result.is_error`, and the kit-server harness in eager+dynamic. One caveat: the unsafe-URL error test must be reconciled with the existing prose assertion (Major above).
