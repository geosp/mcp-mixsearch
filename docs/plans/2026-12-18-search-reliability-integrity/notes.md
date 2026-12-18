# Notes · Search reliability, result integrity and structured diagnostics

## D1 · Engine diagnostics, error codes and fallback decision details

Current `EngineOutcome` and `EngineOutcomeItem` expose only `engine`, `role`, `status` and
`result_count`. Add three required fields (always emitted, nullable where appropriate):

| Field | Type | Meaning |
| --- | --- | --- |
| `error_code` | nullable enum | Stable provider-boundary classification; null for `success`, `empty`, `unsupported`. For `timeout`, use `timeout`. |
| `retryable` | bool | True only when the same engine call may succeed after backoff; false for success/empty/unsupported/blocked/unexpected/invalid-result/denied responses. |
| `upstream_status` | nullable int | Upstream HTTP status when known (e.g. 429, 403, 202); null for browser/text/DNS/DDGS-aggregate failures without one. |

`EngineErrorCode` vocabulary:

- `timeout`: provider deadline expired (`status: timeout`) or engine raised its own timeout; retryable.
- `rate_limited`: HTTP 429 or a scraping response that explicitly signals throttling/challenge (e.g.
  DDG HTML 202), or a provider rate-limit exception; retryable true, `upstream_status` when known.
- `blocked`: `SearchEngineBlockedError` (anti-bot/challenge page) or HTTP 401/403; retryable false.
- `unexpected_response`: malformed/unrecognized search page, non-list engine result, invalid relative
  layout; retryable false; `upstream_status` when the engine observed the status.
- `http_error`: non-authentication 4xx / 5xx HTTP failure; retryable only for 5xx/408 (and maybe 425);
  `upstream_status` set.
- `network_error`: `httpx.HTTPError`/connect/timeout-like transport error without a response status;
  retryable true.
- `execution_failed`: unclassified engine exception (e.g. `DDGSException` from shared internal
  providers); retryable true only if the exception does not indicate a permanent malformed call
  (implementation keeps a conservative default; tests pin the mapping).
- `invalid_result`: rows rejected by provider validation (malformed/merged DDGS row, invalid URL); not
  emitted as a success row; retryable false.

Exception mapping happens at the provider boundary (`_run_engine` plus engine-specific exception
classes). Add a domain `SearchEngineRateLimitError(SearchEngineResponseError)` (optional
`upstream_status` attribute) and optional `upstream_status` on response error classes so scraper
engines can carry the HTTP status without exposing response bodies. Provider diagnostics never include
exception messages, URLs or bodies.

Fallback decision shape, required in `SearchResponse`, `SummaryResponse` and `search_failed.details`:

```json
{"engine": "Brave", "status": "not_needed", "reason": "results_at_limit"}
```

- `engine`: configured fallback label, or null when no fallback engine exists.
- `status`: `not_configured`, `not_eligible`, `not_needed`, `attempted`.
- `reason` fixed strings: `no_fallback_engine`, `source_not_web`, `fallback_unsupported_source`,
  `results_at_limit`, `results_below_limit`.

When attempted, the fallback outcome remains appended after primary outcomes with `role: "fallback"`.
When not attempted, no fallback entry is added to `engine_outcomes`; the `fallback` object makes the
decision explicit.

## D2 · Retry, deadline and provider-overlap mechanics

- Retry only outcomes whose `error_code` is retryable (`rate_limited`, `timeout`, retryable
  `http_error`, `network_error`, conservative retryable `execution_failed`). Never retry `blocked`,
  `unexpected_response`, `invalid_result`, or non-retryable HTTP 4xx.
- Default policy constants in `service.py` (no new required config): max 2 attempts total (initial + 1
  retry), capped exponential backoff (e.g. base 0.5 s, cap 5 s), and `Retry-After` honored when
  provided but clipped to remaining per-engine deadline. A provider deadline covers all attempts; the
  existing `engine_timeout`/fallback timeout semantics remain.
- Tests use fake engines and a controlled sleep/clock or tiny constants so CI never waits on real
  backoff; they assert max attempts, delay bounds, deadline overrun is prevented, and no retry for
  blocked/unexpected.
- Shared-provider observation: `ddgs` `"auto"` internally queries multiple providers and deduplicates
  by provider; in the observed log its internal Brave request returned 429 while separate DuckDuckGo
  HTML returned 202, so apparent engine diversity is not independent failure domains. DDGS internal
  calls are not individually reported as separate MCP outcomes; the DDGS aggregate outcome is
  `execution_failed` (or `rate_limited`/blocked only if a concrete antecedent is observable). Distinct
  browser `Brave` fallback remains a separate `role: "fallback"` outcome when attempted.
- Keep waiting for all primaries up to their deadline even if another engine already returned the
  request limit: RRF agreement/provenance quality depends on all successful engine lists. Fallback is
  still skipped when fused results reach the limit.
- No circuit breaker in this plan: it introduces cross-request shared state and is not required by the
  acceptance fixtures; rate-limit-aware retries/deadlines and explicit diagnostics are bounded.

## D3 · URL integrity, supported redirects, dedup and parser boundaries

Observed defects and causes:

- `unwrap_ddg_redirect` only handles paths starting `/l/` with an `uddg` query; any other link,
  including a relative `/go/v1/<opaque>` returned through DDGS, is returned unchanged. Fusion accepts
  any non-empty string URL, so relative URLs can be advertised.
- `ddgs` `BaseSearchEngine.extract_results` joins every XPath match inside an item with
  `" ".join("".join(item.xpath(value)).split())`; an overly broad item selector (e.g. Yahoo
  `//div[contains(@class,'relsrch')]`) can nest several result blocks, concatenating titles and
  snippets. Yahoo's post-processing then extracts one target URL from the combined href, producing one
  row whose title/description came from several pages.
- `normalize_url` lowercases/drops `www`, default ports, fragments, tracking params and trailing slash
  but runs after engines; relative and canonical forms never meet as duplicates.

Resolver design:

1. At the provider boundary, reject missing/non-string/whitespace URLs and URLs that are not absolute
   http(s) after unwrapping.
2. Unwrap known absolute provider redirects (existing DuckDuckGo `/l/?uddg=`; extend to supported
   provider wrappers where deterministic, e.g. known `uddg` query) and validate the resulting target.
3. For supported relative provider redirects (observed `/go/v1/...`), build the candidate URL against
   the supported provider origin (Brave `https://search.brave.com`) and follow redirects with
   `follow_redirects=False` in a bounded loop (max 5 hops). Run `URLGuard.check` before every hop,
   accept only http(s) absolute targets, and return only the final absolute URL. If any hop is unsafe,
   non-http(s), redirects too many times or returns a non-redirect/non-usable status, drop the row.
4. Validate DDGS rows conservatively before converting: reject rows whose URL contains multiple
   whitespace-separated URLs or is not a single absolute URL, and reject structurally merged rows
   (repeated title/snippet boundaries/implausible concatenated metadata) with a safe log code; keep a
   fixture reproducing the observed five-title merged row and normal rows must pass unchanged.
5. Perform resolution/validation before fusion so canonicalization and duplicate grouping use final
   targets; preserve configured engine order in `engines`.
6. File/link an upstream `ddgs` issue with the sanitized fixture and observed parser behavior; do not
   fork or change the default `ddgs_backend` in this plan.

Fixtures: relative `/go/v1/...` → 302 → public canonical; private hop; > hop cap; DDG `/l/?uddg=`;
relative+canonical duplicate from two engines; merged-row fixture; missing URL; tracking/www/trailing
slash duplicates.

## D4 · Extraction integrity and content-type routing details

Observed false success: Stack Overflow returned HTTP 403; `_extract_with_http` raised; `extract()`
caught any non-`UnsafeURLError` exception and fell back to the browser even for explicit 403; the
browser returned a challenge page (`Enable JavaScript and cookies to continue`, 6 words);
`_extract_with_browser` never ran `is_meaningful_content`, and `_extract_content_concurrent` marked
any non-empty content `fetch_status: "success"`.

Classification/routing rules:

- Content-type resolution happens after a successful 2xx response. For JSON media types
  (`application/json`, `*+json`) or a validated JSON-looking text body, parse JSON and pretty-print
  (`json.dumps(obj, ensure_ascii=False, indent=2)`) into the text content; do not call trafilatura or
  the browser. Invalid JSON with a JSON media type is an extraction error (`extraction_failed`).
  `text/plain`/`text/markdown` (and other non-HTML text types) return decoded body text directly;
  `text/html`/`application/xhtml+xml` use trafilatura. Unknown binary content is not treated as text.
- Do not run the browser after an explicit denial/error status (401/403/429/other >=400, or 202 with no
  usable body); classify 401/403/429 as `blocked`, other non-2xx as `fetch_failed`, with sanitized
  messages. A 200 response whose extracted/raw content matches block/consent/challenge markers
  (including phrases already in `BOT_PHRASES` and consent-wall markers) raises blocked immediately
  without browser fallback. Challenge/consent detection must also run on browser-extracted content and
  DOM before accepting it.
- Legitimate short pages (e.g. Example Domain) are not rejected solely by length: block detection is
  marker/DOM-based; if HTTP extraction is non-empty without block markers, accept it; if empty or a
  JS shell, try the browser and accept non-empty unblocked result. Empty final text remains
  `fetch_status: "empty"`.
- Add extraction error code `blocked` with fixed message `"Page is blocked or requires verification"`
  (exact wording chosen in implementation and documented); existing `url_not_allowed`, `fetch_failed`,
  `timeout`, `extraction_failed` keep their messages. Update `EXTRACTION_ERROR_MESSAGES`, schema enum,
  boundary validation, examples and docs.
- Stage timing logs: record safe durations for HTTP fetch, content-type routing/parse, browser fetch
  (when used), truncation/word count and total extraction, correlated by `request_id`; log only a
  redacted URL identifier (e.g. scheme+host or short hash) and no query/path secrets.
- GitHub JSON example: fixture response `200 application/json` with repository fields; assert
  `full_content` is pretty JSON, `fetch_status: "success"`, browser not opened, trafilatura not called.
- Truncation behavior stays `content[:max_length] + "\n\n[Content truncated at N characters]"`
  (existing `truncate`); tests assert explicit marker and `word_count` reflects the returned text.

## D5 · Request ID, stage durations and redaction

- Generate `request_id = secrets.token_hex(8)` once per tool invocation. Use a `contextvars.ContextVar`
  helper (e.g. in `models.py`) so service, engine, extraction and log statements share the ID without
  changing public function signatures; concurrent async calls keep isolated values; `asyncio.to_thread`
  context propagation must be verified or pass the ID explicitly where needed.
- Success boundary models (`SearchResponse`, `SummaryResponse`, `PageContent`) gain required
  `request_id: str`. Provider error envelopes include `details.request_id` (search_failed details also
  keep reason/outcomes/fallback; internal_error/url_not_allowed details carry only safe fields and
  request_id). Framework/kit errors are outside provider control and documented as not carrying a
  provider request ID.
- Logs per stage with `request_id`, safe tool/engine/role/status/code and `duration_ms` (non-negative,
  monotonic clock): tool start/end, each engine attempt/retry, fallback decision, extraction total per
  result and sub-steps, final status/error mapping. Query is logged only by length; URL only by safe
  redacted identifier (scheme+host or short hash), never raw query/path/token; exception text never.
- Existing `InfoLogsDoNotIncludeRawQueryOrUrl` behavior is preserved and extended to new logs. Note
  third-party `primp` logs emitted by `ddgs` cannot be enriched with request IDs and may contain
  provider URLs; they are outside our logger namespace and must not include secrets, but the demo
  should mention this limitation and redact logs when recording.

## D6 · Date provenance

- Brave API maps `age` → `published_date`; DDGS news maps `date` → `published_date`; DDGS text rows
  have no date field. The observed inline snippet date did not populate `published_date`, which is
  correct under the contract: unknown dates stay null rather than guessed.
- Tests: inline date in title/description leaves `published_date` null; engine-provided date is
  preserved verbatim through conversion/fusion; missing date stays null; fusion uses the first available
  date in the duplicate group. Document snippet-date limitation in tool-contract if helpful.

## D7 · Contract 4.0.0, kit validation and migration

- 3.0.0 schemas use `extra="forbid"` and required fields; adding required `error_code`, `retryable`,
  `upstream_status`, `fallback`, `request_id` and a new extraction enum value breaks strict 3.0.0
  clients. Release as 4.0.0 with a compatibility table and 3.0.0 → 4.0.0 migration steps; update
  `CHANGELOG.md` under a dated 4.0.0 entry and bump `pyproject.toml`/lock/version assertion.
- Installed Service Kit v0.4.1 behavior confirmed from installed source: `ErrorNormalizationMiddleware`
  passes returned provider `ToolResult` errors through unchanged; `OutputValidationMiddleware` skips
  results with `is_error`; FastMCP's dynamic `call_tool` proxy returns `ctx.fastmcp.call_tool`, and
  `BaseSearchTransform`/FunctionTool preserve `is_error`/`structured_content`. Existing protocol tests
  pass for direct/dynamic `search_failed` parity. No kit defect identified; if implementation reveals
  one (e.g. framework errors lacking request IDs), open a linked kit issue and document it.
- Docs/examples updates: `docs/tool-contract.md`, `docs/compatibility.md`,
  `docs/examples/tool-contract-examples.json`, `README.md`, tool instructions if describing errors,
  version tests, and the prior plan/ADR decision log if rules change. Examples tests validate every
  success schema and error envelope.

## D8 · Investigation evidence: deployed environment and per-finding root causes

Deployed environment (from container inspection on 2026-12-18):

- Image: `ghcr.io/geosp/mcp-mixsearch:local-3.0.0`, digest
  `sha256:963929656108f048414823e81cba65b37d0910c6f956db8521722816f1c045de` (created
  2026-12-18T00:58:52Z); package version `mcp-mixsearch 3.0.0`.
- Dependencies: `mcp-service-kit 0.4.1`, `ddgs 9.16.1`, `fastmcp 4.1.4`, `trafilatura 2.3.1`,
  Python 3.13 runtime; env `MCP_TRANSPORT=http`, `MCP_AUTH_ENABLED=false`; no Brave API key set.
- Engine config: primaries DDGS (backend `auto`) + DuckDuckGo HTML; fallback Brave browser; engine
  timeout 10 s, fallback timeout 30 s, HTTP timeout 15 s, default URL guard/private disabled.
- Log window supplied by owner: 2026-12-18 01:15:32–01:17:16 (request IDs absent, opaque provider
  query parameters/tokens omitted here).

Per-finding root-cause map against current main (b40a63f / 3.0.0):

| Finding | Reproduced/explained | Affected layer and cause |
| --- | --- | --- |
| 1. Total failure plain text, no outcomes | Yes. Log shows DDG 202 → `SearchEngineUnexpectedResponseError`; DDGS internal Brave 429 → `DDGSException`; fallback Brave attempted and failed at 01:15:42.116; total 9.97 s; `code=search_failed` logged. | Tool text projection: `error_envelope` puts only the message in `content[0].text`; outcomes are only in `structuredContent`. Current code/tests preserve `structuredContent` through eager/dynamic proxy (kit 0.4.1), so text-only hosts/models miss diagnostics. Fix: R8 text projection + diagnostics. |
| 2. Partial results (5/11), no engine error detail/fallback visibility | Yes. Partial comes from DDGS/DuckDuckGo failures; outcomes record only status/result_count; fallback outcome only appears when attempted; no eligibility/skip reason. | Service outcome model/schema lacks error_code/upstream_status/retryability and explicit fallback decision. Fix: R1/R2. |
| 3. Relative `/go/v1/...` redirects | Yes, code-level: `unwrap_ddg_redirect` handles only `/l/?uddg=`, returns other relative links unchanged; fusion accepts any non-empty string. | Engine URL boundary/fusion validation. Fix: R3/D3. |
| 4. False-success Stack Overflow extraction | Yes: HTTP 403 raises; `ContentExtractor.extract` catches all non-URL errors and falls back to browser; browser challenge page is not classified; service marks any non-empty content success. | Extraction HTTP/browser fallback and service state. Fix: R5/D4. |
| 5. Garbled merged title/snippets | Explained: `ddgs` parser joins all XPath matches per item; broad item selector can nest multiple results; Yahoo post-processing extracts one URL from combined href. Provider accepts row unvalidated. | External ddgs parser + provider boundary validation. Fix: R3/D3 + upstream issue. |
| 6. Duplicate relative/canonical result | Same as #3: relative URL normalized as non-http string, canonical DDG URL different key; fusion does not see equivalence. | URL resolution/normalization before fusion. Fix: R3. |
| 7. `published_date` null with inline snippet dates | Yes: DDGS text result has no date field; provider intentionally maps only explicit `date`/`age`; snippet dates are not parsed. One inconsistent third-party date correctly excluded. | Date provenance policy; verify remaining null/inline fixture. Fix: R4/D6 tests/docs. |
| 8. Latency/timeout observability | Yes: success logs have engine duration; failure/timeout logs lack request IDs and durations; extraction has no stage timings; GitHub JSON fetch did trafilatura work then browser fallback (~1.05–1.07 s each). | Logging/observability and content-type routing. Fix: R6/R7. |
| 9. Content representation GitHub JSON | Yes: `_extract_with_http` ignores `Content-Type`, sends JSON to trafilatura; errors (`parsed tree length: 0`, `empty HTML tree`, `discarding data`) then browser renders JSON viewer HTML → Markdown-wrapped content (~237–303 words). | Extraction content-type routing. Fix: R6/D4 (pretty JSON text in `full_content`, no new field). |
| Supplemental: req ID/stage correlation | Missing across all logs/stages. | Observability. Fix: R7/D5. |
| Supplemental: direct vs dynamic error semantics | Current protocol tests pass; kit preserves provider errors/dynamic structuredContent. Add new diagnostics/protocol matrix to guarantee. | Tool/kit boundary regression coverage. Fix: R1/R9. |
| Supplemental: shared provider failures/rate limits/retries | Logs show DDGS internal Brave 429 and DuckDuckGo HTML 202; no bounded retry/Retry-After policy or safe retryability diagnostics. | Service retry policy. Fix: R1/R2/D2. |
| Supplemental: JSON/blocked retention and short content | Covered by R5/R6 fixtures; summaries retained while per-result extraction errors remain success searches. | Extraction/service. Fix: Phase 02. |

## D9 · Fixture and manual live-repeat plan

Deterministic offline fixtures/tests (no live network, default `pytest` run):

- Total failure: primary/fallback all fail with 429/blocked/timeout; assert `search_failed` details,
  outcomes diagnostics, fallback decision, text projection and request_id in direct/dynamic modes.
- Partial failure/fallback decisions: one failing + one successful/empty engine; fallback
  `not_configured`, `not_eligible`, `not_needed`, `attempted`; partial results preserved.
- Retry/deadline: fake retryable engine failing N times then succeeding, Retry-After clipping,
  non-retryable single attempt, shared-provider failures, bounded elapsed time.
- URL integrity: relative `/go/v1/...` mocked 302 to public URL; private hop blocked; > hops dropped;
  `/l/?uddg=` unwrap; duplicate canonical/tracking/www forms fuse with both engines; merged-row DDGS
  fixture rejected.
- Extraction: 403, 429, 202, 200 challenge (`Enable JavaScript and cookies to continue`), consent page,
  legitimate short Example Domain, empty page, HTML article, JSON GitHub repository fixture, malformed
  JSON, text/plain/markdown, truncation and word count; browser page-open counters.
- Dates: inline snippet date stays null; explicit engine date preserved through fusion.
- Observability: request_id equal across response/logs, durations present, concurrent call isolation,
  redaction of query/URL/token/exception text.
- Docs/schema/protocol: examples validate, version 4.0.0/kit 0.4.1 assertions, stdio/http eager/dynamic
  protocol compliance for new fields/codes.

Manual live check (`docs/demos/2026-12-18-search-reliability-integrity/README.md`):

- Record machine, container image digest/tag, `mcp-mixsearch`/kit/ddgs/FastMCP/trafilatura versions,
  engine config (no secrets) and commit.
- Repeat the original research queries where practical through the 4.0.0 build (HTTP MCP, eager and
  dynamic discovery), using sanitized inputs/outputs; record before/after outcomes, statuses, engine
  outcomes diagnostics, latency, blocked/JSON/redirect/duplicate behavior and limitations/rate-limit
  caveats. Do not commit raw provider URLs with tokens or secrets; note any third-party log URL exposure
  limitation. Do not gate CI on live results.
