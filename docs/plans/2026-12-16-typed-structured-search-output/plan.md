---
title: Typed structured MCP search output
status: in-progress
created: 2026-12-16
updated: 2026-12-16
risk: rigorous
triggers: [public-contract, migration, architecture]
design_review: { status: passed, rounds: 2, last: 2026-12-16 }
approved: 2026-12-16
adr_review: null
---

# Typed structured MCP search output

## Summary

The three MCP tools return Markdown only today, so a program must have an LLM parse prose to use them.
This plan gives each a typed `outputSchema` and schema-valid `structuredContent` while keeping the exact
Markdown, both rendered from one model (D2). It first upgrades the Service Kit from v0.2.1 to the contract
release v0.4.0 (D6), which adds server-side output validation and makes dynamic discovery the default (D5);
clients that read the full catalog move to `search_tools`→`call_tool` or set `MCP_TOOL_DISCOVERY=eager`.
Publication date (engine-provided, else null) splits from retrieval time (D3); tool failures, on any tool,
carry a machine-readable error envelope (D4). Main risk: the kit jump flips discovery and validates typed
output, so the upgrade lands as its own PR — shipped in one release with phase 02 — and every path is
re-checked in both modes before schemas land.

```text
service result (SearchResult/dict) ──► boundary model ──► ToolResult(content=[markdown],
                                       │                   structured_content=model dump)
                                       └─ outputSchema via output_schema= (FastMCP) → kit validates
```

## Why

`features/web_search/tool.py` declares each tool `-> str` and hand-builds Markdown. `mx-knowledge`
(geosp/mx-knowledge#9) must ingest, dedupe and keep source provenance without parsing formatted text. The
prerequisite contract work shipped in Service Kit v0.4.0 (2026-12-11); the repo still pins v0.2.1, which
predates output validation and predates the discovery-default change.

## What changes

- All three tools gain an explicit `outputSchema` and return native `structuredContent` in eager and
  dynamic modes, alongside the unchanged Markdown (D2).
- Each tool returns `ToolResult(content=[markdown], structured_content=model)`; the human text is unchanged
  and both renderings come from one boundary model (D2).
- Result fields split `published_date` (engine-provided string or null) from `retrieved_at` (always set)
  (D3); unavailable optional fields are present as null/empty, never invented.
- A tool-level failure on any tool returns `isError` with a structured `{code, message, details}` envelope
  (D4); a successful call whose individual results failed extraction stays a success.
- **BREAKING** (D5/D6): the kit upgrade makes dynamic discovery the default; clients that read the full
  catalog move to `search_tools`→`call_tool` or set `MCP_TOOL_DISCOVERY=eager`.

### Non-goals

- No changes to search, ranking or fusion logic. Engines change only to carry a date they already fetch,
  as a separate field, instead of folding it into the timestamp (D3).
- No changes to `mx-knowledge` or the Service Kit; shared-framework defects are reported upstream.
- No parallel RPC envelope or hand-rolled schema discovery; reuse the kit and FastMCP APIs.
- The human-readable Markdown is not dropped for programmatic callers: the issue requires both
  representations for backward compatibility (see Risks for the payload cost).

## Terms

- **Service Kit**: `mcp-service-kit`, the internal package that wraps FastMCP with auth, discovery and a
  typed-output validator; this repo pins it as a git dependency.
- **FastMCP**: the MCP server framework the Service Kit builds on; it derives and advertises schemas.
- **Boundary model**: the pydantic model a tool declares as its `outputSchema`, built from internal results
  but with its own field set (split dates, per-tool fields, explicit nullability).
- **SearchResult**: the internal stdlib `@dataclass` a search returns, with one `timestamp` and no date split.
- **Eager / dynamic mode**: `MCP_TOOL_DISCOVERY=eager` advertises the whole catalog via `tools/list`; dynamic
  (kit default) hides it behind the reserved `search_tools`/`call_tool`/`get_instructions` tools.
- **`get_instructions`**: the reserved tool that returns the server's detailed instructions in dynamic mode;
  per-tool text from `features/web_search/instructions*.md` stays the tool `description`.
- **Transports**: stdio and Streamable HTTP, the two ways a client connects.
- **ToolResult**: the FastMCP return object a tool emits, with `content` (human-readable blocks),
  `structured_content` (the machine payload) and `is_error`.
- **Direct / proxied call**: a direct call is `tools/call` of a tool's own name; a proxied call (dynamic
  mode) calls the reserved `call_tool` with `{name, arguments}`. R6 requires the two to agree.
- **`max_content_length`**: the extracted-text cap (server config default 500000 chars, overridable per
  call) that bounds how much page text a result carries.
- **Structured error envelope**: `structuredContent.error = {code, message, details?}` on an error result.

## Requirements

### R1 · Every tool advertises a documented output schema

Each of the three tools advertises an `outputSchema` naming every field of its successful result (inventory
in `notes.md#fields`); the error envelope is documented separately and is not part of the success schema.
- **Given** a client reading the contract in either mode, **when** it inspects a tool, **then**
  `outputSchema` is present and lists every successful result field.

### R2 · Successful calls return schema-valid structuredContent

A successful call returns `structuredContent` that validates against the advertised schema, for the empty,
non-empty and partial-failure cases.
- **Given** results where some pages failed extraction, **when** the tool returns, **then** the result is a
  success and its `structuredContent` validates, with each result carrying its extraction status and error.
- **Given** a search that returns zero results, **when** the tool returns, **then** `structuredContent`
  validates with an empty result list.

### R3 · Human-readable text is preserved and consistent

The existing Markdown text is returned unchanged and agrees with `structuredContent`; both come from one
boundary model.
- **Given** a successful call, **when** a client reads `content[0].text`, **then** it equals the text asserted
  by the current tests in `tests/test_tools.py`, byte for byte.

### R4 · Missing metadata is explicit

A field with no value is present and null (empty for a list), never invented or dropped.
- **Given** a result whose engine gave no publication date, **when** the tool returns, **then**
  `published_date` is null and `retrieved_at` is set.
- **Given** a result whose engine gave a date (`age` or `date`), **when** the tool returns, **then**
  `published_date` is that engine value verbatim.

### R5 · Tool failure is distinct from partial success

A tool-level failure on any tool is an error result with a structured error envelope; a successful call
containing failed individual results is not.
- **Given** `get_single_web_page_content` with a disallowed URL, **when** it returns, **then** `isError` is
  true and `structuredContent.error.code` is `url_not_allowed`.
- **Given** an unexpected failure during `full_web_search`, **when** it returns, **then** `isError` is true
  and `structuredContent.error.code` is a documented code, not prose-only text.
- **Given** a search where one result's extraction failed, **when** it returns, **then** `isError` is false
  and the failure shows only inside that result.

### R6 · Contracts and results match across modes and transports

A tool's advertised schema and its call result are identical in eager and dynamic modes and over both
transports, and a proxied call never re-wraps an object result.
- **Given** dynamic mode, **when** a client runs `search_tools`→`call_tool`, **then** the entry's
  `outputSchema` and the result's `structuredContent` equal the eager-mode direct call's, unwrapped.

### R7 · The contract-capable kit release is pinned exactly

Dependencies pin the tagged Service Kit release that carries the contract, in the lockfile, and reuse its
discovery, dispatch, validation and error handling rather than adding a parallel mechanism.
- **Given** a fresh `uv sync --locked`, **when** the server starts, **then** it runs on kit v0.4.0.

### R8 · Dynamic discovery is the default with an eager opt-out

The server defaults to the kit's dynamic discovery and still supports `MCP_TOOL_DISCOVERY=eager`.
- **Given** the server with no discovery setting, **when** a client initializes, **then** it sees
  `search_tools`/`call_tool`/`get_instructions`.
- **Given** `MCP_TOOL_DISCOVERY=eager`, **when** a client initializes, **then** it sees the three tools.

## Decisions

### D1 · Separate pydantic boundary models over the internal types

Add pydantic models declaring the wire shape, built from the service dicts and `SearchResult`. We choose
pydantic because the boundary needs fields the internal `SearchResult` does not carry (split date fields,
per-tool field subsets, explicit nullability, the error envelope) and pydantic gives field docs and
validation; FastMCP can schema a plain dataclass too (verified), so "dataclass can't" is not the reason.
Rejected: returning `SearchResult` (no split dates, no per-tool field control). Details: notes.md#d1

### D2 · `output_schema=` + `-> ToolResult`, one object two renderings

Give each tool `@mcp.tool(output_schema=Model.model_json_schema())` and annotate `-> ToolResult`, returning
`ToolResult(content=[TextContent(markdown)], structured_content=model.model_dump(mode="json"))`. This keeps
the Markdown and the object schema, emits `structuredContent` unwrapped, and type-checks under the repo's
strict mypy (returning a model where `ToolResult` is annotated would not). Verified against installed
FastMCP 4.1.4. Rejected: `return model` (content becomes JSON, Markdown lost); `-> Model` returning
`ToolResult` (fails mypy). Details: notes.md#d2

### D3 · Carry engine-provided dates; split retrieval time

Engines set a new internal `published_date` field from the raw `age`/`date` they already receive, or leave
it null, instead of folding it into `timestamp`. `retrieved_at` is set at response build (always present).
The value is the engine's string verbatim, not normalized (Brave `age` is relative; DDGS `date` is ISO), so
unavailable stays null and nothing is fabricated. Owner-approved for the split; the minimal engine field is
this plan's choice. Details: notes.md#d3

### D4 · Structured error envelope on every tool

A failing tool returns `ToolResult(is_error=True, content=[msg], structured_content={"error": {code,
message, details?}})`; codes are `url_not_allowed`, `search_failed`, `internal_error`, plus the kit's
`output_validation_failed`. Rejected: text-only `ToolError` (a client would parse prose). Owner-approved.

### D5 · Adopt the kit's dynamic discovery default

Ship with dynamic discovery, keep eager tested. Rejected: pinning eager (diverges from the contract and
`mx-knowledge`'s path). Owner-approved. The kit refuses a service tool under a reserved name; none of our
names collide. Confirmed from kit v0.4.0 release notes and `docs/CONTRACT.md`; re-verified in phase 01.

### D6 · Pin kit v0.4.0 exactly

Depend on the tagged release `v0.4.0`, recorded in `pyproject.toml` and `uv.lock`. Rejected: a range or
staying on v0.3.0 (no server-side output validation). The kit caps FastMCP `>=4.1.3,<4.3`; the repo's
`fastmcp>=4.1.3` (installed 4.1.4) stays in range.

## Assumptions

- `risk: rigorous` — the change touches the public tool contract, upgrades a dependency with breaking
  defaults, and adds a typed boundary layer (the `triggers` above).
- Kit-v0.4.0 behaviors (dynamic default, `get_instructions`, reserved-name refusal, server-side validation,
  error shape) come from the kit's own release notes and `CONTRACT.md`; phase 01 re-confirms them after
  install, since they are not in this repo's pinned source.
- Extraction status keeps today's `fetch_status` values `"success"`/`"error"`; the summary tool's model omits
  content/extraction fields because it never fetches content.
- An empty `full_content`/`content_preview` from the internal dataclass maps to a present null or empty
  string per field as defined in the boundary model, consistently across text and structured.
- `retrieved_at` reuses `models.py` `utc_now_iso()`.

## Risks

- Kit v0.2.1→v0.4.0 flips discovery and turns malformed typed output into errors → land the upgrade as its
  own PR and run the suite plus a live check in both modes before schemas land.
- Server-side validation rejects a result whose fields drift from the model → tests validate real service
  output (not only fixtures) against the advertised schema, and text/structured agree by construction.
- A proxied call could re-wrap an object result to `{"result": …}` → R6 states the no-re-wrap requirement and
  phase 01 task 1.3 asserts the proxied result equals the direct call, unwrapped.
- The auto `main`/`latest` image moves on every push to `main` and prod compose pins `:main` (ADR-0002), so a
  phase-01-only merge would flip discovery on `:main` before phase 02's benefit → gate image publish on the
  version tag for this breaking release (see Rollout).
- Existing text-only clients break if Markdown changes → keep the current asserted text byte-for-byte (R3).
- Every call now sends both full Markdown and a full structured copy, so a large `full_content` is serialized
  twice and validated server-side → `max_content_length` bounds it; keep both because the issue mandates
  backward-compatible text.
- `fastmcp` upper cap (`<4.3`) is enforced by the kit → the repo's `uv.lock` stays in range; documented here.

## Rollout & rollback

Phases land in order, each behind its own PR: kit upgrade (01), typed output (02), docs + protocol test (03).
Only the owner tags releases; ship a single versioned release that carries both phase 01 and 02 together so
clients do not get the breaking discovery change without the structured benefit. To keep the auto-published
`:main`/`latest` image (which moves on every `main` push and is pinned by prod compose, ADR-0002) from
carrying the break early, the discovery-default **flip** is sequenced into phase 02: phase 01 upgrades to
v0.4.0 but pins the shipped default to eager (so `:main` behaves as today), and phase 02 flips the shipped
default to dynamic in the same change that lands `structuredContent`. No publish-workflow change is needed.
The one safe rollback after
01 and 02 are shipped is the `MCP_TOOL_DISCOVERY=eager` config toggle (restores the old catalog with no code
change); reverting the phase-01 PR alone after phase 02 ships breaks the build, because the typed output
relies on the v0.4.0 validator. No data or storage migrations.

## Open questions

- None. The discovery default, date split and error shape are owner-approved (D5, D3, D4); the engines
  change D3 needs is recorded in `docs/decision-log.md` at implementation.

## Impact

- Packages / directories: `server.py`, `features/web_search/` (`tool.py`, `models.py`, `service.py`,
  `engines.py`), `tests/`, `pyproject.toml`, `uv.lock`, `CHANGELOG.md`, `docs/`, `docs/decision-log.md`.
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
| 01 | Upgrade Service Kit to the contract release | draft | 0/6 |
| 02 | Typed output schemas and structuredContent | draft | 0/9 |
| 03 | Contract docs and protocol-level compliance | draft | 0/4 |

## Decision log

<!-- Empty until a post-approval change. D1–D6 are made before approval and live in Decisions above;
     the engines change D3 needs is logged in docs/decision-log.md when phase 02 implements it. -->
