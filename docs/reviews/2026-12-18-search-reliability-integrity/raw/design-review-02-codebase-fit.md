# Design review — codebase fit

Plan: `docs/plans/2026-12-18-search-reliability-integrity` (plan.md, notes.md, phases 01–03)
Repository: `/home/geo/develop/projects/mcp-mixsearch` at `feat/30-search-reliability-integrity`

## Codebase-fit checks that passed

- All named repository paths exist or are explicitly planned for creation: `features/web_search/`
  (`models.py`, `url_safety.py`, `engines.py`, `extraction.py`, `service.py`, `schemas.py`, `tool.py`,
  `fusion.py`, `instructions*.md`), `config.py`, `server.py`, `tests/`, `docs/tool-contract.md`,
  `docs/compatibility.md`, `docs/examples/tool-contract-examples.json`, `docs/decision-log.md`,
  `docs/demos/README.md`, `CHANGELOG.md`, `pyproject.toml`, `uv.lock`, `AGENTS.md`. The planned
  `features/web_search/block_markers.py`, `docs/adrs/0005-*.md`, `docs/demos/2026-12-18-.../README.md`,
  `SearchEngineRateLimitError`, `ProviderURLResolver`, `EngineErrorCode`, `extraction_blocked`,
  `fallback`, `request_id` and `blocked` are new work named in the plan, not pre-existing claims.
- The current-code evidence in notes.md matches the repository: `unwrap_ddg_redirect` only handles
  `/l/` with `uddg` (`features/web_search/engines.py:281-288`); fusion accepts any non-empty string
  URL and normalizes only http(s) (`features/web_search/fusion.py:41-76,134-137`); extraction catches
  every non-`UnsafeURLError` exception and falls back to the browser (`features/web_search/extraction.py:102-116`);
  browser extraction never calls `is_meaningful_content` (`extraction.py:118-128`); service marks any
  non-empty content `success` (`service.py:303-315`); `_extract_with_http` ignores `Content-Type`
  (`extraction.py:113-116`); DDGS videos do not map `published` (`engines.py:158-162`); service
  success logs have elapsed seconds but failure/timeout logs have no request ID or stage durations
  (`service.py:277-288`). Installed versions are `ddgs 9.16.1`, `fastmcp 4.1.4`, `mcp-service-kit 0.4.1`,
  `trafilatura 2.3.1`; `primp` INFO logs use the `primp` Python logger and emit response URLs.
  Service Kit v0.4.1 middleware/proxy behavior described in notes.md D7 matches installed source.
- ADR check: ADR-0001 (parallel RRF/fallback/provenance) and ADR-0002 (image holds app) remain
  consistent with the plan (bounded retries stay inside the per-engine deadline; fallback remains
  web-only and below-limit; image/tag workflow unchanged). ADR-0004 is explicitly superseded at close
  by the planned ADR-0005 (D9), and no accepted ADR is edited. No other ADR contradiction found.

## Findings

### F1 · Major · `ddgs` URL-bearing INFO logs are not suppressed in the plan or tasks

**Location:** `plan.md` R7 (line 158), D5 (line 207), `phases/01-search-reliability-diagnostics.md`
task 3.1 (lines 61–65), `phases/02-extraction-integrity.md` task 2.6 (lines 53–56); contradicts
`notes.md` D5 (lines 205–209).

**What is wrong:** notes.md D5 requires suppressing/anonymizing both `primp` **and** `ddgs`
URL-bearing INFO logs, but R7, D5 and both phase tasks require only `primp` INFO URL suppression.
The installed `ddgs` library logs the raw exception representation at INFO
(`logger.info("Error in engine %s: %r", f_engine.name, ex)`) and wraps primp errors as
`DDGSException` using `{ex!r}` (`ddgs/http_client.py:71`), which can carry the provider request URL
and query string. R7's "provider-owned logs never include raw queries, URL secrets, exception text"
is therefore not covered for the `ddgs` logger by any task or test.

**Evidence:** `notes.md:205-209`: "Configure logging at server startup (or a filter) to
suppress/anonymize `primp` (and `ddgs` URL-bearing INFO logs) so provider logging does not emit raw
queries/URLs". `plan.md:158`: "third-party `primp` INFO URL logs are suppressed/anonymized".
`phases/01...:64`: "third-party `primp` INFO URL logs". Installed source:
`.venv/lib/python3.13/site-packages/ddgs/ddgs.py:208` and
`.venv/lib/python3.13/site-packages/ddgs/http_client.py:71`.

### F2 · Major · `ddgs` `TimeoutException`/`RatelimitException` are not named in the classification/web tasks

**Location:** `notes.md` D1 (lines 14–30), D2 (lines 65–71), `phases/01-search-reliability-diagnostics.md`
task 2.1 (lines 46–49).

**What is wrong:** Installed `ddgs 9.16.1` defines `RatelimitException(DDGSException)` and
`TimeoutException(DDGSException)` (neither is the built-in `TimeoutError`; `ddgs/http_client.py:67-71`
raises `TimeoutException` on primp timeouts and `ddgs.py:223-224` raises `TimeoutException` for
"timed out" errors, otherwise `DDGSException`). The notes classify `DDGSException` as
`execution_failed` with `retryable: true` and only describe an added provider rate-limit exception and
deadline timeout. If classification checks `DDGSException` without first checking the ddgs timeout
subclass, a DDGS timeout becomes `execution_failed`/retryable and is retried, contradicting D2's
"Never retry ... `timeout`" and its no-second-DDGS-worker-overlap rationale; a `RatelimitException`
would likewise become `execution_failed` instead of `rate_limited`. The tasks should explicitly name
both ddgs classes and add tests for them.

**Evidence:** `.venv/lib/python3.13/site-packages/ddgs/exceptions.py:4-12`; `.venv/lib/python3.13/site-packages/ddgs/http_client.py:67-71`;
`.venv/lib/python3.13/site-packages/ddgs/ddgs.py:223-224`; `notes.md:27-28` ("`execution_failed`:
unclassified engine exception (e.g. `DDGSException` ...)"), `notes.md:66-67` ("Never retry `blocked`,
`unexpected_response`, `invalid_result`, non-retryable HTTP 4xx, or `timeout`"), and
`phases/01...:46-49`.

### F3 · Major · Unknown/binary media types have no deterministic mapping or test in Phase 02

**Location:** `notes.md` D4 (lines 167–172), `plan.md` R6 (line 149) / D4 (line 203),
`phases/02-extraction-integrity.md` task 2.2 (lines 30–35).

**What is wrong:** notes.md D4 explicitly says "unknown binary content is not treated as text", but
R6 and task 2.2 define routing only for JSON media types, `text/plain`/`text/markdown`, and HTML;
they do not say whether an unknown binary media type (for example `application/octet-stream` or
`image/png`) or a missing/unparseable `Content-Type` becomes `fetch_failed`, `extraction_failed`,
`empty`, or attempts trafilatura/browser. The task's fixture list also omits a binary/unknown-type
case. A Decision detail therefore has no explicit task or test.

**Evidence:** `notes.md:171-172`: "`text/html`/`application/xhtml+xml` use trafilatura; unknown
binary content is not treated as text."; `phases/02...:34-35` fixture list: "fixtures for 403, 429,
202, malformed JSON, GitHub JSON, plain/markdown, HTML."

### N1 · Nit · `DDGS` validation "before conversion" does not fit the current conversion boundary

`notes.md` D3 (lines 128–132) says DDGS row validation happens "before conversion", but
`DdgsEngine.search` already converts raw ddgs dicts through `convert_ddgs_result` before returning
`SearchResult` (`features/web_search/engines.py:185-189`), while notes D3 keeps sync parser
signatures and `DdgsEngine` constructors unchanged; clarify that validation runs on returned
`SearchResult` fields or expose raw rows deliberately.

### N2 · Nit · Inverted-test list omits `tests/test_tools.py`

`notes.md` D7 (lines 244–249) says existing tests whose expectations invert "must be updated
explicitly" but omits `tests/test_tools.py`, whose `FakeService` lacks new required
fields/`request_id` (`tests/test_tools.py:8-100`) and whose exact Markdown assertions
(`tests/test_tools.py:122-143`, `146-177`, `179-185`) invert once the diagnostics footer and richer
provider error text are added.

### N3 · Nit · Impact lists `config.py` but no config change, and omits `server.py` for startup logging

`plan.md:254` lists `config.py` while notes D2 (`notes.md:68`) says there is "no new required config";
conversely `notes.md:205-209` says to configure third-party log suppression "at server startup",
whose entrypoint is `server.py` (Service Kit's `main` calls `logging.basicConfig` before starting the
service), yet `server.py` is absent from Impact. Either add `server.py` or specify a module-level
logging filter in the impact/task text.

### N4 · Nit · Resolver hop-timeout cap conflicts with `HTTP_TIMEOUT_SECONDS` location

`notes.md` D3 (line 118) caps per-hop timeout at `HTTP_TIMEOUT_SECONDS`, but that constant lives in
`features/web_search/service.py:44`, which imports `url_safety.py` (`service.py:40`); defining the
resolver in `url_safety.py` cannot import it from `service.py` without a circular import. Task 1.3
should state that the cap is passed in/configured or the constant is relocated.

### N5 · Nit · Phase 02 lists `R9` as delivered before the 4.0.0 packaging is in Phase 03

`phases/02-extraction-integrity.md:7` declares `delivers: [R5, R6, R7, R9]`, but R9 includes
`pyproject.toml`/`uv.lock` 4.0.0 and the fresh locked-sync version check (`plan.md:174-178`), which
are only in `phases/03-contract-release-verification.md` task 3.1 (lines 25–27) and final doc work in
task 3.2; Phase 02 tasks 2.7–2.8 do not bump the version or complete all R9 artifacts.
