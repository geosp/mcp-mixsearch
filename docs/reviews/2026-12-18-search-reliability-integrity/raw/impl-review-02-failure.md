# Implementation review — Phase 02 (failure lens)

Repository: `/home/geo/develop/projects/mcp-mixsearch`
Diff reviewed: `3f878446b39c138eb2aeddc153738d2b3cd60f21..efca0317b8b8f4ab9ea1c1040ba32758a492bc27`
Contract: `docs/plans/2026-12-18-search-reliability-integrity/plan.md` and `phases/02-extraction-integrity.md` (delivers R5, R6, R7)
Context: `notes.md`; guidance: `AGENTS.md`
Lens: failure — interrupted/partial execution, retries/resumption, cancellation and overlapping runs.

## Summary

No durable state is written by phase 02. State that survives an await or a run is in memory:
`URLGuard._cache` (`url_safety.py:66,95-110`), `BrowserManager._browser`/`_playwright`/`_lock`
(`browser.py:34-36`), the shared `httpx.AsyncClient` connection pool/cookie jar (`service.py:197-205`),
the `request_id`/`result_index` ContextVars (`observability.py:11-12,31-56`), and process-global
logging configuration (`observability.py:101-116`). Process death discards all of it; a fresh run
starts from clean in-memory state. The failure risks are therefore: partial progress discarded by a
second-stage failure, wrong classification of interrupted browser/transport work, unrecoverable
in-memory browser state across attempts, cancellation cleanup, and stage-log gaps that hide where a
run stopped.

Findings: 0 Blocker, 4 Major, 4 Nit (details at the end; F1 is the strongest partial-progress defect).

## Unit traces (awaits, side effects, and failure states)

### U1 · `ContentExtractor.extract` — `extraction.py:104-152`

Order from entry to completion:
1. Reads `current_request_id()`, `current_result_index()`, `safe_url_identifier(url)` and
   `time.monotonic()` synchronously (`extraction.py:111-114`).
2. `await self._guard.check(url)` (`extraction.py:116`). `URLGuard.check` parses the URL and awaits
   `resolve_host` DNS (`url_safety.py:42-44,68-111`); side effect is a process-memory cache entry
   `_cache[host] = (public, now)` (`url_safety.py:108-110`) or a cache read (`:95-98`). A previous
   run's cached "public" verdict is reused for up to 60 s (`CACHE_TTL_SECONDS`, `url_safety.py:30`),
   including concurrently; DNS rebinding between check/connect remains unprevented as documented.
   Failure here raises `UnsafeURLError`; the warning is logged and re-raised (`extraction.py:125-133`).
3. `content, allow_browser = await self._extract_with_http(url)` (`extraction.py:117`). The HTTP
   body is fully materialized in memory; no external state besides the request and logs. Failure
   states are classified in U2.
4. If `allow_browser`, `browser_content = await self._extract_with_browser(url)`
   (`extraction.py:118-119`). Browser side effects are a new browser context/page and navigation in
   the shared Firefox (U3). If the browser call returns non-empty content, it is truncated and
   returned (`:120-121`); if it returns empty, the earlier HTTP `content` is returned (`:122-123`).
   **If the browser call raises, `content` is local state only and is discarded** (F1).
5. Returns `truncate(content, max_length)` or `""` (`extraction.py:122-124,70-74`); `truncate` is
   synchronous and stateless; the result is not written anywhere until the caller stores it.
6. `except UnsafeURLError` / `except ExtractionError` log a safe warning with code/duration
   (`extraction.py:125-144`); `finally` logs `content extraction completed` **unconditionally**,
   including after exceptions and cancellation (`extraction.py:145-152`, F5). Other exceptions
   (e.g. Playwright `Error`, parser errors, `CancelledError`) skip both warning branches.

Partial-write/retry/fresh-run: no persisted checkpoint exists; a retry or fresh run re-executes DNS
check (possibly from cache), HTTP fetch, and browser fallback from scratch. Cancellation while
awaiting DNS, HTTP, browser navigation or `asyncio.to_thread(html_to_text)` propagates
`CancelledError` (a `BaseException`, not caught by `except Exception` in the service); no result
fields are written by `extract` itself. `asyncio.to_thread` cannot cancel the running trafilatura
worker thread, but that worker mutates no shared state.

### U2 · `ContentExtractor._extract_with_http` — `extraction.py:154-243`

Order:
1. Reads request/index/safe URL/timer; waits `await self._http.get(url, headers=...)`
   (`extraction.py:155-160`). The shared `httpx.AsyncClient` follows redirects with a URLGuard event
   hook per hop (`url_safety.py:113-115`), so a redirect to a private host raises `UnsafeURLError`
   (caught by `extract`, not here). `httpx.TimeoutException` -> `ExtractionError("timeout")`
   (`:161-169`); `httpx.HTTPError`/`OSError` -> `ExtractionError("fetch_failed")` (`:170-178`); both
   log a warning. No partial response is retained after an exception.
2. Logs `extraction http fetch` with status/duration (`extraction.py:181-188`). Status routing is
   synchronous: 401/403/429 -> `ExtractionError("blocked", upstream_status=status)`; 202 -> 
   `fetch_failed`; 204 -> `("", False)`; other non-2xx -> `fetch_failed` (`:189-196`). None of these
   open the browser; all raises skip later parse logs (F4).
3. Empty/whitespace body -> `("", False)` (`extraction.py:198-200`); no parse log (F4).
4. Media-type routing (`extraction.py:202-243`):
   - JSON (`application/json`, `*+json`): `json.loads(response.text)` may raise
     `ValueError`/`TypeError` -> `ExtractionError("extraction_failed")` before any parse log (F4);
     success runs synchronous `json.dumps(..., indent=2)`, logs parse stage, returns `(content, False)`.
   - `text/plain`, `text/markdown`, other non-HTML `text/*`, `application/xml`, `text/xml`: returns
     `response.text.strip()` with **no parse-stage log** (F4).
   - `text/html`, `application/xhtml+xml`, or missing type: missing type is HTML-sniffed via
     `_looks_like_html` (`:82-86,225-227`); `html_looks_blocked(html)` synchronously parses HTML with
     BeautifulSoup (`block_markers.py:67-73`) and can raise `blocked` (F4 skips parse log); otherwise
     `await asyncio.to_thread(html_to_text, html, str(response.url))` (`extraction.py:231`), logs
     parse stage, re-checks `short_text_looks_blocked(content)`, and returns
     `(content, html_looks_like_shell(html))`. `html_looks_like_shell` returns true for any
     `#root`/`#app` or `<noscript>` (`block_markers.py:76-81`), even when `content` is non-empty
     (F1).
   - Binary/unknown -> `ExtractionError("extraction_failed")` (`:243`), no log.
5. Failure before parse leaves no state except logs; death after parse returns only local values;
   cancellation during `to_thread(html_to_text)` leaves the worker running but no shared state.
   Fresh run re-fetches; a previous run's `URLGuard._cache` entry may skip DNS for 60 s.

### U3 · `ContentExtractor._extract_with_browser` and `BrowserManager` — `extraction.py:245-283`, `browser.py:38-67`

Order:
1. Reads context vars/safe URL/timer (`extraction.py:246-249`).
2. `async with self._browser.page() as page` (`extraction.py:250`; helper `browser.py:47-57`):
   - `await self._get_browser()` (`browser.py:38-45`): holds `self._lock`, starts Playwright lazily
     if `_playwright is None` (`:41-42`), launches Firefox (`:44`), stores `_browser`.
   - `await browser.new_context(...)`, `await context.route(...)`, `await context.new_page()`
     (`browser.py:51-55`); `finally: await context.close()` (`:56-57`). If cancellation or an
     exception occurs before `yield`, `new_context` itself leaves nothing; if it occurs inside the
     body, `context.close()` runs on exit (a second cancellation during the close can still leak the
     context until browser shutdown).
3. `await page.goto(url, wait_until="domcontentloaded")` (`extraction.py:252`); only
   `PlaywrightTimeoutError` is caught and mapped to `ExtractionError("timeout")` (`:253-254`).
   Other Playwright navigation errors (`net::ERR_CONNECTION_REFUSED`, `ERR_ABORTED` from route
   abort, target closed) propagate raw (F2). Response status is inspected if `goto` returned a
   response: 401/403/429 -> `blocked`, other non-2xx -> `fetch_failed` (`:255-260`). `goto` may
   return `None` for same-document navigation, in which case status checks are skipped and marker
   checks still apply.
4. `await page.wait_for_load_state("networkidle", timeout=5000)` (`:261-264`), timeout ignored.
5. `html = await page.content()` (`:265`); `html_looks_blocked(html)` may raise `blocked` (`:266-267`);
   `await asyncio.to_thread(html_to_text, html, url)` (`:268`); if empty, `await page.evaluate(...)`
   innerText fallback (`:269-272`); `short_text_looks_blocked` may raise `blocked` (`:273-274`);
   success logs browser stage and returns stripped content (`:275-282`). Failure paths never emit
   the browser-fetch stage log (F4).
6. `finally` closes the context (`browser.py:56-57`).

Previous-run same-key state: `_browser` and `_playwright` persist across tool calls. If the browser
disconnects or the Playwright driver dies/launch fails after `_playwright` is set, `_get_browser`
reuses the stale non-None `_playwright` (`browser.py:40-44`) and never resets it except in `close()`
(`:59-67`), so every later retry/fresh request fails browser fallback until process restart (F3).
Overlapping runs serialize only browser launch under `_lock`; each call gets its own context/page,
so pages do not share cookies/state (`browser.py:4-5,48-57`). Cancellation while awaiting `goto`,
`wait_for_load_state`, `content`, `evaluate` or `context.close()` propagates `CancelledError`
(not caught by `except Exception` in `_extract_content_concurrent`).

### U4 · `WebSearchService._extract_content_concurrent` — `service.py:703-760`

Order:
1. Creates a fresh `asyncio.Semaphore(self.max_concurrent_requests)` per call (`service.py:707`) and
   builds one `extract_with_semaphore(index, result)` coroutine per result in order, 1-based
   (`service.py:758-760`).
2. Each task reads `current_request_id()`/timer (`:711-712`), acquires the semaphore, enters
   `with result_index_scope(index)` (`:715`, helper `observability.py:31-37`), and awaits
   `self.extractor.extract(result.url, max_length)` (`:716`). The context scope is entered inside
   each task's own copied context, so concurrent results keep deterministic indices and reset on
   exit; cancellation/exception unwinds `finally` and resets the ContextVar.
3. After `extract` returns, synchronous field writes (`:717-732`): `result.full_content = content`;
   if `content` (F6: truthiness instead of `.strip()`), sets preview/word_count/fetch_status
   `success`; else sets empty fields/`empty`; clears `error_code`/`error`; then logs `content
   extraction result` with status/words/duration (`:733-740`). There is no await between field
   writes, so cancellation cannot half-write fields after a successful extract.
4. On `except Exception` (`:741-756`), resets all fields to error/empty/0/fixed message using
   `classify_extraction_error(exc)`, logs `content extraction failed` with code, exception class
   chain and duration. `CancelledError` is a `BaseException` and is not caught, so it propagates and
   `asyncio.gather` cancels/propagates to the tool; the service call aborts and local `SearchResult`
   objects are discarded (no persisted partial state).
5. `await asyncio.gather(...)` (`:758-760`); no `return_exceptions`, but normal extraction failures
   are caught per task. Overlapping calls have independent semaphores and independent fused
   `SearchResult` objects (`fusion.py:95-111`), so no cross-request result mutation; they share the
   HTTP client/browser/guard cache only.

### U5 · `WebSearchService.extract_single_page` and `tool._call_single_page` — `service.py:316-336`, `tool.py:321-386`

Order:
1. `extract_single_page` enters `request_scope()` (`service.py:323`; ContextVar set/reset in
   `observability.py:48-56`), logs safe URL length/duration, wraps `extractor.extract` in
   `result_index_scope(1)` (`service.py:327-330`). `finally` logs "Single page extraction completed"
   even on failure/cancellation (`:331-336`). No persisted write.
2. On success, `_call_single_page` builds `PageContent` and Markdown (`tool.py:378-386`) and returns
   a success envelope; empty extraction content is returned as a successful `PageContent` with
   `content=""`/`word_count=0` (schema permits it).
3. On `UnsafeURLError`, tool returns provider `url_not_allowed` (`tool.py:338-351`).
4. On other exceptions (`tool.py:352-376`): if `getattr(exc, "error_code", None)` is a `str`, maps
   `blocked` -> `extraction_blocked`, otherwise keeps the code, uses fixed
   `EXTRACTION_ERROR_MESSAGES` text, includes `details.request_id` and `upstream_status` (even when
   `None`), and returns an error envelope. Any exception without a string `error_code` falls through
   to `_log_failure` + `_internal_error` (`:375-376`), so raw Playwright transport errors and parser
   exceptions become `internal_error` instead of a stable extraction code (F2). `@request_scoped`
   resets the request-id ContextVar in `finally` on every path (`tool.py:50-58`).

### U6 · Shared helpers reused by phase 02

- `URLGuard.check`/`_is_public_host` (`url_safety.py:68-111`): previous-run same-key state is the
  60 s `_cache`; a failed DNS resolution raises `UnsafeURLError` without caching, so the next run
  retries DNS. Concurrent runs race benignly on the same dict entry (same value); cache clear at
  `CACHE_MAX_HOSTS` can drop other entries.
- `URLGuard.route_handler` (`url_safety.py:117-129`): browser requests to non-public hosts are
  aborted via `route.abort("blockedbyclient")`; the browser then raises a Playwright `Error` that
  `_extract_with_browser` does not classify (F2).
- `observability.result_index_scope`/`request_scope` (`observability.py:31-56`): token reset in
  `finally`; async task isolation via ContextVar copies. No stale id/index across sequential calls
  on the same task; no cross-talk between concurrent calls.
- `observability.configure_third_party_logging` (`observability.py:101-116`): process-global
  logger levels/filters; repeated service construction adds filters only when identity is absent.
  Fresh process reads fresh logging config; no persisted state.
- `block_markers.html_looks_blocked`/`html_looks_like_shell` (`block_markers.py:67-81`): synchronous
  BeautifulSoup parsing on the event loop; an unexpected parser exception propagates (in single-page
  becomes `internal_error`, in multi-result `extraction_failed`) and does not emit parse-stage logs.

## Findings

### F1 · Major — Browser fallback failure discards already-extracted HTTP content

- **Location:** `features/web_search/extraction.py:117-124, 241`; `features/web_search/block_markers.py:76-81`
- **Requirement / decision:** R6 ("Given truncated HTML or article..." / extraction routes HTML by
  media type); R5 (failure keeps search results/summaries available); D4 ("browser fallback only
  when extracted content is empty/JS-shell and no block markers are detected"); phase 02 tasks
  2.3–2.4.
- **Failure scenario:** An HTTP 200 `text/html` page yields non-empty trafilatura content, but
  `html_looks_like_shell` is true because the page contains `#root`/`#app` or a `<noscript>` element
  (very common on server-rendered apps that also ship pre-rendered text). `_extract_with_http`
  returns `(content, True)`, so `extract()` starts `_extract_with_browser`. If navigation times out,
  returns HTTP 403/500, or hits a Playwright error (or browser state is broken, F3), the exception
  propagates and the already-computed `content` is discarded. The search result is reported as
  `fetch_status="error"` with empty content even though usable HTTP-extracted content existed.
  A retry/fresh run repeats the same HTTP fetch and browser fallback from scratch; a transient
  browser failure yields the same error repeatedly, and no partial progress is preserved.
- **Evidence:** `extraction.py:118-124` holds `content` only in a local variable and lets
  `_extract_with_browser` exceptions escape; `extraction.py:241` sets `allow_browser` from
  `html_looks_like_shell(html)` alone, not requiring empty content; `block_markers.py:79-81` returns
  true for any `#root`/`#app` or `<noscript>`. Verified `html_to_text` produces 508 chars for an
  article plus `<noscript>` while `html_looks_like_shell` returns `True`. If browser returns empty
  content (`extraction.py:120-123`), the HTTP content is preserved—showing the inconsistency is
  only for exceptions.
- **Exposing test:** Serve `ARTICLE_HTML` plus `<noscript>Please enable JavaScript</noscript>` with
  `text/html`; use `FakeBrowser(FakePage(response=FakeResponse(500)))` (or a page whose `goto`
  raises `PlaywrightTimeoutError`); assert `extract()` returns the HTTP article text rather than
  raising `ExtractionError("fetch_failed"/"timeout")`. Alternatively assert that a blocked browser
  challenge still returns blocked while transient timeout/fetch failure falls back to HTTP content.

### F2 · Major — Browser transport/runtime failures are not classified as extraction errors

- **Location:** `features/web_search/extraction.py:250-254, 44-48`; `features/web_search/tool.py:352-376`
- **Requirement / decision:** R5 (single-page denied/failed extraction provider codes and fixed
  messages), D4 ("there is no browser fallback after explicit denial/error status..."; single-page
  `fetch_failed` for HTTP/network failure; unexpected stays `internal_error`), phase 02 tasks
  2.4–2.5.
- **Failure scenario:** HTTP extraction returns a 200 HTML shell, so the browser fallback runs.
  `page.goto`, `page.content`, or `page.evaluate` raises a Playwright `Error` other than
  `PlaywrightTimeoutError`—for example `net::ERR_CONNECTION_REFUSED`, `net::ERR_NAME_NOT_RESOLVED`,
  `net::ERR_ABORTED` caused by `URLGuard.route_handler` aborting a private redirect (`browser.py`
  via `url_safety.py:117-129`), or target-closed after a browser crash. The raw exception propagates
  out of `extract()`. In `full_web_search`, `classify_extraction_error` returns
  `"extraction_failed"` even though this is a network/navigation failure; in
  `get_single_web_page_content`, `tool._call_single_page` sees no string `error_code` and returns
  `internal_error` instead of the documented `fetch_failed`/`timeout` provider error. A retry/fresh
  run repeats the same misclassification and callers cannot distinguish a transient browser network
  failure from an internal server defect (or from a parse failure).
- **Evidence:** `_extract_with_browser` catches only `PlaywrightTimeoutError` around `goto`
  (`extraction.py:251-254`); no `try` wraps `wait_for_load_state`/`content`/`evaluate`;
  `classify_extraction_error` maps only `UnsafeURLError`, `ExtractionError`, `TimeoutError`/
  `httpx.TimeoutException`/`PlaywrightTimeoutError`, and `httpx.HTTPError`/`OSError`
  (`extraction.py:38-48`) — verified `classify_extraction_error(Error("net::ERR_CONNECTION_REFUSED"))`
  returns `"extraction_failed"`. `tool.py:352-376` only maps exceptions carrying a string
  `error_code`. The same gap applies to parser exceptions from `html_to_text`/BeautifulSoup on the
  HTTP path (multi-result `extraction_failed`, single-page `internal_error`).
- **Exposing test:** Use `FakePage` whose `goto` raises `playwright.async_api.Error("net::ERR_CONNECTION_REFUSED")`
  after an HTTP 200 HTML shell; assert multi-result extraction yields `error_code="fetch_failed"`
  and single-page `get_single_web_page_content` returns provider code `fetch_failed` (not
  `internal_error`). Add a timeout case for `content()`/`evaluate()` raising `PlaywrightTimeoutError`
  and a browser-crash `Error("Target closed")` case.

### F3 · Major — BrowserManager cannot recover after Playwright/browser death or failed launch

- **Location:** `features/web_search/browser.py:38-45, 59-67` (reused helper); called from
  `extraction.py:250`
- **Requirement / decision:** R5/D4 browser extraction reliability and stable failure behavior; lens:
  previous-run state same key, retry/resume/fresh run.
- **Failure scenario:** On the first extraction, `_get_browser` starts Playwright (`_playwright =
  await async_playwright().start()`) and launches Firefox. If the Firefox process or Playwright
  driver dies mid-run, or if `firefox.launch` fails after `_playwright` is assigned (e.g. crash,
  resource exhaustion, broken driver), `_browser` is disconnected/None but `_playwright` remains
  non-None. On the next retry or a completely fresh tool call in the same process, `_get_browser`
  enters the reconnect branch but skips `async_playwright().start()` because `_playwright is not
  None`; it calls `self._playwright.firefox.launch(...)` on the dead/closed Playwright connection
  and raises. `_playwright` is never reset except in `close()`/`aclose()` during server shutdown, so
  every subsequent browser fallback fails permanently until the process restarts. (If
  `async_playwright().start()` itself succeeded and `launch` raised, the started driver is also
  leaked and retried in a possibly bad state.) Because phase 02 routes JS shells through this
  browser, all shell-page extractions and fallback searches remain broken across requests.
- **Evidence:** `browser.py:40-44`: `if self._browser is None or not self._browser.is_connected():`
  then only restarts `self._playwright` when it is `None`; no `except` resets `_browser`/
  `_playwright`; `close()` at `:61-67` is the only place either is cleared. No test covers a
  browser/driver death between calls.
- **Exposing test:** With a fake Playwright whose `firefox.launch` succeeds once, then the fake
  browser reports `is_connected() == False` and `playwright.firefox.launch` raises (driver closed),
  monkeypatch `browser.async_playwright` to count `start()` calls; call `BrowserManager._get_browser`
  / an extraction with a shell page twice and assert the second call restarts Playwright
  (`start()` count increases) and recovers instead of reusing the dead driver.

### F4 · Major — Stage-duration logs are missing on most content-type routes and on failure paths

- **Location:** `features/web_search/extraction.py:193-243, 245-282`; `features/web_search/service.py:733-756`
- **Requirement / decision:** R7 ("provider-owned logs for tool/engine/fallback/extraction stages
  (with `result_index`) carry the same id and durations"); D5 ("per-result extraction stage logs:
  HTTP fetch, content-type routing/parse, browser fetch when used, truncation/word count and
  total"); phase 02 task 2.6.
- **Failure scenario:** When an extraction follows any path other than JSON-success or HTML-success,
  the parse-stage duration is not logged at all: `text/plain`/`text/markdown`/other `text/*`/XML
  success returns at `extraction.py:220-223` with no `extraction content-type parse` line; 204/empty
  returns at `:193-194,199-200`; malformed JSON raises at `:205-208`; missing-type non-HTML raises at
  `:225-227`; binary/unknown raises at `:243`. On browser fallback, `extraction browser fetch` is
  emitted only on success (`:275-282`); a 403/500/blocked-marker/timeout failure has no browser
  stage status/duration record. Only the generic `content extraction failed` warning and the total
  `content extraction completed` line are emitted. During an interrupted/failed run an operator
  cannot tell from logs which routing stage consumed time or failed (e.g. unsupported media type
  vs malformed JSON vs browser 403), and the required truncation/word-count stage record is only a
  combined result log with no truncation indicator (`service.py:733-740`). This weakens correlation
  for retries and fresh runs, which reuse the same `request_id` only within a call and have no
  stage trace to compare.
- **Evidence:** Only two `extraction content-type parse` logs exist (`extraction.py:210-217` JSON
  and `:232-238` HTML); one `extraction browser fetch` log (`:275-282`) inside the success path;
  text/XML returns before any parse log; all `ExtractionError` raises leave no parse/browser-stage
  log. `tests/test_extraction_integrity.py:151-185` only asserts JSON success logs.
- **Exposing test:** With `caplog` at INFO for `features.web_search`, assert a parse-stage log with
  `media_type=text/plain` for a 200 raw-text response, a parse-stage log with `code=extraction_failed`
  for malformed JSON and binary/PDF responses, and a browser-fetch stage log with `status=403` and
  `duration_ms=` for a browser challenge/500 failure. Also assert the per-result log records whether
  truncation occurred (or add a truncation stage log).

## Nits

- **F5 · Nit —** `ContentExtractor.extract` logs `content extraction completed` in `finally`
  (`extraction.py:145-152`) even when it raised an `ExtractionError`/`UnsafeURLError` or was
  cancelled, so failed/cancelled extractions emit both "failed" and "completed" records for the same
  `result_index`; an exposing test asserts no "completed" INFO line on a blocked extraction.
- **F6 · Nit —** `service.py:718` changed `if content.strip():` to `if content:`, so a stub/custom
  extractor returning whitespace-only text (`"   "`) writes `fetch_status="success"` with
  `word_count=0` and whitespace preview, then `SearchResultItem` validation (`schemas.py:119-131`)
  rejects the whole response and `full_web_search` returns `internal_error` instead of marking the
  item `empty`; restore the `.strip()` check and test a whitespace-returning extractor.
- **F7 · Nit —** `test_missing_content_type_uses_html_sniff_or_fails`
  (`tests/test_extraction.py:227-253`) sends `headers={"content-type": "text/html"}` for its HTML
  case, so the missing-Content-Type sniff branch (`extraction.py:225-227`) is untested, and the
  code only sniffs when `media_type` is empty—an unparseable non-empty header such as
  `Content-Type: garbage` is routed to `extraction_failed` without HTML sniffing despite D4's
  "missing/unparseable Content-Type" rule; add a no-header HTML fixture and a garbage-header fixture.
- **F8 · Nit —** `_extract_with_browser` (and HTTP `html_looks_blocked`/`html_to_text`) runs
  synchronous BeautifulSoup/trafilatura parsing inside the browser path without wrapping unexpected
  parser exceptions in `ExtractionError`, so single-page callers get `internal_error` while
  multi-result callers get `extraction_failed`, and `extract()` emits no "failed" warning (only
  "completed"); add a parser-exception test asserting the chosen stable code and failure log.
