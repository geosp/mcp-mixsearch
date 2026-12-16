# Tool output contract

Issue #26 gives every web-search tool a typed `outputSchema` and native `structuredContent`, alongside
the human-readable Markdown (returned unchanged). A programmatic client can branch on `isError`, read a
machine-readable error code, and validate the success payload against the advertised schema — with no
Markdown parsing. This page documents the contract; the examples below live in
[`examples/tool-contract-examples.json`](examples/tool-contract-examples.json) and a test validates each
success example against the schema the server advertises.

## Discovery modes and transports

The server defaults to **dynamic discovery**: only `search_tools` and `call_tool` are advertised; find a
tool by name with `search_tools`, then invoke it through `call_tool`. Set `MCP_TOOL_DISCOVERY=eager` to
restore the direct catalog (all three tools advertised and directly callable). The success payloads and
error envelope are **identical in both modes**; a proxied result is unwrapped (the object payload is the
model itself, never `{"result": …}`) and equals the direct call. Works over stdio and Streamable HTTP.

Each tool returns both renderings from one source: `content[0].text` is the unchanged Markdown and
`structuredContent` is the schema-valid object.

## `full_web_search` — `SearchResponse`

| Field | Type | Notes |
| --- | --- | --- |
| `query` | string | Echoed query |
| `results` | array of item | One entry per merged result |
| `total_results` | integer | Count of `results` |
| `status` | string | `"success"` on a successful search |

Result item: `title`, `url`, `description` (strings; empty string when an engine omitted them, never
`null`); `engines` (array of engine labels that contributed this result, `[]` if none);
`published_date` (the **engine-provided** publication date verbatim, e.g. `"2 days ago"` or an ISO date,
or `null` when the engine gave none — never a retrieval time; when several engines returned the same URL
it is the first date any of them supplied); `retrieved_at` (ISO-8601 UTC, stamped when
the response is built — this is when *we* fetched it, distinct from `published_date`); `full_content`
(extracted page text, `null` on extraction failure), `content_preview`, `word_count` (integer),
`fetch_status` (`"success"` or `"error"` for this result's content extraction) and `error` (`null`, or the
extraction error text). A result whose extraction failed still appears, with `fetch_status="error"`; the
overall call is still a success (partial failure ≠ tool failure).

Success example:

```json
{
  "query": "model context protocol",
  "results": [
    {
      "title": "Model Context Protocol",
      "url": "https://modelcontextprotocol.io",
      "description": "An open protocol that standardizes how applications provide context to LLMs.",
      "engines": ["DDGS", "BraveAPI"],
      "published_date": "2026-12-01",
      "retrieved_at": "2026-12-16T07:00:00+00:00",
      "full_content": "The Model Context Protocol (MCP) is an open standard ...",
      "content_preview": "The Model Context Protocol (MCP) is ...",
      "word_count": 204,
      "fetch_status": "success",
      "error": null
    }
  ],
  "total_results": 1,
  "status": "success"
}
```

## `get_web_search_summaries` — `SummaryResponse`

Same top-level shape (`query`, `results`, `total_results`, `status`). Each item carries
`title`, `url`, `description`, `engines`, `published_date` and `retrieved_at` (same semantics as above),
with no content-extraction fields.

Success example:

```json
{
  "query": "model context protocol",
  "results": [
    {
      "title": "Model Context Protocol",
      "url": "https://modelcontextprotocol.io",
      "description": "An open protocol for LLM context.",
      "engines": ["DDGS"],
      "published_date": "2026-12-01",
      "retrieved_at": "2026-12-16T07:00:00+00:00"
    }
  ],
  "total_results": 1,
  "status": "success"
}
```

## `get_single_web_page_content` — `PageContent`

| Field | Type | Notes |
| --- | --- | --- |
| `url` | string | The requested URL |
| `content` | string | Extracted page text |
| `word_count` | integer | Whitespace-token count of `content` |
| `retrieved_at` | string | ISO-8601 UTC fetch time |

Success example:

```json
{
  "url": "https://modelcontextprotocol.io",
  "content": "The Model Context Protocol (MCP) is an open standard ...",
  "word_count": 204,
  "retrieved_at": "2026-12-16T07:00:00+00:00"
}
```

## Errors

A **tool-execution** failure sets `isError` on the result and returns `structuredContent.error` with
`{ "code": string, "message": string, "details"?: object }`. `content[0].text` remains a human-readable
message. Branch on `isError` first, then read `error.code` - never the text.

> [!WARNING]
> Not every `isError` carries an `error` object. Framework-level failures (a missing or invalid argument,
> or an unknown tool name passed to `call_tool`) are returned by FastMCP with `isError` but **no**
> `structuredContent`. Guard for a missing `error` object before indexing `["error"]["code"]`.

| Code | Meaning |
| --- | --- |
| `url_not_allowed` | The requested URL failed the safety guard (scheme/host not allowed). |
| `search_failed` | An unexpected error while running the search in `full_web_search` / `get_web_search_summaries`. (A search that simply returns no results - including when every engine errored - is an empty `success`, not `search_failed`.) |
| `internal_error` | An unexpected failure in `get_single_web_page_content` after a disallowed-URL check. |
| `output_validation_failed` | Emitted by the Service Kit when a result does not match its advertised `outputSchema`; not produced by this provider's code. |

Error example (`get_single_web_page_content` with a disallowed URL):

```json
{ "error": { "code": "url_not_allowed", "message": "URL not allowed: scheme 'file' is not allowed, only http and https" } }
```
