# Design review 02 · codebase fit

Plan: `docs/plans/2026-12-17-structured-search-failure-semantics/plan.md` at `39952dad5a1ec7821865be4094b10e69f4c0bcfa`
Phase reviewed: `phases/01-failure-semantics.md`
Scope: claims about the repository, reuse, project rules, ADRs, and task/scenario delivery.

## Verified claims and baseline

- Existing code matches the plan's baseline: `SearchEngine` has only `name` and `search` (`features/web_search/engines.py:36-41`); real engines match the capability table (`BraveApiEngine` web/news, `DdgsEngine` all four sources, `DuckDuckGoHtmlEngine` web, `BraveBrowserEngine` web); `SearchResponse`/`SummaryResponse` currently type `status` and `fetch_status` as plain strings (`features/web_search/schemas.py:18-60`); the builders, `error_envelope`, `_run_engine`, `_multi_engine_search`, `_extract_content_concurrent`, `URLGuard`, `UnsafeURLError`, the three tool names, and `/health` exist as described.
- The protocol fixture does have the reported free-port race and fixed `time.sleep(0.2)` teardown (`tests/test_protocol_compliance.py:39-44, 66-93`), and `tests/_protocol_support.py` uses `ProtocolFakeService` rather than a real service.
- `uv.lock` currently resolves `mcp-service-kit` v0.4.0 and `uvicorn` 0.54.0; the installed uvicorn `Server.run(sockets: list[socket.socket] | None = None)` supports the planned `sockets=[...]` call (`.venv/lib/python3.13/site-packages/uvicorn/server.py:85`). The plan explicitly creates `mcp_service_kit.errors`/`ErrorNormalizationMiddleware` via task 1.1; it is absent from the currently installed v0.4.0, so that is a future task, not a missing existing file.
- No ADR contradiction: ADR-0001 (parallel cheap engines, RRF, browser fallback) and ADR-0002 (app baked into the image from `uv.lock`, smoke-tested before publish) are consistent with the plan's rollout and unchanged ranking behavior.
- No reuse issue found: the plan reuses `fuse_results`, the existing boundary builders, `error_envelope`, the tool result pattern, and the kit's server/validation stack rather than adding parallel machinery.

## Findings

### Major — A remaining raw-exception log site in `extraction.py` is outside the redaction tasks

Where: `phases/01-failure-semantics.md:36-38` (task 2.1), `plan.md:150` (D4), `plan.md:186` (Impact), versus `features/web_search/extraction.py:97`.

What is wrong: R5/D4 require provider diagnostic logs to contain only class names, and task 2.1 says to redact "service engine/extraction logs to class names". However `features/web_search/extraction.py:97` still does:

```python
logger.debug(f"HTTP extraction failed for {url}: {e}")
```

That is a raw exception message site outside `service.py`/`tool.py`, and `extraction.py` is absent from the Impact file list (`plan.md:186` names `models.py`, `service.py`, `schemas.py`, `tool.py`, `engines.py`). Unless task 2.1 is amended to cover `extraction.py` and it is added to Impact, a secret carried in an extraction exception can still enter provider logs at DEBUG, violating R5.

### Major — Non-goals and R6 say URL safety is unchanged, while task 2.1 changes `UnsafeURLError` messages and omits `url_safety.py` from Impact

Where: `plan.md:42` ("No changes to ... URL safety guards"), `plan.md:108` (R6 "URL safety ... remain unchanged"), versus `phases/01-failure-semantics.md:36-38` ("make `UnsafeURLError` resolver messages exclude raw `OSError` text"), `plan.md:99`/`plan.md:165` (safe domain reason), and `plan.md:186` (Impact omits `url_safety.py`).

What is wrong: the plan's own task changes `features/web_search/url_safety.py:103` from `UnsafeURLError(f"could not resolve host '{host}': {e}")` to a message without the resolver exception text, and R5 depends on that change. The non-goal and R6 wording contradict the task and could mislead an implementer into leaving `url_safety.py` untouched; Impact also omits the changed file. State the redaction exception explicitly in Non-goals/R6 and add `features/web_search/url_safety.py` to Impact.

### Major — Startup-failure propagation misses uvicorn's `SystemExit` unless the thread wrapper catches `BaseException`

Where: `phases/01-failure-semantics.md:72-78` (task 4.1), `notes.md:105-110` (D6), and `plan.md:124` (R8), versus `.venv/lib/python3.13/site-packages/uvicorn/server.py:118,192`.

What is wrong: installed uvicorn 0.54.0 reports lifespan startup failure with `sys.exit(STARTUP_FAILURE)` (line 118) and bind failure with `sys.exit(STARTUP_FAILURE)` (line 192). `SystemExit` inherits from `BaseException`, not `Exception`. The plan says to "record any startup/runtime exception in a shared list" and propagate startup exceptions to the test, but does not specify catching `BaseException`/`SystemExit` or detecting a dead server thread. A daemon thread target written with `except Exception` will not record the failure; the readiness wait will instead sit until its deadline, so the startup-failure scenario in R8 is not deterministically reported as written.

### Major — Protocol harness has no defined trigger for the required `internal_error` scenario for search tools

Where: `plan.md:125` (R8), `phases/01-failure-semantics.md:79-83` (task 4.2), and `notes.md:117-120` (D6 query/URL selectors).

What is wrong: task 4.2 and R8 require protocol coverage of `internal_error` for the search tools over both transports and modes. D6 defines the controlled harness's query selectors as `q`, `empty`, `partial`, `fail`, `fallback`, `blocked` and says URLs select single-page paths; none of those produces a response-building/model failure in a search tool. An extraction exception is a per-result `fetch_status: "error"` result, not a tool `internal_error`. To make R8 testable as written, D6/task 4.1 must define a query or engine scenario that makes `build_search_response`/`SearchSummary` construction fail (for example an engine row with an invalid `fetch_status` or a malformed row).

### Nit — `tests/test_contract_doc_examples.py:25` needs more than an allowlist update if framework-code or `details` examples are added; it assumes one `success`/`error` per tool and does not validate `details` or the error envelope's full shape, so task 5.1/R9 can pass while new examples drift.
### Nit — Existing `tests/test_structured_output.py:94-99` and `:142-149` assert generic service exceptions map to `search_failed` with raw text; no task explicitly says to update those two expectations to `internal_error` with a safe message (task 3.1 mentions only fixture fields), even though task 3.2's verification runs that file.
### Nit — Task 1.1 verify command `uv run python -c "import mcp_service_kit.errors"` only checks an import, not that `ErrorNormalizationMiddleware` is exported or installed outermost as R7 requires; assert the class/import or middleware ordering explicitly.
### Nit — `features/web_search/url_safety.py:81` raises `UnsafeURLError(f"URL has no host: {url}")`, echoing the full user URL; D4 (`notes.md:87-88`) mentions a generic no-host message, but task 2.1 only covers resolver OSError messages.
### Nit — Task 3.3 asks real-service tests to cover malformed row `results=None`; real `WebSearchService` always returns a list, so that subcase needs an injected/stub service or a malformed engine row (only invalid `fetch_status` is reachable through the real projection), and task 3.3 should say which mechanism.
