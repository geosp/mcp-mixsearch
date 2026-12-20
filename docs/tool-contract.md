# Tool output contract

Version **5.0.0** (Service Kit `v0.4.1`). Every web-search tool advertises a typed `outputSchema` and
returns native `structuredContent`, alongside the human-readable Markdown in `content[0].text`
(per-result lines unchanged; successful search Markdown appends the diagnostics footer described below). Programmatic clients branch on `isError`, read a
machine-readable error code, and validate success payloads against the advertised schema without
parsing Markdown. Examples live in
[`examples/tool-contract-examples.json`](examples/tool-contract-examples.json) and tests validate each
against the advertised schemas and error envelope.

Breaking changes from 4.0.0 and migration steps are in [compatibility.md](compatibility.md).

## Discovery modes and transports

The server defaults to **dynamic discovery**: only `search_tools` and `call_tool` are advertised; find
a tool by name with `search_tools`, then invoke it through `call_tool`. Set `MCP_TOOL_DISCOVERY=eager`
to restore the direct catalog (all three tools advertised and directly callable). Success payloads and
error envelopes are identical in both modes apart from per-call fields (`request_id`,
`retrieved_at`); a proxied result is unwrapped (the object payload is the model itself, never
`{"result": …}`) and matches the direct call. Works over stdio and Streamable HTTP.

## Search status and outcomes

MixSearch queries one configured SearXNG instance (`SEARXNG_BASE_URL`) over a trusted, unguarded HTTP
client with redirects disabled (upstream HTTP 4xx/5xx classification uses the observed status;
3xx/non-200 2xx and malformed payloads are non-retryable `unexpected_response`). SearXNG performs
provider integration, aggregation, ranking, deduplication and provider health. SearXNG-reported
`unresponsive_engines` entries become compatible error outcomes beside the aggregate `SearXNG`
primary outcome.

Both search tools (`full_web_search` and `get_web_search_summaries`) return these top-level fields:

| Field | Type | Notes |
| --- | --- | --- |
| `query` | string | Echoed query |
| `results` | array | One entry per accepted SearXNG result, in SearXNG order |
| `total_results` | integer | Always equals `len(results)` |
| `status` | `"success" \| "partial" \| "empty"` | See the status table below |
| `engine_outcomes` | array of outcome | `SearXNG` primary outcome first, then unresponsive-provider error rows in SearXNG order |
| `fallback` | object | Required decision `{engine, status, reason}`; shipped SearXNG integration always emits `{engine: null, status: "not_configured", reason: "no_fallback_engine"}` |
| `request_id` | string | Opaque per-call identifier also present in provider error details and logs |

`status` values (accepted results are counted after URL validation, resolution, canonical
deduplication and truncation to the normalized requested limit; the requested limit is an upper
bound, not a guarantee of relevant results):

| Accepted results | Upstream provider error outcomes | Status |
| --- | --- | --- |
| At the normalized requested limit | None or some | `success` |
| Positive but below the limit | None | `success` |
| Positive but below the limit | Some | `partial` |
| Zero raw result rows | None | `empty` |
| Zero raw result rows | Some | `partial` |

`status="success"` therefore may coexist with upstream provider error outcomes (`engine_outcomes`
rows with `status="error"`) when the requested result limit is fulfilled; those provider errors remain
in diagnostics. `partial` means positive accepted results below the requested limit with at least one
unresponsive provider, or zero raw result rows with at least one unresponsive provider. `empty` means
SearXNG returned no raw result rows and no unresponsive providers.

When no successful or empty `SearXNG` outcome exists — SearXNG request timeout/HTTP failure/malformed
payload, all raw rows rejected as malformed/rejected/unsafe (`invalid_result`), or valid rows whose
resolution timed out with none accepted (`timeout`) — **the tool returns `isError` with
`search_failed`** (`details.reason="all_engines_failed"`). All-invalid rows stay `search_failed` even
when unresponsive providers are also reported. The legacy `details.reason` values
`all_engines_failed` and `no_applicable_engine` remain in the documented schema; the shipped SearXNG
integration emits `all_engines_failed` for failures (`no_applicable_engine` is retained for schema
compatibility and is not emitted by the shipped configuration).

`engine_outcomes` item:

| Field | Type | Notes |
| --- | --- | --- |
| `engine` | string | `SearXNG` for the aggregate request, or an unresponsive provider name from SearXNG |
| `role` | `"primary" \| "fallback"` | Always `primary` in shipped results; `fallback` remains in the schema for compatibility |
| `status` | `"success" \| "empty" \| "error" \| "timeout" \| "unsupported"` | Aggregate status or unresponsive-provider `error`; `timeout` means the MixSearch SearXNG deadline expired |
| `result_count` | integer ≥ 0 | SearXNG success: returned accepted unique resolved rows after `limit` (equals `total_results`); `0` for every other status |
| `error_code` | enum or null | Stable failure code (`timeout`, `rate_limited`, `blocked`, `unexpected_response`, `http_error`, `network_error`, `execution_failed`, `invalid_result`); null for success/empty; mapped code for unresponsive-provider error rows |
| `retryable` | boolean | True only for retryable non-timeout SearXNG endpoint failures; false for unresponsive-provider rows, timeouts and other outcomes |
| `upstream_status` | integer or null | Observed SearXNG HTTP status when its response supplied one; null for unresponsive-provider rows (SearXNG supplies no upstream HTTP status) |

SearXNG result rows are validated and their URLs resolved through the existing URL guard and
provider-wrapper resolver before advertising; malformed rows are skipped and counted, canonical
duplicate URLs are merged in first-occurrence order, and results are truncated to `limit` (existing
`MAX_LIMIT=10`). Duplicate merge keeps the first non-empty title, longest description, first supplied
`published_date`, and unions `engines` in encounter order. SearXNG `engines`/`engine` attribution is
preserved in result `engines`. SearXNG's free-text unresponsive reasons are mapped conservatively to
existing codes: captcha/access-denied -> `blocked`; too-many-requests -> `rate_limited`; timeout ->
`timeout`; network/connection/SSL/proxy -> `network_error`; HTTP error -> `http_error`;
parsing/protocol/crash -> `unexpected_response`; otherwise `execution_failed`. Raw reason text is
never exposed, and unresponsive-provider rows carry no invented status, count or retryability.
Endpoint retries remain bounded to two attempts for retryable non-timeout failures with capped
backoff/`Retry-After` (each delay capped at the 5 s max retry delay and the remaining deadline);
timeouts, malformed/redirect responses and upstream provider rows are never retried.

Fallback decision `status`/`reason` pairs (schema compatibility values; shipped integration always
uses the first row):

| Status | Reason | Meaning |
| --- | --- | --- |
| `not_configured` | `no_fallback_engine` | No fallback engine (`engine: null`); always emitted by the SearXNG integration |
| `not_eligible` | `source_not_web` | Retained schema value; not emitted |
| `not_eligible` | `fallback_unsupported_source` | Retained schema value; not emitted |
| `not_needed` | `results_at_limit` | Retained schema value; not emitted |
| `attempted` | `results_below_limit` | Retained schema value; not emitted |

Engine error code semantics:

| `error_code` | When | `retryable` |
| --- | --- | --- |
| `timeout` | SearXNG request deadline expired (status `timeout`) or client-raised timeout (status `error`), or unresponsive provider timeout | false |
| `rate_limited` | SearXNG HTTP 429 or unresponsive provider rate limit | true for SearXNG HTTP 429; false for provider rows |
| `blocked` | SearXNG HTTP 401/403 or unresponsive provider CAPTCHA/access denied | false |
| `unexpected_response` | SearXNG redirect/non-JSON/malformed payload or provider parsing/protocol/crash | false |
| `http_error` | Other SearXNG HTTP 4xx/5xx (`Retry-After` honored up to the 5 s max retry delay and remaining deadline for retryable 5xx/408) or provider HTTP error | true for SearXNG 5xx/408, else false |
| `network_error` | Transport failure without a response status, or provider network/connection/SSL/proxy error | true for SearXNG transport; false for provider rows |
| `execution_failed` | Unclassified SearXNG provider execution failure | true for SearXNG endpoint; false for provider rows |
| `invalid_result` | All raw rows rejected as malformed/rejected/unsafe | false |

Filter mapping and upstream behavior differences:

- `source` maps to SearXNG `categories`: `web` -> `general`, `news` -> `news`, `images` -> `images`,
  `videos` -> `videos`; unknown sources normalize to `web`. Category coverage depends on the engines
  enabled in SearXNG.
- `recency_days`: `1` -> `time_range=day`, `2-7` -> `week`, `8-30` -> `month`, `31-365` -> `year`;
  `None`/`<=0`/`>365` send no time filter. SearXNG engines support time filters variably.
- `language`/`country`: explicit language wins and `country` sets a normalized locale region (for
  example `language="fr"`, `country="CA"` -> `fr-CA`; `country="jp"` -> `ja-JP`); invalid values are
  omitted. SearXNG has no separate country parameter and engines treat locale as a hint.
- Requested `limit` (clamped 1-10) is applied after validation/deduplication; SearXNG supplies one
  ranked page of results.

## `full_web_search` — `SearchResponse`

Top-level fields above, plus result items:

| Field | Type | Notes |
| --- | --- | --- |
| `title` | string | Empty string if SearXNG omitted it; never null |
| `url` | string | Validated absolute http(s) public URL; malformed/private/relative rows are dropped before advertising, never empty or null |
| `description` | string | Empty string if SearXNG omitted it; never null |
| `engines` | array of string | Upstream SearXNG provider names that contributed this result, `[]` if none |
| `published_date` | string \| null | SearXNG-supplied `publishedDate` (preferred) or legacy `pubdate` verbatim, or null; never a retrieval time; first supplied date on duplicate merge |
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
| `text/plain`, `text/markdown`, other non-HTML `text/*`, `application/xml`, `text/xml` and non-image `*+xml` (e.g. RSS) | decoded raw text (no JSON sniffing, no marker scan) | success/empty |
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

Success example (`limit=2`, two accepted results, no provider errors):

```json
{
  "query": "model context protocol",
  "results": [
    {
      "title": "Model Context Protocol",
      "url": "https://modelcontextprotocol.io",
      "description": "An open protocol that standardizes how applications provide context to LLMs.",
      "engines": [
        "duckduckgo",
        "bing"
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
      "description": "Summary from SearXNG even though extraction failed.",
      "engines": [
        "startpage"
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
      "engine": "SearXNG",
      "role": "primary",
      "status": "success",
      "result_count": 2,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    }
  ],
  "request_id": "req-example",
  "fallback": {
    "engine": null,
    "status": "not_configured",
    "reason": "no_fallback_engine"
  }
}
```

Success example with retained upstream provider errors (`limit=1`, one accepted result; `status`
stays `success` because the requested limit is fulfilled, while provider error diagnostics remain):

```json
{
  "query": "model context protocol",
  "results": [
    {
      "title": "Model Context Protocol",
      "url": "https://modelcontextprotocol.io",
      "description": "An open protocol for LLM context.",
      "engines": [
        "duckduckgo"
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
  "status": "success",
  "engine_outcomes": [
    {
      "engine": "SearXNG",
      "role": "primary",
      "status": "success",
      "result_count": 1,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "qwant",
      "role": "primary",
      "status": "error",
      "result_count": 0,
      "error_code": "blocked",
      "retryable": false,
      "upstream_status": null
    }
  ],
  "fallback": {
    "engine": null,
    "status": "not_configured",
    "reason": "no_fallback_engine"
  },
  "request_id": "req-example"
}
```

Partial-success example (`limit=2`, SearXNG returned one accepted result and reported an unresponsive
provider):

```json
{
  "query": "model context protocol",
  "results": [
    {
      "title": "Model Context Protocol",
      "url": "https://modelcontextprotocol.io",
      "description": "An open protocol for LLM context.",
      "engines": [
        "duckduckgo"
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
      "engine": "SearXNG",
      "role": "primary",
      "status": "success",
      "result_count": 1,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    },
    {
      "engine": "qwant",
      "role": "primary",
      "status": "error",
      "result_count": 0,
      "error_code": "blocked",
      "retryable": false,
      "upstream_status": null
    }
  ],
  "request_id": "req-example",
  "fallback": {
    "engine": null,
    "status": "not_configured",
    "reason": "no_fallback_engine"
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
      "engine": "SearXNG",
      "role": "primary",
      "status": "empty",
      "result_count": 0,
      "error_code": null,
      "retryable": false,
      "upstream_status": null
    }
  ],
  "request_id": "req-example",
  "fallback": {
    "engine": null,
    "status": "not_configured",
    "reason": "no_fallback_engine"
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
        "duckduckgo",
        "bing"
      ],
      "published_date": "2026-12-01",
      "retrieved_at": "2026-12-17T07:00:00+00:00"
    }
  ],
  "total_results": 1,
  "status": "success",
  "engine_outcomes": [
    {
      "engine": "SearXNG",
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
    "engine": null,
    "status": "not_configured",
    "reason": "no_fallback_engine"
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
| `search_failed` | Provider | SearXNG request failed or returned no usable outcome. `details.reason` is `all_engines_failed` (or retained `no_applicable_engine`); `details.engine_outcomes` carries outcomes with `error_code`/`retryable`/`upstream_status`; `details.fallback` is always the not-configured decision; `details.request_id` is present. |
| `internal_error` | Provider (or kit) | Unexpected service, formatting or boundary-model failure; fixed safe message (`Tool '<name>' failed with an internal error`) and `details.request_id` for provider errors, never raw exception text. |
| `invalid_arguments` | Service Kit v0.4.1 | Missing/invalid tool arguments. `details` has `tool` and per-field `errors`. |
| `unknown_tool` | Service Kit v0.4.1 | Unknown tool name (direct or via `call_tool`). |
| `tool_error` | Service Kit v0.4.1 | A tool raised a FastMCP `ToolError` (not raised by this provider's own code). |
| `authorization_error` | Service Kit v0.4.1 | Framework authorization rejection, when configured. |
| `output_validation_failed` | Service Kit v0.4.1 | Provider output did not match the advertised `outputSchema`; `details.structured_content` carries the rejected payload. |

Provider error content, structured errors and per-result extraction errors omit raw exception text,
tracebacks, upstream bodies and secrets; extraction failures use the stable `error_code` plus
sanitized message above. Provider-owned logs record `request_id`, per-stage `duration_ms`, safe
tool/engine/role/status/error codes, resolved/unique/returned/rejected/skipped validation counts,
extraction `result_index` and safe scheme+host URL identifiers; raw queries, URL paths/query/fragment/userinfo, exception text and
secrets are never logged, and third-party `httpx`/`httpcore` URL logs and tracebacks are suppressed
or URL-redacted.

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
          "engine": "SearXNG",
          "role": "primary",
          "status": "error",
          "result_count": 0,
          "error_code": "http_error",
          "retryable": true,
          "upstream_status": 503
        }
      ],
      "request_id": "req-example",
      "fallback": {
        "engine": null,
        "status": "not_configured",
        "reason": "no_fallback_engine"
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
