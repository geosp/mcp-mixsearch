---
title: Typed structured MCP search output
status: draft
created: 2026-12-16
updated: 2026-12-16
risk: rigorous
triggers: [public-contract, migration, architecture]
design_review: { status: none, rounds: 0, last: null }
approved: null
adr_review: null
---

# Typed structured MCP search output

## Summary

The three MCP tools (`full_web_search`, `get_web_search_summaries`, `get_single_web_page_content`)
return Markdown strings today, so a program must have an LLM parse prose to use them. This plan gives
each tool a typed `outputSchema` and native, schema-valid `structuredContent` while keeping the exact
Markdown text it produces today, both generated from one result object (D2). It first upgrades the
Service Kit from the pinned v0.2.1 to the contract release v0.4.0 (D6), which validates typed output
and makes dynamic discovery the default (D5). Publication date splits from retrieval time (D3), and
tool failures carry a machine-readable error envelope (D4). Main risk: the kit jump (v0.2.1→v0.4.0)
flips the discovery default and adds server-side output validation, so every existing test and client
path must be re-checked in both modes before the typed models land.

```text
service result (SearchResult/dict) ──► pydantic boundary model ──► ToolResult
                                            │                          ├─ content:  exact Markdown (unchanged)
                                            └─ outputSchema (FastMCP)└─ structuredContent: model dump (kit validates)
```

## Why

`features/web_search/tool.py` declares each tool `-> str` and hand-builds Markdown. `mx-knowledge`
(geosp/mx-knowledge#9) must ingest, dedupe and keep source provenance without parsing formatted text.
The prerequisite contract work landed in Service Kit #3 and shipped in kit v0.4.0 (2026-12-11); the
repo still pins v0.2.1, which predates output validation and predates the discovery-default change.

## What changes

- All three tools gain a pydantic return type, so FastMCP advertises an `outputSchema` and clients get
  native `structuredContent` in eager and dynamic modes.
- Each tool returns `ToolResult(content=[markdown], structured_content=model)`: the human text is
  unchanged, the structured fields come from the same object (D2).
- Result fields split `published_date` (engine-provided or null) from `retrieved_at` (always set) (D3);
  unavailable optional fields are present as null/empty, never invented.
- A tool-level failure returns `isError` with a structured `{code, message, details}` envelope (D4);
  a successful call whose individual results failed extraction stays a success.
- **BREAKING** (from D5/D6): the kit upgrade makes dynamic discovery the default; clients that read the
  full catalog move to `search_tools`→`call_tool` or set `MCP_TOOL_DISCOVERY=eager`.

### Non-goals

- No changes to engines, fusion, ranking or extraction logic beyond reading metadata already returned.
- No changes to `mx-knowledge` or the Service Kit; shared-framework defects are reported upstream, not
  patched here.
- No parallel RPC envelope or hand-rolled schema discovery; reuse the kit and FastMCP APIs.

## Terms

- **Typed tool**: a tool whose return annotation gives it an `outputSchema`; the kit validates its
  successful result against that schema.
- **Boundary model**: the pydantic model a tool returns, describing the wire shape, built from internal
  results but not the same object as them.
- **Eager / dynamic mode**: `MCP_TOOL_DISCOVERY=eager` advertises the whole catalog via `tools/list`;
  dynamic (kit default) hides it behind the reserved `search_tools` and `call_tool` tools.
- **Direct / proxied call**: calling a tool by name, vs calling `call_tool` with `{name, arguments}`.
- **Structured error envelope**: `structuredContent.error = {code, message, details?}` on an error result.

## Requirements

### R1 · Every tool advertises a documented output schema

Each of the three tools advertises an `outputSchema` naming every field it can return.
- **Given** a client reading the contract in either mode, **when** it inspects a tool, **then**
  `outputSchema` is present and lists every result field.

### R2 · Successful calls return schema-valid structuredContent

A successful call returns `structuredContent` that validates against the advertised schema, for the
empty, non-empty and partial-failure cases.
- **Given** results where some pages failed extraction, **when** the tool returns, **then** the result is
  a success and its `structuredContent` validates, with each result carrying its extraction status and
  its own error where one occurred.
- **Given** a search that returns zero results, **when** the tool returns, **then** `structuredContent`
  validates with an empty result list.

### R3 · Human-readable text is preserved and consistent

The existing Markdown text is returned unchanged and agrees with `structuredContent`; both come from
one canonical result.
- **Given** a successful call, **when** a client reads `content[0].text`, **then** it equals the text the
  tool produced before this change, byte for byte.

### R4 · Missing metadata is explicit

A field with no value is present and null (or empty for a list), never invented or dropped.
- **Given** a result with no engine-provided publication date, **when** the tool returns, **then**
  `published_date` is null and `retrieved_at` is set.

### R5 · Tool failure is distinct from partial success

A tool-level failure is an error result with a structured error envelope; a successful call containing
failed individual results is not.
- **Given** `get_single_web_page_content` called with a disallowed URL, **when** it returns, **then**
  `isError` is true and `structuredContent.error.code` is `url_not_allowed`.
- **Given** a search where one result's extraction failed, **when** it returns, **then** `isError` is
  false and the failure shows only inside that result.

### R6 · Contracts and results match across modes and transports

A tool's advertised schema and its call result are identical in eager and dynamic modes and over both
transports.
- **Given** dynamic mode, **when** a client runs `search_tools`→`call_tool`, **then** the entry's
  `outputSchema` and the result's fields equal the eager-mode direct call's.

### R7 · The contract-capable kit release is pinned exactly

Dependencies pin the tagged Service Kit release that carries the contract, recorded in the lockfile, and
reuse its discovery, dispatch, validation and error handling rather than adding a parallel mechanism.
- **Given** a fresh `uv sync --locked`, **when** the server starts, **then** it runs on kit v0.4.0.

### R8 · Dynamic discovery is the default with an eager opt-out

The server defaults to the kit's dynamic discovery, still supports `MCP_TOOL_DISCOVERY=eager`, and
registers no tool under a reserved name.
- **Given** the server with no discovery setting, **when** a client initializes, **then** it sees
  `search_tools`/`call_tool`/`get_instructions`; **given** `MCP_TOOL_DISCOVERY=eager`, **then** it sees the
  three tools directly.

## Decisions

### D1 · Separate boundary models over the internal types

Add pydantic models that describe the wire shape, built from `SearchResult`/service dicts. Rejected:
returning the `SearchResult` dataclass directly (FastMCP derives no schema from a dataclass and the kit
cannot validate it); rewriting the service to return pydantic (couples the search pipeline to the
transport contract). Details: notes.md#d1

### D2 · One result object, two renderings via ToolResult

Annotate each tool's return type with its boundary model (FastMCP generates `outputSchema`) and return
`ToolResult(content=[TextContent(markdown)], structured_content=model.model_dump(mode="json"))`. Rejected:
`return model` (content becomes JSON text, the Markdown is lost); annotating `-> ToolResult` (advertises no
schema). Verified against installed FastMCP 4.1.4. Details: notes.md#d2

### D3 · Split retrieval time from publication date

`retrieved_at` is set when the response is built and always present; `published_date` is the engine's
date/age when it supplied one, else null. Rejected: keeping one conflated `timestamp`. Owner-approved.

### D4 · Structured error envelope for provider failures

A failing tool returns `ToolResult(is_error=True, content=[msg], structured_content={"error": {code,
message, details}})`. Rejected: the current text-only `ToolError` (a client would have to parse prose).
Owner-approved; the kit's own failures use this shape.

### D5 · Adopt the kit's dynamic discovery default

Ship with dynamic discovery and keep eager tested. Rejected: pinning eager as the default (diverges from
the shared contract and `mx-knowledge`'s programmatic path). Owner-approved. No tool name collides with a
reserved name. Details: notes.md#d5

### D6 · Pin kit v0.4.0 exactly

Depend on the tagged release `v0.4.0`, recorded in `pyproject.toml` and `uv.lock`. Rejected: a version
range or staying on v0.3.0 (v0.3.0 has no server-side output validation; the issue forbids assuming it
suffices). The kit caps FastMCP `>=4.1.3,<4.3`; the repo's `fastmcp>=4.1.3` (installed 4.1.4) stays in range.

## Assumptions

- `risk: rigorous` is set because the change touches the public tool contract (`public-contract`), upgrades
  a dependency with breaking defaults (`migration`), and adds a typed boundary layer (`architecture`).
- Extraction status keeps today's `fetch_status` string values (`"success"`/`"error"`) on results; the
  summary tool's model omits content/extraction fields because it never fetches content.
- The `instructions.md` per-tool descriptions still travel in the tool entry in dynamic mode, so detailed
  instructions keep reaching clients through `get_instructions`; phase 01 verifies no instruction regression.
- `full_content`, `content_preview` and `word_count` are exposed where present and null/absent otherwise.

## Risks

- Kit v0.2.1→v0.4.0 flips the discovery default and turns malformed typed output into errors → land the
  upgrade alone in phase 01 and run the whole suite (and a live check) in both modes before adding schemas.
- Server-side validation rejects a result whose fields drift from the model → tests validate real and
  fixture results against the advertised schema, and structured/text agree on the same object.
- Existing text-only clients break if Markdown changes → assert the pre-change text byte-for-byte (R3).
- `fastmcp` upper cap (`<4.3`) is enforced by the kit, not this repo → CI on the repo's `uv.lock` stays in
  range; document the cap in rollout notes.

## Rollout & rollback

Phases land in order, each behind its PR: kit upgrade (01), typed output (02), docs + protocol test (03).
Rollback is per-PR revert; phase 01's default change can be reverted in config without touching phase 02's
models. Ship in a versioned release with migration notes for `mx-knowledge#9` to pin. No data or storage
migrations.

## Open questions

- None. The three scope decisions (discovery default, date split, error shape) are owner-approved as D3,
  D4, D5.

## Impact

- Packages / directories: `server.py`, `config.py`, `features/web_search/` (`tool.py`, `models.py`,
  `service.py`), `tests/`, `pyproject.toml`, `uv.lock`, `CHANGELOG.md`, `docs/`.
- Data: none.
- Jobs / APIs: the three MCP tools' output contract and discovery surface.

## Links

- geosp/mcp-mixsearch#26 — this issue: typed, structured MCP results with output schemas.
- geosp/mcp-service-kit#3 — the shared discoverable-contract standard (closed; shipped in kit v0.4.0).
- kit `docs/CONTRACT.md` @v0.4.0 — the provider authoring + client contract this plan follows.
- geosp/mx-knowledge#9 — the downstream consumer that pins and validates the provider release.

## Phases

| Phase | Title | Status | Tasks |
| --- | --- | --- | --- |
| 01 | Upgrade Service Kit to the contract release | draft | 0/5 |
| 02 | Typed output schemas and structuredContent | draft | 0/6 |
| 03 | Contract docs and protocol-level compliance | draft | 0/4 |

## Decision log
