# Design review 01 · codebase fit

Reviewed plan: `docs/plans/2026-12-17-structured-search-failure-semantics/` (the path requested as
`2026-12-17-structured-search-semantics` does not exist; the actual plan directory is
`2026-12-17-structured-search-failure-semantics`).

Inputs read: `plan.md`, `phases/01-failure-semantics.md`, `notes.md`, both accepted ADRs (0001, 0002),
`AGENTS.md`, `CLAUDE.md`, and the code, tests and docs named by the plan.

## Claims verified against the repository and dependencies

- Code paths and symbols named by the plan exist: `features/web_search/{models,service,schemas,tool,engines}.py`,
  `fusion.py`, `url_safety.py`, `tests/test_service.py`, `tests/test_structured_output.py`,
  `tests/test_tools.py`, `tests/test_protocol_compliance.py`, `tests/_protocol_support.py`,
  `tests/test_contract_doc_examples.py`, `docs/tool-contract.md`, `docs/compatibility.md`,
  `docs/examples/tool-contract-examples.json`, `CHANGELOG.md`, `docs/decision-log.md`.
- Current pin is `mcp-service-kit @ v0.4.0` (`pyproject.toml:36`, `uv.lock:1195-1197`). GitHub tag
  `v0.4.1` exists and its `src/mcp_service_kit/errors.py` defines `ErrorNormalizationMiddleware`,
  `INVALID_ARGUMENTS = "invalid_arguments"` and `UNKNOWN_TOOL = "unknown_tool"`, and its `server.py`
  installs the normalizer first (outermost). R7/1.1 are accurate.
- Baseline test collection is 243 tests collected, 4 deselected, matching `notes.md`'s baseline
  evidence. The reproduction claims in `notes.md` match the current code:
  `service.py:113-141` always returns `status: "success"`; `models.py:27` defaults `fetch_status` to
  `"success"`; `schemas.py:30,40,60` use unrestricted `str`; `tool.py:103-105,144-146` maps broad
  exceptions to raw-text `search_failed`; `_protocol_support.py:20-71` is a canned fake service; and
  `tests/test_protocol_compliance.py:39-44,91-93` has the free-port race and `time.sleep(0.2)`.
- `uvicorn.Server.run(sockets=...)` exists in the installed uvicorn 0.54.0 and accepts pre-bound
  sockets, so the D6 harness mechanism is available.
- No Decision contradicts an accepted, un-superseded ADR without an Open question. The engine
  capability/status additions and kit upgrade preserve ADR-0001's parallel RRF/fallback behavior and
  ADR-0002's image/entrypoint contract.

## Findings

### Major — `notes.md` D4 claims provider logging already omits raw exception text; the code and a test contradict this

Location: `notes.md:90-92` (D4), `plan.md:52-58` (R5 / task 3.3), `features/web_search/service.py:205,233`.

`notes.md:90-92` says: “Provider logging records tool name, code, and exception class chain only;
raw exception messages and tracebacks are not logged by provider code today or in this change.”
That is false in the current tree: `service.py:205` logs
`f"Search engine {engine.name} failed: {e!r}"`, `service.py:233` logs
`f"Content extraction failed for {result.url}: {e}"`, and `tool.py:104,145` use `logger.exception`
(which emits tracebacks). Existing `tests/test_service.py:108` explicitly asserts `"boom" in
caplog`. Task 3.2 only directs changes to the tool handlers, while task 3.3 (line 58) requires
“no raw secret in content/structuredContent/logs”. Unless task 2.1/3.2 also redacts the service's
engine-failure and extraction-failure logging (and updates `tests/test_service.py:108`), a secret in
an engine/extraction exception will still be logged and task 3.3's log assertion will fail. The
plan should either add that service-logging change to the tasks or narrow the D4/3.3 claim to
tool-level logs only.

### Major — R5's absolute “No error result exposes raw exception text” conflicts with preserving `url_not_allowed`'s `UnsafeURLError` text

Location: `plan.md:125-127` (R5), `plan.md:194` (D4), `features/web_search/tool.py:170-172`,
`tests/test_structured_output.py:217-218`, `tests/test_tools.py:165-170`,
`docs/tool-contract.md:130-133`.

R5 says “No error result exposes raw exception text.” D4 says the single-page tool “keeps
`url_not_allowed` for `UnsafeURLError`”, and the current handler returns
`error_envelope("url_not_allowed", f"URL not allowed: {e}")` (`tool.py:172`), where `str(e)` is the
`UnsafeURLError` message and can include the host (and for “URL has no host” includes the full URL,
`url_safety.py:81`). Existing tests and the documented error example assert that message text
(`test_structured_output.py:218`, `test_tools.py:170`, `docs/tool-contract.md:126,133`). The plan
must state whether `url_not_allowed` keeps this domain message (making R5's “no raw exception text”
exception explicit) or redacts it (then update the existing tests and contract example). As written
the acceptance criterion is untestable/contradictory for that branch.

### Major — Builder's default `fetch_status` remains `"success"`, which the new extraction-state validation rejects for rows missing extraction fields

Location: `plan.md:45-48` (task 3.1), `plan.md:184-188` (D3), `features/web_search/schemas.py:90`,
`tests/test_structured_output.py:282-302`.

D3 says “The internal dataclass default becomes `not_requested`” (`models.py`) and task 3.1 says to
enforce extraction-state consistency in boundary validation. It does not say to change the boundary
builder's default: `schemas.py:90` still uses
`fetch_status=result.get("fetch_status", "success")`. Under D3's table, `success` requires non-null
`full_content`/`content_preview` and `word_count > 0`, so existing service fixtures that omit
`fetch_status` (notably `NullMetaService` in `tests/test_structured_output.py:282-302`, whose row is
missing `fetch_status`, `full_content`, `content_preview` and `word_count`) would now fail model
construction and map to `internal_error`. That conflicts with the existing preservation test
`test_null_metadata_row_stays_a_success` (`test_structured_output.py:296-302`) and the prior
decision-log rule that null metadata degrades to empty strings. Task 3.1 should explicitly change
the builder default to `not_requested` (or explicitly state the intended behavior and update the
test), and task 3.3's “malformed row -> `internal_error`” scenario should identify a row that is
actually malformed rather than one missing optional extraction metadata.

### Nit — `tests/test_discovery_contract.py` fake service fixtures are not covered by any phase task and will fail the new strict schema

Location: `tests/test_discovery_contract.py:22-60`, `tests/test_tools.py:20-66`, `phases/01-failure-semantics.md:43-59,81-83`. These fixtures omit the new required `engine_outcomes`, and some `success` rows omit `content_preview`/`word_count`; once task 3.1's schema is enforced their calls fail validation/`internal_error`, yet no task names updating `test_discovery_contract.py` (only the full `pytest` run in 5.2 would catch it).

### Nit — D6/notes assume an injectable controlled extractor that `WebSearchService.__init__` does not accept

Location: `notes.md:107-112` (D6), `plan.md:204-210` (D6), `features/web_search/service.py:41-82`, `phases/01-failure-semantics.md:63-66` (task 4.1). The constructor creates `ContentExtractor` internally and has no `extractor` parameter, so task 4.1 must explicitly assign `service.extractor` after construction or add an injection parameter; the plan should state which.

### Nit — Protocol extraction-state coverage omits the `empty` extraction state

Location: `phases/01-failure-semantics.md:67-71` (task 4.2), `plan.md:113-121` (R4), `plan.md:149-156` (R8). Task 4.2 lists wire coverage for extraction `not_requested`/`success`/`error` but not `empty`, while R4/R8 require each extraction state over both transports and modes; add the `empty` extraction scenario or explicitly rely on the service-level test in 3.3.

### Nit — `notes.md` D2's “No exception text is carried on the wire” is broader than R4's preserved per-result extraction `error`

Location: `notes.md:47-48` (D2), `plan.md:121` (R4), `plan.md:219-220` (Assumptions), `features/web_search/schemas.py:31`. Scope the sentence to `engine_outcomes`; as written it contradicts the intentionally preserved `SearchResultItem.error` extraction text.

### Nit — Contract-example test allowlist only knows the three provider codes, not the new kit framework codes

Location: `tests/test_contract_doc_examples.py:25`, `phases/01-failure-semantics.md:73-80` (task 5.1). `ERROR_CODES` is `{"url_not_allowed", "search_failed", "internal_error"}`, while task 5.1 adds Service Kit `v0.4.1` framework codes (`invalid_arguments`, `unknown_tool`, `tool_error`, `authorization_error`) to the documented contract/examples; update the test allowlist (or keep framework envelopes out of the JSON examples) so task 5.1's verification passes.
