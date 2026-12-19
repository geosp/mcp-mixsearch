# Design review · zoom out

Plan: `docs/plans/2026-12-18-search-reliability-integrity/` (draft, 2026-12-18)
Repository revision reviewed: `3de830e` (`feat/30-search-reliability-integrity`)

## Findings

### 1. Major — DDGS-specific exceptions and no-result behavior are not classified

**Where:** `plan.md` §Requirements R1/R2, §Decisions D1/D2; `notes.md#d1` lines 24–30, `notes.md#d2` lines 65–67, 81–86; `phases/01-search-reliability-diagnostics.md` task 2.1.

**What is wrong:** The plan names only `DDGSException` for ddgs failures and maps it to `execution_failed` with `retryable: true`; it does not map ddgs's own `RatelimitException` or `TimeoutException` subclasses, nor decide what ddgs's no-results exception becomes. In installed `ddgs` 9.16.1:

- `.venv/lib/python3.13/site-packages/ddgs/exceptions.py:5-11` defines `RatelimitException(DDGSException)` and `TimeoutException(DDGSException)`.
- `.venv/lib/python3.13/site-packages/ddgs/ddgs.py:242-245` raises `TimeoutException(err)` for timeouts and `DDGSException(err or "No results found.")` when the search returns no rows.
- `features/web_search/engines.py:185-189` lets those exceptions escape `DdgsEngine.search` unchanged.

Those are not `TimeoutError` subclasses, so a generic `isinstance(exc, TimeoutError)` test does not catch them. A ddgs timeout therefore becomes `execution_failed`/`retryable: true` and is retried, directly contradicting R2/D2's rule that timeout outcomes are never retried and avoiding a second DDGS worker overlap (`notes.md#d2:74-77`, `plan.md:195`). A genuine zero-result ddgs search also becomes a retryable `execution_failed` outcome instead of R3's `empty`. A ddgs internal 429 cannot become `rate_limited`/`upstream_status: 429` as R2's shared-provider case expects.

**Evidence:** `notes.md#d1:27-28`: "`execution_failed`: unclassified engine exception (e.g. `DDGSException` from shared internal providers); retryable true conservatively." `notes.md#d2:65-67`: "Never retry `blocked`, `unexpected_response`, `invalid_result`, non-retryable HTTP 4xx, or `timeout`." Installed `ddgs/ddgs.py:242-245` and `ddgs/exceptions.py:5-11`.

**Fix direction:** Explicitly map `ddgs.exceptions.TimeoutException` to `timeout` (non-retryable), `ddgs.exceptions.RatelimitException` to `rate_limited` when observable, and decide/document the `DDGSException("No results found.")` mapping without exposing exception text. Add fixture tests for these classes, including the no-match case.

### 2. Major — URL resolution shares the engine deadline and can turn an engine success into `timeout` or `invalid_result`

**Where:** `notes.md#d3` lines 114–119, 134–137; `phases/01-search-reliability-diagnostics.md` tasks 2.2–2.3; `plan.md` R3.

**What is wrong:** The plan puts both `engine.search(...)` and URL validation/resolution inside the existing `asyncio.wait_for` per-engine deadline, while also claiming "Per-row errors are isolated: one row's failure drops only that row and never turns the whole engine into error/timeout" (`notes.md#d3:115-116`). If the engine search consumes most of the 10 s deadline (common for the observed slow/failing engines), the outer `wait_for` can expire during resolution and cancel the whole attempt, producing an engine `timeout` outcome even though the engine returned results. Conversely, if per-row resolution hits its remaining-time timeout and all rows are relative (the observed `/go/v1/...` case), every row is dropped and the outcome becomes `error`/`invalid_result` with `retryable: false` per `notes.md#d3:134-137`, misclassifying resolution timeout as malformed input.

**Evidence:** `notes.md#d3:114-116`: "`_run_engine` wraps both `engine.search(...)` and row validation/resolution inside the existing `asyncio.wait_for` per-engine deadline. Per-row errors are isolated: one row's failure drops only that row and never turns the whole engine into error/timeout." Current `features/web_search/service.py:272-279` catches the outer `TimeoutError` and returns `EngineOutcome(..., "timeout", 0)`. `notes.md#d3:134-137`: "`error` with `error_code: "invalid_result"` and `result_count: 0` when the engine returned ≥1 rows but all were rejected."

**Fix direction:** Reserve or separate a resolution budget, preserve accepted rows when the resolution deadline expires, and map deadline expiry distinctly from malformed rows (e.g. partial success or `timeout`), rather than reporting valid relative rows as `invalid_result`.

### 3. Major — Redirect resolver HTTP cost and concurrency bound are unspecified at production volume

**Where:** `notes.md#d3` lines 114–127; `plan.md` §Risks line 237; `phases/01-search-reliability-diagnostics.md` task 1.3/2.3.

**What is wrong:** The resolver design fixes `follow_redirects=False`, per-hop timeout, hop cap and a semaphore, but never states the HTTP method or response-body handling. The injected client is the shared `httpx.AsyncClient` (`features/web_search/service.py:87-91`), and a normal `client.get(...)` without streaming reads the full response body. For each resolved redirect hop the resolver may download the target page body just to read `Location`/validate the final URL, and the concurrency semaphore is created per attempt/search, so overlapping tool calls each get up to `max_concurrent_requests` (default 5) concurrent resolver requests against the same providers. The risk mitigation only says "monitoring via stage logs" (`plan.md:237`); it does not bound total resolver requests per search or stop body downloads.

**Evidence:** `notes.md#d3:116-119`: "Resolver uses `follow_redirects=False` per request ..., a per-hop timeout ..., max 5 hops, and a concurrency semaphore (e.g. `max_concurrent_requests`) and `asyncio.gather` over rows". `features/web_search/service.py:87-91` sets `httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True, ...)`; `features/web_search/service.py:295` creates the extraction semaphore per call.

**Fix direction:** Specify `HEAD` or streamed requests with immediate body discard/close for redirect probing, resolve only allowlisted provider redirect URLs (not every absolute result), and state whether the concurrency cap is per search or shared across overlapping calls. Add a fixture/assertion on the request count and method for a multi-row relative-result search.

### 4. Major — Clipping `Retry-After`/backoff to the remaining deadline can stall the full deadline and lose the retryable diagnostic

**Where:** `plan.md` §D2 line 195; `notes.md#d2` lines 68–77.

**What is wrong:** The plan says `Retry-After` is "clipped to remaining per-engine deadline" and "If retryable failures exhaust deadline, stop and record the last safe diagnostic." If a provider returns `Retry-After: 3600` (or any delay larger than the remaining engine budget), clipping the sleep to the remaining budget makes the engine sleep until the deadline and then attempt with zero time left, or expire and turn the outcome into `timeout`. That turns a rate-limited response into a full-deadline stall and can replace the `rate_limited`/`upstream_status: 429`/`retryable: true` diagnostic required by R1 with a timeout outcome. The plan does not say to skip the retry when the requested delay cannot fit before the deadline.

**Evidence:** `notes.md#d2:69-70`: "`Retry-After` honored when provided but clipped to remaining per-engine deadline." `notes.md#d2:76-77`: "If retryable failures exhaust deadline, stop and record the last safe diagnostic." Contrast R1's required outcome for a 429 (`plan.md:104`: "status `error`, `error_code: "rate_limited"`, `upstream_status: 429`, `retryable: true`").

**Fix direction:** Specify that a retry is skipped when backoff/`Retry-After` is greater than (or leaves insufficient time for) the remaining deadline, returning the last retryable failure diagnostic immediately. Test both a large `Retry-After` with a short deadline and the final retry's diagnostics.

### 5. Major — Merged-row validation is a heuristic that drops results and does not cover the parser cause

**Where:** `notes.md#d3` lines 100–104, 128–133; `plan.md` §D3 line 199 and §Risks line 239; `phases/01-search-reliability-diagnostics.md` task 1.3.

**What is wrong:** The observed merged row comes from the `ddgs` Yahoo parser joining nested result blocks (`.venv/lib/python3.13/site-packages/ddgs/engines/yahoo.py:28` broad `items_xpath`, and `notes.md#d3:100-104`). The plan's response is to drop any row whose title is >300 chars or has 3+ common separators, or description >4000 chars. That is symptom filtering: it loses the whole row (including any legitimate result inside a merged row), can reject legitimate titles with several separators (e.g. `A - B - C | D`), and misses merged rows whose combined title is shorter or lacks those exact separators. The risk mitigation only promises "a fixture for valid titles with separators and merged row" (`plan.md:239`), not boundary fixtures for 0–2 versus 3+ separators or merged rows without separators, and the upstream issue does not protect current users.

**Evidence:** `notes.md#d3:128-131`: "reject a row if its raw URL contains whitespace-separated multiple URLs, title length > 300 chars or 3+ occurrences of common title separators (`" - "`, `" | "`, `" — "`, `" – "`, `" :: "`), or description > 4000 chars". `notes.md#d3:100-104`: parser joins XPath matches and Yahoo post-processing extracts one URL from the combined href. `plan.md:239`: "conservative constants, fixture for valid titles with separators and merged row, upstream issue, safe rejected-count logs."

**Fix direction:** Derive validation from structural merge evidence (multiple URLs/repeated site suffixes/concatenated title segments, not only length/separator counts), add boundary tests for valid multi-separator titles and merged rows that evade the current predicate, and record that rejected merged rows reduce results until the upstream parser is fixed.

### 6. Major — Rollout deploy order contradicts the strict 4.0.0 consumer contract

**Where:** `plan.md` §Rollout & rollback line 246.

**What is wrong:** The rollout says consumers must "upgrade/migrate consumer schemas and models before or together with the 4.0.0 server deploy". A consumer upgraded to the 4.0.0 schema cannot validate against a 3.0.0 server that does not emit the new required fields (`fallback`, `request_id`, `error_code`, `retryable`, `upstream_status`). "Before" the server deploy therefore breaks strict-schema consumers unless they use a transitional tolerant schema. The plan only describes pinning 3.0.0 image digests for the legacy consumers, not the order for the upgraded ones.

**Evidence:** `plan.md:246`: "upgrade/migrate consumer schemas and models before or together with the 4.0.0 server deploy, or keep the pinned 3.0.0 image digest until ready." `docs/adrs/0004-structured-search-failure-and-extraction-errors.md:26-28` shows the 3.0.0 outcome shape `{engine, role, status, result_count}`; `features/web_search/schemas.py:27,107` uses `ConfigDict(extra="forbid")` and required fields. `plan.md:50` lists the new required fields and enum values.

**Fix direction:** State the compatible order explicitly: deploy the 4.0.0 server first (or simultaneously with a dual-shape/tolerant consumer schema), then switch consumers to the strict 4.0.0 schema; do not deploy strict-4.0.0 consumers ahead of the server.

### 7. Major — Content-type routing leaves unknown/binary and missing media types undefined

**Where:** `notes.md#d4` lines 167–172; `plan.md` R6 line 149; `phases/02-extraction-integrity.md` task 2.2.

**What is wrong:** The routing table covers JSON media types, `text/plain`/`text/markdown`, and HTML (`text/html`/`application/xhtml+xml`), then only says "unknown binary content is not treated as text". It does not assign a `fetch_status`/`error_code` for a 200 response with `application/pdf`, `application/octet-stream`, `image/*`, XML, or a missing/garbage `Content-Type` header (common on production pages). Implementations can therefore fall through to trafilatura, treat it as erasable text, return `empty`, or raise an unclassified error, none of which is specified by R6.

**Evidence:** `notes.md#d4:171-172`: "`text/html`/`application/xhtml+xml` use trafilatura; unknown binary content is not treated as text. Invalid JSON with JSON media type is `extraction_failed`." `plan.md:149` only specifies JSON/text/HTML and malformed JSON.

**Fix direction:** Define the outcome for every remaining 2xx media type and missing/unparseable `Content-Type` (e.g. `fetch_failed` or `extraction_failed` with a fixed message, and whether HTML sniffing is forbidden), and add fixtures for PDF/octet-stream/missing header.

### 8. Major — Suppression of third-party logs covers `primp` but not `ddgs`'s own URL/exception logs

**Where:** `plan.md` §D5 lines 205–208; `notes.md#d5` lines 205–209; `phases/01-search-reliability-diagnostics.md` task 3.1; `phases/02-extraction-integrity.md` task 2.6.

**What is wrong:** The requirements/tasks and tests scope third-party suppression to `primp` INFO URL logs, but installed `ddgs` also logs at INFO with an exception `repr`: `.venv/lib/python3.13/site-packages/ddgs/ddgs.py:208` uses `logger.info("Error in engine %s: %r", f_engine.name, ex)`, and `.venv/lib/python3.13/site-packages/ddgs/http_client.py:67-68` wraps exception reprs (which can include request URLs/query strings) in `DDGSException`. Service Kit's server calls `logging.basicConfig(level=args.log_level, ...)` (`.venv/lib/python3.13/site-packages/mcp_service_kit/server.py:582`), so these INFO records reach the provider's logs unless the `ddgs` logger is also filtered/suppressed. `notes.md#d5:205-208` mentions "(and `ddgs` URL-bearing INFO logs)" parenthetically, but tasks 3.1/2.6 and the required tests only assert `primp` suppression.

**Evidence:** `plan.md:158`: "third-party `primp` INFO URL logs are suppressed/anonymized"; `phases/01-search-reliability-diagnostics.md:63-65`: "suppress/anonymize third-party `primp` INFO URL logs"; `.venv/lib/python3.13/site-packages/ddgs/ddgs.py:208` and `ddgs/http_client.py:67-68`.

**Fix direction:** Explicitly configure/filter both `primp` and `ddgs` (and any `ddgs.*` child loggers), add a caplog regression fixture for a ddgs exception path, and document remaining third-party limitations as R7 requires.

### 9. Major — Browser extraction ignores the navigation HTTP status

**Where:** `notes.md#d4` lines 150–163; `phases/02-extraction-integrity.md` task 2.4; `features/web_search/extraction.py:118-128`.

**What is wrong:** The extraction mapping assigns HTTP 401/403/429 to `blocked` and other non-2xx to `fetch_failed`, but the browser fallback path only adds marker detection. `page.goto(...)` returns a navigation response whose status is never inspected (`extraction.py:120`), and `_extract_with_browser` accepts any non-empty rendered text that does not match markers. A browser navigation that receives a 403/500 page with non-marker content can therefore still become `fetch_status: "success"`, contradicting R5's "blocked or non-content extraction responses are stable errors, never successful content" and "no browser fallback after explicit denial/challenge".

**Evidence:** `notes.md#d4:158-163`: "HTTP 401/403/429 and detected challenge/consent HTML → `blocked` ... No browser fallback after explicit denial/error status or detected block/challenge." `phases/02-extraction-integrity.md:41-43`: browser task only says "use shared marker predicates before accepting rendered content". `features/web_search/extraction.py:120`: `await page.goto(url, wait_until="domcontentloaded")` result discarded.

**Fix direction:** Inspect the navigation response status (and any main-frame response status) in browser extraction and map 401/403/429 -> `blocked` and other non-2xx -> `fetch_failed`, then run marker predicates only on accepted 2xx rendered content; add browser fakes for 403/500.

### Nits

- Nit: `phases/01-search-reliability-diagnostics.md` task 1.3 (lines 35–39) / `notes.md#d3` line 128 places DDGS title/description merged-row predicates in `ProviderURLResolver` in `url_safety.py`, mixing row-shape validation with URL safety; put row validation beside engine conversion or in a dedicated row validator.
- Nit: `notes.md#d5` lines 191–194 / task 1.1 places the request-id `ContextVar` helper in `models.py`, which is currently pure dataclasses with no logging; use a small observability/logging helper module instead.
- Nit: `notes.md#d3` line 128 says DDGS row validation runs "before conversion", but `features/web_search/engines.py:185-189` converts inside `asyncio.to_thread` and `_run_engine` only sees `SearchResult`; clarify the hook point or validate on converted rows.
- Nit: `notes.md#d1` lines 50–59 defines `fallback_unsupported_source`, which is unreachable in the shipped engine set because non-web hits `source_not_web` first (`notes.md#d1:54`) and `BraveBrowserEngine.supported_sources` is only `web` (`features/web_search/engines.py:202`); document it as custom-config-only or omit it from the required enum.
- Nit: `notes.md#d1` lines 8–12 leaves `retryable` unstated for `success`/`empty`/`unsupported` outcomes even though `EngineOutcomeItem` requires a bool (`features/web_search/schemas.py:26-32`); specify `false` for non-error outcomes.
- Nit: `plan.md` §Rollout line 246 says to monitor added retry/redirect load via stage logs but gives no per-search worst-case request bound or operational rollback trigger if provider load is high; state the bound (results × hops × attempts) and how to disable it.
- Nit: `notes.md#d3` lines 122–124 maps relative `/go/v1/...` to `https://search.brave.com` and calls `/l/?uddg=` an absolute wrapper, but DDG HTML emits relative `/l/?uddg=` links (`features/web_search/engines.py:308`); give `/l/` an explicit DuckDuckGo origin allowlist entry or state that relative `/l/` is rejected.
- Nit: `notes.md#d4` lines 164–166 adds `extraction_blocked` for single-page blocked extraction, while other single-page extraction failures still fall through `features/web_search/tool.py:227-229` to `internal_error`; document or map them consistently.
- Nit: `plan.md` §Risks line 238 offers per-hop `URLGuard` as SSRF mitigation, but `features/web_search/url_safety.py:10` documents that DNS rebinding between check and connection is not prevented; repeat that caveat in the plan's security assumptions.

## Summary against the five questions

- **Root cause:** The plan addresses the diagnostic, extraction, redirect/URL and content-type causes at the provider boundaries, but the DDGS exception classification (finding 1), the heuristic-only merged-row handling (finding 5), and the missing browser status classification (finding 9) leave parts of the reported causes mitigated at the symptom level only.
- **Simplicity:** No smaller change replaces the core structured-diagnostics/redirect/content-type work; the main unnecessary complexity is the unreachable `fallback_unsupported_source` contract value and placing row-shape validation in the URL-safety module (nits).
- **Placement:** The resolver beside `URLGuard`, retry policy in `service.py`, extraction routing in `extraction.py`, and boundary validation in `schemas.py` fit existing layout; DDGS row predicates in `url_safety.py` and the request-id context helper in `models.py` do not (nits).
- **Failure modes:** The resolver deadline (finding 2), resolver request cost/concurrency (finding 3), `Retry-After` clipping (finding 4), DDGS exception retry behavior (finding 1), and undefined binary/missing content types (finding 7) are the main production-volume and timeout hazards; idempotent GET/redirect/fetch steps can safely run twice, but retrying a DDGS timeout violates the plan's own no-retry rule until finding 1 is fixed. Two of the Risks mitigations (merged-row predicate and third-party log suppression) are incomplete (findings 5 and 8).
- **Rollout:** Data migration is explicitly none, reload/overlap behavior is mostly bounded, and rollback names the 3.0.0 digest and consumer cache discard; however the consumer upgrade order is wrong (finding 6) and the added retry/redirect load lacks an explicit bound or trigger beyond monitoring (nit).
