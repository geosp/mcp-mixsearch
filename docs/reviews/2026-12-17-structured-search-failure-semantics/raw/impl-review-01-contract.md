# Implementation review — phase 01 contract lens

Diff reviewed: `git -C /home/geo/develop/projects/mcp-mixsearch diff e132a396933c35842b2613ecfd5e6eee0834014a..a91d3e0`
Scope: R1–R9, Decisions D1–D6, Tasks 1.1–5.2. Lens: contract promises, universal claims, observability, reuse/placement.
I ran the targeted tests (`tests/test_service.py`, `tests/test_structured_output.py`, `tests/test_url_safety.py`, `tests/test_contract_doc_examples.py`): 105 passed, 2 skipped. I also probed the boundary model directly (see Major 1) and inspected the generated advertised JSON Schema.

No Blocker findings. Majors and Nits below.

---

## 1. Promise → enforcement → failing test inventory

### R1 · Engine attempts and outcomes are preserved

| Promise | Enforcing code | Test that would fail without it |
| --- | --- | --- |
| Every configured primary appears once with `role: "primary"` in configured order | `features/web_search/service.py:184-193` (`gather` over `self.engines`, then `outcomes` in `runs` order) | `tests/test_service.py:394-401` (slow-first/fast-second configured order), `tests/test_service.py:179-190` |
| Attempted fallback appears once with `role: "fallback"` after primaries | `features/web_search/service.py:197-215` (`outcomes.append(outcome)`) | `tests/test_service.py:204-217`, `tests/test_service.py:220-229`, `tests/test_structured_output.py:526-580` |
| `result_count` is 0 for non-success statuses and raw engine count for `success` | `features/web_search/service.py:248,255,258,260-265` | `tests/test_service.py:179-190`, `tests/test_service.py:130-143`, `tests/test_service.py:146-153`, `tests/test_service.py:204-217` |
| Fallback attempted only for a `web` source when fused results are below `limit` | `features/web_search/service.py:197-202` | `tests/test_service.py:240-247`, `tests/test_service.py:250-258`, `tests/test_service.py:384-391` |
| Unsupported engine recorded `unsupported`, `search` not called, not counted as success/failure | `features/web_search/service.py:246-248`, `features/web_search/service.py:217-221` | `tests/test_service.py:179-190`, `tests/test_service.py:193-201`, `tests/test_structured_output.py:494-524` |
| Scenario: three primaries + attempted fallback gives four outcomes | Same code; no single test has 3 primaries + 1 fallback (composed by the tests above; Nit below) | `tests/test_service.py:204-217` + `tests/test_service.py:394-401` |

### R2 · Total failure is a structured tool error

| Promise | Enforcing code | Test that would fail without it |
| --- | --- | --- |
| No applicable engine succeeds → both search tools return `isError`, code `search_failed`, safe message, `details.reason` + `details.engine_outcomes` | `features/web_search/service.py:217-223`, `features/web_search/models.py:70-82` (fixed safe `_message`), `features/web_search/tool.py:104-106,159-161,62-66` | `tests/test_service.py:130-153,193-201`; `tests/test_structured_output.py:194-203,296-312,437-456,494-524`; `tests/test_protocol_compliance.py:260-285` |
| All applicable fail/timeout → `reason == "all_engines_failed"` | `features/web_search/service.py:221-223` | `tests/test_service.py:130-153`; `tests/test_structured_output.py:437-456`; `tests/test_protocol_compliance.py:265-271` |
| No engine supports source → `reason == "no_applicable_engine"`, no engine called | `features/web_search/service.py:217-219,246-248` | `tests/test_service.py:193-201` (`calls == 0`); `tests/test_structured_output.py:494-524`; `tests/test_protocol_compliance.py:272-276` (full_web_search only over wire; summaries covered in-process) |

### R3 · Empty success and partial success are distinguishable

| Promise | Enforcing code | Test that would fail without it |
| --- | --- | --- |
| Non-error response has `status ∈ success|partial|empty`, `engine_outcomes`, fused results; `partial` when any applicable failed/timed out | `features/web_search/service.py:225-235`; `features/web_search/schemas.py:86-103,117-134` | `tests/test_service.py:165-176,220-229`; `tests/test_protocol_compliance.py:174-210` |
| All applicable succeed with no matches → `isError false`, `status empty`, `total_results 0`, `results []` | `features/web_search/service.py:221-231`; `features/web_search/schemas.py:99-102,130-133` | `tests/test_service.py:156-162`; `tests/test_structured_output.py:314-350,459-476`; `tests/test_protocol_compliance.py:176-178` |
| Some succeed, another fails/times out → `partial`, both outcomes shown, fused results returned | `features/web_search/service.py:225-227` | `tests/test_service.py:165-176`; `tests/test_structured_output.py:478-493`; `tests/test_protocol_compliance.py:179-191` |
| Fallback succeeds after primary failure → result included, `partial`, fallback outcome present | `features/web_search/service.py:197-227` | `tests/test_service.py:204-217`; `tests/test_structured_output.py:526-548` |
| Partial with zero fused results stays `partial` (notes D1; Task 2.2 "partial with and without results") | Code enforces at `features/web_search/service.py:225-227`; schema permits `partial` with `[]` | **No test** — Major 4 |

### R4 · Extraction states are explicit and schema-enforced

| Promise | Enforcing code | Test that would fail without it |
| --- | --- | --- |
| `fetch_status` required in advertised JSON Schema with enum `not_requested|success|empty|error` | `features/web_search/schemas.py:45`, `features/web_search/models.py:32`, generated schema places `fetch_status` in `required` with enum (verified) | `tests/test_structured_output.py:111-137` validates pydantic rejection; protocol tests validate payloads against advertised schema; no test asserts `required`/enum itself — Major 5 |
| Boundary model enforces each state's consistent content/preview/word-count/error combination | `features/web_search/schemas.py:48-83` | `tests/test_structured_output.py:140-174`; `tests/test_structured_output.py:625-643`; protocol malformed scenario |
| Builder defaults missing internal `fetch_status` to `not_requested`, never `success` | `features/web_search/schemas.py:169` | **No test omits `fetch_status` from a service dict** — Major 5 |
| `include_content=False` → `not_requested`, null content/preview/error, 0 words | `models.py:48` default; `service.py:126-127`; `schemas.py:166-170` maps blanks to null | `tests/test_service.py:324-334`; `tests/test_structured_output.py:604-623`; `tests/test_protocol_compliance.py:213-227` |
| Usable extraction → `success`, non-null content/preview, `error null` | `features/web_search/service.py:277-286,292` | `tests/test_service.py:298-321`; `tests/test_structured_output.py:584-594`; `tests/test_protocol_compliance.py:228-235` |
| No usable text → `empty`, null content/preview, 0 words, null error | `features/web_search/service.py:287-292` | `tests/test_service.py:337-352`; `tests/test_structured_output.py:576-596`; `tests/test_protocol_compliance.py:236-244` |
| Extraction raises → `error`, actual error text preserved, content null, call successful | `features/web_search/service.py:293-299`; `schemas.py:72-82,170` | `tests/test_service.py:298-321,355-360`; `tests/test_structured_output.py:570-600`; `tests/test_protocol_compliance.py:245-257`; **whitespace-only message breaks this — Major 1** |

### R5 · Failure classifications are distinct and redacted

| Promise | Enforcing code | Test that would fail without it |
| --- | --- | --- |
| `SearchExecutionError` → `search_failed` with reason/outcomes | `features/web_search/tool.py:104-106,159-161`; `models.py:70-82` | `tests/test_structured_output.py:194-203,296-312`; `tests/test_protocol_compliance.py:260-285` |
| Unexpected service/formatting/model errors → `internal_error`, fixed safe message, no exception text/traceback/secrets | `features/web_search/tool.py:58-59,107-109,136-138,162-164,184-186,203-205,218-220` | `tests/test_structured_output.py:211-253,625-643`; `tests/test_protocol_compliance.py:302-317`; `tests/test_structured_output.py:437-456,478-493` |
| URL guard rejection → `url_not_allowed` with safe domain reason, no resolver OS text | `features/web_search/url_safety.py:75-87,100-105`; `tool.py:200-202` | `tests/test_url_safety.py:52-72`; `tests/test_structured_output.py:380-390`; `tests/test_tools.py:173-179`; `tests/test_protocol_compliance.py:288-299` |
| Framework errors use Service Kit v0.4.1 envelopes, no provider parallel handler | `pyproject.toml:36`, `uv.lock` (`mcp-service-kit` 0.4.1), kit middleware; no handler in `features/web_search/tool.py` | `tests/test_discovery_contract.py:253-259`; `tests/test_protocol_compliance.py:320-330` |
| Provider errors/logs omit raw exception text, tracebacks, upstream bodies, secrets; logs record tool/engine name, code, exception class names only | `models.py:15-26`; `service.py:256-258,296-299`; `extraction.py:96-97`; `tool.py:47-55` | `tests/test_service.py:93-118,355-360`; `tests/test_structured_output.py:211-228,570-600`; **missed log site `url_safety.py:125-126` — Major 2** |

### R6 · Existing search and contract behavior is preserved

| Promise | Enforcing code | Test that would fail without it |
| --- | --- | --- |
| Result order, merged `engines` provenance, engine dates match prior behavior | `fusion.py` unchanged; `service.py:192-194,214` preserves configured-order lists including `[]` for unsupported | `tests/test_service.py:71-90,394-401`; `tests/test_fusion.py`; `tests/test_discovery_contract.py:96-134` (dates through real fusion) |
| Successful Markdown output unchanged | `features/web_search/tool.py:111-128,166-174,207-217` | `tests/test_tools.py:118-160` (fragments; single-page exact), `tests/test_structured_output.py:78-89` (partial fragment checks — Nit below) |
| Dynamic discovery default, `MCP_TOOL_DISCOVERY=eager` opt-out | `config.py`/`server.py` untouched; kit `create_mcp_app` | `tests/test_discovery_contract.py:137-182,231-247` |

### R7 · Service Kit v0.4.1 is pinned and reused

| Promise | Enforcing code | Test that would fail without it |
| --- | --- | --- |
| `pyproject.toml` and `uv.lock` pin kit v0.4.1 | `pyproject.toml:36`; `uv.lock` `mcp-service-kit` 0.4.1 rev `v0.4.1` commit | Fresh `uv sync --locked` and locked resolution; no runtime test asserts installed version (Nit below) |
| `ErrorNormalizationMiddleware` outermost, `OutputValidationMiddleware` innermost | Kit v0.4.1 `create_mcp_app` | `tests/test_discovery_contract.py:253-259` |
| Framework errors carry kit codes; provider error result passes through unchanged | No provider normalizer in `tool.py`; kit middleware | `tests/test_protocol_compliance.py:260-330` (provider and framework envelopes through kit app, both modes/transports) |

### R8 · Protocol fixture is deterministic and covers the contract

| Promise | Enforcing code | Test that would fail without it |
| --- | --- | --- |
| Sockets pre-bound/owned before serving; daemon threads; startup `BaseException`/`SystemExit` captured; async deadline; bounded join; sockets closed on all paths; startup failure propagates | `tests/test_protocol_compliance.py:36-130,347-362` | `tests/test_protocol_compliance.py:347-362` exercises startup failure/cleanup/SystemExit cause; socket-setup-failure path and hung-thread bounded join untested (Nits below) |
| Protocol tests drive real `WebSearchService` with controlled engines/extractor assigned to `service.extractor`, selectors `q/empty/partial/fail/fallback/blocked/malformed` and URL triggers | `tests/_protocol_support.py:25-143` | All protocol tests via `build_app` (`tests/test_protocol_compliance.py:22,119`); some selectors/scenarios only exercised in-process (Nits below) |
| Scenarios over both transports and modes validate advertised schema/code, no raw exception text | `tests/test_protocol_compliance.py:155-344` | `tests/test_protocol_compliance.py:155-344` |

### R9 · Breaking contract changes are versioned and documented

| Promise | Enforcing code | Test that would fail without it |
| --- | --- | --- |
| Version 3.0.0 | `pyproject.toml:3`; `uv.lock:1141` | `tests/test_contract_doc_examples.py` does not check version; manual/health tests use installed package version |
| Changelog, contract examples, `docs/tool-contract.md`, `docs/compatibility.md` cover vocabularies, required fields, all-failure error, framework codes, migration, mx-knowledge | `CHANGELOG.md:10-59`; `docs/tool-contract.md`; `docs/compatibility.md`; `docs/examples/tool-contract-examples.json`; `docs/decision-log.md:7`; `docs/demos/.../README.md` | `tests/test_contract_doc_examples.py:40-79` validates JSON examples and error envelope shape; markdown snippets not tested and have drifted (Nit below) |
| Examples match advertised schemas and envelope shape | `tests/test_contract_doc_examples.py:46-52` (`jsonschema.validate` against `SearchResponse`/`SummaryResponse`/`PageContent`), `:55-79` error envelope checks | `tests/test_contract_doc_examples.py:40-79` |
| Task 5.1 also requires updating `AGENTS.md` | **Missed** (`AGENTS.md:9` unchanged) | No test — Major 3 |

### Decisions

| Decision | Enforcing code | Test that would fail without it |
| --- | --- | --- |
| D1: `EngineOutcome` dataclass; `supported_sources` single engine declaration (guards derive from it; test engines default all); `_run_engine` returns outcome; fusion gets configured-order lists with `[]` unsupported | `models.py:57-67`; `engines.py:40,49,58,108,141,165,221,229`; `service.py:49-53,184-194,237-265` | `tests/test_engines.py:265-269`; `tests/test_service.py:71-90,179-190`; duplicate `ALL_SOURCES` finding Nit below |
| D2: `SearchResponse`/`SummaryResponse` gain required `engine_outcomes` and enum `status`; `SearchExecutionError(reason, outcomes)` for both reasons, mapped to `search_failed` details | `models.py:29-33,70-82`; `schemas.py:86-134`; `service.py:217-235`; `tool.py:104-106,159-161` | `tests/test_structured_output.py:94-174,194-203,296-312`; `tests/test_service.py:130-201` |
| D3: `fetch_status` required schema enum; `include_content=False` → `not_requested`; extraction sets success/empty/error preserving error; builder defaults missing to `not_requested` never success; boundary validates state | `schemas.py:45,48-83,166-170`; `models.py:48`; `service.py:277-299` | `tests/test_structured_output.py:140-174,204-209,570-623`; `tests/test_service.py:324-352`; **whitespace error Major 1; builder-default and schema-required tests missing Major 5** |
| D4: Service raises only domain `SearchExecutionError`; tool maps only that to `search_failed`, others to safe `internal_error`; `url_not_allowed` keeps guard reason; framework left to kit; logs/errors redacted, all raw `{e!r}`/`{e}`/`logger.exception` sites changed | `models.py:15-26,70-82`; `tool.py:47-66,97-109,157-164,196-220`; `service.py:256-258,293-299`; `extraction.py:96-97`; `url_safety.py:81,103` | `tests/test_structured_output.py:211-253,380-390,625-643`; `tests/test_service.py:93-118,355-360`; `tests/test_url_safety.py:52-72`; **missed `url_safety.py:126` Major 2** |
| D5 (versioning paragraph): Version 3.0.0, dated changelog, examples/contract guide/migration, mx-knowledge status, rollback artifact guidance | `pyproject.toml:3`; `CHANGELOG.md:8-60`; `docs/compatibility.md`; `docs/tool-contract.md`; `docs/decision-log.md:7` | `tests/test_contract_doc_examples.py`; docs review; AGENTS.md missed Major 3 |
| D6: Pre-bound owned sockets to `uvicorn.Server.run`, daemon threads catching `BaseException`/`SystemExit`, bounded joins, cleanup, real service + controlled extractor assigned to `service.extractor`, query scenarios incl. malformed | `tests/test_protocol_compliance.py:36-130,347-362`; `tests/_protocol_support.py:25-143` | `tests/test_protocol_compliance.py:155-362`; Nits below for setup-error cleanup and hung-thread observability |

---

## 2. Findings

### Major 1 — Extraction exception with whitespace-only message turns a successful search into `internal_error`
- **Location:** `features/web_search/service.py:295` (`result.error = str(exc) or type(exc).__name__`) together with `features/web_search/schemas.py:77-79` (`or not self.error.strip()`) and `schemas.py:170` (`error=result.get("error") or None`).
- **Requirement / decision:** R4 ("Given extraction raises, when full search returns, then `fetch_status == "error"`, the result's actual extraction error text is preserved, content is null and the call stays successful"); D3 ("error ... actual exception message (falling back to the exception class name if empty)").
- **Failure scenario:** One result's extractor raises `RuntimeError("   ")`. `str(exc)` is truthy, so the service stores `"   "` as `error` with `fetch_status="error"`. The builder keeps it (truthy), and `SearchResultItem` rejects it because `not self.error.strip()`. The tool catches the `ValidationError` in its response-building `except Exception` (`tool.py:136-138`) and returns `isError: true, code: "internal_error"`, dropping all results instead of returning the successful search with a per-result error. I reproduced this directly: `build_search_response` raises `ValidationError` for `error="   "`.
- **Evidence:** `service.py:295`; `schemas.py:77-79`; `schemas.py:170`. Notes D3 says "falling back to the exception class name if empty"; whitespace is neither empty nor usable. D3's table only requires `error` to be non-null, not non-blank.
- **Test that would expose it:** a real-`WebSearchService` test whose controlled extractor raises `RuntimeError("   ")` (or `build_search_response` with a `fetch_status="error"` row), asserting `not result.is_error`, `fetch_status == "error"`, and preserved error text (fix: normalize with `str(exc).strip() or type(exc).__name__`, or align schema `strip()` check).

### Major 2 — `url_safety.py` still logs `{e}` and the full URL; D4/R5 redaction missed this site
- **Location:** `features/web_search/url_safety.py:125-126` (`logger.warning(f"Blocked browser request to {url}: {e}")`).
- **Requirement / decision:** R5 ("Provider error content, structured errors and diagnostic logs omit raw exception text, tracebacks, upstream bodies and secrets ...; logs record tool, code and exception class names only"); D4 ("Provider logs in service, extraction and tool record engine/tool name, code and exception class names only; ... all current raw `{e!r}`, `{e}` and `logger.exception` sites are changed").
- **Failure scenario:** Playwright route interception blocks a private-host URL such as `http://intranet.internal/admin?token=secret-value`. The route handler logs the full URL (including the query secret) and the interpolated `UnsafeURLError` message at WARNING to provider logs. R5 says diagnostic logs omit secrets and record names/codes/class names only; D4 says every current `{e}` site was changed, but this one was not touched in the diff (only the two raise sites at lines 81 and 103 changed).
- **Evidence:** `url_safety.py:125-126` remains `logger.warning(f"Blocked browser request to {url}: {e}")`; grep for remaining `{e}`/`{e!r}`/`logger.exception` in `features/` returns only this site.
- **Test that would expose it:** call `URLGuard.route_handler` with a fake route whose URL contains a secret query value and assert `caplog.text` contains the exception class name but not the URL/secret or exception message; or assert the log line uses class-chain formatting like the other redacted sites.

### Major 3 — `AGENTS.md` was not updated although Task 5.1 requires it; status line is now wrong
- **Location:** `AGENTS.md:9` (unchanged in the diff; not in `git diff --name-only`).
- **Requirement / decision:** Task 5.1 (marked `[x]`) explicitly lists `AGENTS.md` among files to update for the 3.0.0 contract; R9 release/documentation state. `AGENTS.md` still says "no active plan ... typed structured-search-output plan ... is closed (release 2.0.0, PR pending)", while the active plan `2026-12-17-structured-search-failure-semantics` is `in-progress` and version is 3.0.0.
- **Failure scenario:** A fresh coding agent reads `AGENTS.md` first, sees "no active plan" and "release 2.0.0", and has no pointer to the active 3.0.0 plan/release state; the repository's shared instruction file is stale relative to the merged contract change, and the phase task was ticked without its deliverable.
- **Evidence:** `AGENTS.md:9`; `docs/plans/2026-12-17-structured-search-failure-semantics/phases/01-failure-semantics.md:49` (Safe 5.1 checkbox); `plan.md:3` status `in-progress`; `pyproject.toml:3` version 3.0.0; `git diff --name-only` has no `AGENTS.md`.
- **Test that would expose it:** a doc/consistency check (or the phase checklist review): assert `AGENTS.md` mentions the active plan / 3.0.0 status, or at minimum this is caught by diffing the Task 5.1 file list against the commit.

### Major 4 — Partial-with-zero-results state has no test (Task 2.2 explicitly requires "partial with and without results")
- **Location:** `features/web_search/service.py:225-227` (`failed` list → `status = "partial"` regardless of `merged`); tests lack a case with an applicable error/timeout plus an applicable empty engine and zero fused results.
- **Requirement / decision:** R3/D2 and notes D1 ("A partial response with zero fused results is still `partial` because an applicable engine failed; consumers distinguish it from the legitimate `empty` state"), Task 2.2 ("partial with and without results").
- **Failure scenario:** Engine A errors, Engine B returns no matches. The service returns `status="partial"`, `results=[]`, `total_results=0` and `engine_outcomes=[A:error, B:empty]`; `SearchResponse` accepts it (validator only restricts `success`/`empty`). No test exercises this state. If the status branch regresses to `elif merged: success else: empty` (so an error+empty search reports `empty` or `success`), every existing test still passes because all existing `partial` tests have at least one fused result (`tests/test_service.py:165-176,204-229`, protocol `partial` cases yield 1 result).
- **Evidence:** `service.py:225-231`; existing partial tests all have non-empty `merged`; no `search_summaries`/`search_and_extract` test asserts partial with `results == []`.
- **Test that would expose it:** `FakeEngine("err", error=RuntimeError(...))` + `FakeEngine("empty")`, assert `status == "partial"`, `results == []`, `total_results == 0`, outcomes `error`/`empty`; validate through `build_summary_response`/`build_search_response`.

### Major 5 — Boundary builder `not_requested` default and advertised-JSON-Schema required/enum are not observed by tests
- **Location:** `features/web_search/schemas.py:169` (`fetch_status=result.get("fetch_status", "not_requested")`), `schemas.py:45` (`fetch_status: ExtractionStatus`), `models.py:32`; tests `tests/test_structured_output.py:111-174`.
- **Requirement / decision:** R4 ("Full-search items have `fetch_status` ...; the advertised JSON Schema requires the field and encodes that enum, rejecting any other value"); D3 ("The boundary builder normalizes a missing internal service value to `not_requested` before emitting the required field, never `success`"); Task 3.1.
- **Failure scenario:** No test omits `fetch_status` from a service dictionary. If the builder default regresses to the old `"success"` (the reported defect), every test still passes because the real service's `SearchResult` default now supplies `"not_requested"`, and all fake payloads include the key explicitly. Separately, no test asserts the advertised schema's `required` contains `fetch_status`/`status`/`engine_outcomes` or that the JSON Schema enum rejects another value; `test_schema_rejects_undocumented_statuses` validates the pydantic model, not the advertised `outputSchema`. If `fetch_status` gained a Python default, the advertised schema would silently drop it from `required` and the suite would still pass.
- **Evidence:** grep shows every test payload includes `fetch_status`; generated schema currently has `required` including `fetch_status` and enum (verified), builder currently returns `"not_requested"` — behavior is correct, observability is absent.
- **Test that would expose it:** (a) call `build_search_response` with a result dict lacking `fetch_status` and assert `fetch_status == "not_requested"` and `full_content`/`content_preview` null; (b) assert `jsonschema.validate` rejects payloads missing `fetch_status`/`status`/`engine_outcomes` and with unknown `fetch_status`/`status`, using the advertised schema (`build_app` / `model_json_schema()`).

### Nits (one line each: location, what, why)

- **N1** — `features/web_search/service.py:46` duplicates `features/web_search/filters.py:11` (`ALL_SOURCES` vs `SOURCES`), and `tests/test_service.py:31-35` / `tests/test_structured_output.py:400-404` duplicate the all-sources default again: if a source is added to `SearchFilters.SOURCES` only, undeclared test/legacy engines report `unsupported` and searches return `no_applicable_engine`; reuse `filters.SOURCES` and one shared test fake (or derive the default in one place).
- **N2** — `tests/test_structured_output.py:392` `ControlledEngine` duplicates `tests/test_service.py:21` `FakeEngine` (same `supported_sources` default, results/error/calls behavior): fixing fake behavior in one copy leaves the other stale; move a shared fake engine to `tests/conftest.py` or reuse/extend one class.
- **N3** — `features/web_search/schemas.py:96-103` and `:127-134` duplicate `_consistent_status` verbatim in `SearchResponse` and `SummaryResponse`: a change to one model's status/results rule (e.g., allowing partial rules) can drift from the other; extract a shared mixin/helper.
- **N4** — `docs/tool-contract.md:96-116` duplicates the JSON success example in `docs/examples/tool-contract-examples.json:3-31` and they have already drifted (markdown: `engines: ["DDGS"]`, 1 result, 1 DDGS outcome; JSON: `["DDGS","BraveAPI"]`, 2 results, BraveAPI `unsupported` + DDGS `success`), while `tests/test_contract_doc_examples.py:46-52` validates only the JSON: markdown examples can silently diverge from the schema-validated source (R9); generate/cross-check them or validate the markdown blocks.
- **N5** — `tests/test_protocol_compliance.py:95-102` adds `_http_server` but never uses it (`_clients` reimplements the handle lifecycle inline at `:115-130`): dead helper that can drift from actual teardown; use it in `_clients` or remove it.
- **N6** — `tests/test_protocol_compliance.py:45-62` `_start_http_server` opens and binds a socket before any `try`; if `sock.listen`, `uvicorn.Config`, or `thread.start()` raises, that socket is never closed (and a caller cannot close it because the handle is never returned), contrary to R8 "sockets are closed on every path": wrap setup and close on failure (Test: monkeypatch `listen`/`thread.start` to raise and assert socket fd closed).
- **N7** — `tests/test_protocol_compliance.py:60,78-91` daemon flag and bounded join are not observed by a hanging-thread test (the only startup-failure test `:347-362` joins a thread that already exited): R8's "daemonized" and "bounded wait" can regress unnoticed; add a test with a non-exiting fake server thread asserting `thread.daemon is True`, bounded stop duration, and `RuntimeError` after timeout with socket closed.
- **N8** — `tests/test_protocol_compliance.py:260-285` exercises `no_applicable_engine` over the wire only for `full_web_search` (not `get_web_search_summaries`; summaries is only in-process at `tests/test_structured_output.py:494-524`), and `test_internal_errors_are_safe` `:302-317` has no unexpected-search-service-exception scenario over the wire (only malformed boundary row and single-page extractor error), while Task 4.2/R8 list both tools/service internal errors across transports/modes: protocol coverage can lag without failing tests.
- **N9** — `features/web_search/tool.py:95,155,194`, `features/web_search/service.py:122,139,168`, `features/web_search/engines.py:122,169` log raw queries/filters/full URLs (e.g., single-page URL with a query token); R5 says diagnostic logs omit secrets while D4 scopes redaction to exception logs, so this is accepted as pre-existing info logging but can leak URL tokens in logs (AGENTS.md "Never commit or log secrets").
- **N10** — `features/web_search/service.py:296-299` extraction-failure log records only `exception=<class chain>`, without engine/tool name or code (D4 says logs record engine/tool name, code and exception class names only); acceptable because the extraction helper has no tool context, but consider including result index/phase or align the wording.
- **N11** — `tests/test_structured_output.py:140-174` covers only four broken combinations (`success` null content, `error` null error, `success` missing preview, `not_requested` with error) and not `empty` with content/words/error, `success` with `error`, `error` with content/word_count, whitespace content, or `not_requested` with nonzero words: R4's full combination matrix can regress except for the tested states.
- **N12** — `tests/test_tools.py:118-160` and `tests/test_structured_output.py:78-89` assert Markdown fragments (only single-page is exact at `tests/test_tools.py:163-169`), so R6's "Markdown text unchanged" for full search/summaries is not byte-for-byte locked; a changed separator/whitespace can pass.
- **N13** — `features/web_search/schemas.py:157,185` stamps `retrieved_at` once per response (Task 3.1), but no test asserts all items in one response share the same `retrieved_at` across the 2-item fixtures (`tests/test_structured_output.py:202-209` does not compare timestamps): a per-item `utc_now_iso()` regression would pass.
- **N14** — No test asserts the installed Service Kit distribution version is 0.4.1 (only `tests/test_discovery_contract.py:253-259` imports the middleware class); a stale environment with an older kit exporting the class could pass, though `uv.lock` pins it and Task 1.1's verify command checks it manually.
- **N15** — R1 scenario "three primaries and an attempted fallback → four outcomes" has no single test with that composition (composition is covered separately by `tests/test_service.py:204-217` 1+fallback, `:394-401` ordering, and protocol 2 primaries); adding the exact 3+1 case would lock the scenario literally.
- **N16** — `tests/test_protocol_compliance.py:288-299` / `tests/test_url_safety.py:52-72`: resolver-OSError and no-host redaction are tested at the `URLGuard` unit level, but no end-to-end single-page tool test runs a real `URLGuard` resolver failure and asserts the tool envelope/log omits `OSError` text and the echoed URL; the tool simply interpolates `exc`, so the unit test currently carries the promise.
- **N17** — `tests/test_structured_output.py:211-228` asserts the internal-error log contains `RuntimeError` and omits the secret, but not that it records the tool name and `code=internal_error` (R5 "logs record tool, code and exception class names only"); `_log_failure` does emit them (`tool.py:49-55`), but a regression dropping them would pass.
- **N18** — `docs/tool-contract.md:191-198` removed the single-page `PageContent` success JSON example that existed before while `docs/examples/tool-contract-examples.json` still carries it; the contract is still documented by the field table and the JSON/example test, but the markdown guide lost an example it previously had (R9 documentation completeness, accepted Nit).
- **N19** — `docs/compatibility.md` documents kit `internal_error` under a fixed message template mentioning `Tool '<name>' failed with an internal error` while kit-originated unhandled-exception `internal_error` messages may differ; the provider path matches exactly (`tool.py:58-59`), and all documented examples validate, so accepted as wording imprecision.
- **N20** — `features/web_search/models.py:15-26` `exception_class_chain` has no direct unit test for chained `__cause__`, cycles, or the `"..."` truncation marker; it is exercised indirectly only with single-exception logs, so chain handling/depth could regress silently.

---

## 3. Added code inventory and reuse check

**Production additions/changes:**
- `features/web_search/models.py`: `exception_class_chain` (`:15`), `SearchStatus`/`EngineStatus`/`EngineRole`/`ExtractionStatus`/`SearchFailureReason` (`:29-33`), `EngineOutcome` (`:58`), `SearchExecutionError` (`:70`), `SearchResult.fetch_status` default `not_requested` (`:48`). No equivalent existed; `exception_class_chain` is reused by service and tool.
- `features/web_search/schemas.py`: `EngineOutcomeItem` (`:24`), `SearchResultItem._consistent_extraction_state` (`:49`), status/outcomes fields and `_consistent_status` in `SearchResponse` (`:86-103`) and `SummaryResponse` (`:117-134`), `_build_outcomes` (`:151`), builder changes (`:155-203`). Reuse issues N3; `_build_outcomes` is shared by both builders (good).
- `features/web_search/service.py`: `ALL_SOURCES`/`engine_supports_source` (`:46-53`), `_multi_engine_search` (`:176`), `_run_engine` (`:238`), `_extract_content_concurrent` (`:267`). Reuse/drift issue N1; capability check itself uses the single `supported_sources` declaration (D1, good).
- `features/web_search/tool.py`: `_log_failure` (`:47`), `_internal_error` (`:58`), `_search_failure_details` (`:62`), split try blocks in all three handlers (`:97-138,157-186,196-220`). Helpers are shared across handlers (good); `_search_failure_details` repeats `Service`'s `[o.to_dict() for o in outcomes]` conversion pattern (`service.py:134,158`), small repeated serialization (accepted, no separate finding beyond N1/N2 reuse themes).
- `features/web_search/engines.py`: `SearchEngine.supported_sources` (`:40`) and four real engine declarations; search guards now reference `self.supported_sources` (`:58,165,229`) — single declaration reused (good), except the source list itself duplicates `filters.SOURCES` as `service.ALL_SOURCES` (N1).
- `features/web_search/url_safety.py`: message-only changes (`:81,103`); missed redaction site N/Major 2.
- `features/web_search/extraction.py`: debug log changed to exception class name (`:97`) (good).

**Test/support additions:**
- `tests/_protocol_support.py`: `ARTICLE_HTML`, `_mcp_result`, `_ProtocolEngine`, `_ControlledExtractor`, `_build_service` (`:25-143`). Reuses `tests/conftest.py` `FakeBrowser`, `make_resolver`, `mock_client` and `URLGuard` (good). `_ControlledExtractor` and `_ProtocolEngine` are scenario-specific; no equivalent existed.
- `tests/test_protocol_compliance.py`: `_HTTPHandle`, `_start_http_server`, `_wait_started`, `_stop_http_handles`, `_http_server` (`:36-130`), new protocol tests (`:155-362`). `_http_server` unused (N5); setup-error cleanup N6; hung-thread observability N7; coverage N8.
- `tests/test_structured_output.py`: `Outcomes` constants, `OUTCOMES_*`, `ControlledEngine` (`:392`), `ControlledExtractor` (`:417`), `_real_service` (`:426`), new real-service/schema tests. `ControlledEngine` duplicates `tests/test_service.py:21` `FakeEngine` (N2).
- `tests/test_service.py`: extended `FakeEngine` with `supported_sources`, new outcome/status/extraction/log tests (`:130-360`). Duplicates default-source logic (N1).
- `tests/test_url_safety.py`: two new redaction tests (`:52-72`); `tests/test_engines.py:265-269` capability test; `tests/test_discovery_contract.py:253-259` middleware-order test; `tests/test_contract_doc_examples.py` expanded example checks (`:26-79`).

**Reuse summary:** the diff mostly reuses `filters`/`conftest`/`URLGuard` helpers and shares the new helpers across tools/builders. Duplicated logic that already exists elsewhere: `service.ALL_SOURCES` vs `filters.SOURCES` (N1), `ControlledEngine` vs `FakeEngine` (N2), `_consistent_status` copied in two models (N3), and validation examples duplicated between `docs/tool-contract.md` and the JSON file (N4).
