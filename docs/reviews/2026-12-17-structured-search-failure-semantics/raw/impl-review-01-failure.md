# Implementation review · phase 01 · failure lens

- **Repository:** `/home/geo/develop/projects/mcp-mixsearch`
- **Diff reviewed:** `e132a396933c35842b2613ecfd5e6eee0834014a..a91d3e0`
- **Contract read:** `docs/plans/2026-12-17-structured-search-failure-semantics/plan.md`,
  `docs/plans/2026-12-17-structured-search-failure-semantics/phases/01-failure-semantics.md`,
  `docs/plans/2026-12-17-structured-search-failure-semantics/notes.md`, `AGENTS.md`, `CLAUDE.md`.
- **Scope:** R1–R9, Decisions D1–D4 and D6 (the plan has no D5 heading; rollout carries D5-style content), Tasks 1.1–5.2.
- **Focus:** what is persisted when a run stops partway, what retry/resume/fresh run reads, partial writes, stale state, cancellation and overlap.
- **Repository files modified:** none.

## Verdict

No Blocker found. Two Major mismatches were found in failure/error behavior and task completion
(whitespace-only extraction error text turns a successful search into `internal_error`; the protocol
harness does not exercise the required service-raised `internal_error` scenario). Several
edge-case, test-harness and documentation items are reported as Nits, including the stale
`AGENTS.md` status required by Task 5.1.

There is no durable application state anywhere in the diff: no database, queue, checkpoint, file
write, workflow or batch cursor. A retry/resume/fresh run therefore re-executes from the beginning.
The only persisted state is in memory (shared `WebSearchService` objects and `URLGuard._cache`),
external side effects (HTTP GETs, browser page loads, DDGS worker threads) and test-fixture
sockets/threads.

## Long-running units in the diff: await/side-effect order

### 1. `full_web_search` tool handler (`features/web_search/tool.py:80-138`)

1. Pure `SearchFilters.from_tool_args(...)` (`tool.py:92-94`; clamps limit/source at
   `features/web_search/filters.py:58-64`).
2. Log side effect: `logger.info(...query/filters...)` (`tool.py:95`).
3. `try:` await `web_search_service.search_and_extract(...)` (`tool.py:97-103`):
   a. Service logs query/filters (`service.py:122`).
   b. Await `_multi_engine_search` (`service.py:124`, body `176-235`):
      - `await asyncio.gather(*[_run_engine(engine,"primary",...) ...])` (`service.py:184-191`).
        Each `_run_engine`:
        - capability check/log (`service.py:246-248`, no await, no call when unsupported);
        - awaits `asyncio.wait_for(engine.search(query, filters), timeout)` (`service.py:250-252`):
          side effects are network GETs in `BraveApiEngine`/`DuckDuckGoHtmlEngine`, a Playwright
          page load in `BraveBrowserEngine` (`engines.py:165-179`), or a worker thread in
          `DdgsEngine` (`engines.py:118-126`);
        - catches `TimeoutError` or `Exception` (`service.py:253-258`), logs engine name and class
          chain, returns `(EngineOutcome, [])`;
        - logs count/timing and returns `(EngineOutcome, results)` (`service.py:260-265`).
        `gather` waits for all primary awaitables before proceeding.
      - `fuse_results(lists)` pure memory (`service.py:193-194`; `features/web_search/fusion.py:120-160`).
      - Optional fallback branch (`service.py:197-215`): `await _run_engine(fallback_engine,
        "fallback", ..., FALLBACK_TIMEOUT_SECONDS)`; same side effects and error handling; append
        outcome/result pair; fuse again.
      - Classification and `SearchExecutionError` (`service.py:217-231`):
        `no_applicable_engine` if no non-unsupported outcome; `all_engines_failed` if no
        success/empty; otherwise `partial`/`success`/`empty`.
      - Logs warning on empty merged result (`service.py:233-234`); returns sliced results.
   c. If `include_content`: await `_extract_content_concurrent(results, max_content_length)`
      (`service.py:126-127`, body `267-301`):
      - creates a per-call `asyncio.Semaphore(self.max_concurrent_requests)` (`service.py:271`);
      - `await asyncio.gather(*[extract_with_semaphore(r) ...])` (`service.py:301`); each task takes
        the semaphore and awaits `self.extractor.extract(result.url, max_length)` (`service.py:275-277`).
      - `ContentExtractor.extract` (`features/web_search/extraction.py:81-99`): awaits
        `self._guard.check(url)` (`line 88`); inside `URLGuard._is_public_host` awaits resolver
        (`features/web_search/url_safety.py:100-101`) and writes in-memory cache (`108-110`); on
        HTTP path awaits `self._http.get` (`extraction.py:102`) and `asyncio.to_thread(html_to_text)`
        (`104`); on fallback awaits browser `page()` context (`extraction.py:107-116`,
        `BrowserManager.page` locks/launches browser at `features/web_search/browser.py:42-50`,
        creates route/context and `context.close()` in `finally` at `browser.py:52-64`);
        on normal result mutates the in-memory `SearchResult` (`service.py:278-292`); on `Exception`
        sets `fetch_status="error"`, `error=str(exc) or type(exc).__name__`, logs class chain
        (`service.py:293-299`). The gather waits for all per-result tasks.
   d. Builds and returns a new dict (`service.py:129-135`).
4. On `SearchExecutionError`: warning log with class chain and safe `error_envelope` with
   `details.reason`/`details.engine_outcomes` (`tool.py:104-106`). On any other `Exception`:
   error log with class chain and fixed safe `internal_error` (`tool.py:107-109`).
5. Response-formatting `try`: pure Markdown string building plus `logger.info` (`tool.py:111-130`);
   `build_search_response(result)` validates pydantic boundary models (`tool.py:131`,
   `features/web_search/schemas.py:155-180`); returns `ToolResult` (`tool.py:132-135`).
6. Any exception in formatting/model building: error log with class chain and fixed safe
   `internal_error` (`tool.py:136-138`).

No save/write/commit anywhere; a process death leaves only the in-flight network/browser/thread
side effects.

### 2. `get_web_search_summaries` tool handler (`features/web_search/tool.py:142-186`)

Same as steps 1, 2, 3a–3b, 4 (with `search_summaries` at `service.py:137-159`, which calls
`_multi_engine_search` and builds summary dicts without `_extract_content_concurrent`), then
Markdown formatting + `build_summary_response` (`tool.py:166-186`, `schemas.py:183-203`). No
durable state.

### 3. `get_single_web_page_content` tool handler (`features/web_search/tool.py:190-220`)

1. Log side effect with URL (`tool.py:194`).
2. Await `web_search_service.extract_single_page` (`tool.py:196-199`) -> service logs
   (`service.py:168`) and awaits `self.extractor.extract(url, ...)` (`service.py:169`) with the
   extraction path above (guard resolver/cache, HTTP GET + thread, browser page + context close).
3. Catches `UnsafeURLError` -> warning log with class chain, `url_not_allowed` envelope with safe
   message (`tool.py:200-202`); catches `Exception` -> error log with class chain, fixed safe
   `internal_error` (`tool.py:203-205`).
4. `build_page_content` and Markdown/ToolResult (`tool.py:207-217`); any failure in that block ->
   fixed safe `internal_error` (`tool.py:218-220`). No persistent state.

### 4. Protocol fixture (`tests/test_protocol_compliance.py`, `tests/_protocol_support.py`)

1. `_start_http_server` (`test_protocol_compliance.py:45-62`): creates socket, `setsockopt`, `bind`,
   `listen(128)` (side effects: bound listening socket), constructs `uvicorn.Config`/`Server`,
   starts a daemon thread whose target calls `server.run(sockets=[sock])` (`line 56`) and captures
   `BaseException`/`SystemExit` into a shared list (`54-58`), returns handle.
2. `_wait_started` (`65-75`): polls `server.started`, `handle.errors`, thread liveness, and a 15 s
   deadline with `await asyncio.sleep(0.02)`; raises descriptive `RuntimeError` on startup failure
   or timeout.
3. Uvicorn thread (`uvicorn/server.py` installed v0.54.0): `run` -> `serve` -> `_serve`
   (`85-113`), `startup` awaits lifespan (`115-118`; lifespan startup failure raises `SystemExit`
   at `118` or bind failure at `192`), marks `self.started = True` at `205`; on normal exit
   `_serve` calls `shutdown(sockets=sockets)` (`108-109`) which closes servers and passed sockets
   (`281-288`) then awaits graceful shutdown/lifespan shutdown (`291-300+`). On startup failure,
   `self.started` remains false so uvicorn does not run `shutdown`, leaving the listening socket to
   the fixture cleanup.
4. `_stop_http_handles` (`test_protocol_compliance.py:78-91`): sets `should_exit=True` on every
   handle, awaits `asyncio.to_thread(handle.thread.join, 10)` per live thread, closes each socket
   (`87`, `89`), and raises if any thread is still alive (`90-91`).
5. `_http_server` (`94-101`): `_start_http_server`, `_wait_started`, yields, always
   `_stop_http_handles([handle])` in `finally`.
6. `_clients` (`104-130`): HTTP branch creates both eager/dynamic handles before waiting for any
   (`118-121`), waits for each (`122-123`), yields client factory, always stops handles in
   `finally` (`129-130`). Stdio branch yields `Client(SCRIPTS[mode])` (`107-112`); client context
   managers own subprocess lifecycle.
7. `build_app` (`tests/_protocol_support.py:137-143`) builds `MixSearchService(config)` and replaces
   its `web_search_service` with `_build_service()` (`112-134`), which creates a controlled
   `URLGuard`, `httpx.AsyncClient` mock, `FakeBrowser`, controlled engines, and assigns a controlled
   extractor wrapper to `service.extractor` after construction (`133`).

## Reused-helper behavior relied on (file:line)

- `asyncio.gather` (`python3.13/asyncio/tasks.py:784-813`): if the outer future is cancelled, all
  unfinished children are cancelled (`800-801`); if a child raises/cancels, the first exception is
  propagated (`794-798`, `830-842`) and **other children are deliberately not cancelled**
  (`801-805`, `807-812`). Used at `service.py:184-191` and `service.py:301`.
- `asyncio.wait_for` timeout cancels only the awaitable; `DdgsEngine` runs DDGS in
  `asyncio.to_thread` (`engines.py:118-126`), and the plan/notes explicitly record that a timed-out
  worker thread cannot be cancelled and overlapping/retried searches can accumulate blocked worker
  work (notes.md:40-43, plan D1 line 142).
- `ContentExtractor.extract` re-raises `UnsafeURLError` (`extraction.py:94-95`) and falls back to
  browser extraction (`99`), so a guard failure propagates to the service result handler
  (`service.py:293-299`) or the single-page tool (`tool.py:200-202`).
- `URLGuard`: scheme/no-host checks (`url_safety.py:68-87`), resolver await and cache write
  (`89-111`), and browser route abort/log (`117-129`).
- `BrowserManager`: single-launch lock (`browser.py:42-50`) and per-page context with
  `context.close()` in `finally` (`52-64`); each result's extraction gets a separate context, but
  the browser/playwright process is shared.
- Service Kit v0.4.1 middleware order: `ErrorNormalizationMiddleware` first/outermost
  (`mcp_service_kit/server.py:245-253`), `OutputValidationMiddleware` added last/innermost
  (`283-287`). The error normalizer handles only exceptions raised by `call_next`; returned values
  and provider error `ToolResult`s pass through unchanged
  (`mcp_service_kit/errors.py:471-487`, `524-577`); `OutputValidationMiddleware` skips `is_error`
  results (`mcp_service_kit/validation.py:142-143`).
- Uvicorn startup/shutdown behavior as cited above (`uvicorn/server.py:85-118,192,205,281-300`).

## Failure-state matrix

- **Failure before any state is first saved:** there is no first save. If a tool fails before
  returning, no durable state exists: the tool returns the safe provider envelope for caught
  `Exception`/`SearchExecutionError`, or propagates `BaseException`/cancellation. A retry or fresh
  run re-runs all engine calls and extractions from scratch (no stale partial response is stored).
- **Death after the last save but before completion:** no save point exists. A process death
  mid-`await` leaves only in-flight HTTP GETs/browser pages/DDGS threads (reclaimed on process
  exit) and in-memory results that vanish; a retry repeats the search/extraction. For the test
  fixture, process death reclaims daemon threads/sockets; normal fixture exits close sockets and
  join threads via `finally`.
- **Partial write:** the only in-memory partial updates are per-result `SearchResult` mutations in
  `_extract_content_concurrent` (`service.py:278-299`), local to the request's result objects.
  Extraction state is only exposed through the boundary model, which enforces consistency
  (`schemas.py:48-83`); an inconsistent row becomes a safe `internal_error` rather than a partial
  wire object. `URLGuard` cache writes are single-writer-in-event-loop assignments
  (`url_safety.py:107-110`); a crash simply loses the cache.
- **State a previous run left under the same key or id:** there is no request ID/key and no stored
  state. A long-lived `WebSearchService` shares `URLGuard._cache` (60 s TTL, host key,
  `url_safety.py:30,95-110`), the httpx client and browser; engines build fresh `SearchResult`
  objects. Potential aliasing only if an engine reuses a `SearchResult` instance (see Nit on
  stale extraction fields).
- **Cancellation while paused or waiting:** tool handlers catch `Exception`, not `BaseException`;
  `asyncio.CancelledError` therefore propagates. Request cancellation of the awaiting `gather`
  cancels unfinished children (`tasks.py:800-801`). In the fixture, `asyncio.to_thread(join, 10)`
  is bounded and `finally` closes sockets; daemon threads cannot keep the process alive. Caveat:
  when a child itself raises `CancelledError`/`BaseException`, `gather` propagates without
  cancelling siblings (`tasks.py:801-812`), leaving them running in the background (Nit below).
- **Two runs overlapping:** each tool call has its own `results` list, `outcomes`, and extraction
  semaphore; `httpx.AsyncClient` is shared safely; `BrowserManager` gives each extraction a fresh
  context; `URLGuard` cache is keyed by host and races only benignly (both resolve then write the
  same value); engines are stateless per call. Protocol tests use unique pre-bound ephemeral ports;
  stdio tests use separate subprocesses per client. No shared durable state to corrupt.

## Findings

### F1 · Major · Whitespace-only extraction exception message turns a successful search into `internal_error`

- **Location:** `features/web_search/service.py:293-299` and `features/web_search/schemas.py:72-83`.
- **Requirement/decision:** R4 (“Given extraction raises ... then `fetch_status == "error"`, the
  result's actual extraction error text is preserved ... and the call stays successful”), D3, and
  notes D3 (“falling back to the exception class name if empty”).
- **Failure scenario:** `full_web_search(query="q", include_content=True)` returns one result whose
  extractor raises `RuntimeError("   ")` (or an exception whose `str()` is only whitespace/newline).
  `_extract_content_concurrent` catches it at `service.py:293-295` and sets
  `result.error = str(exc) or type(exc).__name__`; because `"   "` is truthy, the stored error is
  `"   "`. The result dict carries `fetch_status="error"`, `full_content=""` (normalized to null),
  `error="   "`. `build_search_response` constructs `SearchResultItem`; the validator at
  `schemas.py:72-80` checks `not self.error.strip()` and raises `ValueError`. The tool's formatting
  block catches it (`tool.py:136-138`) and returns `isError=true`, `error.code="internal_error"`,
  discarding the successful search results and violating R4's “call stays successful”.
- **Evidence:** `service.py:295` (`result.error = str(exc) or type(exc).__name__`),
  `schemas.py:78` (`or not self.error.strip()`), `tool.py:131-138` (model build inside generic
  catch returning `_internal_error`), notes.md:80-81 (fallback to class name if empty).
- **Test that would expose it:** real-service test with a controlled extractor that raises
  `RuntimeError("   ")` for a valid result URL (`full_web_search` with `include_content=True`);
  assert `not result.is_error`, `item["fetch_status"] == "error"`, non-empty `item["error"]`
  (ideally the class name fallback), `full_content is None`, and `SearchResponse` validates.

### F2 · Major · Protocol compliance tests omit the required service-raised `internal_error` scenario

- **Location:** `tests/_protocol_support.py:42-109` and `tests/test_protocol_compliance.py:302-317`.
- **Requirement/decision:** R8 (“Given each success/empty/partial/search-failure/extraction/
  malformed-search/internal/framework scenario, when exercised over both transports and modes,
  then the advertised schema/code contract holds and no raw exception text appears”) and Task 4.2
  (“... malformed-search internal_error, service internal_error ...”).
- **Failure scenario:** A regression in `WebSearchService` where `search_and_extract` or
  `search_summaries` raises an unexpected non-`SearchExecutionError` exception (for example a
  `RuntimeError("secret stack detail")` or a response-format bug) over the wire would not be
  exercised by the protocol suite. The `_ProtocolEngine` only raises engine-level exceptions,
  which `_run_engine` catches and converts to `error`/`timeout` outcomes
  (`service.py:253-258`); the `malformed` query only returns a row whose boundary model fails
  (`_protocol_support.py:64-73`, `test_protocol_compliance.py:308-317`), so it tests response
  model-building failure, not a service exception path over kit middleware/stdio/HTTP. A provider
  regression leaking raw exception text through the service path could pass the protocol tests
  while violating R5/R8.
- **Evidence:** Task 4.2 lists “malformed-search internal_error, service internal_error”
  (`phases/01-failure-semantics.md:45`); `tests/_protocol_support.py` has no service-level failure
  selector, and `test_internal_errors_are_safe` (`test_protocol_compliance.py:302-317`) exercises
  only `malformed` boundary failures and the single-page `boom.example` extractor failure.
- **Test that would expose it:** Add a query selector (e.g., `service_internal` or a controlled
  service wrapper/engine that makes `WebSearchService.search_and_extract`/`search_summaries` raise
  an unexpected exception containing a secret) and assert over stdio/HTTP and eager/dynamic that
  both search tools return `isError=true`, `error.code == "internal_error"`, the fixed safe message,
  and no secret/exception text appears in content/structuredContent.

### Nits

- `features/web_search/url_safety.py:126`: `route_handler` still logs the full URL and `{e}` (`logger.warning(f"Blocked browser request to {url}: {e}")`); R5/D4 require diagnostic logs to omit secrets and record only tool/engine/name/code/exception-class identifiers, while a blocked URL such as `https://x.example/?token=secret` would be logged verbatim (the exception message itself is now a safe domain reason). Why Nit: pre-existing line outside the diff's changed log sites and the message no longer carries resolver `OSError` text, but it is still a secret-bearing URL log and worth redacting to host/scheme and exception class.
- `features/web_search/service.py:293-299`: the extraction error path sets `fetch_status="error"` and `error` but does not clear `full_content`, `content_preview` or `word_count`, so a `SearchResult` carrying prior content (for example from an engine or a reused object) would fail the error-state boundary validator and turn the call into `internal_error`; why Nit: real engines create fresh empty-content `SearchResult`s, but resetting the fields would make the error state robust and matches R4's null-content rule.
- `tests/test_protocol_compliance.py:45-62`: `_start_http_server` does not close the created socket if `setsockopt`/`bind`/`listen`, `uvicorn.Config` or `thread.start()` raises after `socket.socket()` (the handle is never returned/appended); and `_stop_http_handles` raising `RuntimeError` from `_http_server`/`_clients` `finally` (`94-101`, `129-130`) can mask the original test exception when a server thread fails to stop. Why Nit: test-only rare failure paths; R8/D6 socket cleanup is otherwise correct on normal and startup-failure paths.
- `features/web_search/service.py:184-191` and `service.py:301`: if a child task raises a `BaseException` (for example an engine raises `CancelledError`/`SystemExit`, or `engine_supports_source` raises before `_run_engine`'s `try`), `asyncio.gather` propagates it without cancelling sibling tasks (`python3.13/asyncio/tasks.py:800-812`), so other engines/extractions can continue performing network/browser side effects in the background after the request has failed; why Nit: normal request cancellation cancels `gather` children correctly and ordinary `Exception`s are caught inside `_run_engine`/`extract_with_semaphore`, so this needs an unusual child `BaseException`.
- `features/web_search/service.py:228-235`: status is computed from unsliced `merged` before `merged[: filters.limit]`; calling the service directly with `SearchFilters(limit=0)` yields `status="success"` with zero results, which `SearchResponse` rejects at `schemas.py:101-102` and turns into `internal_error`; why Nit: the tool clamps `limit` to 1–10 at `filters.py:61`, so this is unreachable through the MCP tools.
- `tests/_protocol_support.py:137-143`: `build_app` constructs `MixSearchService(config)` (which builds a real `WebSearchService` with an `httpx.AsyncClient`) and then replaces `service.web_search_service` with `_build_service()` without closing the discarded client; why Nit: test-only resource leak in the fixture, no effect on the served controlled service.
- `AGENTS.md:9`: Task 5.1 and the plan Impact list require updating `AGENTS.md`, but the diff does not touch it; it still says “no active plan” and names only the closed `2026-12-16` plan, while this plan is in progress. Why Nit: documentation/process only, but the explicit task checklist item is not fulfilled and future agents reading the status line are misled.
- `CHANGELOG.md:7-11` / `AGENTS.md:25`: the diff adds a dated `[3.0.0] - 2026-12-17` section and leaves `[Unreleased]` empty, while `AGENTS.md` says changes go under `Unreleased` and the plan says the owner tags releases after review; why Nit: R9 explicitly asks for a dated changelog entry, but if `v3.0.0` is not tagged yet, the entry should either be under `Unreleased` or the decision to date it before tagging recorded in the decision log.
- `features/web_search/tool.py:62-66` / `features/web_search/models.py:78-90`: `search_failed` `details.engine_outcomes` comes directly from `SearchExecutionError.outcomes.to_dict()` and is not validated against `EngineOutcomeItem`; `OutputValidationMiddleware` skips validation of `is_error` results (`mcp_service_kit/validation.py:142-143`), so a future service bug constructing an invalid outcome would put unvalidated details on the wire; why Nit: `WebSearchService` currently constructs only valid outcomes, but validating details before emitting would keep the R1/R2 contract enforced at the boundary.
- `tests/test_protocol_compliance.py:174-210`: the `fallback` success selector implemented at `tests/_protocol_support.py:54-55` is not exercised over the wire (the protocol state test uses `fallback_fail`); fallback success is covered by in-process real-service tests (`test_structured_output.py:536-550`), so why Nit: R3's fallback-success branch is tested in-process but not across transports/modes.
