# Provider compatibility and migration

Audience: consumers that pin this provider (for example [`geosp/mx-knowledge#9`](https://github.com/geosp/mx-knowledge/issues/9)).
It states which Service Kit release pairs with this provider release and what a programmatic client must
change.

## Release pairing

| Provider (`mcp-mixsearch`) | Service Kit (`mcp-service-kit`) | FastMCP | Tool output |
| --- | --- | --- | --- |
| 2.0.0 | `v0.4.0` | `>=4.1.3,<4.3` | typed `outputSchema` + `structuredContent`, dynamic discovery default |

The provider pins the kit at the git tag `v0.4.0` (`pyproject.toml` →
`mcp-service-kit @ git+…@v0.4.0`); `uv.lock` pins the exact resolved commit. Pin the provider's tag, not a
floating kit ref.

## What changed for a programmatic client

1. **Discovery default flipped to dynamic (breaking for catalog enumeration).** By default `tools/list`
   now returns only `search_tools` and `call_tool`; the service tools are hidden from the advertised
   catalog. What breaks is a client that *lists* tools to discover them - it must call `search_tools`
   with the exact tool name, then invoke via `call_tool` with `{"name", "arguments"}`. A client that
   already knows the exact tool name can still call it directly in dynamic mode (FastMCP keeps hidden
   tools callable). To restore the full advertised catalog, set the server env `MCP_TOOL_DISCOVERY=eager`.
   Results are byte-for-byte identical between modes and a proxied object is unwrapped.

   Note on error shape: the codes in point 3 are produced by **tool execution**. Framework-level errors -
   a missing/invalid argument, or an unknown tool name passed to `call_tool` - are returned by FastMCP
   with `isError` but **without** `structuredContent`. A client following the branch recipe must guard for
   a missing `error` object rather than assume `structured_content["error"]["code"]` is always present.

2. **Typed structured output (new).** Every tool now returns `structuredContent` alongside the unchanged
   Markdown, and advertises an `outputSchema`. Success shape per tool and semantics are in
   [tool-contract.md](tool-contract.md). Key new/renamed fields:
   - `published_date` — the engine-provided publication date verbatim, or `null` when the engine gave
     none. It is **not** a retrieval time.
   - `retrieved_at` — ISO-8601 UTC stamped when the response is built.
   - `engines` — the engine labels that contributed a result (`[]` if none).
   - Full-search items also carry `full_content`, `content_preview`, `word_count`, `fetch_status`, `error`.

3. **Structured error envelope (changed).** A tool-level failure sets `isError` and returns
   `structuredContent.error = {code, message, details?}` instead of only prose. Branch on `isError` then
   `error.code` (`url_not_allowed`, `search_failed`, `internal_error`; plus the kit's
   `output_validation_failed`). The human-readable text is still in `content[0].text`.

## Client migration recipe

- If you *list* tools to find them: the advertised catalog no longer contains the service tools, so add a
  `search_tools` step (by-name calls still work), or run the server with `MCP_TOOL_DISCOVERY=eager`.
- If you parsed the Markdown for fields: switch to `structuredContent`; validate it against the tool's
  advertised `outputSchema` (`jsonschema` works - see `tests/test_protocol_compliance.py` and
  `tests/test_contract_doc_examples.py` for reference client code).
- If you detected failures by string-matching the text: switch to `isError` + `error.code`, but guard for a
  missing `structured_content.error` (framework-level argument/dispatch errors set `isError` without it).
- Treat `published_date` as possibly `null`; do not infer a publication date from `retrieved_at`.
- An empty `results` list means no results found, including when every engine errored - it is still a
  `success`, not a `search_failed`.
