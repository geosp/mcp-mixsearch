# Implementation review — SearXNG migration phase 01 — failure lens

Reviewed diff: `git -C /home/geo/develop/projects/mcp-mixsearch diff d0313794e678716d170bc81f96b506809b151bfe..566707abe1b1ef2636356e4fd96bb87e1b502b44`

Contract read: `docs/plans/2026-12-19-searxng-migration/plan.md`, `phases/01-searxng-backend.md`, `notes.md`, `AGENTS.md`, `CLAUDE.md`.

Local checks run on the reviewed commit (`566707a`): `uv run pytest -q` → **409 passed, 2 skipped, 4 deselected**; `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, `uv run .agents/sync_agents.py --check` all pass. I also read the reused helpers (`row_validation.py`, `url_safety.py`, `schemas.py`, `observability.py`, `extraction.py` call sites), the installed `httpx 0.28.1` source, the installed `mcp-service-kit 0.4.1` source, and the locally present pinned SearXNG image config/entrypoint/environment.

Overall: the change is effectively stateless. There are no persistent writes, caches, queues, jobs or durable keys in the new search path; every retry/resume/fresh run repeats a read-only `GET /search`. I found no data-loss/corruption/partial-write defect in the core path. The main findings are missing R7 live-verification evidence and several test/lifecycle enforcement gaps.

---

## 1. Long-running units — await/side-effect order and crash/retry/resume analysis

### U1 · Config load (`WebSearchConfig`, `AppConfig`) — process startup

Order of work and side effects:
1. `WebSearchConfig()` reads env via pydantic-settings (`config.py:16-42`); `_validate_searxng_base_url` runs synchronously (`config.py:44-63`): `strip()`, reject `?`, `#`, whitespace, `urlsplit`, access `parts.port`, check scheme/host/userinfo, `rstrip("/")` path, rebuild URL.
2. `MixSearchService.__init__` constructs `WebSearchService(config.web_search)` (`server.py:33-35`).
3. `WebSearchService.__init__` builds `URLGuard`, guarded `http_client`, `BrowserManager`, `ContentExtractor`, `ProviderURLResolver`, and `SearxngClient` (`features/web_search/service.py:175-205`). No I/O or writes happen here; `SearxngClient` only constructs an `httpx.AsyncClient`.

Failure cases:
- **Before any state is saved:** nothing is saved; a validation error aborts process startup before serving.
- **Death after last save / before completion:** no saved state; restart re-reads env.
- **Partly applied write:** none (pure parsing/validation).
- **Previous run same key/id:** none (process-local).
- **Cancellation:** synchronous; not applicable.
- **Two overlapping runs:** independent processes read their own env; no shared state.

### U2 · `SearxngClient.search` (`features/web_search/searxng.py:199-213`)

Order and side effects:
1. `params = {"q": query, "format": "json", **filters.searxng_params()}` — pure mapping (`searxng.py:200`, `filters.py:115-124`).
2. `await self._client.get(f"{self.base_url}/search", params=params, timeout=self.timeout)` — one outbound read-only HTTP GET (`searxng.py:201-203`). SearXNG itself may make upstream provider requests.
3. Check `300 <= status_code < 400` → raise `SearchEngineUnexpectedResponseError(upstream_status=...)` (`searxng.py:204-205`).
4. `response.raise_for_status()` (`searxng.py:206`; httpx raises `HTTPStatusError` for non-2xx, `_models.py:794-829`).
5. Non-200 2xx (`searxng.py:207-208`) → `SearchEngineUnexpectedResponseError`.
6. `response.json()` (`searxng.py:209-210`; `_models.py:831-832`, JSON/Unicode decode errors are `ValueError` subclasses) → `parse_searxng_response` pure (`searxng.py:111-134`).

Failure cases:
- **Before any state is saved:** no persistence at all; a throw leaves only local variables.
- **Death after last save:** N/A (no save). A fresh process repeats the GET; GET is read-only/idempotent on SearXNG.
- **Partly applied write:** none. The only externally visible effect is the outbound GET; no writes to repo/DB/cache.
- **Previous run same key/id:** none. No stored response/connection key; request is per call.
- **Cancellation:** `CancelledError` (BaseException) propagates through `get`; httpx closes its response in its `BaseException` cleanup (`httpx/_client.py:997-999`). No leftover state; a new run starts clean.
- **Two overlapping runs:** no per-run mutable state on `SearxngClient`; the shared `httpx.AsyncClient` supports concurrent `send` calls, and each cancelled/failed `send` closes only its own response (`_client.py:997-999`). Redirects are not followed on the production client (`SearxngClient` constructs `follow_redirects=False`, `searxng.py:195-197`; httpx follows only when the resolved flag is true, `_client.py:904-908, 991-995`). (See finding on injected clients.)

### U3 · `WebSearchService._run_searxng` retry/deadline loop (`features/web_search/service.py:442-575`)

Order and side effects:
1. `started = time.monotonic()`; `deadline = time.monotonic() + self.searxng_timeout` (`service.py:446-455`).
2. Loop `while attempts < retry_max_attempts` (2): increment `attempts`; compute `remaining = deadline - now`; if `<= 0`, mark timeout and break (`service.py:460-466`).
3. Log attempt start; `await asyncio.wait_for(search_once(), remaining)` where `search_once` awaits U2 (`service.py:467-481`).
4. On success: type-check `isinstance(candidate, SearxngResponse)`, set `response`, break (`service.py:476-481`).
5. On `TimeoutError`: set timeout info, `deadline_timed_out=True`, response `None`, log, break (`service.py:482-494`). No retry.
6. On `Exception`: classify via `classify_engine_error` (`service.py:106-152`), log only exception class chain (no message/URL), set response `None`; if `last_info.retryable and error_code != "timeout" and attempts < retry_max_attempts`, compute delay from `Retry-After` or capped backoff `min(base * 2**(attempts-1), max_delay)` (`service.py:495-522`), check `delay + MIN_RETRY_ATTEMPT_SECONDS <= remaining_after` (`service.py:523-524`); if it fits, log and `await asyncio.sleep(delay)` then continue; else break (`service.py:525-534`).
7. If `response is None`: optionally default `last_info`, emit timeout or error `EngineOutcome` with persisted upstream status/retryability (`service.py:536-574`). Otherwise return `(response, None)` (`service.py:575`).

Failure cases:
- **Before any state is saved:** all loop state (`attempts`, `last_info`, `deadline`, `response`, `deadline_timed_out`) is coroutine-local; nothing is persisted. A throw before attempt 1 leaves no state.
- **Death after last save / before completion:** no save exists; a fresh process re-sends the read-only GET. If the process dies mid-request, SearXNG may have processed a read-only request; no side effect to reconcile.
- **Partly applied write:** none. The only awaited side effect is the HTTP GET and the retry sleep.
- **Previous run same key/id:** none. No cached failure/backoff state; a fresh run starts with `attempts=0`, full timeout. `request_id` is per-call random and context-local (`observability.py:25-32, 56-64`).
- **Cancellation:** during `wait_for`, cancellation cancels the inner request (httpx cleans up) and propagates; during `await asyncio.sleep(delay)`, cancellation propagates. Neither `except TimeoutError` nor `except Exception` catches `CancelledError` (BaseException in Python 3.13), so no retry or half-finished loop continues.
- **Two overlapping runs:** only shared immutable `self.searxng_client` and shared `NO_FALLBACK` dataclass (not mutated); loop state is per task. At most two attempts each; no shared retry counter.

### U4 · `WebSearchService._search` validation, bounded resolution and dedupe (`service.py:319-380`)

Order and side effects:
1. `request_id = current_request_id()`; `await self._run_searxng(...)` (U3) (`service.py:322-323`).
2. If response is None → raise `SearchExecutionError("all_engines_failed", [failure], NO_FALLBACK, request_id)` (`service.py:324-326`).
3. `validate_rows(response.results)` — pure structural filtering (`row_validation.py:57-72`, `34-54`).
4. Slice `candidates = valid_rows[: filters.limit + 10]` (`service.py:327-328`).
5. `await self._resolve_rows(candidates, probe_budget=[filters.limit])` (`service.py:330-332`): for each row, `resolver.needs_network_probe(url)` is pure (`url_safety.py:289-294`); provider-wrapper rows consume the per-request `probe_budget` list; selected rows become tasks (`service.py:387-400`). Each `_resolve_one` awaits `resolver.resolve(url)` (`service.py:429-440`), which validates the URL, runs `URLGuard.check` (including DNS resolution with 60 s in-memory cache, `url_safety.py:86-136`), and for allowlisted provider wrappers performs bounded awaited HTTP `stream("GET", ..., follow_redirects=False)` probes with hop timeout (`url_safety.py:296-352`). `asyncio.wait(tasks, timeout=5)` waits (`service.py:402`); on BaseException it cancels all tasks, awaits their cleanup and re-raises (`service.py:403-407`); on timeout it cancels pending tasks and awaits them (`service.py:408-412`), collects accepted rows and timeout flag (`service.py:413-427`).
6. Pure `dedupe_results(accepted)[:filters.limit]` (`row_validation.py:112-134`); log validation metrics; choose `SearXNG` outcome (`success`/`empty`/error `timeout`/error `invalid_result`); append `unresponsive_outcomes` in SearXNG order; raise `all_engines_failed` if no success/empty outcome; compute `success`/`partial`/`empty` (`service.py:333-380`).

Failure cases:
- **Before any state is saved:** no persistence; validation/dedupe are pure; an exception before resolution writes nothing.
- **Death after last save / before completion:** no saved state. Resolution probes are read-only guarded GETs; a fresh run repeats the search and resolution. In-memory accepted rows vanish with the process.
- **Partly applied write:** none. In-memory partial resolver results are local; cancellation cancels tasks and awaits them before propagating.
- **Previous run same key/id:** no stored rows/keys. The only cross-request memo is `URLGuard._cache` (host → public/private, 60 s TTL, `url_safety.py:120-136`) which is pre-existing and shared for overlap; it is safe in the single-task event loop, and a previous run's cached verdict can survive up to 60 s (documented DNS-rebinding limitation, not new in this diff).
- **Cancellation:** during `asyncio.wait`, the `except BaseException` path cancels/awaits tasks then re-raises (`service.py:403-407`); during `gather(pending)` cancellation propagates; per-row resolution exceptions are isolated: `URLResolutionTimeout` → `"timeout"`, `UnsafeURLError` → `"unsafe"`, other `Exception` → `"invalid"` (`service.py:432-439`); tasks raising exceptions are skipped via `task.exception()` (`service.py:419-421`). Nothing is left running.
- **Two overlapping runs:** shared `ProviderURLResolver._semaphore` bounds concurrent probes across runs (`url_safety.py:193, 323`); `URLGuard._cache` shared; both are asyncio-safe for single-threaded concurrent tasks; each run has its own task list/`probe_budget` list/outcome lists.

### U5 · `search_and_extract` extraction and `search_summaries` (`service.py:210-289, 577-634`)

Order and side effects:
1. Enter `request_scope()` → log start → await `_search` (U4) (`service.py:218-228`).
2. If `include_content`: await `_extract_content_concurrent` (`service.py:230-231, 577-634`): creates an `asyncio.Semaphore(max_concurrent_requests)`; `asyncio.gather` over `extract_with_semaphore` tasks (`service.py:632-634`); each task awaits `semaphore`, then `extractor.extract(url, max_length)` while `result_index_scope(index)` is set (`service.py:584-590`). Extraction may do guarded HTTP GET and optionally browser page extraction. On return it mutates the request-local `SearchResult` (`full_content`, preview, word count, `fetch_status`, error fields) and logs (`service.py:591-614`); on `Exception` it sets the error state/logs class chain (`service.py:615-630`).
3. Log completion, return response dict; `request_scope` resets contextvar in `finally` (`observability.py:56-64`). `search_summaries` omits extraction (`service.py:250-289`).

Failure cases:
- **Before any state is saved:** no persistence; results list is request-local (copies made in `dedupe_results`, `row_validation.py:122`).
- **Death after last save / before completion:** no save. Extraction side effects are read-only fetches; partial in-memory mutations vanish; fresh run repeats search/extraction.
- **Partly applied write:** in-memory only. If extraction tasks are cancelled mid-`gather` or a task raises a BaseException, the whole request is discarded; already-mutated `SearchResult`s are not shared outside the request. If one extraction raises `Exception`, only that row becomes `fetch_status="error"` and the search still returns success (unchanged behavior).
- **Previous run same key/id:** none; result objects are new per search; `result_index_scope` and `request_scope` contextvars reset in `finally` (`observability.py:39-45, 56-64`), and concurrent tasks inherit isolated copies of the context.
- **Cancellation:** `CancelledError` is not caught by `except Exception` (`service.py:615`), so it propagates out of `gather`; children are cancelled by asyncio gather semantics; request_scope resets in `finally`; no response is emitted.
- **Two overlapping runs:** each has its own result list and semaphore; shared extractor/browser/HTTP guard retain their existing concurrency behavior; per-task context values are isolated (tested by concurrent tool-call test, `tests/test_search_reliability.py:728-746`).

### U6 · Tool wrappers and schema building (`tool.py:166-268, 271-359, 362-435`)

Order and side effects:
1. `@request_scoped` enters `request_scope()` (`tool.py:51-59`); each handler reads/new `request_id`; `SearchFilters.from_tool_args` pure (`tool.py:181, 284`); log start.
2. Await `web_search_service.search_and_extract` / `search_summaries` / `extract_single_page`.
3. On `SearchExecutionError`, `_search_failure_details` validates each `EngineOutcome` through `EngineOutcomeItem` (`tool.py:130-144`), returns `error_envelope("search_failed", ...)`; on other `Exception`, logs class chain and returns `internal_error` envelope (`tool.py:196-231, 292-328, 374-425`).
4. On success builds Markdown text, then `schemas.build_search_response`/`build_summary_response`/`build_page_content` (pydantic validation of status/count/extraction consistency, `schemas.py:149-174, 105-146, 235-299`); returns `ToolResult` (`tool.py:232-268` etc.).

Failure cases:
- **Before any state is saved:** no persistence; only logs/contextvar.
- **Death / after last save:** no save; next call starts fresh with new random request id (`observability.py:25-27`).
- **Partly applied write:** only log lines may be partially emitted; no persistent state.
- **Previous run same id:** ids are random 8-byte hex per call; contextvar resets in `finally` (`observability.py:56-64`).
- **Cancellation:** handlers catch `Exception`, not `CancelledError`; cancellation propagates; request_scope resets. A cancelled tool call returns no success envelope.
- **Two overlapping runs:** each call has its own contextvar/task; test `test_concurrent_tool_calls_have_distinct_correlated_request_ids` proves distinct ids; no shared mutable output state.

### U7 · `WebSearchService.aclose` and server cleanup (`service.py:313-317`, `server.py:60-62`)

Order:
1. `await self.searxng_client.aclose()` (`service.py:315`).
2. `await self.http_client.aclose()` (`service.py:316`).
3. `await self.browser.close()` (`service.py:317`).
4. Separately, `MixSearchService.cleanup()` only logs (`server.py:60-62`); kit `BaseMCPServer.run()` calls synchronous `cleanup()` in `finally` (`.venv/lib/python3.13/site-packages/mcp_service_kit/server.py:389-390`; `create_asgi_app` explicitly notes cleanup is not called automatically, kit line 313). Tests call `await service.aclose()` directly everywhere.

Failure cases:
- **Before/after saves:** no persistence.
- **Throw at step 1:** steps 2 and 3 are skipped (no `try/finally`).
- **Death:** OS closes sockets/process on exit; graceful shutdown does not close the new `SearxngClient` client at all through the production server path.
- **Cancellation:** cancellation during one await skips remaining closes.
- **Previous run same id / overlap:** none.
- See Minor finding F4.

### U8 · Compose deployment units (`docker/mcp/docker-compose.yml`, `docker/prod/docker-compose.yml`, `docker/searxng/settings.yml`)

Order and side effects:
1. Compose interpolation requires `SEARXNG_SECRET=${SEARXNG_SECRET:?...}` before creating services (`docker/mcp/docker-compose.yml:29`, prod `:27`).
2. `searxng` starts pinned digest with single-file read-only settings mount (`../searxng/settings.yml:/etc/searxng/settings.yml:ro`), caps dropped to `CHOWN/SETGID/SETUID`, no published port, json-file logging capped 10m×3 (`docker/mcp/docker-compose.yml:23-51`).
3. Verified from the local pinned image: entrypoint checks/chowns `/etc/searxng` and `/var/cache/searxng` inside the container (image dirs owned `searxng:searxng` 755, so no chown), `setup()` skips copying/sed if `/etc/searxng/settings.yml` exists, then execs Granian with image `GRANIAN_*` env and no `UWSGI_*`; `python` exists at `/usr/sbin/python` for the healthcheck.
4. Healthcheck polls `http://127.0.0.1:8080/healthz` (`docker/mcp/docker-compose.yml:40-45`); `mcp-mixsearch` waits `depends_on: condition: service_healthy` and gets `SEARXNG_BASE_URL=http://searxng:8080` (`:17-20`).
5. SearXNG `restart: unless-stopped`, MixSearch `restart: unless-stopped`.

Failure cases:
- **Before any state:** Compose config failure (missing secret) stops before containers start; no persisted data.
- **Death after startup:** SearXNG restarts (`unless-stopped`); MixSearch stays up returning `search_failed` after bounded retry, `/health` remains liveness; if MixSearch dies mid-request Docker restarts fresh process, in-flight call lost, no state. If SearXNG is unhealthy at startup, `depends_on: service_healthy` blocks MixSearch until SearXNG passes healthcheck or restarts.
- **Partly applied write:** no named volumes, no Valkey/Redis; settings file is read-only, so entrypoint cannot write it; no host write from container. (If the host `docker/searxng/settings.yml` path were missing, Docker would create a directory and entrypoint `check_file` would exit/restart-loop; the file is tracked in the repo.)
- **Previous run same project/container name:** fixed project `mcp-mixsearch` and container names `mcp-mixsearch`/`searxng` can recreate existing services, as R6 notes; live verification must use separate project/name/port (no demo record).
- **Cancellation/stop:** `docker compose down` stops containers; no data to flush.
- **Two overlapping Compose runs:** fixed project/container names collide/recreate; expected for local/prod, but live test isolation unrecorded.
- See findings F1/F2/F3.

### U9 · Live verification / manual demo consumer (`tests/test_live.py`, `docs/demos/...`)

Order: fixture constructs `WebSearchService`, yields, awaits `aclose()`; live tests perform real SearXNG search/extraction. No writes. Failure/cancel/death leaves no repository state. The required manual record (`docs/demos/2026-12-19-searxng-migration/README.md`) is absent from the diff (see F1).

---

## 2. Findings

### Major

**F1 — Required R7 manual/live verification record is missing from the delivered tree**
- **Severity:** Major
- **Location:** absence of `docs/demos/2026-12-19-searxng-migration/README.md` (diff contains no `docs/demos` changes; repo has only older demo folders); contract `docs/plans/2026-12-19-searxng-migration/plan.md:136-138` (R7), `phases/01-searxng-backend.md:97-104` (task 5.1).
- **Requirement / decision:** R7 (“search/extraction smoke evidence is in `docs/demos/2026-12-19-searxng-migration/`”), task 5.1, and R6’s live verification clause (`plan.md:131`).
- **Failure scenario:** the phase claims a working Compose/MCP deployment and 4.0.0/5.0.0 compatibility, but there is no committed record of the live run against a separate Compose project with overridden container names/port, no evidence that existing running services were untouched, no evidence that `settings.yml` keeps host ownership/container readability, no effective enabled-engine/shortcut-collision result, and no live MCP search/extraction smoke output. A runtime-only defect (e.g., healthcheck command/entrypoint behavior, engine configuration/shortcut collision, effective provider availability, mount ownership) would ship without a recorded check; also R7 requires the demo to explain setup, filter limits, diagnostics semantics, retryability change and migration pairing, which is currently absent.
- **Evidence:** R7 quote: “**when** complete, **then** … search/extraction smoke evidence is in `docs/demos/2026-12-19-searxng-migration/`”. Task 5.1 quote: “Record `docs/demos/2026-12-19-searxng-migration/README.md` with all `docs/demos/README.md` fields plus PR link, versions/digest, config findings and limitations.” `git diff --name-status` has no `docs/demos` entry; the only new ADR/doc commit adds `docs/adrs/0006...` and docs but no demo. Unit tests only inspect files and mock HTTP; they cannot verify the live container/image behavior.
- **How to expose:** add the demo record with the required fields (Result, Machine, Versions, Who ran it, Commands, Observations) plus PR link, versions/digest, config findings and limitations; run the separate-project/override-name/free-port Compose/MCP smoke and record search summaries, full extraction and single-page extraction. As a lightweight regression guard, add a test/CI check that the required demo file exists and contains the template headings, in addition to the live run itself.

### Minor

**F2 — Compose/settings tests omit the promised `UWSGI_*`/Granian assertion**
- **Severity:** Minor
- **Location:** `tests/test_docker_publish.py:107-127` (compose assertions) and `:130-148` (settings assertions); `docker/mcp/docker-compose.yml:23-51`; `docker/prod/docker-compose.yml:21-49`; `docker/searxng/settings.yml:1-43`.
- **Requirement / decision:** R6 (`plan.md:130`: “it runs Granian (`GRANIAN_*`; no ignored `UWSGI_*`)”); phase task 4.1 verification (`phases/01-searxng-backend.md:89-93`: “`test_docker_publish.py` asserts … no UWSGI”).
- **Failure scenario:** a future edit adds `UWSGI_WORKERS`/`UWSGI_THREADS` to the `searxng.environment` list (e.g., copied from the trial notes/issue #36) or changes worker env in a way the pinned image ignores. The image runs Granian and ignores `UWSGI_*`, so deployment silently runs the wrong worker configuration, and the suite still passes: `test_compose_deploys_pinned_private_searxng` only checks secret interpolation, `SEARXNG_BASE_URL`, image, mount, caps, healthcheck substring, logging, and no Valkey/Redis.
- **Evidence:** `tests/test_docker_publish.py:115-126` has no assertion over environment keys/values for `UWSGI_` or `GRANIAN_`; `tests/test_docker_publish.py:130-148` only parses settings fields. (The pinned image itself was verified to have `GRANIAN_*` and no `UWSGI_*`; the gap is the promised verification/regression test, not the current file content.)
- **How to expose:** smallest check: iterate `searxng["environment"]` and assert no entry starts with `UWSGI_` (and optionally assert any expected `GRANIAN_*`/no extra worker keys), and similarly assert `settings.yml` has no `UWSGI`/worker overrides; add this assertion to `test_compose_deploys_pinned_private_searxng`.

**F3 — Trial engine set is not pinned by the settings test**
- **Severity:** Minor
- **Location:** `tests/test_docker_publish.py:130-148`; `docker/searxng/settings.yml:26-43`.
- **Requirement / decision:** R6 (`plan.md:129`: “trial settings are kept with `inactive:false` for startpage/mojeek/github code”), D7, notes.md#d7.
- **Failure scenario:** dropping an entry such as `qwant`, `bing`, `yahoo`, `wikipedia`, `wikidata`, `arxiv`, `github`, `hackernews`, `stackexchange`, `pypi` or `docker hub`, or setting `disabled: true` on them, still passes `test_searxng_settings_enable_json_and_effective_trial_engines`; that test only checks `startpage`, `mojeek`, `github code` inactive flags plus `ahmia`/`torch` disabled. SearXNG then searches fewer providers than the trial set claimed by R6/D7 with no test failure.
- **Evidence:** `tests/test_docker_publish.py:141-146` checks only `("startpage", "mojeek", "github code")`, `ahmia`, and `torch`; the trial list in `notes.md:123-126`/`plan.md:74` has 15 enabled engines.
- **How to expose:** assert that `{item["name"] for item in settings["engines"]}` contains the full trial engine list with `disabled is False` for those entries and that `ahmia`/`torch` remain disabled; also verify no duplicate active shortcuts as noted in the live-check clause (or keep the shortcut check in the live demo).

**F4 — Production shutdown never calls `WebSearchService.aclose()`, and sequential closes can skip remaining resources**
- **Severity:** Minor
- **Location:** `server.py:60-62`; `features/web_search/service.py:313-317`; kit `BaseMCPServer.run` finally calls synchronous `service.cleanup()` (`.venv/lib/python3.13/site-packages/mcp_service_kit/server.py:389-390`; `create_asgi_app` notes cleanup is not called automatically, kit `:313`).
- **Requirement / decision:** D4 (`plan.md:169-171`: separate client with “config timeout, test injection and `aclose()`”), phase task 2.2 (“close the SearXNG client in `aclose()`”), F4 lifecycle.
- **Failure scenario:** after a normal HTTP/stdio server shutdown, `MixSearchService.cleanup()` only logs; `WebSearchService.aclose()` is invoked directly only by tests, so the new `SearxngClient`’s `httpx.AsyncClient` (and the guarded `http_client`/browser) is never closed through the server lifecycle; resources remain open until process exit. If `searxng_client.aclose()` raises in `aclose()`, the subsequent `await self.http_client.aclose()` and `await self.browser.close()` are skipped because there is no `try/finally`. Existing tests each call `await service.aclose()` manually (e.g., `tests/test_service.py:65-66`, `tests/test_search_reliability.py:157`, `tests/test_live.py:19-20`), so they cannot catch the production cleanup gap or a failing first close.
- **Evidence:** `server.py:60-62` contains only `logger.info(...)`; `service.py:315-317` has three sequential awaits with no `try/finally`; kit server invokes `self.service.cleanup()` in `finally` at `server.py:389-390`.
- **How to expose:** add a test that constructs the service-backed server/service, invokes cleanup/shutdown, and asserts the clients’ `aclose()`/`close()` are called (for example with a spy fake whose first `aclose` raises, verifying the remaining closes still run), and wire asynchronous closure into the kit lifecycle (or a properly scheduled cleanup) rather than leaving `aclose()` test-only.

**F5 — Injected `searxng_http_client` can follow redirects because `follow_redirects=False` is only enforced when `SearxngClient` creates its own client**
- **Severity:** Minor
- **Location:** `features/web_search/searxng.py:186-205`; `features/web_search/service.py:163-164, 201-205`.
- **Requirement / decision:** R4 (`plan.md:114`: “does not follow redirects (`follow_redirects=False`)” and “a 3xx/non-200 response … is classified as a non-retryable `unexpected_response` endpoint failure with observed `upstream_status` and never followed”); D4 (`plan.md:169-171`).
- **Failure scenario:** a caller constructs `WebSearchService(..., searxng_http_client=client)` or `SearxngClient(..., http_client=client)` with an injected `httpx.AsyncClient(follow_redirects=True)` (for example, a reused client whose default differs, since the constructor accepts any client and the parameter is public on the service). SearXNG responds `302` with `Location: http://...`; httpx resolves `follow_redirects` from the injected client default (`httpx/_client.py:904-908`) and follows it (`:991-995`), returning the redirect target’s `200` JSON. `SearxngClient.search` sees status 200, never hits the `300 <= status < 400` branch (`searxng.py:204-205`), and returns results from the redirect target instead of raising non-retryable `unexpected_response` with `upstream_status=302`. The existing redirect test passes a client explicitly constructed with `follow_redirects=False` (`tests/test_searxng.py:207`), so it does not cover this injection.
- **Evidence:** `SearxngClient.__init__` only sets `follow_redirects=False` in the `httpx.AsyncClient(...)` fallback (`searxng.py:195-197`); `search()` calls `self._client.get(...)` without `follow_redirects=False` (`searxng.py:201-203`); httpx behavior verified in `httpx/_client.py:904-908` and `:991-995`.
- **How to expose:** smallest check: pass `follow_redirects=False` explicitly to `self._client.get(...)` (or validate/normalize the injected client) and add a test that injects an `httpx.AsyncClient(follow_redirects=True)` and asserts a single request, `SearchEngineUnexpectedResponseError` with `upstream_status=302`, and no `Location` fetch.

**F6 — Advertised-schema test was weakened for the unchanged R5 contract**
- **Severity:** Minor
- **Location:** `tests/test_structured_output.py:821-847` (and diff-removed assertions in the real-service extraction tests, e.g. around `test_real_service_extraction_states_and_preserved_error` and `test_real_service_include_content_false_is_not_requested`).
- **Requirement / decision:** R5 (`plan.md:121`: “names, arguments, output schema fields/enums and error envelopes remain valid”); phase task 3.2 verification (“contract/example/version tests pass”).
- **Failure scenario:** a future schema edit that drops required `results`/`total_results`/`query` fields, removes `fetch_status`/`error_code` from `SearchResultItem` required fields, widens/changes the `error_code` or `fetch_status`/`status` enums, or stops rejecting malformed outcome objects would pass `test_advertised_schema_requires_fields_and_rejects_unknown_enums`: it now checks only that `SearchResponse.required` contains the five top-level names and that `status: "garbage"` fails. The removed schema assertions were not failing on the current schema (`schemas.py` is unchanged in this diff), so this is currently only lost regression coverage, not a present schema mismatch.
- **Evidence:** diff removes assertions for `SearchResultItem.required`, `status`/`fetch_status`/`error_code` enum sets, missing-field validation, and malformed `engine_outcomes` rejection; current test lines `821-847` contain only the top-level required check and status garbage check. Contract examples (`tests/test_contract_doc_examples.py:45-57`) validate example payloads but do not prove required/enum constraints if fields become optional or enums widen.
- **How to expose:** restore the removed assertions against the current `schemas` models (they should pass now), or add an explicit schema-shape test asserting required fields, enum sets, `additionalProperties: false` rejection, and missing required-field failures.

### Nits

- `features/web_search/searxng.py:76-79` — `publishedDate=""` (“empty”) falls back to legacy `pubdate` (and whitespace-only is treated as empty) while R1 says empty/absent/null → null and notes says `publishedDate` is preferred; the codified test is `tests/test_searxng.py:55-66` — clarify whether blank `publishedDate` should force null or fall back to `pubdate`.
- `features/web_search/searxng.py:62-70` — `engines` is deduplicated and empty strings are dropped rather than preserving SearXNG’s list verbatim; acceptable if SearXNG emits unique non-empty names, but differs from R1’s “preserves SearXNG `engines`”.
- `features/web_search/searxng.py:92-94` — `unresponsive_engines: null` is accepted as `[]` while the plan assumption says a malformed field fails the payload; `tests/test_searxng.py:119` codifies `None -> []`, so confirm null vs absent is intended.
- `features/web_search/searxng.py:41-59` + `features/web_search/row_validation.py:37-38` — a row with `url: null`/missing url is normalized to `SearchResult(url="")` with `malformed_count=0` and only rejected later as `missing_url`, whereas `url: 123` counts as malformed; external outcome is still `invalid_result`, but raw/malformed log counts differ.
- `config.py:47-63` — validation accepts `http://host\x00` (NUL/control characters) and `http://host:`; NUL passes startup validation and then every search fails at `httpx.Request` with `InvalidURL` (classified execution_failed and retried twice) instead of failing at config load; existing invalid-URL tests (`tests/test_service.py:472-486`) do not cover non-printable characters.
- `features/web_search/searxng.py:207-208` — the non-200 2xx branch has no test (tests cover 302, 503, 200); a regression that accepts `201` with JSON results as success would not be caught; smallest check is a 204/201 response expecting `unexpected_response` with `upstream_status`.
- `features/web_search/service.py:327-349` — `rejected_count` omits valid rows beyond the `limit + 10` lookahead slice (e.g., 40 valid rows, limit 1, candidates 11, accepted 1 logs `rejected=10` although 29 valid rows were never considered); log-only metric, but D8 asks for safe rejected/malformed counts.
- `docs/compatibility.md:81-86, 145-147` — historical 4.0.0/3.0.0 sections still mention DDGS/Brave/RRF; acceptable because task 3.2 explicitly exempts historical entries, but noted so the exemption is deliberate.
- `tests/_protocol_support.py:66-75` — the `service_crash` query branch is now unused after the protocol test that invoked it was removed; dead fixture path, harmless.
- `docs/plans/2026-12-19-searxng-migration/plan.md:137` — PR linkage (`Closes #36`, `Related: #35`) and the demo’s PR link cannot be verified from this diff (no PR artifact/commit in range); verify when opening the PR.

---

## 3. Failure-lens verdict by requested category

- **Failure before any state is first saved:** no persistent state exists; all failures leave clean local state and a fresh run starts normally (U1–U9).
- **Death after the last save but before completion:** no saves in the application; search resolution/extraction results are in-memory only; a restart repeats read-only requests; Compose services restart cleanly with no named volumes/Valkey.
- **Write that partly applied:** no application writes. The only in-memory mutation is request-local extraction result mutation; cancellation/BaseException discards the request. Compose/settings are read-only mounts.
- **Previous run left under the same key or id:** no persistent keys/ids; `request_id` is per-call random context state reset in `finally`; only cross-request memo is pre-existing `URLGuard._cache` (60 s TTL) shared safely in the event loop.
- **Cancellation, including while paused/waiting:** retry sleep and `asyncio.wait_for` cancellation propagate as `CancelledError` (not caught by `except Exception`/`TimeoutError`); `_resolve_rows` cancels and awaits child tasks on BaseException/timeout; httpx closes its response on cancellation; contextvars reset in `finally`; `aclose()` sequential awaits can skip later closes (F4).
- **Two runs overlapping:** search tasks share only `SearxngClient`/`httpx.AsyncClient` connection pool, `ProviderURLResolver._semaphore`, and `URLGuard._cache`; each call has local attempt/outcome/result state and contextvars; concurrent tool test verifies distinct request IDs. Fixed Compose project/container names collide if local/prod files are used, as documented; live verification must use a separate project/name/port (F1).
