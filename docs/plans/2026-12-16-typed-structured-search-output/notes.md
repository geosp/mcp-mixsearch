# Notes · Typed structured MCP search output

Evidence and mechanics that `plan.md` links to. Nobody needs this to understand the plan.

## D1 · Boundary models, not the dataclass

`features/web_search/models.py` defines a `SearchResult` dataclass and the service returns plain dicts
(`{query, results[], total_results, status}`). FastMCP derives an `outputSchema` from a return
*annotation*, and only from types it can serialize (pydantic models / typed dicts / scalars). A plain
`@dataclass` return yields no schema and nothing for the kit to validate (verified: the `tuple_tool` probe
returned `output_schema=NO`). So the tools return pydantic boundary models that the tool layer builds from
the service dicts.

Why not make the service return pydantic: the search pipeline, engines and fusion are transport-agnostic and
tested against dicts and the dataclass; binding them to the MCP wire shape would couple ranking code to a
public contract and enlarge the diff (issue: "Avoid changes to unrelated search or ranking logic").

Planned models (names indicative, refined in phase 02):
- `SearchResultItem`: `title`, `url`, `description`, `engines[]`, `published_date|None`, `retrieved_at`,
  and for the full tool `full_content|None`, `content_preview|None`, `word_count|None`,
  `fetch_status`, `error|None`.
- `SearchResponse`: `query`, `results[]`, `total_results`, `status`.
- `SummaryItem` / `SummaryResponse`: the summary fields only (no content/extraction fields).
- `PageContent`: `url`, `content`, `word_count`, `retrieved_at`.
- A shared `ErrorDetail`: `{code, message, details?}` for error results.

## D2 · Return ToolResult with an annotated model return type

Verified against the installed FastMCP 4.1.4 (`features/.../tool.py` runs on it). Behavior of
`Tool.convert_result` (`fastmcp/tools/base.py:368`): a returned `ToolResult` is passed through untouched
(`base.py:374`), the `outputSchema` comes from the return annotation, and when an `output_schema` is set the
`structured_content` is emitted unwrapped (no `{"result": …}`) unless `x-fastmcp-wrap-result` is present
(`base.py:437`). The object-shaped models set no wrap flag, so structured content is the model dump directly.

Probe result (same interpreter the server uses):

```text
tool_a annotated `-> Resp`, returning ToolResult(content=[TextContent("**1. T**...")],
                                                structured_content=Resp(...).model_dump(mode="json"))
  output_schema present: True    props: ['query', 'results', 'total']
  content[0].text: '**1. T**\nURL: u'
  structured: {"query": "x", "results": [{...}], "total": 1}
```

A plain `-> str` tool instead advertises `outputSchema = {result: string}` and wraps text as
`{"result": "..."}`; a `tuple` return serializes the whole tuple as one JSON text block. So the ToolResult
passthrough is the only supported way here to keep the exact Markdown and a real object schema together.

The kit validates this `structured_content` against the model schema server-side before sending
(`docs/CONTRACT.md`: "a successful result of a typed tool is validated on the server"). Because the text and
the dump come from one model, agreement between the two renderings is by construction.

## D5 · Discovery-default consequence

Kit v0.3.0 made `MCP_TOOL_DISCOVERY` default to `dynamic`: at initialize a client gets `search_tools`,
`call_tool` and (when the server has instructions) `get_instructions`, not the tool catalog. Kit startup
refuses a service tool named `search_tools`, `call_tool` or `get_instructions`; this server's tools are
`full_web_search`, `get_web_search_summaries`, `get_single_web_page_content`, so none collide.

Consequences to verify in phase 01:
- Existing tests in `tests/test_tools.py` call `client.list_tools()` and index the three names; in dynamic
  mode that list no longer holds them. Tests must either set `eager` or drive `search_tools`→`call_tool`.
- The per-tool descriptions injected by `docstring_from(instructions*.md)` remain the tool `description` in
  the `search_tools` entry, so descriptions still reach clients; server-level `instructions` reach them via
  `get_instructions`. Confirm no instruction text is silently dropped.
- `BaseMCPServer.bootstrap_instructions()` supplies short dynamic-mode guidance; confirm it does not
  contradict the detailed `instructions.md` text.

## Contract reference (kit v0.4.0 `docs/CONTRACT.md`)

- Typed tool: annotate the return (or `output_schema=`). Object-shaped → schema is the model; scalar/None →
  wrapped `{result: …}` with `x-fastmcp-wrap-result`.
- Failures the client must branch on: `ToolResult(is_error=True, structured_content={"error": {code,
  message, details}})`. `isError` is the only required signal; codes are provider-owned.
- Validation never runs on: legacy (no schema) tools, error results already `isError`, `search_tools`/
  `call_tool` in dynamic mode.
- Kit caps FastMCP `>=4.1.3,<4.3`; 4.1.3 audited, 4.2.8 passes the suite.

## Protocol-level client recipe (basis for phase 03 compliance test)

Adapted from kit `examples/contract_client.py`: detect mode by `"search_tools"` in `list_tools`; in dynamic
mode `call_tool_mcp("search_tools", {query: name})`, read `structured_content["result"]`, pick the exact
name, then `call_tool_mcp("call_tool", {name, arguments})`; else call the tool directly. Branch on `isError`,
then `structured_content.error.code`; `jsonschema.validate(structured_content, schema)` for success. Uses the
wire `call_tool_mcp`, not the `.data` helper, which differs between call paths.
