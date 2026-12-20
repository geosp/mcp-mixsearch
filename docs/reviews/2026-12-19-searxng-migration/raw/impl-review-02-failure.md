# Implementation review — SearXNG migration phase 01 — failure lens (round 02)

Reviewed diff: `git -C /home/geo/develop/projects/mcp-mixsearch diff 566707abe1b1ef2636356e4fd96bb87e1b502b44..62f7df2` (resolved head `62f7df29fe3fd0f14aaecf07cbcdb953d83259cf`).

Context diff read: `git -C /home/geo/develop/projects/mcp-mixsearch diff d0313794e678716d170bc81f96b506809b151bfe..62f7df29fe3fd0f14aaecf07cbcdb953d83259cf` (used only for context; no Blocker/Major found outside the review diff).

Contract read: `docs/plans/2026-12-19-searxng-migration/plan.md`, `phases/01-searxng-backend.md`, `notes.md`, `AGENTS.md`, `CLAUDE.md`.

Checks run on reviewed commit `62f7df2`: `uv run pytest -q` → **438 passed, 2 skipped, 4 deselected**; `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, `uv run .agents/sync_agents.py --check` all pass.

Already-decided items I5 and I20 were not re-raised. The review diff is essentially stateless: no persistent writes, queues, jobs or durable keys exist in the changed path; every retry/fresh run repeats a read-only search. The findings below are residual/edge issues introduced or left by this diff, not data-loss defects.

---

## 1. Long-running units — await/side-effect order and crash/retry/resume analysis

### U1 · Config load and validation (`config.py:16-70`, `service.py:155-205`)

Order and side effects:
1. `WebSearchConfig()` reads env via pydantic-settings (`config.py:16-24`).
2. `_validate_searxng_base_url` runs synchronously (`config.py:44-70`): `strip()`; reject `?`/`#`, whitespace, ASCII controls (`ord < 32` or `127`); `urlsplit` and `parts.port`; reject netloc ending in `:`; require http/https scheme, host, no userinfo; trim trailing slash; rebuild with `urlunsplit`.
3. `MixSearchService.__init__` constructs `WebSearchService(config.web_search)` (`server.py:33-35`).
4. `WebSearchService.__init__` builds `URLGuard`, guarded `http_client`, `BrowserManager`, `ContentExtractor`, `ProviderURLResolver`, `SearxngClient` (`service.py:175-205`). No awaits or persistent writes; `UserAgent()` and `httpx.AsyncClient` constructors only.

Failure cases:
- Before any state is saved: nothing saved; validation error aborts process startup (`ValidationError`).
- Death after last save / before completion: no save; restart re-reads env.
- Partly applied write: none (pure validation).
- Previous run same key/id: none.
- Cancellation: synchronous; not applicable.
- Two overlapping runs: independent processes/configs; no shared state.
- Residual: the control-character check does not reject C1 controls (`U+0080`–`U+009F`) or zero-width format characters (`U+200B`); see Finding 1.

### U2 · `SearxngClient.search` (`features/web_search/searxng.py:199-216`)

Order and side effects:
1. Build params `{"q": query, "format": "json", **filters.searxng_params()}` (`searxng.py:200`; filter helpers `filters.py:95-124` are pure regex/map operations).
2. `await self._client.get(f"{self.base_url}/search", params=params, timeout=self.timeout, follow_redirects=False)` (`searxng.py:201-206`). One outbound read-only GET. `follow_redirects=False` is now explicitly per-request, so it overrides an injected client's default (`httpx/_client.py:1619-1623`); the async redirect branch only follows when `follow_redirects` is true (`httpx/_client.py:1707-1711`).
3. Redirect status 3xx raises `SearchEngineUnexpectedResponseError(upstream_status=...)` (`searxng.py:207-208`); `raise_for_status()` handles 4xx/5xx (`:209`); non-200 2xx raises unexpected with observed status (`:210-211`).
4. `response.json()` (catching `ValueError`, which includes JSON/Unicode decode errors) (`:212-215`) then pure `parse_searxng_response` (`:216`; `parse_unresponsive_engines` `:89-108`; `normalize_result` `:50-86`; `parse_searxng_response` `:111-134`).

Failure cases:
- Before any state is saved: no persistence; a throw leaves only locals.
- Death after last save / before completion: no save; a fresh process repeats the idempotent GET.
- Partly applied write: none; the only external effect is the read-only GET. Response is read before return (`get` is non-streaming; `httpx/_client.py:1635-1639`).
- Previous run same key/id: none; request is per call.
- Cancellation: `CancelledError` (BaseException) propagates; httpx closes the response on BaseException in send/auth/redirect cleanup (`httpx/_client.py:1641-1643`, `1673-1675`, `1713-1715`). No stale state.
- Two overlapping runs: shared `httpx.AsyncClient` supports concurrent sends; each caller has its own response/request; per-request redirect override makes the redirect guarantee independent of client defaults. Verified by `tests/test_searxng.py:302-318`.
- Edge: if `SEARXNG_BASE_URL` contains a C1/zero-width host character accepted by U1, httpx raises `InvalidURL` before sending (see Finding 1).

### U3 · `WebSearchService._run_searxng` retry/deadline loop (`features/web_search/service.py:451-582`)

Order and side effects:
1. `request_id`/`started`; `search_once` awaits `self.searxng_client.search` and maps an inner `TimeoutError` to `_EngineRaisedTimeout` (`service.py:458-462`).
2. `deadline = time.monotonic() + self.searxng_timeout` (`:464`).
3. Loop `attempts < retry_max_attempts` (`:469`): increment attempts, compute `remaining`; if `<= 0` mark timeout and break (`:471-475`); log start (`:477-482`); `await asyncio.wait_for(search_once(), remaining)` (`:484`); accept only a `SearxngResponse` and break on success (`:485-490`).
4. On `TimeoutError`: set `last_info` timeout, `deadline_timed_out=True`, `response=None`, break (`:491-503`). No retry.
5. On `Exception`: classify via `classify_engine_error` (`:504-506`; `service.py:106-152`), log class chain only (`:507-517`), set `response=None`; if retryable non-timeout and attempts remain (`:519-523`), compute `raw_delay` from `retry_after_seconds` or exponential base (`:524-528`), cap with `delay = min(raw_delay, self.retry_max_delay_seconds)` (`:529`), require `delay + MIN_RETRY_ATTEMPT_SECONDS <= remaining_after` (`:530-531`), log and `await asyncio.sleep(delay)` (`:532-540`), then continue; else break (`:541`).
6. If `response is None`: default `last_info`; emit timeout or error `EngineOutcome` with observed upstream status/retryability (`:543-581`); else return `(response, None)` (`:582`).

Failure cases:
- Before any state saved: all loop state (`attempts`, `last_info`, `deadline`, `response`, `deadline_timed_out`) is coroutine-local; nothing persisted.
- Death after last save / before completion: no save; fresh process repeats the read-only GET with a full timeout.
- Partly applied write: none; only awaited side effects are the GET and the retry sleep.
- Previous run same key/id: none; no cached failure/backoff state; `request_id` is per-call context-local (`observability.py:25-32,56-64`).
- Cancellation: during `wait_for` it cancels the inner request (httpx closes response) and propagates; during `await asyncio.sleep(delay)` it propagates. Neither `except TimeoutError` nor `except Exception` catches `CancelledError`, so no retry or half-finished loop continues.
- Two overlapping runs: shared `searxng_client` and immutable `NO_FALLBACK` (`service.py:62`; `models.py:111-112` returns a fresh dict from `to_dict`) are not mutated; loop state is per task. Instance retry fields are read-only during requests.
- Note: the diff now caps `Retry-After` as well as backoff at `retry_max_delay_seconds`; see Finding 2 and Nit 2.

### U4 · `WebSearchService._search`, bounded resolution, dedupe (`features/web_search/service.py:323-449`)

Order and side effects:
1. `request_id = current_request_id()`; `await self._run_searxng(...)` (`service.py:326-327`). If response is `None`, raise `SearchExecutionError("all_engines_failed", [failure], NO_FALLBACK, request_id)` (`:328-330`).
2. `validate_rows(response.results)` pure (`:331`; `row_validation.py:57-72`, `rejection_reason:34-54`); slice `candidates = valid_rows[: filters.limit + RESOLUTION_LOOKAHEAD]` (`:332`; `RESOLUTION_LOOKAHEAD=10` at `:56`).
3. `await self._resolve_rows(candidates, probe_budget=[len(candidates)])` (`:334-336`). Inside `_resolve_rows`: filter rows via `resolver.needs_network_probe` (`:397-401`; pure `url_safety.py:289-294`), decrement the per-request `probe_budget` list for probe rows (`:402-405`), create tasks in ranked order (`:409`), `await asyncio.wait(tasks, timeout=self.url_resolution_timeout)` (`:411`); on BaseException cancel all tasks, await gather, re-raise (`:412-416`); on timeout cancel pending and gather (`:418-421`); collect completed results in task order (`:422-436`). Each `_resolve_one` awaits `resolver.resolve(url)` (`:438-449`); `ProviderURLResolver.resolve` validates and runs `await self._guard.check` (`url_safety.py:304-313, 321, 346`; `URLGuard.check` DNS/cache at `:86-136`), uses shared `self._semaphore` (`:193,323`), `asyncio.timeout` (`:324`) and `await self._http.stream(... follow_redirects=False)` (`:325-329`), with redirect handling (`:335-352`).
4. `deduped = dedupe_results(accepted)` pure (`:337`; `row_validation.py:112-134`), results truncated to `filters.limit` (`:338`).
5. Compute counts and log safe metadata (`:339-359`), including `skipped_beyond_window = max(0, len(valid_rows)-len(candidates))`.
6. Choose primary `SearXNG` outcome (`:360-373`): success with returned count, empty for zero raw rows, error/timeout for resolution timeout with candidates, else error/invalid_result; append `unresponsive_outcomes` (`:374`; `searxng.py:167-180`); `succeeded` check and `SearchExecutionError` when none (`:375-377`); status `partial`/`success`/`empty` and return (`:378-389`).

Failure cases:
- Before any state saved: no persistence; validation/dedupe/logging are pure; a throw before resolution writes nothing.
- Death after last save / before completion: no save; resolved rows are in-memory only; fresh run repeats search and resolution. Resolution probes are read-only guarded GETs.
- Partly applied write: no persistent write; in-memory accepted lists are request-local. Cancellation during wait cancels and awaits tasks (`:412-416`); timeout cancels pending (`:418-421`); per-row exceptions are isolated (`_resolve_one` catches `URLResolutionTimeout`, `UnsafeURLError`, and other `Exception` at `:443-448`). No tasks remain running on cancellation.
- Previous run same key/id: no stored rows/keys. Cross-request shared state is pre-existing `URLGuard._cache` (`url_safety.py:120-136`; 60 s TTL, cleared at `CACHE_MAX_HOSTS` `:133-135`) and `ProviderURLResolver._semaphore` (`:193,323`); safe in the single-threaded event loop; stale cache verdict up to 60 s is the documented DNS-rebinding limitation (`url_safety.py:10`).
- Two overlapping runs: shared resolver semaphore/cache and guarded HTTP client; each run has its own task list, `probe_budget` list, accepted list, and outcome list. `probe_budget=[len(candidates)]` is freshly allocated per call, so it cannot leak between runs; all candidate probe rows within the `limit+10` lookahead are eligible as required by D8.
- Lookahead/resolution order: tasks are collected in creation order, so later-completing rows cannot reorder results; new test `tests/test_service.py:753-765` verifies this.

### U5 · Search/extraction consumers (`service.py:210-311, 584-641`)

Order and side effects:
1. `search_and_extract`/`search_summaries` enter `request_scope()` (`service.py:218`, `:252`; `observability.py:56-64`), log, `await self._search(...)` (`:228`, `:262`).
2. For `search_and_extract` with `include_content`: `await self._extract_content_concurrent(results, ...)` (`:230-231`, `:584-641`): create semaphore (`:588`), `await asyncio.gather` over per-result tasks (`:639-641`); each task `async with semaphore` (`:594`), `result_index_scope(index)` (`:596`; `observability.py:39-45`), `await self.extractor.extract(url, max_length)` (`:597`; extraction helper: guard `extraction.py:125`, `await self._http.get` `:189`, optional browser `:130`, `await asyncio.to_thread` `:291`/`:346`, browser page context `browser.py:55-65`), then mutate request-local `SearchResult` (`service.py:598-613`) or set error state on `Exception` (`:622-629`).
3. Log completion; build response dict; `request_scope` resets contextvar in `finally` (`observability.py:56-64`). `search_summaries` skips extraction.

Failure cases:
- No persistence; results are request-local and fresh per call.
- Death after last save: no save; fresh run repeats search/extraction; extraction side effects are read-only fetches.
- Partly applied write: only in-memory mutations on request-local `SearchResult`s; cancellation discards the whole request (inner handler catches `Exception`, not `CancelledError`).
- Previous run same key/id: none; contextvars reset in `finally` (`observability.py:39-45,56-64`); concurrent tasks inherit isolated context values; concurrent request-id test covers isolation.
- Cancellation: propagates through gather; request_scope resets; child tasks are cancelled by asyncio gather semantics. Browser page context closes in `finally` (`browser.py:60-65`); lazy browser startup is guarded by `self._lock` (`browser.py:36-53`).
- Two overlapping runs: each has its own result list/semaphore; shared extractor/browser/http guard retain pre-existing concurrency behavior; no new shared mutable state in this diff.

### U6 · `WebSearchService.aclose` (`service.py:313-321`)

Order and side effects:
1. Outer `try`: `await self.searxng_client.aclose()` → `SearxngClient.aclose` awaits `self._client.aclose()` (`searxng.py:218-219`; closing the AsyncClient).
2. `finally`: inner `try`: `await self.http_client.aclose()`.
3. Inner `finally`: `await self.browser.close()` → BrowserManager acquires `self._lock`, closes browser, stops Playwright, clears fields (`browser.py:67-75`).

Failure cases:
- Throw at step 1: steps 2 and 3 still run (`try/finally`); verified by `tests/test_service.py:719-750`. Exception from step 1 propagates if later closes succeed.
- Throw at step 2: step 3 still runs (nested `finally`); if step 2 also raises, it replaces step 1 as the active exception (implicit __context__ chain); Nit 3 notes lack of direct test for this.
- Cancellation: if cancelled during step 1, finally still awaits steps 2/3 unless cancelled again; no persistence.
- Death: OS closes sockets; production still never calls `aclose()` through the server lifecycle (`server.py:60-62` only logs; kit cleanup is synchronous) — I5 accepted as pre-existing/out of phase scope.
- Two overlapping runs: closing while a search is active can make an in-flight request fail against a closed client; `classify_engine_error` would return retryable `execution_failed`/network and retry once against the closed client, then return `search_failed`. Production does not invoke `aclose` during service lifetime (I5), and tests close after requests; no persistent state.
- Test nit: `test_aclose_attempts_remaining_closes_when_first_raises` replaces the service's original `mock_client` without closing it; see Nit 3.

### U7 · Test and live-verification consumers changed in the diff

- `tests/test_service.py:524-765` new tests; `tests/test_searxng.py:168-318`; `tests/test_search_reliability.py:44-58,172-194`; `tests/conftest.py:148-194`; `tests/test_docker_publish.py:128-170`; `tests/test_structured_output.py:820-935`; `tests/test_live.py:31-43`. No persistent writes. Failures are test failures only. New timing tests use bounded fake sleeps/timeouts; `test_default_wiring...` closes injected and guarded clients; monkeypatched `asyncio.sleep` is restored by pytest monkeypatch (`test_service.py:697`).
- `test_live.py` is skipped by default (`pytestmark = pytest.mark.live`, `test_live.py:13`); when run it performs real network extraction and now requires at least one `fetch_status == "success"` row with non-empty content/preview and word_count > 0 (`:37-43`). External site blocking could make a live run fail even when code is correct, but the demo record documents a passing run on commit `6d438c2`.
- `tests/test_docker_publish.py` only reads repository files and YAML; no writes. Its new assertions are read-only.
- `docs/demos/2026-12-19-searxng-migration/README.md`, plan/notes/reviews additions are static documentation; no runtime state.
- `docs/plans/2026-12-19-searxng-migration/notes.md:43` contains a stray `X`; see Nit 2.

### U8 · Compose/deployment (not changed in the review diff; context only)

No Blocker/Major found in the context diff. Compose merges are separate commits before the review range; the live demo records separate project/container names/port, health `OK`, host ownership unchanged, and teardown without touching the pre-existing service.

---

## 2. Findings

### 1. Minor — Config validation still accepts non-ASCII control/zero-width host characters that make every search fail retried as `execution_failed`

- **Location:** `config.py:47-70` (validator at `:52`), runtime path `features/web_search/service.py:106-152` (`classify_engine_error` fallback `:150-152`), `features/web_search/searxng.py:201-206`.
- **Requirement/decision:** D5 (`plan.md:173-178`: `SEARXNG_BASE_URL` validation), R5 config migration, and the stated fix for I19 in `docs/plans/.../reviews.md:94` (“config validation rejects control/non-printable chars”).
- **Concrete failure scenario:** Set `SEARXNG_BASE_URL=http://host\x80` (C1 control U+0080) or `http://host\u200b` (zero-width space). `WebSearchConfig()` accepts it: verified `WebSearchConfig(searxng_base_url='http://host\\x80')` returns unchanged `searxng_base_url`. On the first search, `httpx.Request("GET", "http://host\x80/search")` raises `httpx.InvalidURL: Invalid IDNA hostname`. `httpx.InvalidURL` derives from `Exception`, not `httpx.HTTPError`/`OSError`, so `classify_engine_error` falls through to `_EngineErrorInfo("execution_failed", True)` (`service.py:150-152`); the retry loop issues a second doomed attempt, and the tool returns `search_failed` with `execution_failed`, `retryable=true` instead of failing startup validation. Verified with `uv run python` against the reviewed tree.
- **Evidence:** `config.py:52` only checks `ch.isspace() or ord(ch) < 32 or ord(ch) == 127`; `U+0080` (ord 128), `U+009F`, and `U+200B` (category Cf) fail none of those; `urlsplit` accepts them and httpx 0.28.1 `InvalidURL.__mro__` is `['InvalidURL', 'Exception', 'BaseException', 'object']`; `tests/test_service.py:460-474` only covers `\x00`, `\x7f`, trailing colon, etc.
- **How to expose:** Add invalid-URL cases `"http://host\x80"`, `"http://host\u009f"`, `"http://host\u200b"` to `test_config_rejects_invalid_searxng_urls` and broaden the validator to reject Unicode control/format categories (for example `unicodedata.category(ch)` in `Cc`/`Cf`/`Cs` plus `_has_unsafe_chars`-style checks, or validate the host through IDNA/host validation). Optionally classify `httpx.InvalidURL` as non-retryable if one escapes config.

### 2. Minor — `Retry-After` is now capped at `retry_max_delay_seconds` while the public contract still says it is honored; a server asking for a long backoff is retried early

- **Location:** `features/web_search/service.py:59` (`RETRY_MAX_DELAY_SECONDS = 5.0`), `service.py:524-529` (new `delay = min(raw_delay, self.retry_max_delay_seconds)`), docs `docs/tool-contract.md:82-83` and `:105`, `docs/compatibility.md:81-83`.
- **Requirement/decision:** R3 (`plan.md:106`: “at most two attempts with capped backoff/`Retry-After` apply”), D6 (`plan.md:180-184`), and the public HTTP-error semantics in `docs/tool-contract.md:105` (“`Retry-After` honored for retryable 5xx/408”).
- **Concrete failure scenario:** Configure `SEARXNG_TIMEOUT_SECONDS=60` (allowed >0) and SearXNG returns `503` or `429` with `Retry-After: 60`. Before this fix, `delay = 60` exceeded `remaining_after` and no retry occurred. After this diff, `delay = min(60, 5.0) = 5.0`, `5.0 + 0.05 <= remaining_after (~60)` is true, and the service retries after 5 seconds, before the upstream-requested 60-second backoff. The plan’s R3 wording supports a cap, and `test_service.py:685-716` pins `10 -> 5`, but `docs/tool-contract.md:105` still promises `Retry-After` is honored without mentioning the 5-second cap (while `docs/compatibility.md:81-83` describes the 4.0.0 behavior as clipping only to the engine deadline).
- **Evidence:** `service.py:524-529` caps both branches with `min(raw_delay, self.retry_max_delay_seconds)`; `tests/test_service.py:687-708` asserts `(10.0, 5.0)` with a monkeypatched sleep; `tool-contract.md:105` has the stale “honored” wording.
- **How to expose:** Update the contract line to state `Retry-After` is honored up to the max retry delay and remaining deadline (and reconcile the compatibility wording), or, if full server `Retry-After` respect is intended, cap only exponential backoff and leave `Retry-After` subject only to the remaining deadline; add a test with `Retry-After: 30`, timeout 15/60 asserting the chosen delay and documentation-consistent outcome.

### 3. Minor — Docker test forbids all `GRANIAN_*` environment entries even though the plan/notes document Granian settings as valid

- **Location:** `tests/test_docker_publish.py:128-131`; contract `plan.md:130` (R6: “it runs Granian (`GRANIAN_*`; no ignored `UWSGI_*`)”), `plan.md:186-190` (D7: “Granian env (no ignored `UWSGI_*`)”), `notes.md:111-116,133-135` (“env `GRANIAN_PROCESS_NAME`, ..., `GRANIAN_BLOCKING_THREADS=4`, ...”; “Granian env verified against the pinned image (e.g. `GRANIAN_BLOCKING_THREADS=4`; no `UWSGI_*`/extra workers)”).
- **Requirement/decision:** R6, D7, phase task 4.1 verification.
- **Concrete failure scenario:** An engineer follows `notes.md#d7` and adds `GRANIAN_BLOCKING_THREADS=4` (or `GRANIAN_WORKERS_KILL_TIMEOUT`, etc.) to the `searxng.environment` list in either Compose file as the documented verified Granian setting. The new assertion `assert not key.startswith("GRANIAN_")` fails even though the configuration matches the plan’s Granian guidance (only ignored `UWSGI_*`/extra workers are prohibited). Current Compose files contain no `GRANIAN_*` keys, so this is a test-contract mismatch rather than a current runtime defect.
- **Evidence:** `tests/test_docker_publish.py:128-131` checks `assert not key.startswith("GRANIAN_")`; `notes.md:112-115` lists the image’s `GRANIAN_*` env and `:133-134` gives `GRANIAN_BLOCKING_THREADS=4` as an example; `plan.md:130` says `GRANIAN_*` (no ignored `UWSGI_*`).
- **How to expose:** Restrict the test to `assert not key.startswith("UWSGI_")` and, if needed, assert no extra-worker override (for example no `GRANIAN_WORKERS`/worker-count change) while allowing documented Granian defaults/tuning; or explicitly document in the plan/notes that Compose must not set any `GRANIAN_*` key if that is the intended invariant.

### Nits

- `tests/test_search_reliability.py:172-194` with `tests/conftest.py:167-168`: after `make_service` zeroes `retry_max_delay_seconds`, `retry_after=10` becomes `delay=min(10, 0)=0` and the 0.05 s timeout equals `MIN_RETRY_ATTEMPT_SECONDS`, so the test named “retry_after_larger_than_deadline” no longer exercises its stated premise and the removed “Retrying search engine” log assertion leaves only the boundary check; set `retry_max_delay_seconds=5.0` and a timeout clearly above `MIN_RETRY_ATTEMPT_SECONDS` (for example 1.0 s) to pin the clip-to-deadline path.
- `docs/plans/2026-12-19-searxng-migration/notes.md:43`: stray `X` line between the reason-mapping bullet and “Top-level status uses existing rules”; remove it.
- `tests/test_service.py:741-746`: `test_aclose_attempts_remaining_closes_when_first_raises` overwrites `service.http_client` (and backend/browser) created by `make_service` without closing the original `mock_client` AsyncClient, and only exercises the first close raising; close the original client or construct the service directly, and add a case where `http_client.aclose()` raises to prove `browser.close()` still runs.
- `tests/test_service.py:697`: `monkeypatch.setattr("features.web_search.service.asyncio.sleep", fake_sleep)` replaces the process-global `asyncio.sleep` attribute for the test duration; safe for this sequential test but could affect unrelated background tasks—prefer monkeypatching a service-local sleep helper or patching only the service module symbol if it is factored.
- `tests/test_docker_publish.py:132`: asserts the healthcheck contains `urllib.request.urlopen` but does not run `docker compose config`/schema validation; the live demo covers compose startup, so this is a marginal guard for future YAML/compose errors.
