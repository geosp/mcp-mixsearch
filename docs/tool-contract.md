# Tool output contract

Version **4.0.0** (Service Kit `v0.4.1`). Every web-search tool advertises a typed `outputSchema` and
returns native `structuredContent`, alongside the human-readable Markdown in `content[0].text`
(per-result lines unchanged; successful search Markdown appends the diagnostics footer described below). Programmatic clients branch on `isError`, read a
machine-readable error code, and validate success payloads against the advertised schema without
parsing Markdown. Examples live in
[`examples/tool-contract-examples.json`](examples/tool-contract-examples.json) and tests validate each
against the advertised schemas and error envelope.

Breaking changes from 2.0.0 and migration steps are in [compatibility.md](compatibility.md).

## Discovery modes and transports

The server defaults to **dynamic discovery**: only `search_tools` and `call_tool` are advertised; find
a tool by name with `search_tools`, then invoke it through `call_tool`. Set `MCP_TOOL_DISCOVERY=eager`
to restore the direct catalog (all three tools advertised and directly callable). Success payloads and
error envelopes are identical in both modes apart from per-call fields (`request_id`,
`retrieved_at`); a proxied result is unwrapped (the object payload is the model itself, never
`{"result": …}`) and matches the direct call. Works over stdio and Streamable HTTP.

## Search status and engine outcomes

Both search tools (`full_web_search` and `get_web_search_summaries`) return these top-level fields:

| Field | Type | Notes |
| --- | --- | --- |
| `query` | string | Echoed query |
| `results` | array | One entry per merged result |
| `total_results` | integer | Always equals `len(results)` |
| `status` | `"success" \| "partial" \| "empty"` | See the status table below |
| `engine_outcomes` | array of outcome | Ordered primary outcomes, then any attempted fallback |
| `fallback` | object | Required decision `{engine, status, reason}` (`not_configured`, `not_eligible`, `not_needed`, `attempted`) |
| `request_id` | string | Opaque per-call identifier also present in provider error details and logs |

`status` values:

| Status | Meaning |
| --- | --- |
| `success` | All applicable engines succeeded and results were returned |
| `empty` | Every applicable engine succeeded (returned no matches) and there are no results |
| `partial` | At least one applicable engine failed or timed out, but at least one succeeded or returned empty; available fused results are returned (possibly zero) |

When no applicable engine succeeds — every applicable primary and attempted fallback failed/timed out,
or no engine supports the requested source — **the tool returns `isError` with `search_failed`**, not a
successful empty response. Unsupported engines are never counted as a successful or failed search.

`engine_outcomes` item:

| Field | Type | Notes |
| --- | --- | --- |
| `engine` | string | Engine label, e.g. `DDGS`, `BraveAPI`, `Brave` |
| `role` | `"primary" \| "fallback"` | Config primaries first; fallback appended only when attempted |
| `status` | `"success" \| "empty" \| "error" \| "timeout" \| "unsupported"` | Engine attempt outcome; `timeout` means the provider per-engine time limit expired (see below) |
| `result_count` | integer ≥ 0 | Accepted resolved results for `success`; `0` for every other status |
| `error_code` | enum or null | Stable engine failure code (`timeout`, `rate_limited`, `blocked`, `unexpected_response`, `http_error`, `network_error`, `execution_failed`, `invalid_result`); null for success/empty/unsupported |
| `retryable` | boolean | True only for retryable non-timeout engine failures; false for all other outcomes |
| `upstream_status` | integer or null | Upstream HTTP status when an engine response supplied one |

Every configured primary appears once in configured order, including `unsupported` engines (which are
not called). The fallback (the Brave browser engine) is attempted only for a `web` source when fused
results are below `limit`; its outcome appears only when it was attempted. `fallback` is always present:
`not_configured/no_fallback_engine` when no fallback is configured, `not_eligible/source_not_web` for
non-web sources, `not_eligible/fallback_unsupported_source` for custom fallbacks without web support,
`not_needed/results_at_limit` when fused results meet the limit, or `attempted/results_below_limit`
with the fallback outcome appended. Engine rows with missing/invalid URLs or structurally merged
metadata are rejected before fusion: accepted rows determine `result_count`, an engine whose rows are
all rejected reports `error`/`invalid_result` with `result_count: 0`, and resolution timeout with no
accepted rows reports `error`/`timeout`. Engine outcomes carry no exception text or raw URLs.

Scraping engines distinguish genuine no-match pages from anti-bot/challenge, malformed or
unrecognized upstream responses: a recognized no-results page returns an `empty` outcome, while a
blocked or unrecognized page is raised as an engine error and recorded as `error` (it is never
treated as a legitimate empty search). The provider logs only the exception class name.

Fallback decision `status`/`reason` pairs:

| Status | Reason | Meaning |
| --- | --- | --- |
| `not_configured` | `no_fallback_engine` | No fallback engine configured (`engine: null`) |
| `not_eligible` | `source_not_web` | Requested source is not `web` |
| `not_eligible` | `fallback_unsupported_source` | Configured fallback does not support `web` (custom configs) |
| `not_needed` | `results_at_limit` | Fused results already meet `limit` |
| `attempted` | `results_below_limit` | Fallback was attempted and appended to `engine_outcomes` |

Engine error code semantics:

| `error_code` | When | `retryable` |
| --- | --- | --- |
| `timeout` | Provider deadline expired or engine-raised timeout (status `timeout` only for provider deadline) | false |
| `rate_limited` | HTTP 429 or provider throttle/challenge (e.g. DDG HTML 202) | true |
| `blocked` | Anti-bot/challenge page or HTTP 401/403 | false |
| `unexpected_response` | Unrecognized/malformed results page | false |
| `http_error` | Other HTTP 4xx/5xx (`Retry-After` honored for retryable 5xx/408) | true for 5xx/408, else false |
| `network_error` | Transport failure without a response status | true |
| `execution_failed` | Unclassified engine/provider execution failure | true (non-timeout only) |
| `invalid_result` | All returned rows rejected as malformed/unsafe/unlisted | false |

In the shipped engine set DDGS supports all four sources and unknown sources fall back to `web`,
so `no_applicable_engine` arises only when a custom engine configuration exposes no engine for the
requested source; it is retained as a documented contract state for restricted/custom engine sets.

## `full_web_search` — `SearchResponse`

Top-level fields above, plus result items:

| Field | Type | Notes |
| --- | --- | --- |
| `title` | string | Empty string if an engine omitted it; never null |
| `url` | string | Validated absolute http(s) public URL; malformed/private/relative/unresolvable rows are dropped before fusion, never empty or null |
| `description` | string | Empty string if an engine omitted it; never null |
| `engines` | array of string | Labels of engines that contributed this result, `[]` if none |
| `published_date` | string \| null | Engine-provided publication date verbatim (e.g. `"2 days ago"` or ISO 8601), or null; never a retrieval time. When several engines returned the same URL it is the first date any supplied |
| `retrieved_at` | string | ISO-8601 UTC when this response was built; stamped once per response |
| `full_content` | string \| null | Extracted page text (`null` unless `fetch_status="success"`) |
| `content_preview` | string \| null | Short preview (`null` unless `fetch_status="success"`) |
| `word_count` | integer | Whitespace-token count of the extracted text (`0` unless success) |
| `fetch_status` | `"not_requested" \| "success" \| "empty" \| "error"` | Extraction state for this result |
| `error_code` | `"url_not_allowed" \| "fetch_failed" \| "timeout" \| "extraction_failed" \| "blocked"` \| null | Stable extraction error code when `fetch_status="error"`, else null |
| `error` | string \| null | Sanitized client-facing message for `error_code` when `fetch_status="error"`, else null |

Extraction states (the advertised JSON Schema enforces the enum and requires the field; boundary
validation enforces the matching field combination before the response is returned):

| `fetch_status` | When | `full_content` / `content_preview` | `word_count` | `error_code` | `error` |
| --- | --- | --- | --- | --- | --- |
| `not_requested` | `include_content=False` | both null | 0 | null | null |
| `success` | extraction returned usable text | both non-null, non-empty | > 0 | null | null |
| `empty` | extraction completed with no usable text | both null | 0 | null | null |
| `error` | extraction raised | both null | 0 | one of the five stable codes | fixed sanitized message for the code |

Search Markdown keeps per-result lines unchanged and appends a diagnostics footer after the results:
`Status: ...`, `Engine outcomes:` lines with status/code/upstream/retryable, `Fallback: ...` and
`Request ID: ...`; provider error text includes `Error code`, safe message, `Request ID` and for
`search_failed` the reason, outcomes and fallback. A result whose extraction failed still appears and
the search call remains a success (partial extraction failure is not a tool failure). `error_code` and `error` are a fixed pair:
`url_not_allowed` -> `"URL is not allowed by the safety policy"`, `fetch_failed` -> `"Could not fetch
page content"`, `timeout` -> `"Content extraction timed out"`, `extraction_failed` -> `"Could not
extract page content"`, and `blocked` -> `"Page is blocked or requires verification"`.

Content-type routing (HTTP status/media type, validated before parsing; binary/unknown never text):

| Response | Representation | Outcome / browser |
| --- | --- | --- |
| 204, 200 empty body | none | `fetch_status="empty"`, no browser |
| `application/json`, `*+json` | pretty-printed JSON text in `full_content` | success; malformed JSON -> `extraction_failed`; no trafilatura/browser |
| `text/plain`, `text/markdown`, other non-HTML `text/*`, `application/xml`, `text/xml` and non-image `*+xml` (e.g. RSS/Atom) | decoded raw text (no JSON sniffing, no marker scan) | success/empty |
| `text/html`, `application/xhtml+xml` | trafilatura markdown | challenge/consent markers -> `blocked`; empty JS shell may try browser; empty -> `empty` |
| missing/unparseable `Content-Type` | HTML extraction only if HTML-like markup, else `extraction_failed` | no browser for non-HTML |
| binary/unknown (`application/pdf`, `application/octet-stream`, `image/*` including `image/svg+xml`, ...) | none | `extraction_failed`; no browser |
| HTTP 401/403/429 or challenge/consent HTML | none | `blocked`; no browser fallback |
| HTTP 202 or other non-2xx | none | `fetch_failed` (202 also `fetch_failed`); no browser fallback |
| timeout | none | `timeout` |

Single-page `get_single_web_page_content` maps extraction failures to provider error codes:
`blocked` -> `extraction_blocked` (fixed message above), `fetch_failed`, `timeout` and
`extraction_failed` keep their code names; `details.request_id` is always present and
`details.upstream_status` is included when an upstream HTTP status was observed. URL guard rejections
stay `url_not_allowed`; unexpected errors stay `internal_error`. Raw exception messages, tracebacks, upstream bodies and secrets are never
exposed in provider output or logs; server-side diagnostics retain only the error code and exception
class chain.

Success example:

```json
{
  "query": "model context protocol",
  "results": [
    {
      "title": "Model Context Protocol",
      "url": "https://modelcontextprotocol.io",
      "description": "An open protocol that standardizes how applications provide context to LLMs.",
      "engines": [
        "BraveAPI",
        "DDGS"
      ],
      "published_date": "2026-12-01",
      "retrieved_at": "2026-12-17T07:00:00+00:00",
      "full_content": "The Model Context Protocol (MCP) is an open standard ...",
      "content_preview": "The Model Context Protocol (MCP) is ...",
      "word_count": 204,
      "fetch_status": "success",
      "error": null,
      "error_code": null
    },
    {
      "title": "Some unreachable page",
      "url": "https://slow.example",
      "description": "Summary from the engine even though extraction failed.",
      "engines": [
        "DDGS",
        "DuckDuckGo"
      ],
      "published_date": null,
      "retrieved_at": "2026-12-17T07:00:00+00:00",
      "full_content": null,
      "content_preview": null,
      "word_count": 0,
      "fetch_status": "error",
      "error": "Content extraction timed out",
      "error_code": "timeout"
    }
  ],
  "total_results": 2,
  "status": "success",
  "engine_outcomes": [
    {
      "engine": "BraveAPI",
      "role": "primary",
      "status": "success",
      "result_count": 1,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "DDGS",
      "role": "primary",
      "status": "success",
      "result_count": 2,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "DuckDuckGo",
      "role": "primary",
      "status": "success",
      "result_count": 1,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    }
  ],
  "request_id": "req-example",
  "fallback": {
    "engine": "Brave",
    "status": "not_needed",
    "reason": "results_at_limit"
  }
}
```

Partial-success example (one engine failed, one succeeded; results are still usable):

```json
{
  "query": "model context protocol",
  "results": [
    {
      "title": "Model Context Protocol",
      "url": "https://modelcontextprotocol.io",
      "description": "An open protocol for LLM context.",
      "engines": [
        "DDGS",
        "DuckDuckGo"
      ],
      "published_date": "2026-12-01",
      "retrieved_at": "2026-12-17T07:00:00+00:00",
      "full_content": null,
      "content_preview": null,
      "word_count": 0,
      "fetch_status": "not_requested",
      "error": null,
      "error_code": null
    }
  ],
  "total_results": 1,
  "status": "partial",
  "engine_outcomes": [
    {
      "engine": "BraveAPI",
      "role": "primary",
      "status": "timeout",
      "result_count": 0,
      "error_code": "timeout",
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "DDGS",
      "role": "primary",
      "status": "success",
      "result_count": 1,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "DuckDuckGo",
      "role": "primary",
      "status": "success",
      "result_count": 1,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "Brave",
      "role": "fallback",
      "status": "error",
      "result_count": 0,
      "error_code": "execution_failed",
      "retryable": true,
      "upstream_status": null
    }
  ],
  "request_id": "req-example",
  "fallback": {
    "engine": "Brave",
    "status": "attempted",
    "reason": "results_below_limit"
  }
}
```

Legitimate empty example (`status="empty"`, not an error):

```json
{
  "query": "no such page",
  "results": [],
  "total_results": 0,
  "status": "empty",
  "engine_outcomes": [
    {
      "engine": "BraveAPI",
      "role": "primary",
      "status": "empty",
      "result_count": 0,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "DDGS",
      "role": "primary",
      "status": "empty",
      "result_count": 0,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "DuckDuckGo",
      "role": "primary",
      "status": "empty",
      "result_count": 0,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "Brave",
      "role": "fallback",
      "status": "empty",
      "result_count": 0,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    }
  ],
  "request_id": "req-example",
  "fallback": {
    "engine": "Brave",
    "status": "attempted",
    "reason": "results_below_limit"
  }
}
```

## `get_web_search_summaries` — `SummaryResponse`

Same top-level fields (`query`, `results`, `total_results`, `status`, `engine_outcomes`, `fallback`,
`request_id`). Each item carries `title`, `url`, `description`, `engines`, `published_date` and
`retrieved_at` with the same semantics as above, and no content-extraction fields.

```json
{
  "query": "model context protocol",
  "results": [
    {
      "title": "Model Context Protocol",
      "url": "https://modelcontextprotocol.io",
      "description": "An open protocol for LLM context.",
      "engines": [
        "BraveAPI",
        "DDGS",
        "DuckDuckGo"
      ],
      "published_date": "2026-12-01",
      "retrieved_at": "2026-12-17T07:00:00+00:00"
    }
  ],
  "total_results": 1,
  "status": "success",
  "engine_outcomes": [
    {
      "engine": "BraveAPI",
      "role": "primary",
      "status": "success",
      "result_count": 1,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "DDGS",
      "role": "primary",
      "status": "success",
      "result_count": 1,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "DuckDuckGo",
      "role": "primary",
      "status": "success",
      "result_count": 1,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    }
  ],
  "request_id": "req-example",
  "fallback": {
    "engine": "Brave",
    "status": "not_needed",
    "reason": "results_at_limit"
  }
}
```

## `get_single_web_page_content` — `PageContent`

| Field | Type | Notes |
| --- | --- | --- |
| `url` | string | The requested URL |
| `content` | string | Extracted page text |
| `word_count` | integer | Whitespace-token count of `content` |
| `request_id` | string | Opaque per-call identifier also present in provider logs/error details |
| `retrieved_at` | string | ISO-8601 UTC fetch time |

Success example:

```json
{
  "url": "https://modelcontextprotocol.io",
  "content": "The Model Context Protocol (MCP) is an open standard ...",
  "word_count": 204,
  "retrieved_at": "2026-12-17T07:00:00+00:00",
  "request_id": "req-example"
}
```

## Errors

A **tool-execution** failure sets `isError` on the result and returns `structuredContent.error` with
`{ "error": { "code": string, "message": string, "details"?: object } }`.

Branch on `isError` first, then read `error.code` — never the text. Service Kit v0.4.1 normalizes
framework tool-execution failures too, so invalid arguments and unknown tool names carry the same
envelope. Failures outside tool execution (malformed JSON-RPC, transport-level rejections) may still
surface as protocol errors rather than tool results.

| Code | Producer | Meaning / details |
| --- | --- | --- |
| `url_not_allowed` | Provider | Single-page URL rejected by the safety guard (including malformed/control/IDNA-invalid/private URLs). Message includes the guard's safe domain reason, never resolver/OS error text; `details.request_id` present. |
| `extraction_blocked` | Provider | Single-page blocked/challenge/consent extraction (`upstream_status` when observed). |
| `fetch_failed` | Provider | Single-page extraction fetch/network failure (including browser Playwright errors); fixed message, `details.request_id`. |
| `timeout` | Provider | Single-page extraction timeout; fixed message, `details.request_id`. |
| `extraction_failed` | Provider | Single-page extraction parse/content failure; fixed message, `details.request_id`. |
| `search_failed` | Provider | No applicable search engine succeeded. `details.reason` is `all_engines_failed` or `no_applicable_engine`; `details.engine_outcomes` carries outcomes with `error_code`/`retryable`/`upstream_status`; `details.fallback` and `details.request_id` are present. |
| `internal_error` | Provider (or kit) | Unexpected service, formatting or boundary-model failure; fixed safe message (`Tool '<name>' failed with an internal error`) and `details.request_id` for provider errors, never raw exception text. |
| `invalid_arguments` | Service Kit v0.4.1 | Missing/invalid tool arguments. `details` has `tool` and per-field `errors`. |
| `unknown_tool` | Service Kit v0.4.1 | Unknown tool name (direct or via `call_tool`). |
| `tool_error` | Service Kit v0.4.1 | A tool raised a FastMCP `ToolError` (not raised by this provider's own code). |
| `authorization_error` | Service Kit v0.4.1 | Framework authorization rejection, when configured. |
| `output_validation_failed` | Service Kit v0.4.1 | Provider output did not match the advertised `outputSchema`; `details.structured_content` carries the rejected payload. |

Provider error content, structured errors and per-result extraction errors omit raw exception text,
tracebacks, upstream bodies and secrets; extraction failures use the stable `error_code` plus
sanitized message above. Provider-owned logs record `request_id`, per-stage `duration_ms`, safe
tool/engine/role/status/error codes, accepted/rejected counts, extraction `result_index` and safe
scheme+host URL identifiers; raw queries, URL paths/query/fragment/userinfo, exception text and
secrets are never logged, and third-party `primp`/`ddgs`/`httpx`/`httpcore` URL logs and tracebacks
are suppressed or URL-redacted.

`search_failed` example:

```json
{
  "error": {
    "code": "search_failed",
    "message": "Search failed: all applicable search engines failed or timed out",
    "details": {
      "reason": "all_engines_failed",
      "engine_outcomes": [
        {
          "engine": "BraveAPI",
          "role": "primary",
          "status": "error",
          "result_count": 0,
          "error_code": "execution_failed",
          "retryable": true,
          "upstream_status": null
        },
        {
          "engine": "DDGS",
          "role": "primary",
          "status": "timeout",
          "result_count": 0,
          "error_code": "timeout",
          "retryable": false,
          "upstream_status": null
        },
        {
          "engine": "DuckDuckGo",
          "role": "primary",
          "status": "error",
          "result_count": 0,
          "error_code": "execution_failed",
          "retryable": true,
          "upstream_status": null
        },
        {
          "engine": "Brave",
          "role": "fallback",
          "status": "error",
          "result_count": 0,
          "error_code": "execution_failed",
          "retryable": true,
          "upstream_status": null
        }
      ],
      "request_id": "req-example",
      "fallback": {
        "engine": "Brave",
        "status": "attempted",
        "reason": "results_below_limit"
      }
    }
  }
}
```

`url_not_allowed` example:

```json
{
  "error": {
    "code": "url_not_allowed",
    "message": "URL not allowed: scheme 'file' is not allowed, only http and https",
    "details": {
      "request_id": "req-example"
    }
  }
}
```
