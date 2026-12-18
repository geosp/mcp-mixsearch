# Notes · Search reliability, result integrity and structured diagnostics

## D1 · Structured outcomes, error codes, fallback precedence and error carrier

Current `EngineOutcome` and `EngineOutcomeItem` expose only `engine`, `role`, `status` and
`result_count`. Add three required fields (always emitted, nullable where appropriate):

| Field | Meaning |
| --- | --- |
| `error_code` | Stable provider-boundary classification; null for `success`, `empty`, `unsupported`. |
| `retryable` | True only when the same call may succeed after backoff; false for success/empty/unsupported and for `timeout`, blocked, malformed, unexpected or denied responses. |
| `upstream_status` | Upstream HTTP status when known (e.g. 429, 403, 202); else null. |

`EngineErrorCode` mapping:

- `timeout`: provider deadline expired (`status: timeout`), engine-raised timeout, or
  `ddgs.exceptions.TimeoutException`; `error_code: timeout`, `retryable: false`.
- `rate_limited`: HTTP 429, DDG HTML 202 throttle/challenge, `ddgs.exceptions.RatelimitException`;
  retryable true, `upstream_status` when known.
- `blocked`: `SearchEngineBlockedError` (anti-bot/challenge page) or HTTP 401/403; retryable false.
- `unexpected_response`: malformed/unrecognized search page, non-list engine result, invalid layout;
  retryable false; `upstream_status` when observed.
- `http_error`: non-authentication 4xx / 5xx HTTP failure; retryable only 5xx/408; `upstream_status` set.
- `network_error`: `httpx.HTTPError`/connect failures without response status; retryable true.
- `execution_failed`: unclassified engine exception below; retryable true conservatively.
- `invalid_result`: all rows returned by an engine were rejected by validation; status error,
  `result_count: 0`, retryable false.

DDGS-specific exception mapping in `DdgsEngine` (installed ddgs 9.16.1 defines
`TimeoutException(DDGSException)`, `RatelimitException(DDGSException)`; neither subclasses built-in
`TimeoutError`):

- `ddgs.exceptions.TimeoutException` → domain timeout (`status: error`, `error_code: timeout`,
  `retryable: false`) so it is never retried as a timeout.
- `ddgs.exceptions.RatelimitException` → domain rate-limit (`status: error`,
  `error_code: rate_limited`, `retryable: true`, upstream null if unknown).
- `DDGSException` whose internal message is exactly `"No results found."` → return empty engine list
  (`status: empty`); never expose/log the message. Any other `DDGSException` → domain execution
  failure (`execution_failed`, retryable true). Tests use fake `ddgs_factory` raising each class.

Exception mapping happens at the provider boundary (`_run_engine` plus engine exception classes). Add
`SearchEngineRateLimitError(SearchEngineResponseError)` with optional `upstream_status` and
`retry_after_seconds`; add optional `upstream_status`/`retry_after_seconds` to
`SearchEngineResponseError`. `_classify_engine_error` reads `httpx.HTTPStatusError.response.status_code`
and headers (`Retry-After`) when present. Provider diagnostics never include exception messages, URLs
or bodies.

`SearchExecutionError` currently carries `(reason, outcomes)`; extend it to carry fallback decision and
request-id metadata (or shared detail helper) so `_search_failure_details` emits `reason`,
`engine_outcomes`, `fallback` and `request_id`. `tool.py` supplies `request_id` from context when
absent.

Fallback decision shape, required in `SearchResponse`, `SummaryResponse` and `search_failed.details`:

```json
{"engine": "Brave", "status": "not_needed", "reason": "results_at_limit"}
```

Precedence:

1. no fallback engine configured → `{engine: null, status: "not_configured", reason: "no_fallback_engine"}`.
2. requested `source != "web"` → `not_eligible` / `source_not_web`.
3. fallback doesn't support `web` → `not_eligible` / `fallback_unsupported_source` (custom configs only;
   shipped Brave fallback supports web and non-web already hits step 2).
4. fused results `>= filters.limit` → `not_needed` / `results_at_limit`.
5. else attempt fallback → `attempted` / `results_below_limit`; append fallback outcome with
   `role: "fallback"` after primary outcomes. When not attempted, no fallback entry appears in
   `engine_outcomes`; the `fallback` object is authoritative.

Rejection reporting: rejected rows are excluded from `result_count` (accepted rows only). The number
rejected is emitted only as a safe provider log field (`rejected_count`) with no row content or URL;
no new schema field is added. Outcome semantics: accepted > 0 → `success`; all engine-returned rows
rejected as malformed/unsafe/unlisted → `error`/`invalid_result`; all unresolved due resolution timeout
→ `error`/`timeout`; engine returned no rows → `empty`.

## D2 · Retry, deadline, Retry-After and provider-overlap mechanics

- Retry only outcomes whose `error_code` is retryable and not `timeout`: `rate_limited`, retryable
  `http_error`, `network_error`, conservative `execution_failed`. Never retry `blocked`, `unexpected_response`,
  `invalid_result`, non-retryable HTTP 4xx, or `timeout` (including ddgs `TimeoutException`).
- Default constants in `service.py` (no new required config): max 2 attempts total (initial + retry),
  base backoff 0.5 s, cap 5 s. Parse `Retry-After` as delta-seconds or HTTP-date
  (`email.utils.parsedate_to_datetime`); absent/invalid → exponential backoff. Carrier:
  `_classify_engine_error` returns metadata with `retry_after_seconds` from domain attributes or
  `httpx.HTTPStatusError.response.headers`.
- Do not sleep to the deadline: if `Retry-After`/backoff delay is greater than or leaves no usable time
  before the per-engine deadline, skip the retry and return the last retryable failure diagnostic
  immediately (e.g. keep `rate_limited`/429/retryable true). If a retry attempt fails, preserve the
  last diagnostic unless a newer safe failure supersedes it.
- Provider deadline (`ENGINE_TIMEOUT_SECONDS`, default 10 s) covers `engine.search(...)` only; URL
  validation/resolution uses a separate 5 s budget (D3) so engine success is not mislabeled timeout.
  Fallback has its own 30 s timeout.
- Timeout outcomes are never retried, avoiding a second DDGS `asyncio.to_thread` call while the first
  uncancellable worker still runs. DDGS timeout subclasses map to timeout in D1.
- Shared-provider observation: `ddgs` `"auto"` internally queries multiple providers and deduplicates
  by provider; observed DDGS internal Brave 429 and separate DuckDuckGo HTML 202 are not independent
  engines. DDGS aggregate outcomes are `execution_failed`/`rate_limited` only when observable; browser
  `Brave` fallback remains a separate `role: "fallback"` outcome when attempted.
- Keep waiting for all primaries up to their deadline for RRF quality even if another reached the limit;
  fallback is skipped when fused results reach the limit.
- No circuit breaker: adds cross-request shared state not required by acceptance fixtures.

## D3 · URL integrity, resolver placement, row validation and dedup

Observed defects and causes:

- `unwrap_ddg_redirect` only handles `/l/` with `uddg`; relative `/go/v1/<opaque>` links return
  unchanged. Fusion accepts any non-empty URL string, so relative URLs can be advertised. DDG HTML
  can emit relative `/l/?uddg=` links too.
- `ddgs` `BaseSearchEngine.extract_results` joins all XPath matches per item with
  `" ".join("".join(item.xpath(value)).split())`; broad selectors like Yahoo
  `//div[contains(@class,'relsrch')]` can nest several blocks, concatenating titles/snippets; Yahoo
  post-processing extracts one target URL from the combined href.
- `normalize_url` runs after engines, so relative/canonical forms never meet as duplicates.

Design:

1. `ProviderURLResolver` in `features/web_search/url_safety.py` (beside `URLGuard`) constructed with
   injected guarded `httpx.AsyncClient`, `URLGuard`, `hop_timeout_seconds` (own constant, not imported
   from service), `max_hops=5`, `resolution_timeout_seconds=5.0`, and a service-scoped concurrency
   semaphore shared across overlapping calls. It performs async network I/O; sync parser signatures and
   `DdgsEngine` constructor stay unchanged. Row-shape validation lives separately in
   `features/web_search/row_validation.py` beside engine result conversion helpers.
2. `_run_engine` calls `engine.search(...)` under the existing engine deadline. After it returns, a
   separate resolution budget (5 s, `asyncio.wait_for`) validates/resolves rows. Per-row errors are
   isolated; accepted rows are preserved if the budget expires. Resolution timeout with zero accepted
   rows maps to `error`/`timeout` (not `invalid_result`); malformed/unsafe/unlisted rows map to
   `invalid_result` only when all returned rows fail validation.
3. Resolver only probes allowlisted relative provider redirects (never every absolute result):
   `/l/?uddg=` → `https://duckduckgo.com`, `/go/v1/` → `https://search.brave.com`. Unknown relative
   paths are rejected. Unwrap absolute DDG `/l/?uddg=` and validate target.
4. Each probe uses `client.stream("GET", url, follow_redirects=False)` (or HEAD when supported) and
   closes without reading the body, inspecting `Location`/status; run `URLGuard.check` before every
   hop; accept only absolute public http(s) final targets; max 5 hops, per-hop timeout capped by
   remaining budget; non-redirect/non-usable status or private/non-allowlisted hop drops the row.
   Worst-case probes per search `<= limit (10) × 5 hops`; only allowlisted relative rows cause network
   requests; service-scoped semaphore bounds overlapping calls. URLGuard checks DNS before connect;
   DNS rebinding between check/connect remains unprevented as documented in `url_safety.py`.
5. Row validation (in `row_validation.py`, on converted `SearchResult` fields returned by the engine;
   `DdgsEngine` conversion stays inside `asyncio.to_thread`) rejects: raw URL with whitespace/multiple
   URLs; title >300 chars or 4+ title-separator segments (`" - "`, `" | "`, `" — "`, `" – "`,
   `" :: "`) when repeated/long shape; description >4000 chars. Valid multi-separator titles like
   `A - B - C | D` pass. Fixture reproduces the observed five-title merged row (rejected) and documents
   a known residual short-merge shape not catchable without the upstream ddgs parser fix; rejected
   rows reduce results until upstream fixes it. Draft upstream `ddgs` issue with sanitized fixture in notes.md (owner to file; not yet filed);
   no backend change/fork.
6. Outcome semantics per D1: accepted rows determine `result_count`; safe `rejected_count` logged only;
   all malformed/unsafe rejected → `error`/`invalid_result`; resolution timeout with none accepted →
   `error`/`timeout`; engine no rows → `empty`.
7. Validate/resolve before fusion so canonicalization uses final URLs. Existing `fuse_results` dedupes
   each engine list by normalized-URL seen set (no RRF double counting), groups across engines, sums
   scores, and merges `engines` labels in configured engine order from `engine_indexes`; `engines` is
   the existing provenance field (no new field).

Fixtures: relative `/go/v1/...` 302 public; relative `/l/?uddg=` allowlist; unlisted relative path;
private hop; > hop cap; streamed probe body not downloaded; request-count/method assertions; duplicate
canonical/tracking/www forms fuse with both engines; merged fixture; valid separator title; residual
merged shape documented; missing URL; per-row timeout isolation; resolution-budget expiry preserving
accepted rows and mapping none-accepted to timeout.

## D4 · Extraction integrity, shared markers, content-type routing and browser status

Observed false success: Stack Overflow HTTP 403 raised; `extract()` fell back to browser for any
non-`UnsafeURLError`; browser returned a 6-word challenge page; `_extract_with_browser` never ran
`is_meaningful_content`; `_extract_content_concurrent` marked any non-empty content success.

Rules:

- Deterministic status/error mapping: HTTP 401/403/429 and detected challenge/consent HTML → `blocked`
  extraction (`error_code: "blocked"`, fixed message); HTTP 202 → `fetch_failed`; other non-2xx →
  `fetch_failed`; timeout exceptions → `timeout`; malformed JSON with JSON media type →
  `extraction_failed`; URL guard rejection → `url_not_allowed`. 200/2xx challenge/consent never
  succeeds. No browser fallback after explicit denial/error status or detected block/challenge.
- Content-type routing after successful 2xx:
  - JSON media types `application/json`, `*+json`: parse and pretty-print (`json.dumps(obj,
    ensure_ascii=False, indent=2)`) into `full_content`; never trafilatura/browser; invalid JSON →
    `extraction_failed`.
  - `text/html`/`application/xhtml+xml`: trafilatura; browser fallback only when extracted content is
    empty/JS-shell and no block markers are detected (and navigation status is 2xx).
  - `text/plain`, `text/markdown`, other `text/*` (non-HTML), `application/xml`/`text/xml`: decoded raw
    text; no JSON pretty-printing/sniffing, no block-marker scanning.
  - Other/binary media types (`application/pdf`, `application/octet-stream`, `image/*`, etc.):
    `fetch_status: "error"`, `error_code: "extraction_failed"` with fixed message; no browser fallback.
  - Missing/unparseable `Content-Type`: if decoded text starts with HTML-like markup
    (`<!doctype`/`<html`/`<head`/`<body`/`<article` after whitespace/BOM), run HTML extraction; else
    `extraction_failed`.
  - 204 or 200 with empty body → `fetch_status: "empty"`.
- Shared block/consent marker module (`block_markers.py`) holds phrases/DOM selectors used by engines
  and extraction. Marker scanning applies only to HTML/browser content: DOM blocked selectors plus
  short visible text (< `SHORT_PAGE_CHARS` = 2000) phrase checks (long-article exemption retained);
  consent-wall markers in short text/consent DOM. Never scan raw JSON/text/XML bodies (fixtures include
  JSON/text containing "captcha"/"access denied").
- Browser extraction inspects `page.goto`/main-frame navigation response status: 401/403/429 → blocked,
  other non-2xx → `fetch_failed`, no marker-only acceptance of denied pages; add browser fakes for
  403/500. Only 2xx rendered content runs marker predicates; legitimate short unblocked content is
  accepted without length-only failure; empty final content stays `empty`.
- Single-page `get_single_web_page_content` shares the extractor: domain `ExtractionError` carries
  `error_code` (`blocked|fetch_failed|timeout|extraction_failed`); tool maps to provider error codes
  `extraction_blocked`, `fetch_failed`, `timeout`, `extraction_failed` respectively, with fixed safe
  message, safe `details.request_id` (and `details.upstream_status` when known for fetch failures);
  URL guard keeps `url_not_allowed`, unexpected errors stay `internal_error`. Update error-code
  quick-reference/examples/tests.
- Truncation stays `content[:max_length] + "\n\n[Content truncated at N characters]"`; `word_count`
  reflects returned content. JSON GitHub fixture: 200 `application/json` → pretty JSON in
  `full_content`, `fetch_status: "success"`, browser not opened, no trafilatura error.
- Per-result extraction stage logs: HTTP fetch, content-type routing/parse, browser fetch when used,
  truncation/word count and total; tagged with `request_id` and 1-based `result_index`; safe URL
  identifier scheme+host/short hash; no query/path secrets.

## D5 · Request IDs, stage durations, redaction and third-party log suppression

- Generate `request_id = secrets.token_hex(8)` once per tool invocation. Put the
  `contextvars.ContextVar`/helpers in new `features/web_search/observability.py` (not pure-dataclass
  `models.py`) so service/engine/extraction/log code shares it without signature changes; verify async
  isolation and `asyncio.to_thread` propagation or pass explicitly where needed.
- Success boundary models (`SearchResponse`, `SummaryResponse`, `PageContent`) gain required
  `request_id: str`. Provider error envelope includes `details.request_id`; `search_failed.details` also
  includes reason/outcomes/fallback. Framework/kit errors remain outside provider control and documented
  as lacking provider request ID. `SearchExecutionError` carries fallback metadata; tool adds
  request_id from context.
- Provider-owned logs (`features.web_search`, `server`) per stage: `request_id`, safe tool/engine/role/
  status/code, monotonic `duration_ms`; stages include tool start/end, each engine attempt/retry,
  validation/resolution summary (accepted/rejected counts, no row content), fallback decision,
  extraction per-result (`result_index`) and final mapping. Query only by length; URL only by scheme+host
  or short hash; no path/query/fragment/userinfo/token; exception text never.
- Third-party logs: `primp` and `ddgs`/`ddgs.*` loggers emit INFO response URLs/exception reprs
  (including provider request URLs/queries). Configure `server.py` logging setup (or attached filters)
  to suppress/anonymize these logger names so URL-bearing INFO lines do not reach provider logs; add
  caplog regression fixture for a ddgs exception path; document remaining third-party limits in notes/
  demo. R7 applies to provider-owned logs plus this suppression.
- Extract multiple pages per tool call use `result_index` (1-based position in response results) and
  optional aggregate extraction total; no URL needed; concurrent results keep deterministic indices.

## D6 · Date provenance

- Brave API maps `age` → `published_date`; DDGS news maps `date` → `published_date`; DDGS text rows have
  no date field; inline snippet date stays null.
- Map explicit DDGS video `VideosResult.published` (raw dict `published`) → `published_date` verbatim
  or null; do not discard it.
- Fusion picks first occurrence date in ordered occurrence order (rank ascending = 1-based position in
  each engine list after per-engine URL dedup, then configured engine index), preserving verbatim
  values; missing stays null.
- Tests: inline snippet date null; API/news/video dates survive conversion/fusion; missing stays null;
  document snippet-date limitation in tool-contract.

## D7 · Contract 4.0.0, kit validation, ADR supersession and migration

- 3.0.0 schemas use `extra="forbid"` and required fields; required `error_code`, `retryable`,
  `upstream_status`, `fallback`, `request_id`, extraction `blocked`, and single-page provider codes
  (`extraction_blocked`, `fetch_failed`, `timeout`, `extraction_failed`) break strict 3.0.0 clients.
  Release 4.0.0 with compatibility table and 3.0.0 → 4.0.0 migration; date CHANGELOG 4.0.0; bump
  `pyproject.toml`/lock/version assertions; update `docs/decision-log.md`; update `AGENTS.md` status at
  close; create `docs/adrs/0005-*.md` with `supersedes: ADR-0004` and never edit ADR-0004.
- ADR-0002 remains: image holds app and `:main`/`:latest` move on main pushes; rollout orders server
  4.0.0 first or with dual/tolerant consumer schema; strict-4.0 consumers never validate against 3.0.
- Service Kit 0.4.1 confirmed from installed source: `ErrorNormalizationMiddleware` passes provider
  `ToolResult` errors through; `OutputValidationMiddleware` skips `is_error`; dynamic `call_tool` proxy
  preserves `is_error`/`structured_content`; parity tests strip `retrieved_at` and `request_id`. Open/
  link kit issue only if implementation reveals a concrete defect.
- Tests whose expectations invert must be updated explicitly: `tests/test_extraction.py` (short page,
  403 fallback), `tests/test_engines.py` (429/202), `tests/test_service.py` exact outcomes,
  `tests/test_structured_output.py` envelopes, `tests/test_tools.py` FakeService/Markdown assertions,
  `tests/test_discovery_contract.py` fake payloads/version, `tests/test_protocol_compliance.py` exact
  diagnostics/parity stripping, `tests/test_contract_doc_examples.py` examples/error codes.
- Docs/examples updates: `docs/tool-contract.md`, `docs/compatibility.md`, `README.md`,
  `features/web_search/instructions*.md`, `docs/examples/tool-contract-examples.json`; error-code quick
  reference includes new provider/extraction codes and demo record format.

## D8 · Investigation evidence: deployed environment and per-finding root causes

Deployed environment (2026-12-18):

- Image `ghcr.io/geosp/mcp-mixsearch:local-3.0.0`, digest
  `sha256:963929656108f048414823e81cba65b37d0910c6f956db8521722816f1c045de` (created
  2026-12-18T00:58:52Z); package version `mcp-mixsearch 3.0.0`.
- Dependencies: `mcp-service-kit 0.4.1`, `ddgs 9.16.1`, `fastmcp 4.1.4`, `trafilatura 2.3.1`,
  Python 3.13; env `MCP_TRANSPORT=http`, `MCP_AUTH_ENABLED=false`; no Brave API key.
- Engine config: primaries DDGS (`auto`) + DuckDuckGo HTML; fallback Brave browser; engine timeout
  10 s, fallback 30 s, HTTP timeout 15 s, URL guard private disabled.
- Log window 2026-12-18 01:15:32–01:17:16; opaque provider tokens omitted.

Per-finding root-cause map against main `b40a63f`:

| Finding | Reproduced/explained | Layer and cause |
| --- | --- | --- |
| 1. Total failure plain text, no outcomes | Yes | `error_envelope` text only message; outcomes only in `structuredContent`; text-only hosts miss diagnostics. Fix R8. |
| 2. Partial (5/11), no engine detail/fallback visibility | Yes | Outcome schema lacks error_code/upstream/retryability; fallback absent unless attempted. Fix R1/R2. |
| 3. Relative `/go/v1/...` redirects | Yes | `unwrap_ddg_redirect` only `/l/`; fusion accepts any non-empty URL. Fix R3/D3. |
| 4. False-success Stack Overflow extraction | Yes | 403 caught and browser fallback ran; browser challenge page unclassified; any non-empty content success. Fix R5/D4. |
| 5. Garbled merged title/snippets | Explained | ddgs XPath join + broad Yahoo selector + single URL extraction; provider accepts unvalidated. Fix R3/D3 + upstream issue. |
| 6. Duplicate relative/canonical | Yes | Relative URL and canonical key differ; resolution running after engines. Fix R3/D3. |
| 7. Null published_date with snippet date | Correct policy | DDGS text has no date; snippet dates not parsed; video `published` unmapped. Fix R4/D6. |
| 8. Latency/timeout observability | Yes | Success logs have engine elapsed seconds; failures/timeouts lack request IDs/structured durations; extraction no stage timings. Fix R7/D5. |
| 9. GitHub JSON wrapped Markdown | Yes | `_extract_with_http` ignores Content-Type; trafilatura errors then browser JSON viewer HTML → Markdown (~237–303 words, ~1.05–1.07 s each). Fix R6/D4. |
| Supplemental: request ID/stage correlation | Missing | Provider logs/stages lack correlation. Fix R7/D5. |
| Supplemental: direct vs dynamic | Passing | Kit preserves errors/structuredContent; add new contract parity matrix. Fix R9. |
| Supplemental: shared provider/rate limits/retries | Yes | DDGS internal Brave 429 + DDG HTML 202; no bounded retry/Retry-After/diagnostics. Fix R1/R2/D2. |
| Supplemental: JSON/blocked retention/short content | Covered | R5/R6 fixtures; summaries retained on per-result extraction errors. Fix Phase 02. |

## D9 · Fixture and manual live-repeat plan

Deterministic offline fixtures (default `pytest`, no live network):

- Search: total failure/partial; fallback statuses/reasons/precedence; retry attempts/backoff/Retry-After
  seconds+HTTP-date/clipping skip/large Retry-After preserving 429; no timeout retry; ddgs
  TimeoutException/RatelimitException/no-results sentinel; shared-provider failures; success/partial/
  error text diagnostics footer; request_id parity stripping.
- URLs: `/go/v1/` 302 public; relative `/l/?uddg=` allowlist; unlisted relative; private hop; hop cap;
  streamed bodyless probe request count/method; service-scoped concurrency; canonical/tracking/www
  duplicates with provenance; merged fixture; valid multi-separator title; residual merged shape
  documented; partial/all-rejected vs resolution-timeout outcomes.
- Extraction: 401/403/429, 202, 200 challenge/consent, consent wall, legitimate short page, empty page,
  HTML article, JSON GitHub, malformed JSON, text/plain/markdown, JSON-looking text raw, XML raw,
  binary/PDF/octet-stream, missing Content-Type HTML/non-HTML, long article mentioning bot words,
  legitimate JSON/text with captcha/access denied; browser navigation 403/500; browser page counters;
  single-page extraction_blocked/fetch_failed/timeout/extraction_failed; truncation/word count.
- Dates: snippet date null; API/news/video dates preserved by rank/engine order.
- Observability: request_id across response/provider logs; durations; concurrent isolation; redaction;
  result_index extraction logs; primp/ddgs INFO URL/exception lines suppressed/anonymized.
- Docs/schema/protocol: examples validate; version 4.0.0/kit 0.4.1; stdio/http eager/dynamic parity
  strips `retrieved_at`/`request_id`; sync_agents check.

Manual live check (`docs/demos/2026-12-18-search-reliability-integrity/README.md`):

- Fields: `Result`, `Machine`, `Versions` (commit, image digest/tag, package versions, engine config
  without secrets), `Who ran it`, exact sanitized `Commands`, `Observations` before/after/latency/
  limitations. Repeat issue-recorded queries verbatim where safe, or sanitized equivalents when needed
  and documented; never secrets/private data/raw provider tokens. Verified build identity = commit +
  image digest/tag; CI stays offline.


## Upstream ddgs issue draft

Title: Yahoo result parser can merge several results into one row (relative redirects also appear)

Body: `BaseSearchEngine.extract_results` joins all XPath matches per item with
`" ".join("".join(item.xpath(value)).split())`. An overly broad item XPath such as Yahoo's
`//div[contains(@class,'relsrch')]` can match a container nesting several result blocks; the title and
body then concatenate several pages' titles/snippets while post-extraction collapses the combined
href to the first target URL. Observed in ddgs 9.16.1 with a row whose title concatenated five page
titles and whose description merged snippets from multiple sites under one URL. A sanitized fixture is
included in `tests/test_search_reliability.py` (`row_validation` rejects the row); ddgs also returns
relative `/go/v1/...` provider redirects that consumers must resolve. Expected fix: bound item
XPaths to one result container or split extracted results per item; keep redirect links absolute or
document supported origins. Provider-side validation rejects detected merged rows, but rows that evade
the conservative heuristic reduce results until the parser is fixed.


## Finding-to-fixture map

| Issue #30 finding / supplemental criterion | Deterministic test / fixture |
| --- | --- |
| Total failure plain text / diagnostics visibility | `test_structured_output.py` search-failure envelope/text tests; `test_search_reliability.py::test_tool_text_footer_and_provider_logs_correlate`; protocol `test_search_failures_are_search_failed` |
| Partial results + engine diagnostics/fallback decisions | `test_search_reliability.py::test_fallback_decision_precedence`, retry/shared-provider tests; service/protocol partial tests |
| Relative `/go/v1/` + `/l/?uddg=` redirects, private/unlisted/hop cap | `test_search_reliability.py::test_resolver_relative_redirect_streamed_and_guarded`, `test_resolver_rejects_unlisted_private_and_hop_cap`, `test_resolver_guards_uddg_redirect_targets...`, `test_resolver_hop_cap_bounds_probe_count` |
| Duplicate canonical URLs / provenance / dates ordering | `test_search_reliability.py::test_published_date_uses_first_occurrence...`; existing fusion/rank tests |
| Merged DDGS rows / residual shape | `test_search_reliability.py::test_row_validation_rejects_merged_rows...`, `test_row_validation_rejects_non_result_items...`; upstream issue draft notes.md#d3 |
| False-success Stack Overflow 403 / challenge/consent pages | `test_extraction.py::test_http_challenge_and_consent_pages_are_blocked`, `test_browser_navigation_status_is_classified`; `test_extraction_integrity.py::test_blocked_extraction_preserves_result...`, `test_single_page_blocked_maps...` |
| JSON GitHub API / malformed JSON / binary/text/XML/missing type | `test_extraction.py` content-type variants; `test_extraction_integrity.py::test_json_github_fixture...`, `test_text_xml_binary_routing...`; protocol `test_extraction_blocked_json_and_single_page_codes_over_wire` |
| Truncation marker / word count | `test_extraction.py::test_truncate`; `test_extraction_integrity.py::test_truncation_marker_and_word_count` |
| Unknown/inline snippet dates / DDGS video date | `test_search_reliability.py::test_inline_snippet_date_is_not_guessed`; `test_engines.py::test_convert_ddgs_video_keeps_published_date` |
| Request IDs / stage durations / redaction / result_index / third-party logs | `test_search_reliability.py::test_request_id_context_isolation`, `test_third_party_logs_suppressed_and_redacted`, `test_tool_text_footer...`; `test_extraction_integrity.py::test_extraction_stage_logs_correlate_and_redact` |
| Retry/backoff/Retry-After/deadline/shared provider | `test_search_reliability.py::test_parse_retry_after...`, `test_classify_engine_error...`, retry tests; `test_engines.py` ddgs exception mapping |
| Direct vs dynamic stdio/HTTP protocol parity | `test_protocol_compliance.py` all scenarios including extraction blocked/json/single-page; `test_discovery_contract.py`; `test_contract_doc_examples.py` |

## Final PR #31 review remediation (2026-12-18)

- F1: malformed URL parsing (`https://[invalid`, invalid/out-of-range ports) is converted to
  `UnsafeURLError` in `ProviderURLResolver`; result rows are isolated in `_run_engine`/`_resolve_rows`
  so malformed rows never escape through `asyncio.gather`. Missing/invalid rows are excluded from
  results and outcomes report accepted counts/`invalid_result` accurately. Tests cover mixed rows,
  multiple engines and both search tool interfaces.
- F2: consent-only detection now compares body content before/after consent-element removal; a
  consent-only `.consent-wall` page is `blocked`, legitimate article+banner pages remain success, and
  browser `innerText` fallback is checked with `is_meaningful_content` so challenge/consent text is
  never returned as success. HTTP and browser paths have regression tests.
- F3: DuckDuckGo HTML parsing preserves redirect wrapper URLs rather than unwrapping them in the
  engine; `ProviderURLResolver` is the single authoritative wrapper/provenance validator and guards
  redirect targets with `URLGuard` without issuing destination requests. Private DDG targets are
  dropped, legitimate redirects resolve, and canonical dedup/provenance tests remain green.
- F4: third-party log redaction now sanitizes `record.exc_info` tracebacks (and stack info) in addition
  to messages/args; `primp`, `ddgs`/`ddgs.*`, `httpx` and `httpcore` namespaces are suppressed at INFO
  and URL-redacted at WARNING/ERROR with synthetic-secret regression tests.
- F5: actual `playwright.async_api.TimeoutError` class (and DDGS-wrapped timeout classes) map to
  `timeout`/`retryable: false`; fallback timeout attempts are never retried (single-attempt test).
- F6: provider-specific anti-bot selectors (`#anomaly-form`, `.anomaly-modal`, `.anomaly-form`,
  `#captcha`, etc.) are restored as `SEARCH_ENGINE_BLOCKED_SELECTORS` for search engines while general
  webpage extraction keeps narrow challenge selectors; genuine no-results pages remain empty.

The 4.0.0 contract is unchanged. Service Kit remains 0.4.1. Remaining documented limitations: upstream
`ddgs` parser issue draft not filed; provider variability in live repeat; DNS rebinding caveat.

## Post-review hardening (F1-F6 final2)

- URL parsing rejects whitespace/control/NUL characters and invalid-IDNA/overlong host labels in both
  `URLGuard` and `ProviderURLResolver`; resolver/guard parse errors are converted to `UnsafeURLError`
  so single-page malformed URLs return `url_not_allowed` and search result rows are isolated per row.
- `ProviderURLResolver.resolve` iterates nested provider wrappers (e.g. `/l/?uddg=https://search.brave.com/go/v1/...`
  or nested DuckDuckGo wrappers) with bounded unwrap/probe counts, rejecting unresolved provider 2xx
  responses and guarding external targets without fetching them.
- `image/svg+xml` is treated as binary failure (`extraction_failed`), not raw XML; `application/xhtml+xml`
  uses HTML extraction; non-image XML (`application/xml`, `text/xml`, RSS/Atom `+xml`) stays raw.
- `html_looks_blocked` ignores noscript marker phrases when legitimate body content exists but still
  blocks noscript-only challenge pages; consent-only pages remain blocked while content+banner pages
  stay success (common `.cookie-banner`, `#cookie-notice` selectors added).
- Browser parser failures are wrapped as `ExtractionError("extraction_failed")` (not raw
  internal_error); browser fallback logs include `result_index`; HTML sniff accepts fragments/comments
  and strips comments before trafilatura.
- Third-party URL redaction is case-insensitive for `HTTP(S)://` and protocol-relative URLs; docs now
  match behavior (`url` non-empty public, proxy parity apart from per-call fields, XHTML/XML/SVG rules).

## Final3 hardening addendum

- `_has_unsafe_chars` now rejects Unicode categories C (Cc/Cf/Cs/Co/Cn) in addition to whitespace;
  `URLGuard` and `ProviderURLResolver` use strict `idna.encode(uts46=False, std3_rules=True)` host
  validation and reject leading/trailing whitespace/newlines instead of trimming; URL encoding/IDNA
  errors in HTTP fetch map to `UnsafeURLError` (single-page `url_not_allowed`), and malformed
  `Location` headers are wrapped as `UnsafeURLError`.
- Protocol-relative URL redaction now handles optional userinfo, IPv4, bracketed IPv6, `localhost`
  and single-label hosts, case-insensitively; synthetic protocol-relative/IP/localhost secrets are
  tested in messages and tracebacks.
- Tool failure logs include `duration_ms` on search failures, single-page extraction errors and
  internal-error paths, matching success-path latency logging.
- Browser context/manager `PlaywrightError` maps to `fetch_failed`; Brave API malformed JSON/shape
  and DDGS non-dict rows raise non-retryable `SearchEngineUnexpectedResponseError`; docs/examples
  updated for single-page error codes and proxy/url/routing wording; demo limitation wording fixed.

## Final4 hardening addendum

- Resolver probes catch `httpx.TimeoutException` as `URLResolutionTimeout` and transport/HTTP/URL
  failures as `UnsafeURLError`; provider allowlist now enforces scheme and effective port against
  configured origins, rejects provider-looking URLs on non-allowlisted origins/schemes/ports, and does
  not follow a Location that points at a non-allowlisted provider wrapper.
- Third-party protocol-relative redaction covers userinfo, IPv4, bracketed IPv6 (including mapped
  IPv4 and zone IDs), `localhost`, single-label hosts and ports case-insensitively.
- Brave API field types and DDGS result field types are validated as non-retryable
  `SearchEngineUnexpectedResponseError`; contract/compatibility docs describe provider log fields
  accurately.
