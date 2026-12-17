---
phase: 1
title: Failure semantics, extraction states and contract release
status: in-progress
branch: feat/28-structured-search-failure-semantics
base: e132a396933c35842b2613ecfd5e6eee0834014a
delivers: [R1, R2, R3, R4, R5, R6, R7, R8, R9]
design_review: { status: passed, rounds: 2, last: 2026-12-17 }
impl_review: { status: passed, rounds: 2, last: 2026-12-17 }
approved: 2026-12-17
---

# Phase 01 · Failure semantics, extraction states and contract release

## Goal

Search tools distinguish total engine failure, legitimate empty results and partial success, preserve
engine/fallback outcomes, expose schema-enforced extraction states, classify provider failures safely,
run on Service Kit v0.4.1, and pass deterministic protocol and real-service tests across modes and
transports with updated 3.0.0 contract documentation.

## Tasks

### 1. Service Kit upgrade

- [x] 1.1 Upgrade `mcp-service-kit` to tag `v0.4.1` in `pyproject.toml` and refresh `uv.lock`; confirm
      the installed kit exports `ErrorNormalizationMiddleware` and installs it outermost in
      `create_mcp_app` with `OutputValidationMiddleware` innermost (R7). Verify:
      `uv sync --locked && uv run python -c "from mcp_service_kit.errors import ErrorNormalizationMiddleware"` (note: class name `ErrorNormalizationMiddleware`) and a middleware-order test.

### 2. Domain models and service

- [x] 2.1 Add `SearchStatus`, `EngineStatus`, `EngineRole`, `ExtractionStatus`, `EngineOutcome`, and `SearchExecutionError` in `models.py`; declare `supported_sources` on `SearchEngine` implementations and derive their `search` source guards from it; make `_run_engine` return `(EngineOutcome, results)` recording `success|empty|error|timeout|unsupported`, preserve fusion input order/empty lists for unsupported engines, classify `success|partial|empty` across primary+attempted fallback, raise `SearchExecutionError` for `all_engines_failed`/`no_applicable_engine`, set extraction states `not_requested|success|empty|error` with preserved extraction error text, redact service/extraction debug logs to exception class names, and make `UnsafeURLError` use safe domain reasons (generic no-host message; resolver `OSError` text dropped). (R1, R2, R3, R4, R5, R6). Verify: `uv run pytest tests/test_service.py tests/test_url_safety.py`.
- [x] 2.2 Update/add service tests for all applicable fail, all empty, mixed success/failure, unsupported sources, no applicable engine, partial with and without results, fallback success/failure/outcomes, extraction states, unchanged RRF ranking/provenance/dates, and log redaction rejecting raw exception secrets (R1, R2, R3, R4, R5, R6). Verify: `uv run pytest tests/test_service.py`.

### 3. Boundary schemas and tool

- [x] 3.1 Add `EngineOutcomeItem` and Literal constraints for `status`, engine status/role and `fetch_status`; require `engine_outcomes` and `status` on `SearchResponse`/`SummaryResponse`; require and validate extraction-state consistency in `SearchResultItem`; make the builder default a missing internal `fetch_status` to `not_requested` (never `success`), emit the new fields and stamp `retrieved_at` once per response; keep successful Markdown byte-for-byte unchanged; update inline fake fixtures in `tests/test_tools.py`, `tests/test_discovery_contract.py`, `tests/test_structured_output.py` and test harnesses (R3, R4, R6, R9). Verify: `uv run pytest tests/test_structured_output.py tests/test_tools.py tests/test_discovery_contract.py`.
- [x] 3.2 Split tool handlers into service call and response formatting/model building: map `SearchExecutionError` to `search_failed` with `details.reason` and `details.engine_outcomes`; map unexpected service or response-building exceptions to fixed safe `internal_error`; keep `url_not_allowed` with safe guard reason; log tool name/code/exception class chain without raw exception text; let kit normalize framework errors; remove broad raw-exception `search_failed` handlers (R2, R5). Verify: `uv run pytest tests/test_tools.py tests/test_structured_output.py`.
- [x] 3.3 Add real-service regression tests with controlled engines and extractors covering full search and summaries: all fail, all empty, partial, unsupported, fallback success/failure, extraction skipped/success/empty/error, service exception -> `internal_error`, malformed boundary row -> `internal_error`, `url_not_allowed` safe reason without resolver/no-host echo, framework invalid/unknown errors, no raw secret in content/structuredContent/logs; update old tests asserting raw exception text (R1-R5). Verify: `uv run pytest tests/test_structured_output.py tests/test_tools.py`.

### 4. Protocol harness and compliance

- [x] 4.1 Rewrite the HTTP protocol fixture to bind owned sockets before serving and pass them to `uvicorn.Server.run(sockets=[...])`, run daemon threads that capture `BaseException`/`SystemExit` startup failures, wait on `server.started` or thread exit with an async deadline, perform bounded joins and close sockets on all paths, and add a startup-failure cleanup test; rebuild `tests/_protocol_support.py` around real `WebSearchService` with controlled engines and a controlled extractor assigned to `service.extractor` after construction, with query selectors `q`, `empty`, `partial`, `fail`, `fallback`, `blocked`, `malformed` and URL triggers for single-page errors (R8). Verify: `uv run pytest tests/test_protocol_compliance.py`.
- [x] 4.2 Extend protocol compliance tests across eager/dynamic modes and stdio/Streamable HTTP for success, empty, partial, search_failed (both search tools), extraction `not_requested`/`success`/`empty`/`error`, malformed-search internal_error, service internal_error, url_not_allowed, invalid_arguments and unknown_tool, validating advertised schemas and asserting no raw exception text (R2-R5, R7, R8). Verify: `uv run pytest tests/test_protocol_compliance.py`.

### 5. Contract, docs and release

- [x] 5.1 Update `docs/tool-contract.md`, `docs/examples/tool-contract-examples.json`, `docs/compatibility.md`, `CHANGELOG.md`, `docs/decision-log.md`, `AGENTS.md` and `tests/test_contract_doc_examples.py` for the breaking 3.0.0 contract: status/outcome/extraction vocabularies, partial/empty representations, search_failed details, kit v0.4.1 framework codes, safe messages/redaction, release pairing, consumer migration from 2.0.0 and mx-knowledge notes; bump `pyproject.toml` to 3.0.0 (R9). Verify: `uv run pytest tests/test_contract_doc_examples.py` and plan-tool check.
- [x] 5.2 Record the manual check under `docs/demos/2026-12-17-structured-search-failure-semantics/README.md` and run all repository checks (`uv sync --locked`, `ruff check .`, `ruff format --check .`, `mypy`, `pytest`, `sync_agents.py --check`) capturing exact results (R9). Verify: all commands exit 0.
