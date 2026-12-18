# Implementation review: PR #29 (`1e48ce6..d2d5633`), issue #28

## 1. Verdict

**Pass with Nits.** No Blocker or Major remains. I checked every requirement (R1–R9) and every decision against the code, the tests and the installed Service Kit v0.4.1, and they hold. The findings below are documentation inaccuracies, weak test assertions and edge cases that real engines don't hit. None of them changes how a client classifies a response.

How the main promises are met:

- **Total failure, empty and partial results (R1–R3).** `_multi_engine_search` (`service.py:190-246`) builds outcomes in configured order and appends the fallback only when it was tried. Engines that don't support the source are excluded from both the success and failure counts. It raises `SearchExecutionError` only when no applicable engine exists or none succeeded. Any applicable `error` or `timeout` makes the status `partial`, even with zero results.
  - Every branch is tested through a real `WebSearchService`. That includes a timeout alongside a success, partial with zero results, fallback success and failure, a fallback that doesn't support the source, and three primaries plus a fallback. The same states are exercised in eager and dynamic modes over stdio and Streamable HTTP.
- **RRF ranking and provenance (R6).** Fusion still receives one list per primary in configured order, with an empty list for an unsupported engine. Ranking and tie-break order are therefore unchanged; `fusion.py` itself was not modified.
- **Extraction states (R4).** The advertised JSON Schema requires `fetch_status` and restricts it to the four values. `SearchResultItem._consistent_extraction_state` enforces the matching content fields. A missing value becomes `not_requested`. Extraction errors keep their actual text, falling back to the exception class name when the text is blank.
- **Error classification and redaction (R5).**
  - Only `SearchExecutionError` becomes `search_failed`. Service failures, formatting failures, model-building failures and failures while building the error details all become a fixed `internal_error`.
  - `url_not_allowed` returns only the URL guard's reason, with the resolver's OS error text and the full URL removed.
  - A grep confirms no `{e}`, `{e!r}` or `logger.exception` call remains in `features/`.
- **Service Kit pass-through (R7).** In the installed kit v0.4.1, `ErrorNormalizationMiddleware` acts only on raised exceptions, so the provider's returned error results pass through unchanged. `OutputValidationMiddleware` skips results with `is_error` set. Tests check both middleware positions in both discovery modes.
- **Protocol fixture (R8).** Sockets are bound before serving and owned by the test; server threads are daemon threads; startup failures, including `SystemExit`, are captured; joins have a time limit; and sockets are closed on every path.
- **Examples (R9).** Every success example in `tool-contract-examples.json` also passes the pydantic boundary models, not only the JSON Schema (I checked this by running them).

## 2. Findings

| # | Sev | Location | Req / Dec / Task | Failure scenario | Evidence | Exposing test |
|---|---|---|---|---|---|---|
| N1 | Nit | `features/web_search/service.py:271`, `:309` | R3, R4 | An engine returns a non-list such as `None` while another engine succeeds: `len(None)` runs outside the `try`. The whole call becomes `internal_error` instead of `partial` with that engine marked `error`. Same if an extraction exception's `__str__` raises (R4 says extraction failure keeps the call successful). Reproduced both. This already happened before the PR and real engines always return lists. | `count = len(results)` sits after the `try`/`except`; `message = str(exc).strip()` sits inside the `except` handler. | Missing: an engine returning `None` next to a good engine, expecting `partial` with an `error` outcome. |
| N2 | Nit | `service.py:264`; `docs/tool-contract.md` (engine outcome table) | R1, D1 | `timeout` means only the provider's own time limit or a built-in `TimeoutError`. `httpx.ReadTimeout` and Playwright's `TimeoutError` are not `TimeoutError` subclasses (checked the class hierarchy), so they report `error`. The Brave browser fallback has a 15 s navigation limit (`browser.py:19`), shorter than its 30 s budget, so a slow fallback page reports `error`, almost never `timeout`. An engine raising `TimeoutError` itself is logged as "timed out after 10s" (reproduced). Classification is unaffected: both count as failure. | Docs describe `status` only as "Engine attempt outcome". | Doc fix: define `timeout` as "exceeded the provider's per-engine time limit". |
| N3 | Nit | `docs/tool-contract.md`; `docs/examples/tool-contract-examples.json` | R9 | The example engine sets can't occur in the shipped configuration: `DuckDuckGo` is always a primary but is missing from every full-search example. `no_applicable_engine` can't occur either, because `DDGS` supports all four sources and unknown sources fall back to `web`. A consumer could build handling around a state the shipped server never emits. | `_build_engines` always adds DDGS and DuckDuckGo; `filters.py` `SOURCES` lists the four sources DDGS supports. | Doc fix: say `no_applicable_engine` arises only with custom engine sets; add DuckDuckGo to the examples. |
| N4 | Nit | `docs/plans/.../plan.md:152-158` | D5 | The `### D5` heading was deleted in `e132a39`, so the D5 text (3.0.0 versioning, rollout and pinning) now reads as part of D4. Anyone tracing "D1–D6" finds no D5. | `git log -S"### D5"` shows it was added in `39952da` and removed in `e132a39`. | Not applicable. |
| N5 | Nit | `docs/plans/.../notes.md:126` | D6, Task 4.1 | The notes still say `malformed` makes an engine return an invalid `fetch_status`. The harness actually uses `published_date=123`, because fusion resets `fetch_status`. That deviation was already accepted (IR1-N21), but the notes were never corrected. | `tests/_protocol_support.py`, the `malformed` branch. | Not applicable. |
| N6 | Nit | `README.md:12`, `:98` | R9 | The README still says a failing engine "is logged and skipped" and doesn't mention `search_failed`, `status` or `engine_outcomes`, and doesn't link to `tool-contract.md` or `compatibility.md`. R9 doesn't require the README, but it is the operator-facing description. | README text. | Not applicable. |
| N7 | Nit | `tests/test_contract_doc_examples.py:52,107,110` | R9 | Examples are checked only against the JSON Schema. A future example with `fetch_status: "success"` and null content, or `status: "empty"` with results, would still pass. The current examples are valid (I ran them through the pydantic models). | Uses `jsonschema.validate` only. | Add `SearchResponse`/`SummaryResponse.model_validate` for each example. |
| N8 | Nit | `tests/test_contract_doc_examples.py:91` | — | Tautological assertion: `assert "foo" not in text or True`. | Line 91. | Remove it. |
| N9 | Nit | `tests/test_structured_output.py:229` | R5 | Checks that `"engine exploded"` is absent, but the fake service never produces that text, so the check can't fail. | Line 229. | Put a secret in the fake's exception text, or assert the exact message. |
| N10 | Nit | `tests/test_structured_output.py:255` | R5 | Accepts `"RuntimeError" in text`, which would allow the exception class name in client text even though the contract promises a fixed message. The protocol tests do pin the exact message, so this is only weak, not a gap. | Line 255. | Assert the exact fixed message. |
| N11 | Nit | `tests/test_service.py` | Plan Risks ("add ranking/fusion regression tests") | No test places an unsupported engine before contributing engines and checks ranking and provenance. By inspection the risk is negligible: dropping empty lists can't change the relative engine order, which is the only tie-break input. | Risks section of `plan.md`. | Optional: an unsupported engine first, with ranking and `engines` asserted. |
| N12 | Nit | `tests/test_structured_output.py:94-103` | R2, R3 | Uses `pytest.raises(Exception)`, which passes on any failure, including a typo. `test_advertised_schema_requires_fields_and_rejects_unknown_enums` covers the same promise properly. | Lines 94-103. | Narrow to `pydantic.ValidationError`. |

The accepted items (IR1-N2, IR1-N10, IR1-N22, IR2-N2, IR2-N10, IR2-S5) were not reopened: I found no new evidence against them.

## 3. Lens status

- Contract: completed
- Failure and retry: completed
  - Search runs are stateless per call: fusion creates fresh `SearchResult` objects, and the semaphore is created per call. Cancellation propagates.
  - The only state shared across calls is the URL guard's cache, which predates this PR and is unchanged.
  - The DDGS worker thread surviving its time limit is a known limitation already recorded in the notes.
- Scope and composition: completed
  - The per-engine time limit, the fallback trigger, the per-call semaphore and the provider-handler-before-kit layering were each checked where they are created and where they are enforced.

## 4. Checks run

| Command | Result |
| --- | --- |
| `uv sync --locked` | exit 0 (103 resolved, 100 audited) |
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | 125 files already formatted |
| `uv run mypy` | no issues in 14 source files |
| `uv run pytest -q` | 304 passed, 2 skipped, 4 deselected |
| `uv run .agents/sync_agents.py --check` | ok: 0 generated agent files out of date |
| `pytest -rs` | The 2 skips are the single-page tool's empty and partial examples, which don't exist by design |
| Version check | `mcp-service-kit` 0.4.1, `fastmcp` 4.1.4, `mcp` 2.3.0, `pydantic` 2.14.3, Python 3.13 |
| Read installed kit source | `errors.py` (classification, pass-through, cause chain) and `validation.py` (skips `is_error` results) |
| Pydantic check of every success example | all pass |
| Runtime probe script (scratchpad) | engine returns `None` → `internal_error` (N1); engine raises `TimeoutError` → `timeout` plus a misleading log (N2); exception `__str__` raises → `internal_error` (N1); leading-whitespace content → valid `success`; slow engine → `timeout`/`partial`; schema has `result_count` minimum 0 |
| Exception class hierarchy | Playwright and httpx timeouts are not `TimeoutError` subclasses (N2) |
| `gh issue view 28`, `gh pr view 29` | PR head matches `d2d5633`; the body records the verification results |

## 5. Not verified, or still a risk

- I did not run the live engines (`-m live` is deselected), the real Playwright browser path, the Docker build or CI.
- I could not observe the real-world `timeout`/`error` split for the Brave fallback (see N2).
- In the shipped configuration, a legitimate no-match web search with a failing Brave fallback is reported `partial`, not `empty`. That follows the plan, but it means `empty` (the cacheable state) only appears when the browser fallback also runs successfully.
- Third-party logs (httpx request lines with URLs, FastMCP internals) are outside what the provider can redact; this was accepted earlier.
- I did not check the `mx-knowledge` repository directly. No mutation testing was run in this review.
