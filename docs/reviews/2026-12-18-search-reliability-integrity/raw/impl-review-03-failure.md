# Implementation review — phase 03 · failure lens

- **Pinned diff:** `efca0317b8b8f4ab9ea1c1040ba32758a492bc27..d9908c176e0e8550fdcafea5dad0d1678c139404` (commit `d9908c1`, release 4.0.0 contract verification/demo)
- **Inputs:** `plan.md` (R9, R10, D7–D9), `phases/03-contract-release-verification.md`, `notes.md` D9, `AGENTS.md`, `docs/demos/README.md`
- **Verdict:** **FAIL** — Major findings open.

## Failure-lens inventory (pinned diff)

The diff adds no production runtime code: `features/` and `server.py` are untouched between `efca0317` and `d9908c1`. The only executable units in the diff are:

- The live-repeat script in `docs/demos/2026-12-18-search-reliability-integrity/README.md:48-77`:
  - `await service.search_and_extract(...)` at `:58` — live network side effects through DDGS/DuckDuckGo primaries and URL-resolution probes; `include_content=False` skips extraction; no outer timeout, retry, resume or overlap handling; the service owns engine/fallback/resolution deadlines and bounded retries.
  - `finally: await service.aclose()` at `:63-64` — cleanup side effect; no timeout/cancellation guard.
  - `asyncio.run(main())` at `:76` — no signal handling/cancellation; an unhandled `SearchExecutionError` aborts the check without a sanitized failure record.
  - `WebSearchConfig(brave_api_key=None)` at `:56` still builds the `BraveBrowserEngine` fallback (`service.py:214-216`), so fallback is configured (observed `not_needed`).
- The added assertion in `tests/test_discovery_contract.py:319`: synchronous read of a repository-relative path; no awaits, retries or cancellation, but cwd-sensitive (F5).

## Findings

### F1 · Major — Live repeat does not exercise HTTP MCP, direct or dynamic discovery; only one service-level query
- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:46-77`, `docs/plans/2026-12-18-search-reliability-integrity/phases/03-contract-release-verification.md` task 3.5 (`:48-51`).
- **Requirement/decision:** R10, task 3.5 ("against the 4.0.0 build (HTTP MCP, direct and dynamic discovery)"; "Repeat issue-recorded research queries verbatim where safe… record before/after outcomes, latency, blocked/JSON/redirect/date behavior and rate-limit/limitations"), notes.md D9 (`:323-329`).
- **Concrete failure scenario:** A regression in the tool wrapper, output-schema validation, dynamic `call_tool` proxy, or HTTP transport (for example a missing `details.request_id`, schema rejection of the new required fields, or direct/dynamic text divergence) passes phase 03 because the record only calls `WebSearchService.search_and_extract` directly from Python. The live record also does not demonstrate the new Markdown diagnostics footer or provider error text: the service is called below the MCP tool layer, and `request_id` is not printed. Re-running the documented command cannot reproduce any MCP contract behavior, and only one query is recorded against the issue's set of research queries.
- **Evidence:** The script imports `WebSearchService` and calls `search_and_extract` directly (`README.md:51-62`); there is no MCP app, stdio/HTTP client, `tools/call`, `search_tools`, or `call_tool` invocation. Output prints only `status`, result count/URLs/dates, `fallback`, and a subset of `engine_outcomes` (`:65-74`); no `request_id`, diagnostics footer, or error envelope is checked.
- **Exposing test/verification:** Run the sanitized live repeat through the 4.0.0 MCP server over HTTP (and/or stdio) in both eager direct-call and dynamic `search_tools`/`call_tool` modes, recording structured diagnostics and text for the same queries, including `request_id`, footer, and a total-failure case; add or reuse a protocol-client driver rather than calling the service directly.

### F2 · Major — Live repeat has no verified build identity (no commit hash and no 4.0.0 image digest/tag)
- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:19-32`, `docs/plans/2026-12-18-search-reliability-integrity/notes.md:325-329`, task 3.3 (`phases/03...:37-40`).
- **Requirement/decision:** R10 ("verified build identity"), task 3.3 ("Versions (commit, image digest/tag, dependencies, engine config without secrets)"), notes.md D9 ("Verified build identity = commit + image digest/tag").
- **Concrete failure scenario:** The "After" build is identified only as package `4.0.0` on "base commit `efca0317…` plus phase 03 release/docs changes", not by the actual phase 03 commit hash, and no 4.0.0 image digest or tag exists. Later commits on the branch change runtime behavior (`7bd288b`, `51a8ff1` exist locally), so re-running the live check at another revision produces outcomes that cannot be tied to the recorded evidence; the deploy/rollback path also has no immutable artifact to pin. If the claim is contested, there is no reproducible tree or image to inspect.
- **Evidence:** `README.md:26-31` explicitly says "No local 4.0.0 Docker image was built in this sandbox"; the "After" line gives only the base commit plus an uncommitted/unspecified "phase 03 release/docs changes" description. The demo format and D9 require the commit checked plus image digest/tag.
- **Exposing test/verification:** Record the full checked-out commit SHAs and the built image tag/digest (building the 4.0.0 image or recording the exact source tree ID), and add a check that the demo's Versions entries match `git rev-parse HEAD` / the image digest.

### F3 · Major — Recorded live observations cannot be reproduced from the documented command
- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:80-82`, `:46-77`; task 3.3/3.5 (`phases/03...:37-51`).
- **Requirement/decision:** R10 / task 3.3 ("exact sanitized Commands"), task 3.5 ("record before/after outcomes, latency, blocked/JSON/redirect/date behavior and rate-limit/limitations"), notes.md D9 (`:325-329`).
- **Concrete failure scenario:** The record claims "DDGS `error/invalid_result` rejected 3 rows" and "3448 ms", but the documented script prints neither rejected-row counts nor any latency/duration, and `result` does not include a rejected-row count; it prints only `result_count` (accepted rows) and no timer. Re-running the exact command cannot regenerate the recorded numbers, so the evidence cannot be audited or repeated. The latency field required by task 3.5 is present only as prose. The live repeat also does not record the required blocked/JSON/redirect behaviors from live traffic (the After bullets mix them with deterministic-suite claims under "deterministic suite and one live repeat", without attribution).
- **Evidence:** The script output fields are `status`, `results`, `url_kinds`, `relative_urls`, `published_dates`, `fallback`, and per-outcome keys `engine,role,status,result_count,error_code,retryable,upstream_status` (`README.md:65-74`); there is no rejected count, duration, request_id, or accuracy of the "3448 ms" figure. `Result:` prose also lacks explicit test counts/exit evidence for the documented checks.
- **Exposing test/verification:** Instrument the live command to print request_id, per-stage/per-engine durations, rejected-row counts, and to record each query's structured/text result; separate deterministic-suite evidence from live-repeat evidence and add a check that every number in "Observed … output" is emitted by the command.

### F4 · Major — Task 3.4's finding-to-fixture map is not recorded; coverage audit is unverifiable
- **Location:** `docs/plans/2026-12-18-search-reliability-integrity/phases/03-contract-release-verification.md:41-47` (task 3.4), `notes.md:300-321` (planned categories only), demo prose `README.md:93-108`.
- **Requirement/decision:** Task 3.4 ("Audit deterministic coverage against every issue #30 finding/supplemental criterion … add missing tests … Verify: all checks pass and finding-to-fixture map is recorded"); R9.
- **Concrete failure scenario:** The task is ticked `[x]`, but no finding→test/fixture mapping exists in the phase, notes, or demo. If a later edit removes or breaks the fixture for one issue #30 finding (for example JSON content-type routing, retry/build-deadline, or `result_index` logging), there is no recorded mapping to detect the coverage loss, and a fresh audit must redo the mapping from scratch. The verify clause cannot be checked from the repository state.
- **Evidence:** `grep -rn "finding-to-fixture\|finding to fixture\|fixture map"` matches only the requirement text in `phases/03...:47`; `notes.md` D8 maps findings to requirements/fixes and D9 lists fixture categories, and the demo gives prose bullets, not a finding→test mapping.
- **Exposing test/verification:** Add the finding-to-test/fixture table (issue finding/supplemental criterion → test node id(s)/fixture names), and preferably a small check that each referenced test id exists in the suite.

### F5 · Nit — New version assertion reads a cwd-relative documentation path
- **Location:** `tests/test_discovery_contract.py:319` (import at `:7`); contrast the existing `Path(__file__).resolve().parent.parent` pattern in `tests/test_contract_doc_examples.py:18,96`.
- **Requirement/decision:** R9 deterministic protocol/docs validation; task 3.4 checks pass from a clean checkout.
- **Concrete failure scenario:** Running the test from outside the repository root (for example `/tmp` or an IDE workspace) raises `FileNotFoundError` before the assertion, despite the test otherwise being valid; it also makes the middleware-order test depend on doc wording.
- **Evidence:** `Path("docs/tool-contract.md")` was introduced while the existing doc-example tests resolve from `__file__`; the diff adds this relative path without a fixture.
- **Exposing test/verification:** Run `uv run pytest /home/geo/develop/projects/mcp-mixsearch/tests/test_discovery_contract.py` from a non-repo cwd; fix to resolve via `Path(__file__).resolve().parent.parent`.

### F6 · Nit — Demo record omits required `Result` pass/fail line and Machine CPU/GPU fields
- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:3-17`; format `docs/demos/README.md:10-18`; task 3.3 verification.
- **Requirement/decision:** Task 3.3 "record contains every demo-format field"; demo format asks for `Result` pass/fail in one line and Machine CPU/GPU/OS.
- **Concrete failure scenario:** A format check cannot confirm the verdict or hardware context; the record starts with a paragraph of claims rather than an explicit `pass`/`fail` line, and Machine lists only host OS/Python/secrets with no CPU/GPU.
- **Evidence:** Section starts with "Completed the phase 01–03 implementation…" rather than `- **Result:** pass.` and Machine has no CPU/GPU entry.
- **Exposing test/verification:** Add the explicit Result line and Machine CPU/GPU values (or "no GPU used") per demo format.

### F7 · Nit — Task 3.6 is ticked while `AGENTS.md` still reports no active plan
- **Location:** `docs/plans/2026-12-18-search-reliability-integrity/phases/03-contract-release-verification.md:52-55`; `AGENTS.md` status paragraph.
- **Requirement/decision:** Task 3.6 ("update `AGENTS.md` active-plan/status text when the plan closes"; verify AGENTS changes present and consistent).
- **Concrete failure scenario:** The plan/phase statuses remain `in-progress` and `AGENTS.md` still says "no active plan", yet 3.6 is checked `[x]`; if the phase is closed from these checkboxes, `AGENTS.md` stays stale.
- **Evidence:** The diff does not touch `AGENTS.md`; the current file still states no active plan. Either leave 3.6 unchecked until close or update the active-plan line when closing.
- **Exposing test/verification:** At phase close, `uv run .agents/sync_agents.py --check` plus inspect AGENTS status line matches the plan state.

### F8 · Nit — Live-repeat script has no failure handling/overall timeout around awaited service call
- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:55-76`; `features/web_search/service.py:393,397` (`SearchExecutionError` raised on all-engine/no-applicable failure).
- **Requirement/decision:** R10 manual check should record before/after outcomes including failure states safely; D9 live check.
- **Concrete failure scenario:** If the live repeat hits the total-failure state that issue #30 is about, `search_and_extract` raises `SearchExecutionError`; the script has no `except`, so it aborts with a traceback instead of printing the recorded reason/outcomes/fallback/request_id, and the documented "prints only whitelisted fields" promise is broken for the failure path. Also there is no overall deadline/cancellation around `await service.search_and_extract` or `await service.aclose`; a stalled provider/browser cleanup hangs the manual check.
- **Evidence:** `README.md:57-64` has `try/finally` only for `aclose()`; no `except`, no `asyncio.timeout`, no signal handling; `service.py:393-397` raises on total failure.
- **Exposing test/verification:** Run the script against a mocked all-engine failure (or inspect code path); add an `except SearchExecutionError` branch printing safe diagnostics and a bounded timeout if desired.

## Gate note

No runtime concurrency/retry/cancellation logic changed in this phase diff, so the failure lens finds no new retry/resume/overlap defect in product code. The blocking failures are in the verification/evidence path (F1–F4); F5–F8 are non-blocking nits.
