# Notes · Typed structured MCP search output

Evidence and mechanics that `plan.md` links to. Nobody needs this to understand the plan.

## Fields · the outputSchema inventory (R1)

Per-tool fields the boundary models expose. `None`/`[]` are present, not dropped (R4).

- **full_web_search → `SearchResponse`**: `query: str`, `total_results: int`, `status: str`,
  `results: [SearchResultItem]`.
  - **`SearchResultItem`**: `title: str`, `url: str`, `description: str`, `engines: [str]`,
    `published_date: str | None` (engine `age`/`date` verbatim, else null), `retrieved_at: str` (always set),
    `full_content: str | None`, `content_preview: str | None`, `word_count: int`, `fetch_status: str`
    (`"success"`/`"error"`), `error: str | None`.
- **get_web_search_summaries → `SummaryResponse`**: `query`, `total_results`, `status`,
  `results: [SummaryItem]`.
  - **`SummaryItem`**: `title`, `url`, `description`, `engines: [str]`, `published_date: str | None`,
    `retrieved_at: str`. (No content/extraction fields — this tool never fetches content.)
- **get_single_web_page_content → `PageContent`**: `url: str`, `content: str`, `word_count: int`,
  `retrieved_at: str`.
- **Error envelope (any tool)**: `{"error": {"code": str, "message": str, "details": object?}}`. Codes:
  `url_not_allowed`, `search_failed`, `internal_error`; plus the kit's `output_validation_failed`.

## D1 · Boundary models, not the dataclass

`features/web_search/models.py` defines a `SearchResult` dataclass and the service returns plain dicts.
FastMCP **can** derive a schema from a plain `@dataclass` return (verified: a dataclass-annotated tool
advertised `{title, url, engines}`), so a dataclass is not untypeable. The reason for separate pydantic
boundary models is that the wire shape needs fields and docs the internal type lacks: `published_date` and
`retrieved_at` as two fields, per-tool field subsets (summaries have no content fields), explicit
nullability, and the error envelope. Pydantic gives those plus server-side validation; the internal
dataclass stays transport-agnostic for the search pipeline.

Why not make the service return pydantic: engines, fusion and the dataclass are tested against dicts and
the dataclass; binding them to the MCP wire shape couples ranking code to a public contract and enlarges
the diff (issue: "Avoid changes to unrelated search or ranking logic").

## D2 · `output_schema=` + `-> ToolResult`

Verified against installed FastMCP 4.1.4. Behavior of `Tool.convert_result` (`fastmcp/tools/base.py`,
method `convert_result`): a returned `ToolResult` is passed through untouched at the top of the method, so
the emitted `structured_content` is exactly what the tool put in the `ToolResult` — for an object model that
means the dump, unwrapped (the `x-fastmcp-wrap-result` wrap branch runs only for non-`ToolResult` raw returns,
so it does not apply here; the probe below confirms the object payload comes back unwrapped). Build the text
block as `TextContent(text=markdown)` (it is a keyword-only pydantic model); a bare string in a list would be
JSON-serialized as text and break R3.

The return annotation drives mypy and is *not* the schema source once `output_schema=` is set, so annotate
`-> ToolResult` (the thing actually returned) and pass `output_schema=Model.model_json_schema()` for the
advertised schema. Probes on the server's interpreter:

```text
dataclass-annotated tool   → output_schema advertised {title, url, engines}   (so "dataclass can't" is false)
tool(output_schema=Resp…) -> ToolResult, returns ToolResult(content=[md], structured=dump)
  output_schema props: ['query','total']   x-fastmcp-wrap-result: None
  content[0].text: '**1. T**\nURL: u'   structured: {"query":"x","total":1}   (unwrapped)
```

Annotating `-> Model` and returning `ToolResult` would break the repo's `mypy strict` gate, so the plan uses
the `output_schema=` path instead. The kit validates the emitted `structured_content` against the declared
schema before sending (kit `docs/CONTRACT.md`).

## D3 · Dates on the read path

Today engines fold any date into the single `timestamp` with a now-fallback: `engines.py` sets
`timestamp=item.get("age") or utc_now_iso()` (Brave) and `item.get("date") or utc_now_iso()` (DDGS news),
so the tool layer cannot tell an engine date from a stamped-now and the two formats differ (relative string
vs ISO). To honor D3/R4, engines keep that raw value in a new `SearchResult.published_date` field (null when
absent) instead of folding it into `timestamp`; the boundary builder sets `retrieved_at = utc_now_iso()` at
build time. `published_date` is the engine string verbatim — no normalization, no fabrication — so it is
null exactly when the engine supplied nothing. This is the one engine touch the plan allows.

The `full_web_search` path carries the field because it returns `r.to_dict()` (all fields); the
`search_summaries` path hand-builds a reduced dict and must be extended to include `published_date` (phase 02
task 1.1), or a summary's `published_date` would always be null. The boundary models and the builder live in
a new `features/web_search/schemas.py` (not `models.py`, which D1 keeps transport-agnostic), and the three
error paths share one `error_envelope()` helper.

## D5 · Discovery-default consequence

Kit v0.3.0 made `MCP_TOOL_DISCOVERY` default to `dynamic`: at initialize a client gets `search_tools`,
`call_tool` and (when set) `get_instructions`, not the catalog. Kit startup refuses a service tool named
`search_tools`, `call_tool` or `get_instructions`; our tool names don't collide. These facts come from kit
v0.4.0 release notes and `docs/CONTRACT.md`, not this repo's pinned source, and are re-confirmed in phase 01.

Consequences to verify in phase 01:
- Existing `tests/test_tools.py` builds a bare `FastMCP("test")`, which never goes through the kit server, so
  the discovery toggle does not apply there. Dynamic-mode assertions must build the kit server app
  (`MixSearchServer(...).create_mcp_app()`, as `tests/test_server.py` does) with an in-process fake service.
- Per-tool descriptions from `instructions*.md` stay the tool `description` in the `search_tools` entry;
  server text reaches clients via `get_instructions`. Confirm `bootstrap_instructions()` does not contradict.

## Contract reference (kit v0.4.0 `docs/CONTRACT.md`)

- Typed tool: annotate the return or set `output_schema=`. Object-shaped → schema is the model; scalar/None →
  wrapped `{result: …}` with `x-fastmcp-wrap-result`.
- Failures the client must branch on: `ToolResult(is_error=True, structured_content={"error": {code,
  message, details}})`. `isError` is the only required signal; codes are provider-owned.
- Validation never runs on: legacy (no schema) tools, results already `isError`, and `search_tools`/
  `call_tool` in dynamic mode.

## Protocol-level client recipe (basis for phase 03 compliance test)

Adapted from kit `examples/contract_client.py`: detect mode by `"search_tools"` in `list_tools`; in dynamic
mode `call_tool_mcp("search_tools", {query: name})`, read `structured_content["result"]`, pick the exact
name, then `call_tool_mcp("call_tool", {name, arguments})`; else call the tool directly. Branch on `isError`,
then `structured_content.error.code`; `jsonschema.validate(structured_content, schema)` for success. Use the
wire `call_tool_mcp`, not the `.data` helper, which differs between call paths, and assert the proxied object
result is unwrapped (matches the direct call).
