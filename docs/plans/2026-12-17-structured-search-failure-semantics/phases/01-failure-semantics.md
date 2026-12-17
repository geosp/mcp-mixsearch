---
phase: 1
title: Failure semantics, extraction states and contract release
status: draft
branch: null
base: null
delivers: [R1, R2, R3, R4, R5, R6, R7, R8, R9]
design_review: { status: passed, rounds: 1, last: 2026-12-17 }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 01 · Failure semantics, extraction states and contract release

## Goal

Search tools distinguish total engine failure, legitimate empty results and partial success, preserve
engine/fallback outcomes, expose schema-enforced extraction states, classify provider failures safely
without raw exception text, run on Service Kit v0.4.1, and pass deterministic protocol and real-service
tests across modes and transports with updated 3.0.0 contract documentation.

## Tasks

### 1. Service Kit upgrade

- [ ] 1.1 Upgrade `mcp-service-kit` to tag `v0.4.1` in `pyproject.toml`, refresh `uv.lock`, and
      confirm the installed kit exposes `ErrorNormalizationMiddleware` and that existing tests pass
      against its outermost middleware (R7). Verify: `uv sync --locked && uv run python -c "import mcp_service_kit.errors"`.

### 2. Domain models and service

- [ ] 2.1 Add `SearchStatus`, `EngineStatus`, `EngineRole`, `ExtractionStatus`, `EngineOutcome`,
      `SearchExecutionError`; add `supported_sources` on real engines; make `_run_engine` record
      primary/fallback outcomes, skip unsupported engines without counting them, preserve fusion
      input order and RRF behavior, classify `success|partial|empty`, raise `SearchExecutionError`
      for `all_engines_failed`/`no_applicable_engine`, set extraction states
      `not_requested|success|empty|error`, redact service engine/extraction logs to class names, and
      make `UnsafeURLError` resolver messages exclude raw `OSError` text (R1, R2, R3, R4, R5, R6).
      Verify: `uv run pytest tests/test_service.py tests/test_url_safety.py`.
- [ ] 2.2 Update/add service tests for all applicable fail, all empty, mixed success/failure,
      unsupported sources, no applicable engine, partial with and without results, fallback
      success/failure and outcomes, extraction not_requested/success/empty/error with preserved
      error text, unchanged RRF ranking/provenance/dates, and redacted log assertions that reject
      raw exception secrets (R1, R2, R3, R4, R5, R6). Verify: `uv run pytest tests/test_service.py`.

### 3. Boundary schemas and tool

- [ ] 3.1 Constrain `SearchResponse`/`SummaryResponse` `status`, `engine_outcomes` and `fetch_status`
      with Literal enums; make the builder default missing `fetch_status` to `not_requested`; enforce
      extraction-state content/preview/word-count/error consistency in boundary validation; build
      `engine_outcomes`/new required fields and stamp `retrieved_at` once per response; keep every
      success Markdown string unchanged. Update inline fake service fixtures in `tests/test_tools.py`,
      `tests/test_discovery_contract.py` and other test harnesses to emit the new fields (R3, R4, R6,
      R9). Verify: `uv run pytest tests/test_structured_output.py tests/test_tools.py
      tests/test_discovery_contract.py`.
- [ ] 3.2 Split tool handlers into service call vs response formatting/model building: map
      `SearchExecutionError` to `search_failed` with `details.reason` and `details.engine_outcomes`,
      map unexpected service/build/format exceptions to fixed safe `internal_error` envelope (code
      `internal_error`), keep `url_not_allowed` with the safe domain reason, and log tool name, code
      and exception class chain without raw exception text or traceback; remove broad raw-exception
      `search_failed` handlers (R2, R5). Verify: `uv run pytest tests/test_tools.py
      tests/test_structured_output.py`.
- [ ] 3.3 Add real-service regression tests with controlled engines and extractors covering full
      search and summaries: all applicable fail, all empty, partial, unsupported, fallback
      success/failure, extraction skipped/success/empty/error, service exception -> `internal_error`,
      malformed row (`results=None` or invalid `fetch_status`) -> `internal_error`, `url_not_allowed`
      without resolver error text, and no raw secret in content/structuredContent/logs (R1-R5). Verify:
      `uv run pytest tests/test_structured_output.py tests/test_tools.py`.

### 4. Protocol harness and compliance

- [ ] 4.1 Replace the loopback fixture's free-port race and fixed teardown sleeps with pre-bound owned
      sockets passed to `uvicorn.Server.run(sockets=[...])`, daemon server threads with captured
      startup/runtime exceptions, async readiness on `server.started`, bounded joins and socket
      cleanup on every path; add a startup-failure cleanup test; make `tests/_protocol_support.py`
      drive a real `WebSearchService` with controlled engines and an extractor assigned to
      `service.extractor` after construction (R8). Verify: `uv run pytest
      tests/test_protocol_compliance.py`.
- [ ] 4.2 Extend protocol tests to cover success, empty, partial, search_failed (both tools),
      extraction `not_requested`/`success`/`empty`/`error`, internal_error, url_not_allowed, invalid
      arguments and unknown tool across eager/dynamic modes over stdio and Streamable HTTP, with
      advertised-schema validation and no raw exception text (R2-R5, R7, R8). Verify: `uv run pytest
      tests/test_protocol_compliance.py`.

### 5. Contract docs and release

- [ ] 5.1 Rewrite `docs/tool-contract.md`, `docs/examples/` examples JSON and `docs/compatibility.md`
      for the 3.0.0 contract: status/outcome/extraction vocabularies, partial/empty representations,
      `search_failed` details, framework codes from kit v0.4.1, redaction, release pairing, consumer
      migration from 2.0.0 and mx-knowledge guidance; update the doc-example test allowlist to include
      framework codes; bump `pyproject.toml` to 3.0.0; update `CHANGELOG.md`, `docs/decision-log.md`,
      `AGENTS.md` (R9). Verify: `uv run pytest tests/test_contract_doc_examples.py` and
      `uv run /home/geo/.agents/skills/impl-plan/plan-tool.py check docs/plans/2026-12-17-structured-search-failure-semantics`.
- [ ] 5.2 Add the manual-check record under
      `docs/demos/2026-12-17-structured-search-failure-semantics/README.md` and run full verification
      (`uv sync --locked`, `ruff check .`, `ruff format --check .`, `mypy`, `pytest`,
      `sync_agents.py --check`) recording exact output in the PR (R9). Verify: all commands exit 0.
