# Implementation review — Phase 01 (failure lens)

Repository: `/home/geo/develop/projects/mcp-mixsearch`
Diff reviewed: `efe05db977049357dbd8a873fa2e740c552ce283..3f878446b39c138eb2aeddc153738d2b3cd60f21`
Plan: `docs/plans/2026-12-18-search-reliability-integrity/plan.md` and `phases/01-search-reliability-diagnostics.md`
Scope delivered: R1, R2, R3, R4, R8; D1, D2, D3, D5, D6, D8.

## Summary

No persistent state is written by this phase. All state that survives one await or call is in memory:
service configuration/engines, `URLGuard._cache` (60 s, capped at 1024 hosts), the service-scoped
`ProviderURLResolver._semaphore`, `ContextVar`s for `request_id`, and process-global Python logging
configuration. Process death loses only in-flight work; the next fresh run starts from clean in-memory
state. The failure risks are therefore in partial failure isolation, retry/deadline state transitions,
cancellation cleanup, and partial side effects on shared in-memory collaborators.

Findings: 0 Blocker, 5 Major, 2 Nit (listed at the end; F1 is the strongest failure-isolation defect).

## Unit traces (order of awaits and side effects)

### U1 · `WebSearchService._run_engine` — `service.py:464-667`

Order from entry to completion:
1. Reads `current_request_id()` and `time.monotonic()`; logs source-support check (`service.py:473-483`) and returns `unsupported` with no await.
2. Sets `deadline = now + timeout` (`service.py:491`).
3. Loop up to `retry_max_attempts` (`service.py:496-568`):
   - checks remaining budget (`service.py:498-502`); if `<= 0`, overwrites `last_info` with `timeout`, sets `deadline_timed_out`, breaks.
   - logs attempt start (`service.py:504-509`).
   - `await asyncio.wait_for(search_once(), remaining)` (`service.py:511`); `search_once` awaits `engine.search(query, filters)` (`service.py:486-490`) and converts engine-raised `TimeoutError` to `_EngineRaisedTimeout`.
   - If candidate is not a `list`, raises `TypeError` inside the try (`service.py:512-513`).
   - On timeout: sets timeout diagnostic and breaks (`service.py:516-528`).
   - On exception: classifies via `classify_engine_error` (`service.py:107-153`), logs only class chain/status/code, and may `await asyncio.sleep(delay)` then continue (`service.py:529-568`).
4. If no results, returns error/timeout `EngineOutcome` with `result_count=0` (`service.py:570-610`).
5. Synchronous `validate_rows(results)` (`service.py:612`; helper at `row_validation.py:37-51`) — not inside any `try`.
6. `await self._resolve_rows(valid_rows)` (`service.py:614`; helper at `service.py:427-449`), which creates tasks for `_resolve_one` (`service.py:452-462`); each calls `await self.resolver.resolve(result.url)` (`url_safety.py:211-248`), which awaits:
   - `await self._guard.check(current)` per hop, which may await DNS `loop.getaddrinfo` (`url_safety.py:100-101` via `resolve_host` at `url_safety.py:40-44`), and
   - `await` semaphore acquisition and `asyncio.timeout` around `self._http.stream("GET", current, follow_redirects=False)` (`url_safety.py:219-228`).
   `_resolve_rows` awaits `asyncio.wait(tasks, timeout=...)`, then cancels pending tasks and awaits `asyncio.gather(*pending, return_exceptions=True)` (`service.py:430-436`).
7. Logs validation counts and returns outcome (`service.py:615-668`).

Side effects: engine search network I/O, outbound resolver probe GETs for allowlisted provider redirects (no bodies read), `URLGuard._cache` updates, log records, shared semaphore acquisition. No persistence; results are new objects via `dataclasses.replace` (`service.py:462`), so no partial row mutation on resolution failure.

Failure states:
- Failure before any result: engine attempt throws; retry loop records `last_info`; after retry exhaustion returns safe `EngineOutcome`/`[]` — except for the diagnostic overwrite in F2 and classification bug in F5.
- Failure after engine success but before validation completes: `validate_rows` can raise `TypeError` outside any `try`, escaping `_run_engine` and `asyncio.gather` — F1.
- Failure during resolution: per-row exceptions are isolated in `_resolve_one` (`service.py:454-461`) and pending rows are cancelled at the resolution timeout (`service.py:431-437`); accepted rows are preserved (`service.py:437-450`). Cancellation of the parent during `asyncio.wait` does not cancel the child tasks — F4.
- Overlapping runs: no per-request mutable service state except shared guard cache, HTTP client, and resolver semaphore; request IDs are isolated per task via `ContextVar` (`observability.py:11,48-56`). Shared semaphore bounds resolver probes; guard cache TTL can return stale public/private verdicts for up to 60 s (`url_safety.py:95-110`), which is documented DNS-rebinding caveat.
- Process death/retry/fresh run: no persisted checkpoints; next call re-runs engines from scratch. Non-timeout retries reuse the same stateless engine object; DDGS timeout is not retried (`service.py:544-546`), so the uncancellable `asyncio.to_thread` worker (`engines.py:207-209`) is not overlapped by a second DDGS attempt.

### U2 · `ProviderURLResolver.resolve` / `_prepare` / `_unwrap_uddg` — `url_safety.py:147-248`

Order from entry to completion:
1. `_prepare(url)` synchronously parses/normalizes (`url_safety.py:180-209`). It may call `_unwrap_uddg` (`url_safety.py:167-178`) and can raise `UnsafeURLError`. No await, no side effect, no state saved.
2. If `needs_probe` is false, returns the candidate immediately without calling `URLGuard.check` (`url_safety.py:213-215`) — F3.
3. Otherwise loops `0..max_hops` (`url_safety.py:219-246`):
   - `await self._guard.check(current)` (`url_safety.py:220`; DNS await via `url_safety.py:100-101` or cached dict read/write at `url_safety.py:95-110`),
   - `async with self._semaphore:` (`url_safety.py:222`), `async with asyncio.timeout(hop_timeout_seconds):`, `async with self._http.stream("GET", current, follow_redirects=False)` (`url_safety.py:223-228`);
   - side effects: outbound GET probe (body no-read, context closed on exit), guard cache update.
   - handles 3xx with `location`, follows via `urljoin` with scheme/host check; 2xx returns final; non-redirect/non-2xx/cap returns/raises `UnsafeURLError` (`url_safety.py:232-246`).
   - `TimeoutError` from the timeout context becomes `URLResolutionTimeout` (`url_safety.py:229-230`).
4. Exhausting hops raises `UnsafeURLError` (`url_safety.py:248`).

Failure states:
- Unsafe/malformed/private-hop inputs raise `UnsafeURLError`; caller `_resolve_one` maps to `"unsafe"` (`service.py:458-459`). Because the check is per hop, a private redirect hop is rejected before the next request (`url_safety.py:220`).
- Cancellation while awaiting DNS/stream propagates `CancelledError` out of `resolve` (`_resolve_one` catches `Exception`, not `BaseException`), but when the caller is `_resolve_rows`, the child tasks only get cancelled on timeout, not on outer cancellation — F4.
- Shared semaphore over overlapping searches bounds stream probes, not DNS checks which happen before semaphore acquisition (`url_safety.py:220-222`).
- No persisted state; guard cache and semaphore are process-memory only.

### U3 · `_resolve_rows` / `_resolve_one` — `service.py:427-462`

Order:
1. Empty rows return `([], False)` immediately (`service.py:428-429`).
2. Creates `_resolve_one` task per row (`service.py:430`).
3. `await asyncio.wait(tasks, timeout=self.url_resolution_timeout)` (`service.py:431`).
4. On timeout, marks `saw_timeout`, cancels pending tasks, `await asyncio.gather(*pending, return_exceptions=True)` (`service.py:432-436`).
5. Iterates completed tasks in original order, skips missing/cancelled/exception tasks, maps `URLResolutionTimeout` to `"timeout"`, `UnsafeURLError` to `"unsafe"`, other exceptions to `"invalid"` (`service.py:437-462`).

Failure states:
- Partial results: accepted rows survive timeout in original engine order (`service.py:437-446`); no mutation of input `SearchResult` (returns `replace`) so a failed resolution cannot leave a half-written row.
- Parent cancellation: `asyncio.wait` cancels neither the awaited tasks nor cleans them; the child probe/DNS tasks remain alive after the request is gone — F4.
- All rows rejected/timed out: `_run_engine` maps `resolution_timeout and valid_rows` to `error/timeout`, else non-empty `results` to `error/invalid_result`, else `empty` (`service.py:641-667`).

### U4 · `_multi_engine_search` — `service.py:340-413`

Order:
1. `request_id = current_request_id()` (`service.py:348`).
2. `await asyncio.gather(*[self._run_engine(engine, "primary", ...)])` (`service.py:349-356`) — concurrent primaries; side effects are all engine/resolver I/O and logs.
3. Synchronous `fuse_results(lists)` (`service.py:359`; `fusion.py:114-149`).
4. Synchronous `_decide_fallback(filters, len(merged))` and log (`service.py:362-371`).
5. If attempted: `await self._run_engine(self.fallback_engine, "fallback", ..., FALLBACK_TIMEOUT_SECONDS)` (`service.py:379-385`), append outcome/list and re-fuse (`service.py:386-389`).
6. Decide applicability/success and raise `SearchExecutionError(reason, outcomes, fallback, request_id)` if no applicable engine or all failed (`service.py:390-397`).
7. Compute status/result slice and return (`service.py:398-413`).

Failure states:
- A `_run_engine` exception not caught internally (F1 `validate_rows` `TypeError`) aborts `asyncio.gather`; the other primary tasks are not cancelled and continue running in the background while the tool returns `internal_error` — partial-result loss and orphan work.
- Fallback failure after primaries: `_run_engine` handles normal engine exceptions and returns an `error` outcome which is appended (`service.py:386-387`); if fallback raises an unexpected non-engine exception (same validation path), it propagates and loses primary results.
- Overlap: two searches share the same service engines/resolver/client; only stateless engines and semaphore/guard-cache state are shared. No persistence.

### U5 · Service entry points `search_and_extract`, `search_summaries`, `extract_single_page` — `service.py:233-334`

Order:
1. `with request_scope() as request_id:` sets ContextVar (`service.py:241/275/321`, helper `observability.py:48-56`); logs safe query length, awaits search/extraction, logs completion; finally resets token (`observability.py:53-56`).
2. `search_and_extract` awaits `_multi_engine_search` then, if requested, awaits `_extract_content_concurrent` (`service.py:251-254`; extraction not part of this diff beyond being invoked). Extraction mutates each result's fields only inside per-result `try` (`service.py:676+` unchanged) and its `asyncio.gather` propagates cancellation to children.
3. `search_summaries` awaits `_multi_engine_search` only (`service.py:285`).
4. `extract_single_page` wraps extraction in `try/finally` logging completion even on error (`service.py:324-334`).

Failure states:
- `SearchExecutionError` retains `fallback` and request id (`service.py:393,397`; `models.py:160-182`) and scope resets on exception.
- No persisted state; in-flight extraction writes are only to local `SearchResult` objects discarded on exception/cancellation.

### U6 · Tool handlers and `request_scoped` — `tool.py:47-54,163-386`

Order:
1. `@request_scoped` enters `request_scope()` around the handler (`tool.py:47-54`), guaranteeing ContextVar reset on return/exception.
2. `_call_full_web_search` / `_call_summaries`: compute filters synchronously, log tool start, `await` service; catch `SearchExecutionError` (build details via `EngineOutcomeItem.model_validate`, log safe summary, return `error_envelope` with provider text) or any `Exception` (log safe class chain + request id, return `_internal_error` envelope) (`tool.py:176-215`, `260-293`).
3. Mutate `result["request_id"] = request_id` and build Markdown + diagnostics footer (`tool.py:216-233`, `294-305`) — outside any `try` (F6).
4. Build boundary model inside `try/except Exception` returning `_internal_error` (`tool.py:234-238`, `306-310`); log completion and return `_success_result` (`tool.py:239-246`, `311-318`).
5. `_call_single_page`: awaits service extraction, maps `UnsafeURLError` to `url_not_allowed` and other exceptions to provider/internal error (`tool.py:334-365`), builds `PageContent` and Markdown synchronously (`tool.py:366-386`).

Failure states:
- Service exception yields safe provider envelope with request id; `@request_scoped` resets context so the next call on the same task cannot inherit a stale id.
- Exception during Markdown/footer construction escapes to the MCP framework without `_log_failure` or provider error envelope/`details.request_id` — F6.
- No persisted state; a failed call returns a fresh envelope.

### U7 · Engine boundary changes — `engines.py`

- `convert_ddgs_result` (`engines.py:155-172`) synchronously maps optional explicit `published`/`date`/`age` fields verbatim or `None`; no await/side effect. Inline snippet dates are not parsed.
- `DdgsEngine.search` (`engines.py:190-215`): awaits `asyncio.to_thread(run)` (`engines.py:207`); side effect is synchronous DDGS/HTTP work in a worker thread. Exceptions map `DdgsTimeoutException`→`SearchEngineTimeoutError` (`engines.py:208-209`), `RatelimitException`→`SearchEngineRateLimitError` (`210-211`), `DDGSSException` exact `"No results found."`→`[]` without logging text (`212-215`), other `DDGSException`→`SearchEngineExecutionError`. On timeout/cancellation the worker thread cannot be cancelled; `_run_engine` never retries timeout outcomes (`service.py:544-546`), so a second worker is not spawned.
- `DuckDuckGoHtmlEngine.search` (`engines.py:363-381`): `await self._http.get(...)`; `raise_for_status()` maps HTTP statuses through `classify_engine_error` (`service.py:117-130`), then explicit 202→`SearchEngineRateLimitError(upstream_status=202)` (`engines.py:371-374`) and non-200→`SearchEngineUnexpectedResponseError(upstream_status=...)` (`engines.py:375-379`); no persistence.

### U8 · Observability/log configuration — `observability.py:11-116`, `server.py:34`

- `request_scope` (`observability.py:48-56`) uses ContextVar token and `finally` reset; nested service scope reuses the tool's current id and restores it (`observability.py:51`; service uses same mechanism at `service.py:241`). Async task children inherit a copy of the context; concurrent tool invocations remain isolated.
- `configure_third_party_logging` (`observability.py:101-116`) runs synchronously in `MixSearchService.__init__` (`server.py:34`): iterates currently known `primp`/`ddgs` logger names in the process-global `loggerDict`, sets their level to `WARNING`, attaches the singleton redaction filter, and attaches it to existing root handlers. Side effect is process-global and not persisted; repeated service constructions add filter only when identity is absent. The filter rewrites `record.msg`/clears `record.args` for primp/ddgs records (`observability.py:81-98`); it does not strip `record.exc_info` tracebacks (noted, not counted as a separate finding because only message-bearing INFO URL logs are required to be suppressed/anonymized by the plan and warning exception output is a documented third-party limit).
- Failure states: process death discards ContextVar and logger configuration; fresh process reads fresh state. A previous call cannot leak a request id because resets are in `finally`.

## Findings

### F1 · Major (failure isolation) — Non-`SearchResult` row aborts the whole search instead of being rejected per row

- Location: `features/web_search/row_validation.py:43-45`, `features/web_search/service.py:612-614`, `features/web_search/service.py:349-356`.
- Requirement/decision: R3, D3 ("Per-row errors are isolated"; malformed rows rejected, all rejected → `invalid_result`; accepted rows preserved); D1 (`unexpected_response`/invalid row handling).
- Concrete failure scenario: An engine (e.g., a parser bug or custom engine) returns `[SearchResult(valid...), {"title": "x", "url": "https://a.example"}]` or simply `[{"url": "https://a.example"}]` while another primary engine returns valid results. `validate_rows` raises `TypeError("engine returned a non-SearchResult item")` from line 45. That call is outside the `try` in `_run_engine` (line 612), so it escapes `_run_engine` → `asyncio.gather` (`service.py:350-355`) → service → tool `except Exception` → `internal_error`. The successful primary's results are dropped, and the other primary tasks continue running unobserved. Expected: the bad row is rejected like other malformed rows (or the engine outcome is `invalid_result`/`unexpected_response`), preserving accepted rows and other engines' results.
- Evidence: `row_validation.py:44-45` raises `TypeError`; `service.py:612` has no `try`; `service.py:350-356` uses `asyncio.gather` with default `return_exceptions=False`.
- Test that would expose it: `FakeEngine("a", [SearchResult("ok", "https://a.example", "d"), {"url": "https://b.example"}])` plus a healthy engine; call `service.search_summaries(...)` and assert a normal response (`a` outcome `invalid_result` or rejection with accepted row kept, healthy engine result present) rather than `SearchExecutionError`/tool `internal_error`/raised `TypeError`.

### F2 · Major (retry/deadline state) — Retry delay can sleep to the deadline and overwrite the retryable diagnostic with `timeout`

- Location: `features/web_search/service.py:498-502`, `features/web_search/service.py:557-567`, `features/web_search/service.py:573-588`.
- Requirement/decision: R2, D2 ("Skip retry when delay leaves no deadline budget and return the last diagnostic"; "Do not sleep to the deadline: if `Retry-After`/backoff delay is greater than or leaves no usable time before the per-engine deadline, skip the retry and return the last retryable failure diagnostic immediately (e.g. keep `rate_limited`/429/retryable true)").
- Concrete failure scenario: `timeout=1.0`, attempts=2. Attempt 1 raises `SearchEngineRateLimitError(upstream_status=429, retry_after_seconds=0.99)` after ~0 s. `remaining_after ≈ 1.0`, condition `delay < remaining_after` (`0.99 < 1.0`) is true (`service.py:558`), so the service logs a retry and `await asyncio.sleep(0.99)` (`service.py:566`). Attempt 2 gets ~0.01 s, `asyncio.wait_for` times out (`service.py:516-518`), sets `last_info = timeout` and `deadline_timed_out = True`, and the final outcome is `status=timeout, error_code=timeout, retryable=false` (`service.py:573-588`). The 429 `rate_limited`/retryable diagnostic is lost and the call waits nearly the entire deadline instead of returning immediately. Independently, if `asyncio.sleep` overshoots so the loop-top check `remaining <= 0` (`service.py:499-502`) fires, it unconditionally replaces the prior retryable `last_info` with a timeout diagnostic.
- Evidence: `service.py:558` only checks strict `delay < remaining_after`, with no reserved attempt budget; `service.py:499-502` overwrites `last_info = _EngineErrorInfo("timeout", False)`; `service.py:573-588` turns that into a non-retryable timeout outcome.
- Test that would expose it: fake engine's first call raises `SearchEngineRateLimitError("limited", upstream_status=429, retry_after_seconds=0.99)` and its second call sleeps 1 s; with `engine_timeout_seconds=1.0`, assert elapsed is small (no near-deadline sleep), `calls == 1`, and outcome is `("error", "rate_limited", True, 429)`. Current code sleeps ~1 s, calls twice, and returns `("timeout", "timeout", False, None)`.

### F3 · Major (URL validation bypass) — Absolute result URLs and unwrapped `uddg` targets never pass `URLGuard`; private/loopback and unresolved wrapper URLs are advertised

- Location: `features/web_search/url_safety.py:167-199`, `features/web_search/url_safety.py:205-215`, `features/web_search/service.py:452-462`.
- Requirement/decision: R3 ("Search results advertise only validated absolute http(s) URLs"; "private hop … rejected and no unsafe/relative URL is advertised"), D3 ("accept only absolute public http(s) final targets"; "Unwrap absolute DDG `/l/?uddg=` and validate target").
- Concrete failure scenario: With the normal guard mapping `intranet.internal` to `10.0.0.5`, an engine returns `http://intranet.internal/secret`. `_prepare` sees an absolute http(s) URL (`url_safety.py:190`), `_unwrap_uddg` returns `None`, and it returns `(raw, False)` (`url_safety.py:199`); `resolve` returns `candidate` at line 215 without calling `self._guard.check` (which is only at line 220 inside the probe loop). `_resolve_one` accepts it and it is fused and emitted in `search_summaries`/`search_and_extract` results. The same bypass applies to absolute `https://duckduckgo.com/l/?uddg=http%3A%2F%2Fintranet.local%2Fsecret`: `_unwrap_uddg` validates only scheme/hostname presence (`url_safety.py:175-177`), returns the private target with `needs_probe=False` (`url_safety.py:191-193`), and it is accepted unguarded. Additionally, an absolute DDG wrapper with a missing/empty `uddg` (`https://duckduckgo.com/l/`) returns `raw, False` because `_unwrap_uddg` returns `None` (`url_safety.py:171-173`), so the provider redirect wrapper itself is advertised unresolved rather than rejected.
- Evidence: non-probe early return at `url_safety.py:213-215` precedes `await self._guard.check(current)` at `url_safety.py:220`; `_unwrap_uddg` checks only scheme/hostname at `url_safety.py:175-177`.
- Test that would expose it: using the `guard` fixture, `pytest.raises(UnsafeURLError)` for `await resolver.resolve("http://intranet.internal/secret")` and for `await resolver.resolve("https://duckduckgo.com/l/?uddg=http%3A%2F%2Fintranet.internal%2Fsecret")`, plus a service test asserting a `FakeEngine` row with a private absolute URL produces no advertised result (outcome `invalid_result` when it is the only row). Current resolver returns those URLs unchanged.

### F4 · Major (cancellation cleanup) — Cancelling while `_resolve_rows` awaits `asyncio.wait` leaves resolution/probe tasks orphaned

- Location: `features/web_search/service.py:427-436` (children `service.py:452-462`; resolver awaits `url_safety.py:220-228`).
- Requirement/decision: Failure-lens cancellation while waiting; D3 bounded guarded probe concurrency/side effects ("service-scoped concurrency semaphore", "bounded hops").
- Concrete failure scenario: A client disconnects or the server cancels the tool task while rows are awaiting resolver probes (DNS or HTTP stream GET). `done, pending = await asyncio.wait(tasks, timeout=...)` (`service.py:431`) raises `CancelledError` and, per asyncio semantics, does not cancel the futures in `tasks`. Because there is no `try/finally` cancelling `tasks`, every `_resolve_one` child keeps running its resolver network I/O after the request ended, can hold `ProviderURLResolver._semaphore` (`url_safety.py:222`), and may attempt requests after `service.aclose()` closes `http_client` (`service.py:336-339`). A subsequent call can then be delayed by the leaked probes' semaphore slots and shared-client use. Expected: on any exit from `_resolve_rows` (timeout, exception, or cancellation), all spawned tasks are cancelled and awaited.
- Evidence: `service.py:430` creates tasks; `service.py:431` awaits `asyncio.wait` with no surrounding `try/finally`; cancellation cleanup only runs in the timeout branch at `service.py:432-436`, unreachable when `asyncio.wait` itself raises `CancelledError`.
- Test that would expose it: a `FakeResolver` whose `resolve` awaits an `asyncio.Event`; start `asyncio.create_task(service._resolve_rows([row]))`, yield once so the child starts awaiting the event, cancel the parent task and suppress `CancelledError`; after yielding, assert the resolver is cancelled / no pending resolver task remains. Current child task remains pending and uncancelled.

### F5 · Major (engine error classification/retry) — Non-list engine results are classified as retryable `execution_failed` and retried, not `unexpected_response`

- Location: `features/web_search/service.py:511-515`, `features/web_search/service.py:107-153`, `features/web_search/service.py:544-568`.
- Requirement/decision: R1, R2, D1/D2; notes D1 explicitly maps "non-list engine result" to `unexpected_response`, `retryable: false`, and D2 excludes `unexpected_response` from retries.
- Concrete failure scenario: An engine returns a dict/`None`/scalar instead of a list (malformed provider result). `_run_engine` raises `TypeError("engine returned non-list results")` at `service.py:513`; because that raise is inside the `try`, the `except Exception` branch (`service.py:529-531`) calls `classify_engine_error(TypeError)`. There is no `TypeError`/non-list branch in `classify_engine_error`, so it falls through to `_EngineErrorInfo("execution_failed", True)` at `service.py:153`. `retryable=True` causes a second engine attempt (`service.py:544-568`) and the final outcome reports `error_code: "execution_failed", retryable: true` instead of `unexpected_response`/`retryable: false`. With a real engine this performs an unnecessary duplicate upstream request and reports the wrong retry contract.
- Evidence: `service.py:512-513` raises bare `TypeError`; `service.py:145-153` maps only domain/httpx types, defaulting unknown `Exception` to `execution_failed` retryable.
- Test that would expose it: custom fake engine returning `{"not": "a list"}` (or `None`); with zero retry delays, assert `calls == 1` and outcome `(status="error", error_code="unexpected_response", retryable=False, upstream_status=None)`. Current result is two calls and `execution_failed`/`True`.

### F6 · Nit (tool error envelope) — Response formatting/diagnostics footer runs outside the handler's `try`, so a malformed service result escapes without a provider `internal_error` envelope/request id

- Location: `features/web_search/tool.py:216-238`, `features/web_search/tool.py:294-310`, `_format_fallback` at `features/web_search/tool.py:76-78` (also single-page build at `tool.py:366+`).
- Requirement/decision: R7/D5/R8 provider error contract (`details.request_id`; safe `internal_error` envelope; request context reset).
- Concrete failure scenario: A service result missing `fallback` (e.g., a future service change or an injected/fake service) or containing a non-dict result item causes `result['query']`/`_diagnostics_footer`/`item.get` to raise outside any `try` block before `build_search_response` is reached. The exception escapes `_call_full_web_search` through `@request_scoped` (context still resets, so no stale id) to the MCP framework, producing a framework error rather than the provider's `internal_error` `ToolResult` with `structuredContent.error.details.request_id` and `_log_failure` output. The previous implementation wrapped formatting inside the `try`.
- Evidence: `tool.py:216-233` and `tool.py:294-305` build Markdown/footer before the `try` at `tool.py:234`/`306`; `_format_fallback` calls `raw.get` with no `None` guard (`tool.py:76-78`).
- Test that would expose it: a `FakeService.search_and_extract` returning a structurally incomplete dict (e.g., no `"fallback"` key) through `Client.call_tool(..., raise_on_error=False)`; assert provider `internal_error` envelope with `details.request_id` (current code raises/returns framework error instead).

### F7 · Nit (URL resolver completeness) — Absolute DuckDuckGo `/l/` wrappers with no/empty `uddg` are accepted as final URLs without probe or rejection

- Location: `features/web_search/url_safety.py:167-178`, `features/web_search/url_safety.py:188-199`.
- Requirement/decision: R3/D3 ("Unwrap absolute DDG `/l/?uddg=` and validate target"; "accept only absolute public http(s) final targets"; unknown/unusable redirects drop the row).
- Concrete failure scenario: `https://duckduckgo.com/l/?uddg=` or `https://duckduckgo.com/l/` reaches `_prepare`; `_unwrap_uddg` returns `None` when `uddg` is missing/blank (`url_safety.py:171-173`), then the absolute branch falls through to `return raw, False` (`url_safety.py:199`), so `resolve` returns the provider wrapper itself as the final advertised URL instead of probing/rejecting it. This can be produced by a malformed DDG result and advertises a non-canonical redirect URL.
- Test that would expose it: `await resolver.resolve("https://duckduckgo.com/l/")` and `await resolver.resolve("https://duckduckgo.com/l/?uddg=")` should raise `UnsafeURLError` (or probe and resolve); current resolver returns the wrapper unchanged.
