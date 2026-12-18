# Notes · Search reliability, result integrity and structured diagnostics

## D1 · Engine diagnostics, error codes, fallback decision and error carrier

Current `EngineOutcome` and `EngineOutcomeItem` expose only `engine`, `role`, `status` and
`result_count`. Add three required fields (always emitted, nullable where appropriate):

| Field | Type | Meaning |
| --- | --- | --- |
| `error_code` | nullable enum | Stable provider-boundary classification; null for `success`, `empty`, `unsupported`. |
| `retryable` | bool | True only when the same engine call may succeed after backoff; false for `timeout`, blocked, malformed, unexpected or denied responses. |
| `upstream_status` | nullable int | Upstream HTTP status when known (e.g. 429, 403, 202); null for browser/text/DNS/DDGS-aggregate failures without one. |

`EngineErrorCode` vocabulary:

- `timeout`: provider deadline expired (`status: timeout`) or an engine-raised timeout; `error_code`
  `timeout`, `retryable: false` under this policy because the deadline is exhausted or the
  uncancellable DDGS `to_thread` worker is still running.
- `rate_limited`: HTTP 429, DDG HTML 202 throttle/challenge, or a provider rate-limit exception;
  retryable true, `upstream_status` when known.
- `blocked`: `SearchEngineBlockedError` (anti-bot/challenge page) or HTTP 401/403; retryable false.
- `unexpected_response`: malformed/unrecognized search page, non-list engine result, invalid layout;
  retryable false; `upstream_status` when observed.
- `http_error`: non-authentication 4xx / 5xx HTTP failure; retryable only for 5xx/408; `upstream_status`
  set.
- `network_error`: `httpx.HTTPError`/connect failures without a response status; retryable true.
- `execution_failed`: unclassified engine exception (e.g. `DDGSException` from shared internal
  providers); retryable true conservatively.
- `invalid_result`: rows rejected by provider validation; used when all rows returned by an engine are
  rejected (status error, result_count 0, retryable false); never used for accepted rows.

Exception mapping happens at the provider boundary (`_run_engine` plus engine-specific exception
classes). Add `SearchEngineRateLimitError(SearchEngineResponseError)` with optional `upstream_status`
and `retry_after_seconds` attributes; add optional `upstream_status`/`retry_after_seconds` to
`SearchEngineResponseError`. Scraper engines attach the observed status; API engines can let
`httpx.HTTPStatusError` be classified by `_run_engine` (status from `exc.response.status_code`,
`Retry-After` from `exc.response.headers`). Provider diagnostics never include exception messages,
URLs or bodies.

`SearchExecutionError` currently carries `(reason, outcomes)`. Extend it to carry the fallback decision
and request-id/context metadata (or build details from shared helper) so `_search_failure_details`
emits `reason`, `engine_outcomes`, `fallback` and `request_id`. `tool.py` passes `request_id` from the
context helper if the exception has none.

Fallback decision shape, required in `SearchResponse`, `SummaryResponse` and `search_failed.details`:

```json
{"engine": "Brave", "status": "not_needed", "reason": "results_at_limit"}
```

- `engine`: configured fallback label, or null if no fallback engine exists.
- `status`/`reason` precedence (evaluated in this order):
  1. no fallback engine configured → `not_configured` / `no_fallback_engine`.
  2. requested `source != "web"` → `not_eligible` / `source_not_web` (even if fallback also doesn't
     support the source).
  3. fallback doesn't support `web` → `not_eligible` / `fallback_unsupported_source`.
  4. fused results `>= filters.limit` → `not_needed` / `results_at_limit`.
  5. otherwise attempt fallback → `attempted` / `results_below_limit`, appending the fallback outcome
     with `role: "fallback"` after primary outcomes in `engine_outcomes`.
- When not attempted, no fallback entry is added to `engine_outcomes`; the `fallback` object makes the
  decision explicit.

## D2 · Retry, deadline, Retry-After and provider-overlap mechanics

- Retry only outcomes whose `error_code` is retryable and not `timeout`: `rate_limited`, retryable
  `http_error`, `network_error`, conservative `execution_failed`. Never retry `blocked`,
  `unexpected_response`, `invalid_result`, non-retryable HTTP 4xx, or `timeout`.
- Default policy constants in `service.py` (no new required config): max 2 attempts total (initial + 1
  retry), capped exponential backoff (base 0.5 s, cap 5 s), and `Retry-After` honored when provided but
  clipped to remaining per-engine deadline. Parse `Retry-After` as delta-seconds when numeric or HTTP-date
  via `email.utils.parsedate_to_datetime`; absent/invalid falls back to exponential backoff. Carrier:
  `_classify_engine_error` returns metadata including `retry_after_seconds` from domain exception
  attributes or `httpx.HTTPStatusError.response.headers`.
- A provider deadline covers all attempts (`asyncio.wait_for` around `engine.search` + URL
  validation/resolution for that attempt); fallback timeout remains separate. Timeout outcomes are not
  retried, avoiding a second DDGS `to_thread` call while the first uncancellable thread still runs.
  If retryable failures exhaust deadline, stop and record the last safe diagnostic.
- Tests patch/constant fake delays or use fake engines with tiny delays; no real long sleeps. Assert max
  attempts, delay bounds, `Retry-After` clipping (seconds and HTTP-date), deadline non-overrun, no
  retry for blocked/unexpected/timeout, and shared-provider failures.
- Shared-provider observation: `ddgs` `"auto"` internally queries multiple providers and deduplicates
  by provider; in the observed log its internal Brave request returned 429 while separate DuckDuckGo
  HTML returned 202, so apparent engine diversity is not independent failure domains. DDGS internal
  calls are not individually reported as separate MCP outcomes; the DDGS aggregate outcome is
  `execution_failed`/`rate_limited` only when a concrete antecedent is observable. Distinct browser
  `Brave` fallback remains a separate `role: "fallback"` outcome when attempted.
- Keep waiting for all primaries up to their deadline even if another engine returned the limit:
  RRF agreement/provenance quality needs all successful engine lists. Fallback is still skipped when
  fused results reach the limit.
- No circuit breaker in this plan: it introduces cross-request shared state not required by acceptance
  fixtures; bounded retries/deadlines and diagnostics are bounded.

## D3 · URL integrity, resolver placement, dedup and parser boundaries

Observed defects and causes:

- `unwrap_ddg_redirect` only handles paths starting `/l/` with an `uddg` query; any other link,
  including relative `/go/v1/<opaque>` returned through DDGS, is returned unchanged. Fusion accepts any
  non-empty string URL, so relative URLs can be advertised.
- `ddgs` `BaseSearchEngine.extract_results` joins every XPath match inside an item with
  `" ".join("".join(item.xpath(value)).split())`; an overly broad item selector (e.g. Yahoo
  `//div[contains(@class,'relsrch')]`) can nest several result blocks, concatenating titles and
  snippets. Yahoo post-processing then extracts one target URL from the combined href, producing one
  row whose title/description came from several pages.
- `normalize_url` lowercases/drops default ports, fragments, tracking params and trailing slash but
  runs after engines; relative and canonical forms never meet as duplicates.

Placement/resolver design:

1. Create `ProviderURLResolver` in `features/web_search/url_safety.py` (beside `URLGuard`) injected into
   `WebSearchService` with the service's guarded `httpx.AsyncClient` and `URLGuard` (with optional test
   overrides). It performs async bounded network I/O without changing sync parser signatures or
   `DdgsEngine` constructors.
2. `_run_engine` wraps both `engine.search(...)` and row validation/resolution inside the existing
   `asyncio.wait_for` per-engine deadline. Per-row errors are isolated: one row's failure drops only
   that row and never turns the whole engine into error/timeout. Resolver uses `follow_redirects=False`
   per request (overriding the shared client's `follow_redirects=True`), a per-hop timeout bounded by
   remaining deadline (cap `HTTP_TIMEOUT_SECONDS`), max 5 hops, and a concurrency semaphore (e.g.
   `max_concurrent_requests`) and `asyncio.gather` over rows; never raises past `_run_engine`.
3. Validate raw URLs: reject missing/non-string/whitespace URLs and any URL that is not absolute http(s)
   after unwrapping. Unwrap known absolute DuckDuckGo `/l/?uddg=` links and validate target. For
   supported relative provider redirects, resolve only through an explicit allowlist prefix/origin map:
   observed `/go/v1/...` → `https://search.brave.com`; `/l/?uddg=` handled as absolute wrapper. Never
   infer a host from arbitrary relative paths; unknown relative paths are rejected (`invalid_result`).
4. Before every redirect hop run `URLGuard.check`; accept only http(s) absolute public targets; stop on
   non-redirect/non-usable status; if any hop is unsafe, non-http(s), exceeds hops/timeouts or cannot
   resolve, drop the row.
5. DDGS row validation before conversion is conservative and deterministic: reject a row if its raw URL
   contains whitespace-separated multiple URLs, title length > 300 chars or 3+ occurrences of common
   title separators (`" - "`, `" | "`, `" — "`, `" – "`, `" :: "`), or description > 4000 chars; add a
   fixture reproducing the observed five-title merged row and a valid row with long title/one separator
   that must pass. Log only a safe rejected count/code. File/link an upstream `ddgs` issue with the
   sanitized fixture; do not fork or change default `ddgs_backend`.
6. Outcome semantics: validation/resolution happens before outcome construction. Accepted results count
   toward `result_count`; `success` if accepted count > 0 (`result_count` = accepted count), `error`
   with `error_code: "invalid_result"` and `result_count: 0` when the engine returned ≥1 rows but all
   were rejected, `empty` when engine returned no rows. Rejected-row count is logged safely; contract
   docs/examples/tests update result_count semantics.
7. Perform validation/resolution before fusion so canonicalization and duplicate grouping use final
   resolved URLs. Existing `fuse_results` dedupes within one engine via normalized-URL `seen` (no RRF
   double counting), groups across engines, sums scores and emits engine labels in configured engine
   order from `engine_indexes`.

Fixtures: relative `/go/v1/...` → 302 → public canonical; non-allowlisted relative path; private hop;
> hop cap; DDG `/l/?uddg=`; relative+canonical duplicate from two engines; merged-row fixture; valid
separator title fixture; missing URL; tracking/www/trailing-slash duplicates; per-row timeout isolation.

## D4 · Extraction integrity, shared markers and content-type routing

Observed false success: Stack Overflow returned HTTP 403; `_extract_with_http` raised; `extract()`
caught any non-`UnsafeURLError` exception and fell back to the browser even for explicit 403; the
browser returned a challenge page (`Enable JavaScript and cookies to continue`, 6 words);
`_extract_with_browser` never ran `is_meaningful_content`, and `_extract_content_concurrent` marked any
non-empty content `fetch_status: "success"`.

Classification/routing rules:

- Deterministic extraction mapping: HTTP 401/403/429 and detected challenge/consent HTML → `blocked`
  (fixed message e.g. `"Page is blocked or requires verification"`); HTTP 202 (Accepted with no usable
  content) → `fetch_failed`; other non-2xx → `fetch_failed`; timeout exceptions → `timeout`; malformed
  JSON with JSON media type → `extraction_failed`; URL guard rejection → `url_not_allowed`. 200/2xx
  challenge/consent HTML never succeeds. No browser fallback after explicit denial/error status or
  detected block/challenge.
- Single-page `get_single_web_page_content` shares the extractor. Add a domain blocked-extraction error
  carrying `blocked`; the tool maps it to provider `error.code = "extraction_blocked"`, fixed safe
  message, and `details.request_id` (instead of `internal_error`). Update docs/examples/error-code tests.
- Content-type resolution happens after a successful 2xx response. JSON is recognized only by JSON
  media types (`application/json`, `*+json`) — never by sniffing text. Parse and pretty-print JSON
  (`json.dumps(obj, ensure_ascii=False, indent=2)`) into `full_content`; do not call trafilatura or
  the browser. `text/plain`/`text/markdown` always return decoded raw text (even if JSON-looking) and
  are not block-marker scanned. `text/html`/`application/xhtml+xml` use trafilatura; unknown binary
  content is not treated as text. Invalid JSON with JSON media type is `extraction_failed`.
- Shared block/consent marker module (e.g. `features/web_search/block_markers.py`) holds phrase and DOM
  selector vocabularies used by both engines and extraction to avoid drift. Marker scanning applies
  only to HTML responses and browser-rendered content: DOM blocked selectors plus short visible text
  (< `SHORT_PAGE_CHARS` = 2000) phrase checks (preserving long-article exemption); consent-wall markers
  checked in short text/consent DOM. Never scan raw JSON/text bodies for marker words.
- Legitimate short HTML pages (e.g. Example Domain) are not rejected solely by length: if extracted
  text is non-empty without block markers, succeed; if empty/JS shell, try browser and accept non-empty
  unblocked result; empty final text remains `fetch_status: "empty"`.
- Truncation stays `content[:max_length] + "\n\n[Content truncated at N characters]"`; tests assert
  explicit marker and `word_count` reflects returned text. JSON fixture: 200 `application/json` GitHub
  repository response yields pretty JSON in `full_content`, `fetch_status: "success"`, browser not
  opened, no trafilatura error.
- Stage timing logs: durations for HTTP fetch, content-type parse, browser fetch (when used),
  truncation/word count and total extraction, correlated by `request_id`; log only safe redacted URL
  identifier (scheme+host or short hash), no query/path secrets.

## D5 · Request ID, stage durations, log redaction and third-party logs

- Generate `request_id = secrets.token_hex(8)` once per tool invocation. Use a `contextvars.ContextVar`
  helper (e.g. in `models.py`) so service, engine, extraction and log statements share the ID without
  changing public signatures; async task isolation and `asyncio.to_thread` context propagation must be
  verified, or pass the ID explicitly where needed.
- Success boundary models (`SearchResponse`, `SummaryResponse`, `PageContent`) gain required
  `request_id: str`. Provider error envelopes include `details.request_id`; `search_failed.details` also
  includes reason/outcomes/fallback. Framework/kit errors are outside provider control and documented as
  not carrying a provider request ID. `SearchExecutionError` carries fallback decision; tool adds
  request_id from context.
- Provider-owned logs per stage with `request_id`, safe tool/engine/role/status/code and `duration_ms`
  (monotonic clock): tool start/end, each engine attempt/retry, validation/resolution per row summary,
  fallback decision, extraction total per result and sub-steps, final status/error mapping. Query only
  by length; URL only by safe redacted identifier (scheme+host or short hash), never raw query/path/
  token; exception text never.
- Third-party logs: `ddgs` uses `primp`, whose INFO logs include provider response URLs/query strings
  and cannot be enriched with our request ID. Configure logging at server startup (or a filter) to
  suppress/anonymize `primp` (and `ddgs` URL-bearing INFO logs) so provider logging does not emit raw
  queries/URLs; record any remaining limitation in notes/demo. R7 applies to provider-owned logs, not
  arbitrary third-party third-party internals that are suppressed/anonymized.
- Existing `InfoLogsDoNotIncludeRawQueryOrUrl` behavior is preserved and extended to new logs.

## D6 · Date provenance

- Brave API maps `age` → `published_date`; DDGS news maps `date` → `published_date`; DDGS text rows have
  no date field. The observed inline snippet date did not populate `published_date`, which is correct:
  unknown dates stay null rather than guessed.
- Map explicit DDGS video `VideosResult.published` (raw dict `published`) to `published_date` verbatim
  (or null when absent) so video dates are not silently discarded.
- Fusion chooses the first occurrence with a date in ordered occurrence order (rank ascending, then
  configured engine index), preserving verbatim values; missing stays null.
- Tests: inline date in title/description leaves `published_date` null; engine-provided API/DDGS
  news/video dates survive conversion/fusion; missing date stays null; document snippet-date limitation
  in tool-contract if helpful.

## D7 · Contract 4.0.0, kit validation, ADR supersession and migration

- 3.0.0 schemas use `extra="forbid"` and required fields; adding required `error_code`, `retryable`,
  `upstream_status`, `fallback`, `request_id` and extraction code `blocked`/tool error
  `extraction_blocked` breaks strict 3.0.0 clients. Release as 4.0.0 with compatibility table and
  3.0.0 → 4.0.0 migration steps; update `CHANGELOG.md` under a dated 4.0.0 entry, bump
  `pyproject.toml`/lock/version assertions, update `docs/decision-log.md`, and update `AGENTS.md` plan
  status at close.
- Installed Service Kit v0.4.1 behavior confirmed from installed source: `ErrorNormalizationMiddleware`
  passes returned provider `ToolResult` errors through unchanged; `OutputValidationMiddleware` skips
  `is_error` results; FastMCP's dynamic `call_tool` proxy returns `ctx.fastmcp.call_tool`, and
  `BaseSearchTransform`/FunctionTool preserve `is_error`/`structured_content`. Existing parity tests
  pass for direct/dynamic `search_failed`; when adding unique per-call `request_id`, parity assertions
  must strip/normalize `request_id` alongside `retrieved_at`. If implementation reveals a kit defect
  (e.g. framework errors lacking request IDs), open a linked kit issue and document the deviation.
- ADR-0004 is in force and fixes the previous outcome shape `{engine, role, status, result_count}` and
  extraction codes `url_not_allowed|fetch_failed|timeout|extraction_failed`. This plan's decisions
  supersede it; at close write `docs/adrs/0005-*.md` with `supersedes: ADR-0004` and never edit
  ADR-0004. Record the project-wide decision in `docs/decision-log.md`.
- Existing tests whose expectations invert must be updated explicitly: `tests/test_extraction.py`
  (short page not failure by length; no browser fallback after 403), `tests/test_engines.py`
  (`HTTPStatusError` on 429, 202 classification), exact outcome dicts in `tests/test_service.py`,
  `tests/test_structured_output.py` and `tests/test_discovery_contract.py` fakes missing new required
  fields/request_id, `tests/test_protocol_compliance.py` exact diagnostics/parity strips, and
  `tests/test_contract_doc_examples.py` examples/error codes.
- Docs/examples updates: `docs/tool-contract.md`, `docs/compatibility.md`, `README.md`, tool
  instructions (`features/web_search/instructions*.md`) and `docs/examples/tool-contract-examples.json`;
  add demo record format and error code quick reference entries (`extraction_blocked`).

## D8 · Investigation evidence: deployed environment and per-finding root causes

Deployed environment (from container inspection on 2026-12-18):

- Image: `ghcr.io/geosp/mcp-mixsearch:local-3.0.0`, digest
  `sha256:963929656108f048414823e81cba65b37d0910c6f956db8521722816f1c045de` (created
  2026-12-18T00:58:52Z); package version `mcp-mixsearch 3.0.0`.
- Dependencies: `mcp-service-kit 0.4.1`, `ddgs 9.16.1`, `fastmcp 4.1.4`, `trafilatura 2.3.1`,
  Python 3.13 runtime; env `MCP_TRANSPORT=http`, `MCP_AUTH_ENABLED=false`; no Brave API key set.
- Engine config: primaries DDGS (backend `auto`) + DuckDuckGo HTML; fallback Brave browser; engine
  timeout 10 s, fallback timeout 30 s, HTTP timeout 15 s, default URL guard/private disabled.
- Log window: 2026-12-18 01:15:32–01:17:16 (request IDs absent; opaque provider query parameters/tokens
  omitted here).

Per-finding root-cause map against current main (b40a63f) / 3.0.0:

| Finding | Reproduced/explained | Affected layer and cause |
| --- | --- | --- |
| 1. Total failure plain text, no outcomes | Yes. Log shows DDG 202 → `SearchEngineUnexpectedResponseError`; DDGS internal Brave 429 → `DDGSException`; fallback Brave attempted and failed at 01:15:42.116; total 9.97 s; `code=search_failed` logged. | Tool text projection: `error_envelope` puts only message in `content[0].text`; outcomes only in `structuredContent`. Current code/tests preserve `structuredContent` through eager/dynamic proxy; text-only hosts/models miss diagnostics. Fix: R8 text footer/diagnostics. |
| 2. Partial results (5/11), no engine error detail/fallback visibility | Yes. Partial comes from DDGS/DuckDuckGo failures; outcomes record only status/result_count; fallback only appears when attempted; no eligibility/skip reason. | Service outcome model/schema lacks error_code/upstream_status/retryability and explicit fallback decision. Fix: R1/R2. |
| 3. Relative `/go/v1/...` redirects | Yes, code-level: `unwrap_ddg_redirect` handles only `/l/?uddg=`, returns other relative links unchanged; fusion accepts any non-empty string. | Engine URL boundary/fusion validation. Fix: R3/D3. |
| 4. False-success Stack Overflow extraction | Yes: HTTP 403 raises; `ContentExtractor.extract` catches all non-URL errors and falls back to browser; browser challenge page not classified; service marks any non-empty content success. | Extraction HTTP/browser fallback and service state. Fix: R5/D4. |
| 5. Garbled merged title/snippets | Explained: `ddgs` parser joins all XPath matches per item; broad item selector can nest multiple blocks; Yahoo post-processing extracts one URL from combined href. Provider accepts row unvalidated. | External ddgs parser + provider boundary validation. Fix: R3/D3 + upstream issue. |
| 6. Duplicate relative/canonical result | Same as #3: relative URL normalized as non-http string, canonical DDG URL different key; fusion does not see equivalence. | URL resolution/normalization before fusion. Fix: R3. |
| 7. `published_date` null with inline snippet dates | Yes: DDGS text result has no date field; provider intentionally maps only explicit `date`/`age`; snippet dates are not parsed. One inconsistent third-party date correctly excluded. | Date provenance policy; verify remaining null/inline fixture. Fix: R4/D6 tests/docs. |
| 8. Latency/timeout observability | Yes: success logs have engine duration (`Search engine X: n results in ...s`) but failure/timeout logs lack request IDs and structured stage durations; extraction has no stage timings; GitHub JSON fetch did trafilatura work then browser fallback (~1.05–1.07 s each). | Logging/observability and content-type routing. Fix: R6/R7. |
| 9. Content representation GitHub JSON | Yes: `_extract_with_http` ignores `Content-Type`, sends JSON to trafilatura; errors (`parsed tree length: 0`, `empty HTML tree`, `discarding data`) then browser fallback renders JSON viewer HTML → Markdown-wrapped content (~237–303 words). | Extraction content-type routing. Fix: R6/D4 (pretty JSON text in `full_content`, no new field). |
| Supplemental: req ID/stage correlation | Missing across all provider logs/stages; success engine elapsed seconds exist but no request IDs/correlation. | Observability. Fix: R7/D5. |
| Supplemental: direct vs dynamic error semantics | Current protocol tests pass; kit preserves provider errors/dynamic structuredContent. Add new diagnostics/protocol matrix to guarantee. | Tool/kit boundary regression coverage. Fix: R1/R9. |
| Supplemental: shared provider failures/rate limits/retries | Logs show DDGS internal Brave 429 and DuckDuckGo HTML 202; no bounded retry/Retry-After policy or safe retryability diagnostics. | Service retry policy. Fix: R1/R2/D2. |
| Supplemental: JSON/blocked retention and short content | Covered by R5/R6 fixtures; summaries retained while per-result extraction errors remain success searches. | Extraction/service. Fix: Phase 02. |

## D9 · Fixture and manual live-repeat plan

Deterministic offline fixtures/tests (no live network, default `pytest` run):

- Total failure: primary/fallback all fail with 429/blocked/timeout; assert `search_failed` details,
  outcome diagnostics, fallback decision and request_id in direct/dynamic modes.
- Partial failure/fallback decisions: one failing + one successful/empty engine; fallback
  `not_configured`, `not_eligible`, `not_needed`, `attempted` with exact reasons/precedence; partial
  results preserved; success/partial/empty Markdown footer.
- Retry/deadline: fake retryable engine failing N times then succeeding, Retry-After seconds/HTTP-date
  clipping, non-retryable single attempt, timeout no retry/no second DDGS call, shared-provider
  failures, bounded elapsed time.
- URL integrity: relative `/go/v1/...` mocked 302 to public URL; non-allowlisted relative path;
  private hop blocked; > hops dropped; `/l/?uddg=` unwrap; duplicate canonical/tracking/www forms fuse
  with both engines; merged-row DDGS fixture rejected; valid separator title passes; partial/all-row
  rejection outcome semantics.
- Extraction: 403, 429, 202, 200 challenge (`Enable JavaScript and cookies to continue`), consent page,
  legitimate short Example Domain, empty page, HTML article, JSON GitHub repository fixture, malformed
  JSON, text/plain/markdown, JSON-looking text/plain raw, long article mentioning bot words, legitimate
  JSON containing "captcha"/"access denied", truncation and word count; browser page-open counters;
  single-page `extraction_blocked`.
- Dates: inline snippet date stays null; explicit engine date API/news/video preserved through fusion.
- Observability: request_id equal across response/provider logs, durations present, concurrent call
  isolation, redaction of query/URL/token/exception text, third-party primp INFO URL lines suppressed.
- Docs/schema/protocol: examples validate, version 4.0.0/kit 0.4.1 assertions, stdio/http eager/dynamic
  protocol compliance and parity strips `retrieved_at` and `request_id`.

Manual live check (`docs/demos/2026-12-18-search-reliability-integrity/README.md`):

- Required fields per `docs/demos/README.md`: `Result`, `Machine`, `Versions` (commit, image digest/tag,
  package versions, engine config with no secrets), `Who ran it`, exact sanitized `Commands`, and
  `Observations` with before/after outcomes, latency, blocked/JSON/redirect/duplicate/date behavior and
  limitations/rate-limit caveats.
- Repeat the original research queries where safe (issue-recorded queries or sanitized equivalents;
  no secrets/private data, no raw provider tokens). Record a verified build identity (commit +
  image digest/tag); do not gate CI on live results.
