# Implementation review · phase 01 · failure lens

- **Repository:** `/home/geo/develop/projects/mcp-mixsearch`
- **Diff reviewed:** `git diff e132a396933c35842b2613ecfd5e6eee0834014a..28a57fdfa19eb4e2ac9c152cb2275aed51d63ad6`
- **Contract read:** `docs/plans/2026-12-17-structured-search-failure-semantics/plan.md`,
  `docs/plans/2026-12-17-structured-search-failure-semantics/phases/01-failure-semantics.md`,
  `docs/plans/2026-12-17-structured-search-failure-semantics/notes.md`, `AGENTS.md`, `CLAUDE.md`.
- **Scope:** R1–R9, Decisions D1–D4 and D6, Tasks 1.1–5.2.
- **Focus:** what happens when a unit stops partway and runs again: persisted state, retry/resume/fresh
  run, partly applied writes, stale state under the same key/id, cancellation while paused or waiting,
  and overlapping runs.
- **Repository files modified:** none.

## Verdict

No Blocker. One Major: R3's timeout-plus-success partial classification is implemented correctly but
is not pinned by any test, so a regression that drops `timeout` from the failure set would pass the
entire suite and silently report degraded, timed-out results as complete `success` (a consumer could
cache that as complete). The failure-state analysis for production code is otherwise sound: there is
no durable state, no write/checkpoint/queue, and all task cancellation/overlap paths behave as the plan
and acceptance notes describe. The remaining findings are Nits, including one failure-path diagnostic
masking issue in the protocol fixture and a pre-existing zero-semaphore config deadlock.

There is no durable application state anywhere in the diff: no database, queue, batch cursor, file
write, workflow or checkpoint. A retry, resume or fresh run therefore re-executes the whole tool call
from the start. The only cross-run state is in memory (`URLGuard._cache`, the shared
`WebSearchService`/`httpx.AsyncClient`/`BrowserManager`) and test-fixture sockets/threads/subprocesses.

## Long-running units in the diff: ordered awaits and side effects

### 1. `full_web_search` tool handler (`features/web_search/tool.py:82-147`)

1. Pure `SearchFilters.from_tool_args(...)` (`tool.py:96-98`; clamps limit/source at
   `features/web_search/filters.py:58-66`).
2. Log side effect: `logger.info` with query length/source/limit only (`tool.py:99-104`).
3. `try:` await `web_search_service.search_and_extract(...)` (`tool.py:106-112`):
   a. Service logs lengths/source/limit (`features/web_search/service.py:122-127`).
   b. Await `_multi_engine_search` (`service.py:129`, body `186-246`):
      - `await asyncio.gather(*[_run_engine(engine, "primary", ...) ...])` (`service.py:194-201`).
        Each `_run_engine` (`service.py:248-276`):
        - capability check/log, no engine call when unsupported (`service.py:257-259`);
        - awaits `asyncio.wait_for(engine.search(query, filters), timeout)` (`service.py:263`) —
          side effects: HTTP GET in `BraveApiEngine`/`DuckDuckGoHtmlEngine`, Playwright page load in
          `BraveBrowserEngine`, worker thread in `DdgsEngine`;
        - catches `TimeoutError`/`Exception`, logs engine name + class chain, returns
          `(EngineOutcome, [])` (`service.py:264-269`);
        - logs count/timing and returns `(EngineOutcome, results)` (`service.py:271-276`).
      - `fuse_results(lists)` pure memory (`service.py:204`, `features/web_search/fusion.py:120-160`).
      - Optional fallback branch (`service.py:207-225`): `await _run_engine(fallback, "fallback", ...)`
        with the same side effects/error handling for fallback results below `limit` on `web`.
      - Classification and `SearchExecutionError` (`service.py:227-242`): no applicable →
        `no_applicable_engine`; no success/empty applicable → `all_engines_failed`; else
        `partial`/`success`/`empty` computed from the sliced `results`.
      - Warning log when no results (`service.py:244-245`); returns `(results, status, outcomes)`.
   c. If `include_content`: await `_extract_content_concurrent(results, max_content_length)`
      (`service.py:131-132`, body `278-316`):
      - per-call `asyncio.Semaphore(self.max_concurrent_requests)` (`service.py:282`), `max_length`
        resolution (`283`);
      - `await asyncio.gather(*[extract_with_semaphore(r) ...])` (`service.py:316`); each task:
        - acquires semaphore (`286`), awaits `self.extractor.extract(result.url, max_length)` (`288`);
        - `ContentExtractor.extract` (`features/web_search/extraction.py:81-99`) awaits
          `self._guard.check(url)` (`88`; resolver await + cache write at
          `features/web_search/url_safety.py:100-110`), awaits HTTP GET (`extraction.py:102`) and
          `asyncio.to_thread(html_to_text, ...)` (`104`), or falls back to browser `page()` context
          (`extraction.py:99,106-116`; `BrowserManager.page` locks/launches browser at
          `features/web_search/browser.py:42-50`, creates context/route/page at `52-64`, closes
          context in `finally` at `62-63`);
        - on success mutates in-memory `SearchResult` (`service.py:289-303`); on `Exception` sets
          `full_content=""`, `content_preview=""`, `word_count=0`, `fetch_status="error"`,
          `error=str(exc).strip() or type(exc).__name__`, logs class chain (`service.py:304-314`).
   d. Builds and returns a fresh dict (`service.py:134-140`).
4. On `SearchExecutionError`: warning log + safe `search_failed` envelope with validated
   `details.reason`/`details.engine_outcomes` (`tool.py:113-115`, helpers `48-70`). On any other
   `Exception`: error log class chain + fixed safe `internal_error` (`tool.py:116-118`).
5. Response-formatting `try` (`tool.py:120-144`): pure Markdown building + completion
   `logger.info` (`139`), `build_search_response(result)` pydantic validation
   (`schemas.py:156-181`), returns `ToolResult` (`141-144`).
6. Any `Exception` in formatting/model building → error log class chain + fixed safe `internal_error`
   (`tool.py:145-147`).

No save/write/commit anywhere; a process death leaves only in-flight HTTP/browser/thread side effects.

### 2. `get_web_search_summaries` tool handler (`features/web_search/tool.py:149-200`)

Same shape as unit 1 without extraction: log (`tool.py:164-169`) → await
`web_search_service.search_summaries` (`171-178`; service `142-169` logs and calls
`_multi_engine_search` only, returns fresh summary dicts) → `SearchExecutionError`/`Exception` mapping
(`tool.py:173-178`) → Markdown + completion log (`190-192`) + `build_summary_response`
(`schemas.py:184-204`) + `ToolResult` (`193-197`) → catch-all safe `internal_error` (`198-200`).
No durable state.

### 3. `get_single_web_page_content` tool handler (`features/web_search/tool.py:202-234`)

1. Log URL length (`tool.py:208`).
2. Await `web_search_service.extract_single_page` (`210-219`; service logs length and awaits
   `self.extractor.extract(url, ...)` at `service.py:171-179`) with the extraction path above
   (guard check/resolver/cache, HTTP GET + thread, browser page + context close).
3. Catches `UnsafeURLError` → warning log + `url_not_allowed` envelope with guard's safe reason
   (`tool.py:214-216`); other `Exception` → error log + fixed safe `internal_error` (`217-219`).
4. `build_page_content` + Markdown/ToolResult (`221-231`); any failure there → fixed safe
   `internal_error` (`232-234`). No durable state.

### 4. Protocol fixture (`tests/test_protocol_compliance.py`, `tests/_protocol_support.py`)

1. `_start_http_server` (`test_protocol_compliance.py:44-66`): creates socket, `SO_REUSEADDR`, bind,
   `listen(128)`; constructs `uvicorn.Config`/`Server`; starts daemon thread whose target calls
   `server.run(sockets=[sock])` and appends `BaseException`/`SystemExit` to `errors`; any exception
   before return closes the socket (`64-66`). Side effects: bound listening socket + daemon thread.
2. `_wait_started` (`69-80`): polls `server.started`, `handle.errors` (both before and after the
   liveness check), thread liveness, and a 15 s deadline with `await asyncio.sleep(0.02)`; raises
   descriptive `RuntimeError` on startup error/timeout.
3. Uvicorn thread (`uvicorn/server.py` 0.54.0): `run`→`serve`→`_serve` (`85-113`); `startup` awaits
   lifespan and raises `SystemExit` on lifespan/bind failure (`115-205`); sets `self.started = True`
   at `205`; normal exit calls `shutdown(sockets=sockets)` (`281-311`) which closes servers and passed
   sockets and awaits graceful/lifespan shutdown. Startup failure leaves `started` false so uvicorn
   skips `shutdown`; the fixture owns the socket then.
4. `_stop_http_handles` (`84-103`): sets `should_exit=True` on all handles, joins live threads through
   one shared 10 s deadline via `await asyncio.to_thread(handle.thread.join, remaining)`, closes every
   socket in `finally`, raises if any thread is still alive.
5. `_clients` (`106-132`): HTTP branch creates both eager/dynamic handles before waiting for either
   (`118-121`), waits for both (`122-123`), yields a client factory, always stops handles in `finally`
   (`131-132`). Stdio branch yields `Client(SCRIPTS[mode])` (`110-114`); FastMCP client context
   managers own the stdio subprocess lifecycle (StdioTransport `disconnect` sets stop_event and waits
   for its connect task).
6. `build_app` (`tests/_protocol_support.py:140-146`) builds `MixSearchService(config)` and replaces
   `web_search_service` with `_build_service()` (`115-137`), which creates a controlled `URLGuard`, a
   `httpx.AsyncClient` with `MockTransport`, `FakeBrowser`, controlled engines and a controlled
   extractor wrapper assigned to `service.extractor` after construction.

## Failure-state matrix

- **Failure before any state is first saved:** there is no first save. If the service fails before
  returning, the tool returns the safe provider envelope for `Exception`/`SearchExecutionError`; a
  fresh run re-executes all engine calls/extractions from scratch. No partial response is stored.
- **Death after the last save before completion:** no save point exists. Process death mid-await
  leaves only in-flight HTTP GETs, browser pages and DDGS worker threads (reclaimed on process exit)
  and in-memory results that vanish. A retry repeats the search/extraction. In the fixture, daemon
  server threads and pre-bound sockets die with the process; normal exits close sockets/join threads
  via `finally`.
- **Partial write:** no durable write. The only partial updates are per-result `SearchResult`
  mutations in `_extract_content_concurrent` (`service.py:289-314`), local to the request's result
  objects; on failure/inconsistency the boundary model (`schemas.py:48-83`) rejects the row and the
  tool returns safe `internal_error` rather than a partially populated wire object. `URLGuard` cache
  writes are single-event-loop assignments (`url_safety.py:108-110`); a crash loses the cache.
- **State a previous run left under the same key/id:** no request key/id and no stored results. A
  long-lived `WebSearchService` shares `URLGuard._cache` (60 s TTL, keyed by host,
  `url_safety.py:30,95-110`), the HTTP client and browser; engines build fresh `SearchResult` objects
  per call and fusion builds new merged objects (`fusion.py:99-122`). The only stale cross-run read is
  the URL guard's cached host decision (see Nit below). Protocol tests use fresh pre-bound ephemeral
  ports per `_clients`; stdio tests use a fresh subprocess per client.
- **Cancellation while paused or waiting:** tool handlers catch `Exception`, not `BaseException`, so
  `asyncio.CancelledError` propagates. Request cancellation of the awaiting `gather` cancels unfinished
  children (`asyncio/tasks.py` gather cancellation path). In the fixture, `asyncio.to_thread(join,
  remaining)` is bounded by the shared deadline and `finally` closes sockets; daemon threads cannot
  keep pytest alive. Known/accepted caveats: a child raising `BaseException` propagates without
  cancelling siblings (IR1-N21 accepted); `asyncio.wait_for` timeout cannot stop the DDGS worker
  thread (D1/notes documented); a cancelled extraction leaves partially mutated per-call objects that
  are discarded.
- **Two runs overlapping:** each tool call has its own `results`, `outcomes` and extraction semaphore;
  `httpx.AsyncClient` is shared safely; `BrowserManager` gives each extraction a fresh context
  (`browser.py:52-64`); `URLGuard` cache writes race only benignly (both resolve then write the same
  decision); engines are stateless per call. Protocol tests use unique sockets/daemon threads per test.
  No shared durable state to corrupt.

## Reused-helper behavior relied on (file:line)

- `asyncio.gather` (CPython 3.13 `asyncio/tasks.py:784-915`): outer cancellation cancels unfinished
  children; a child exception propagates without cancelling siblings. Used at `service.py:194-201` and
  `service.py:316`. The sibling-cancellation limitation for `BaseException` is accepted IR1-N21.
- `asyncio.wait_for`: cancels only the awaited coroutine on timeout; DDGS `asyncio.to_thread`
  (`engines.py:118-126`) worker threads continue, recorded in plan D1/notes.md:40-43.
- `uvicorn.Server` 0.54.0: `run`/`serve`/`_serve` (`uvicorn/server.py:85-113`), `startup` lifespan
  failure raises `SystemExit` (`115-205`), `started = True` only after startup (`205`), `shutdown`
  closes passed sockets (`281-311`).
- Service Kit v0.4.1: `create_mcp_app` installs `ErrorNormalizationMiddleware` first/outermost and
  `OutputValidationMiddleware` last/innermost (`mcp_service_kit/server.py:245-293`). Error normalizer
  only normalizes exceptions raised by `call_next`; returned `ToolResult`s pass through
  (`mcp_service_kit/errors.py:524-585`). Output validation skips `is_error` results
  (`mcp_service_kit/validation.py:123-143`).
- `ContentExtractor.extract` re-raises `UnsafeURLError` (`extraction.py:94-95`), falls back to browser
  extraction (`99`), so a guard failure reaches the per-result handler (`service.py:304-314`) or the
  single-page tool's `url_not_allowed` handler (`tool.py:214-216`).
- `URLGuard`: scheme/no-host checks (`url_safety.py:68-87`), resolver await and cache read/write
  (`89-110`), browser route abort/log (`117-129`).
- `BrowserManager`: launch lock (`browser.py:42-50`), per-page context with `context.close()` in
  `finally` (`52-64`).
- FastMCP stdio `Client` transport: `disconnect` sets stop_event and waits for the connection task, so
  each test's subprocess is torn down by the client context manager.

## Findings

### F1 · Major · R3 timeout-plus-success partial classification is unpinned (a regression would pass)

- **Location:** `features/web_search/service.py:235-242` (classification), tests
  `tests/test_service.py:90-117` (`test_failing_and_slow_engines_are_logged_and_skipped`) and
  `tests/test_service.py:270-279` (`test_slow_fallback_times_out`); protocol scenarios use
  `RuntimeError` errors, not timeouts (`tests/test_protocol_compliance.py:176-232`).
- **Requirement/decision:** R3 ("`partial` is used when any applicable engine failed or timed out";
  Given at least one applicable engine succeeds and another fails **or times out**, then
  `status == "partial"`, outcomes show both, and fused results are returned). R3 fallback timeouts are
  likewise a failure classification.
- **Failure scenario:** With `FakeEngine("slow", [...], delay=...)` hitting the engine timeout plus a
  succeeding `FakeEngine("good", ...)`, the current code returns `status == "partial"`. If the `failed`
  filter regresses to `o.status == "error"` (dropping `"timeout"`), the service returns
  `status == "success"` with a timed-out engine in `engine_outcomes`; every existing test still passes
  because the two timeout tests only assert results/logs, not `status`. A consumer branches on
  `status == "success"` and treats timed-out, degraded results as complete.
- **Evidence:** `service.py:235` includes `"timeout"` in `failed`; `test_failing_and_slow_engines...`
  (`tests/test_service.py:109-116`) asserts only results/log lines and never `summaries["status"]`;
  `test_slow_fallback_times_out` (`tests/test_service.py:278-279`) asserts only titles and the timeout
  log. Protocol `partial`/`partial_zero` selectors raise `RuntimeError`, never time out.
- **Test that would expose it:** a service test with one delayed engine that times out plus one
  succeeding engine asserting `status == "partial"` and outcomes `timeout`/`success`; and asserting
  `status == "partial"` in `test_slow_fallback_times_out`.

### Nits

- **N1** `tests/test_protocol_compliance.py:122-132` + `_wait_started` (`69-80`): if `_wait_started` raises for a hung/stuck server, `_clients`' `finally: await _stop_http_handles(handles)` can itself raise `RuntimeError("HTTP servers did not stop cleanly")`, replacing the original startup error (R8 "startup failures propagate to the test"); why Nit: the original remains chained as `__context__`, both are fatal failures, sockets are closed, and this only occurs when shutdown also times out.
- **N2** `tests/test_protocol_compliance.py:87-99`: the `should_exit = True` loop sits outside the `try/finally` that closes sockets, so an exception assigning `should_exit` (e.g., a malformed/duck-typed handle) would skip socket cleanup; why Nit: real `uvicorn.Server` always accepts the attribute and every normal/startup-failure path closes sockets.
- **N3** `features/web_search/tool.py:113-118,173-178`: `_search_failure_details` validates `exc.outcomes` inside the `except SearchExecutionError` handler, outside the sibling generic `except Exception`, so an invalid `EngineOutcome` (Literal not runtime-enforced) would escape to the kit normalizer instead of the provider's fixed `internal_error` message; why Nit: `WebSearchService` only constructs valid outcomes today, and the kit still produces a safe `internal_error`.
- **N4** `features/web_search/service.py:282` + `config.py:39`: `MAX_CONCURRENT_REQUESTS<=0` yields `asyncio.Semaphore(0)`, so every extraction task blocks forever at `async with semaphore` with no timeout (only cancellation unwinds; retries overlap waiting tasks); why Nit: pre-existing config validation gap outside the changed lines and default is 5.
- **N5** `features/web_search/url_safety.py:95-110`: `URLGuard._cache` persists across tool runs in the same process for 60 s, so a next fresh run can reuse a previous run's cached "public" decision after DNS changes (public→private is fail-open within TTL); why Nit: pre-existing behavior outside the diff, URL-safety policy explicitly unchanged by R6/non-goals, and DNS rebinding is documented as unprevented.
- **N6** `features/web_search/service.py:271-276` + tests: R1's "raw engine result count for `success`" is only exercised at count 0 or 1 from the service (the `result_count: 2` fixtures in `tests/test_structured_output.py` are canned service dicts), so a regression capping the count at the returned `limit` would pass; why Nit: not a failure/retry path and the code computes `len(results)` directly before slicing.
