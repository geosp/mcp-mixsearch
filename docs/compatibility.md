# Provider compatibility and migration

Audience: consumers that pin this provider (for example
[`geosp/mx-knowledge#9`](https://github.com/geosp/mx-knowledge/issues/9)). It states which Service Kit
release pairs with this provider release and what a programmatic client must change.

## Release pairing

| Provider (`mcp-mixsearch`) | Service Kit (`mcp-service-kit`) | FastMCP | Tool output |
| --- | --- | --- | --- |
| 5.0.0 | `v0.4.1` | `>=4.1.3,<4.3` | typed output with SearXNG backend, unresponsive-provider diagnostics, required non-configured fallback decision, request_id, diagnostics footer and unchanged extraction routing |
| 4.0.0 | `v0.4.1` | `>=4.1.3,<4.3` | typed output with engine diagnostics, fallback decision, request_id, diagnostics footer and blocked/content-type extraction routing |
| 3.0.0 | `v0.4.1` | `>=4.1.3,<4.3` | typed `outputSchema` + `structuredContent`; explicit search/extraction states; structured framework errors |
| 2.0.0 (untagged `main` baseline) | `v0.4.0` | `>=4.1.3,<4.3` | typed output; dynamic discovery default |
| 1.1.0 (latest published tag) | earlier kit | — | Markdown/text only, no typed output contract |

The provider pins the kit at the git tag `v0.4.1` (`pyproject.toml` → `mcp-service-kit @
git+…@v0.4.1`); `uv.lock` pins the exact resolved commit. Pin the provider's release tag (or an
immutable image digest), not a floating kit ref.

`2.0.0` has no published git tag — its contract is the merged `main` baseline. Before merging the
3.0.0 PR the owner may tag that commit `v2.0.0` and/or record its image sha; `v1.1.0` predates typed
output and is not a 2.0.0 rollback target. Merging to `main` moves the floating `:main`/`:latest`
images (published on every push to `main`) to 3.0.0 before the `v3.0.0` tag exists; pin an immutable
sha/digest if you need to stay on 2.0.0.

## What changed in 5.0.0 (breaking from 4.0.0)

1. **SearXNG is the sole search backend.** MixSearch queries the configured trusted SearXNG JSON
   endpoint (`SEARXNG_BASE_URL`) instead of maintaining Brave API, DDGS, DuckDuckGo and Brave
   browser search engines, RRF fusion and browser search fallback. The `outputSchema` fields and
   enums are unchanged, but `engine_outcomes` now contains one aggregate primary `SearXNG` outcome
   (accepted unique resolved results returned after `limit`, so it equals `total_results` on
   success) followed by one non-retryable error outcome per SearXNG `unresponsive_engines` entry.
   Result `engines` carries SearXNG's upstream provider attribution. DDGS/Brave/DuckDuckGo search
   code, dependency, configuration and tests are removed.
2. **Fallback is always `not_configured`.** Both search responses and `search_failed.details`
   require `fallback = {engine: null, status: "not_configured", reason: "no_fallback_engine"}`.
   Schema compatibility values remain documented, but no fallback engine is attempted.
3. **Unresponsive-provider diagnostics are conservative.** SearXNG's free-text reasons map
   conservatively to existing `error_code` values; unresponsive rows carry `retryable=false` and
   `upstream_status=null` (even for `rate_limited`/`http_error`/`network_error`) because SearXNG
   supplies neither HTTP status nor retryability. SearXNG endpoint failures keep the observed
   HTTP status and bounded two-attempt retry classification; delay is capped at the 5 s max retry
   delay and the remaining deadline; timeouts, malformed/redirect responses and upstream provider
   rows are never retried. Aggregate `status` separates requested-limit fulfillment from provider
   health: complete result sets (accepted count at the normalized limit) are `success` even when
   unresponsive-provider error rows are retained; positive below-limit results are `partial` only
   when provider errors are reported and `success` otherwise; zero raw rows are `partial` with
   provider errors and `empty` otherwise. `status="partial"` can therefore carry zero results when
   SearXNG returns no raw rows plus unresponsive providers. All-invalid rows still stay `search_failed`
   (`invalid_result`) even with unresponsive providers.
4. **Filter mapping and behavior differ upstream.** `source` maps to SearXNG `categories` (`web` ->
   `general`), `recency_days` to `time_range` (`day/week/month/year`), and `language`/`country` to a
   normalized SearXNG `language` locale; SearXNG has no separate country parameter and engines vary
   in time/locale support. Invalid locale values are omitted. `limit` is applied client-side after
   validation and canonical deduplication. See `tool-contract.md`.
5. **Configuration migration (breaking).** `BRAVE_API_KEY`, `DDGS_BACKEND` and
   `ENGINE_TIMEOUT_SECONDS` are removed; set `SEARXNG_BASE_URL` (default
   `http://localhost:8080`; Compose sets `http://searxng:8080`) and optional
   `SEARXNG_TIMEOUT_SECONDS` (default 15 s). Stale variables are ignored. SearXNG's JSON API must be
   enabled. Docker Compose now runs a pinned private SearXNG service and requires `SEARXNG_SECRET`.
6. **Compatibility and rollout.** No `outputSchema` fields/enums were removed or renamed, so clients
   built for 4.0.0 can validate 5.0.0 responses; behavior changes (`fallback`, engine labels,
   `result_count` post-limit semantics, `partial` zero-result outcomes, `no_applicable_engine`
   retained but unreachable) may still affect strict consumers. Keep the 4.0.0 image for rollback
   with its legacy configuration; no data migration exists. Issue #35's legacy DDGS-specific fixes
   are superseded by this migration and issue #35 was closed by the owner as superseded; the
   replacement search/extraction behavior is verified by the 5.0.0 live check.

## What changed in 4.0.0 (breaking from 3.0.0)

1. **Engine outcomes gain safe diagnostics.** `engine_outcomes` items now require `error_code`,
   `retryable` and `upstream_status`; `result_count` counts accepted/resolved rows. A row rejected as
   malformed/rejected/unsafe produces `error`/`invalid_result`; resolution timeout with no accepted rows
   produces `error`/`timeout`; resolution timeout preserves accepted rows. Engine error codes are
   `timeout`, `rate_limited`, `blocked`, `unexpected_response`, `http_error`, `network_error`,
   `execution_failed`, `invalid_result`.
2. **Fallback decisions and request IDs are required.** Both search responses require `fallback`
   (`{engine, status, reason}`, statuses `not_configured|not_eligible|not_needed|attempted`) and
   `request_id`; `PageContent` requires `request_id`. Provider error envelopes include
   `details.request_id`; `search_failed` details add `details.fallback`.
3. **Search Markdown gains a diagnostics footer** (`Status`, `Engine outcomes`, `Fallback`,
   `Request ID`) while per-result lines are unchanged; provider error text includes the error code,
   safe message, request ID and (for search failures) reason/outcomes/fallback. Text-only hosts now
   receive the same safe diagnostics as structured clients.
4. **Retries and URL integrity changed.** Retryable non-timeout engine failures retry at most twice
   with capped backoff and `Retry-After` clipped to the engine deadline (timeouts never retry); only
   allowlisted relative provider redirects are resolved through bounded guarded hops and malformed
   DDGS rows are rejected. Unsupported/unresolvable rows are never advertised.
5. **Dates remain engine-sourced:** `published_date` is null unless an engine supplied an explicit date
   (including DDGS video `published`); snippet dates are never guessed.
6. **Extraction contract changes.** Extraction `error_code` adds `blocked` (bot wall/challenge/consent or
   explicit 401/403/429 denial) with fixed message `"Page is blocked or requires verification"`.
   Extraction routes by HTTP status/media type: JSON (`application/json`, `*+json`) is pretty-printed
   JSON text in `full_content`; `text/plain`/`text/markdown`/other non-HTML `text/*` and XML return
   raw decoded text (no JSON sniffing, no marker scanning); HTML uses trafilatura; binary/unknown
   media types and malformed JSON are `extraction_failed`; 202 and other non-2xx are `fetch_failed`;
   timeouts are `timeout`; 204/empty bodies are `empty`; explicit denials/challenge HTML never trigger
   browser fallback. Browser navigation status is checked too. Single-page `get_single_web_page_content`
   returns provider `extraction_blocked` for blocked pages and `fetch_failed`/`timeout`/
   `extraction_failed` for extraction failures (new provider codes in 4.0.0), with `details.request_id` and optional
   `details.upstream_status`; `url_not_allowed` and `internal_error` keep their existing meanings.
7. **Migration.** Regenerate client models from the advertised 4.0.0 `outputSchema`; strict
   `additionalProperties: false` 3.0.0 models reject the new required fields. Branch on
   `error_code`/`retryable`/`fallback`/`request_id` as documented in `tool-contract.md`. Version is
   bumped to **4.0.0** (Service Kit remains `v0.4.1`); ADR-0005 supersedes ADR-0004 at plan close.

## What changed in 3.0.0 (breaking from 2.0.0)

1. **Search status and engine outcomes are explicit.** `SearchResponse` and `SummaryResponse` now
   require `engine_outcomes` (ordered `{engine, role, status, result_count}` for every configured
   primary plus the fallback when attempted) and constrain `status` to `success | partial | empty`.
   Previously `status` was always `"success"` and all-engine failure returned an empty success.
   `partial` means at least one applicable engine failed or timed out while at least one succeeded
   or returned empty; available fused results are still returned. `empty` means every applicable
   engine succeeded with no matches. Unsupported engines are recorded `unsupported`, never called,
   and do not count as success or failure.

2. **No applicable engine succeeding is an error.** When every applicable engine fails/times out (or
   no engine supports the requested source), both search tools return `isError` with
   `error.code = "search_failed"`, safe message and `details.reason`
   (`all_engines_failed` / `no_applicable_engine`) plus `details.engine_outcomes`. Clients must not
   cache this as a legitimate no-match result.

3. **Extraction states are explicit and schema-enforced.** Full-search items require `fetch_status`
   in `not_requested | success | empty | error` and matching content fields: `not_requested` for
   `include_content=False` (previously reported `success`), `success` with non-null non-empty
   `full_content`/`content_preview` and `word_count > 0`, `empty` with null content and `0` words,
   and `error` with null content, `0` words, a stable `error_code`
   (`url_not_allowed | fetch_failed | timeout | extraction_failed`) and its fixed sanitized `error`
   message. Boundary validation rejects inconsistent combinations before serialization. A failed
   extraction remains a successful search call with a per-result `error_code`/`error` pair; raw
   exception text is never exposed.

4. **Provider errors are classified and redacted.** Search execution failure maps to `search_failed`
   with details; unexpected service/formatting/model-building errors map to `internal_error` with the
   fixed safe message `Tool '<name>' failed with an internal error` (no raw exception text,
   traceback or secrets); disallowed single-page URLs map to `url_not_allowed` with the URL guard's
   safe domain reason. Provider-owned logs record `request_id`, per-stage `duration_ms`, safe codes/counts/result indexes and safe scheme+host URL identifiers; raw queries/URL secrets/exception text are never logged.
   Unrecognized, malformed or anti-bot scraping-engine pages are engine errors (never legitimate
   `empty` results). No tool output or provider log exposes raw exception text.

5. **Framework errors are structured by Service Kit v0.4.1.** Missing/invalid arguments return
   `invalid_arguments` (with `details.tool` and per-field errors), unknown tools return `unknown_tool`,
   and kit `ToolError`/authorization failures use `tool_error`/`authorization_error` — all with
   `structuredContent.error`. Output schema failures still return `output_validation_failed` with
   `details.structured_content`. Clients must branch on `isError` then `error.code`; framework tool
   failures no longer arrive without an `error` object.

6. **Unchanged:** dynamic discovery remains the shipped default (`MCP_TOOL_DISCOVERY=eager` opt-out),
   successful Markdown text in `content[0].text`, RRF ranking/fusion, engine/fallback provenance,
   `published_date` semantics, URL safety policy and result streaming over stdio/Streamable HTTP.

## Consumer migration (3.0.0 → 4.0.0)

1. **Pin provider and kit together.** A 4.0.0 provider requires the 4.0.0 contract; keep the recorded
   3.0.0 image digest (notes.md section d8) until the consumer is ready. Deploy the 4.0.0 server
   first, or with a dual-shape/tolerant schema; do not point a strict-4.0.0 consumer at a 3.0.0
   server.
2. **Regenerate models from the advertised `outputSchema`.** Strict `additionalProperties: false`
   models built for 3.0.0 reject the new required `fallback`, `request_id`, `engine_outcomes`
   fields (`error_code`, `retryable`, `upstream_status`) and extraction `blocked` enum.
3. **Read safe diagnostics.** Branch on `engine_outcomes[].error_code`/`retryable`/
   `upstream_status` and the always-present `fallback` decision; use `details.fallback` and
   `details.request_id` on `search_failed`, and `request_id` on `PageContent`/provider errors.
   Search Markdown now appends a diagnostics footer (`Status`, `Engine outcomes`, `Fallback`,
   `Request ID`) while per-result lines stay unchanged; provider error text includes the error code,
   safe message, request ID and search-failure diagnostics.
4. **Handle extraction states and single-page provider codes.** Treat `fetch_status="error"` codes
   `url_not_allowed | fetch_failed | timeout | extraction_failed | blocked` with their fixed messages;
   single-page blocked extraction returns `extraction_blocked` (plus `fetch_failed`, `timeout`,
   `extraction_failed`; these provider codes are new in 4.0.0) with `details.request_id` and optional `details.upstream_status`.
   JSON media types return pretty JSON text in `full_content`; raw text/XML stays raw; binary/unknown
   media types fail safely without browser fallback.
   Browser fallback now runs only when HTTP extraction yields no usable extracted content after
   stripping scripts/styles/noscript placeholders and consent banners; the previous short-content
   threshold fallback is gone. Plain `text/*` and non-image XML (including RSS/Atom `+xml`) stay raw;
   `application/xhtml+xml` uses HTML extraction and `image/svg+xml` is a binary failure.

5. **Discard incompatible consumer caches and roll back together.** Invalidate caches keyed to 3.0.0
   schemas/error states; on rollback switch consumers to a 3.0-compatible/tolerant schema before or
   with redeploying the 3.0.0 server, never a strict-4.0 consumer against 3.0.0. No server data or
   persistent cache migration exists.

## Consumer migration (2.0.0 → 3.0.0)

1. **Pin the 3.0.0 provider and kit together.** A 3.0.0 provider requires a 3.0.0-aware client; do
   not point a 2.0.0-validating client at it. A 2.0.0 consumer keeps a pre-merge sha/digest (or a
   published `v2.0.0` tag) until it is ready to adopt this contract. Rollback redeploys that pre-merge
   artifact together with the matching consumer version.
2. **Regenerate from the advertised `outputSchema`.** The schema adds required `engine_outcomes`
   and `error_code` and constrains `status`/`fetch_status`/`error_code` enums; models with
   `additionalProperties: false` built against 2.0.0 will reject 3.0.0 payloads until updated.
   Validate every payload against the live advertised schema.
3. **Branch on status and outcomes, not just results.**
   - `isError == true` + `error.code == "search_failed"` → search execution failed; retry/back off or
     report an outage. Read `details.reason` and `details.engine_outcomes` for diagnostics.
   - `isError == false` + `status == "partial"` → degraded but usable; consume available `results`
     and surface/record the failed/timed-out outcomes.
   - `isError == false` + `status == "empty"` → legitimate no-match; safe to cache as empty.
   - `isError == false` + `status == "success"` → complete results; check `engine_outcomes` for
     `unsupported` engines, which are informational.
4. **Check `fetch_status` explicitly.** Treat only `"success"` as extracted content. `"not_requested"`
   (including every `include_content=False` call), `"empty"`, and `"error"` all have null
   `full_content`/`content_preview`; do not mark them as fetched or blank-extracted. When
   `fetch_status == "error"`, branch on the stable `error_code` and display the fixed sanitized
   `error` message; do not expect or log raw exception text.
5. **Replace prose error parsing with codes.** Branch on `isError`, then `error.code`. Handle
   provider codes (`search_failed`, `url_not_allowed`, `internal_error`) and kit codes
   (`invalid_arguments`, `unknown_tool`, `tool_error`, `authorization_error`,
   `output_validation_failed`). Do not parse exception text; provider messages are fixed/safe.
   Transport/protocol-level failures outside tool execution may still be JSON-RPC errors.
6. **Discard incompatible caches.** If you cached results from a 2.0.0 provider, either invalidate
   provider-keyed cache entries or discard cached empty-outage successes (2.0.0 stored all-engine
   failures as `status: "success"` with zero results) and cached `fetch_status: "success"` responses
   from `include_content=False` calls. Re-ingest under the new states.

### `mx-knowledge` status

As of 2026-12-19, `geosp/mx-knowledge#9` is open and its repository main tree contains no MixSearch
provider adapter code or pinned provider contract. No other repository is changed by 5.0.0; the
advertised schema remains compatible with 4.0.0 consumers, and adapters should read
`engine_outcomes`/`fallback` values rather than assuming legacy engine names or fallback attempts.
See the 5.0.0 section above and `docs/tool-contract.md` for the SearXNG semantics.

## Error code quick reference

| Code | Producer | Meaning |
| --- | --- | --- |
| `search_failed` | Provider | No applicable search engine succeeded (`details.reason`, `details.engine_outcomes` with diagnostics, `details.fallback`, `details.request_id`) |
| `internal_error` | Provider / kit | Provider: unexpected service/formatting/model failure with fixed safe message. Kit: normalized framework internal error (message defined by kit v0.4.1) |
| `url_not_allowed` | Provider | Single-page URL rejected by the safety URL guard; safe domain reason |
| `extraction_blocked` | Provider | Single-page page blocked/challenge/consent (fixed message; `details.request_id`, optional `details.upstream_status`) |
| `fetch_failed` | Provider | Single-page extraction HTTP/network failure (fixed message; `details.request_id`) |
| `timeout` | Provider | Single-page extraction timeout (fixed message; `details.request_id`) |
| `extraction_failed` | Provider | Single-page extraction parse/content failure (fixed message; `details.request_id`) |
| `invalid_arguments` | Service Kit | Missing/invalid tool arguments (`details.tool`, `details.errors`) |
| `unknown_tool` | Service Kit | Unknown tool name (direct or through `call_tool`) |
| `tool_error` | Service Kit | Tool raised a framework `ToolError` |
| `authorization_error` | Service Kit | Framework authorization rejection when configured |
| `output_validation_failed` | Service Kit | Output failed the advertised `outputSchema` (`details.structured_content`) |

Per-result extraction uses its own stable codes (`url_not_allowed`, `fetch_failed`, `timeout`,
`extraction_failed`, `blocked`) in `results[].error_code` with fixed sanitized `results[].error`
messages, separate from the tool-level `error.code` envelope above.
