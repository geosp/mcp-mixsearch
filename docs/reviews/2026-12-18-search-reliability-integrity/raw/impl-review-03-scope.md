# Implementation review · phase 03 · scope lens

Diff: `efca0317b8b8f4ab9ea1c1040ba32758a492bc27..d9908c176e0e8550fdcafea5dad0d1678c139404`
Contract: `plan.md`, `phases/03-contract-release-verification.md` (delivers R9, R10)

Summary: 8 Major, 3 Nit, 0 Blocker.

## Findings

### F1 · Major — Task 3.4's finding-to-fixture map is not recorded

- **Location:** `docs/plans/2026-12-18-search-reliability-integrity/phases/03-contract-release-verification.md:41-47`;
  `docs/plans/2026-12-18-search-reliability-integrity/notes.md:282-321`;
  `docs/demos/2026-12-18-search-reliability-integrity/README.md`.
- **Requirement / decision:** Phase 03 task 3.4 verify clause ("all checks pass and finding-to-fixture map is recorded"); R9.
- **Concrete failure scenario:** The task is ticked `[x]`, but no finding→test/fixture mapping exists in the repository. A later change that deletes or renames the fixture for an issue #30 finding (for example JSON media-type routing, retry/deadline diagnostics, or `result_index` stage logs) leaves no recorded mapping to detect coverage loss; a fresh audit must redo the mapping from scratch, and the ticked Verify clause cannot be checked.
- **Valid evidence:** `grep -rn "finding-to-fixture\|finding to fixture\|fixture map"` matches only the requirement text in `phases/03-contract-release-verification.md:47`. `notes.md` D8 maps findings to fixes and D9 lists planned fixture categories, not to test node ids; the demo contains prose bullets, not a mapping.
- **Exposing test / verification:** Add a finding/supplemental-criterion → test node id(s)/fixture names table to `notes.md` or the demo, and a small check that each referenced test node id exists in `tests/`.

### F2 · Major — Promised retry/shared-provider fixtures are missing at this commit

- **Location:** `tests/test_search_reliability.py:177-265`; phase 03 task 3.4 (`phases/03-contract-release-verification.md:41-47`);
  `notes.md:304-306`.
- **Requirement / decision:** R2 ("attempts stop at max 2 attempts or deadline"; "DDGS and DuckDuckGo share a failing provider ... both report their own status/code/retryability within the deadline and partial results survive"); phase 03 task 3.4 coverage audit; notes D9 fixture list ("retry attempts/backoff/Retry-After seconds+HTTP-date/clipping skip/large Retry-After preserving 429 ... shared-provider failures").
- **Concrete failure scenario:** The suite covers a first-attempt retry that succeeds (`RateLimitOnce`), non-retryable/timeout outcomes, and a huge `Retry-After` skip, but never an always-retryable failure (max-attempt/second-attempt-failure diagnostic preservation), a backoff delay that leaves no usable deadline budget, or DDGS + DuckDuckGo failing against a shared provider with partial results surviving. If the retry loop made three attempts, overwrote the `rate_limited`/429 diagnostic with `timeout` on the second failure, or collapsed shared-provider outcomes, these tests would still pass.
- **Valid evidence:** `tests/test_search_reliability.py:177-265` contains no assertion for max attempts beyond the successful second attempt, no second-attempt failure path, no tiny-deadline backoff skip, and no test exercising both DDGS and DuckDuckGo as separate failing engines. `git grep "shared.*provider\|max.*attempt" d9908c1 -- tests` returns no matching tests.
- **Exposing test / verification:** Add a fake engine that always raises `SearchEngineRateLimitError` and assert `calls == 2`, elapsed bound, and preserved `rate_limited`/429/`retryable=True`; add a tiny-deadline backoff-skip assertion; add a shared-provider test with DDGS and DuckDuckGo both failing plus a successful engine and assert partial results plus distinct outcomes.

### F3 · Major — Demo record lacks the after-build's verified identity

- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:19-30`.
- **Requirement / decision:** R10 ("Versions (commit, image digest/tag, dependencies, engine config without secrets)"; "verified build identity"); phase 03 task 3.3; notes D9 ("Verified build identity = commit + image digest/tag").
- **Concrete failure scenario:** The "After" record gives only package version `4.0.0` at base commit `efca0317...` plus vague "phase 03 release/docs changes", and explicitly says no 4.0.0 image was built. There is no commit SHA for the tested tree and no image digest/tag for the 4.0.0 build, so the live observations cannot be tied to an exact artifact or reproduced; the required verified build identity is absent.
- **Valid evidence:** Demo lines 26-30; `plan.md:193` (R10 required fields/verified build identity) and `phases/03-contract-release-verification.md:37-40`.
- **Exposing test / verification:** Record the exact tested commit SHA and the 4.0.0 image digest/tag (build the local image if needed, or record the post-merge owner tag/digest before closing the check); add a doc check that the demo has non-placeholder commit, image digest/tag, package versions, and engine config fields.

### F4 · Major — Live repeat does not exercise the promised HTTP MCP / direct / dynamic paths or issue findings

- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:46-82` and `:93-117`;
  phase 03 task 3.5 (`phases/03-contract-release-verification.md:48-51`).
- **Requirement / decision:** Phase 03 task 3.5 ("against the 4.0.0 build (HTTP MCP, direct and dynamic discovery); record before/after outcomes, latency, blocked/JSON/redirect/date behavior and rate-limit/limitations in the demo"); R10.
- **Concrete failure scenario:** The recorded live command calls `WebSearchService.search_and_extract` in-process only, with `include_content=False`, once. It never starts the HTTP server or calls `/mcp`, never invokes direct vs dynamic discovery (`search_tools`/`call_tool`) or proves parity, and has no live extraction/blocked/JSON/redirect/date observation. It also provides no matched before/after result for the repeated query (before is aggregate issue logs) and does not label whether the query is verbatim or a sanitized equivalent. Protocol and extraction/redirect/date behavior can regress without this manual check catching it.
- **Valid evidence:** Demo script lines 49-77 use `WebSearchService` directly and `include_content=False`; no FastMCP client/server or HTTP request; only one query; Observations lines 93-117 restate deterministic-suite claims rather than live outcomes for those behaviors.
- **Exposing test / verification:** Add manual commands (or a script) that start the 4.0.0 HTTP MCP server and run the repeated issue query through direct/eager and dynamic/`call_tool` discovery, and record extraction/blocked/JSON/redirect/date fields and before/after results; document verbatim vs sanitized-equivalent status.

### F5 · Major — Reported live latency is not reproducible from the recorded commands

- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:9,80-82,48-77`.
- **Requirement / decision:** R10 ("exact sanitized Commands"; "before/after outcomes/latency/rate-limit caveats").
- **Concrete failure scenario:** The record claims DuckDuckGo returned 3 results in `3448 ms`, but the exact Python command prints no elapsed time, no engine duration, and does not configure/capture provider logs. Rerunning the documented command produces no timing value, so the latency observation cannot be verified or reproduced.
- **Valid evidence:** Script lines 65-74 print status/results/URLs/dates/fallback/outcomes without any duration field; line 80-82 observed output includes no latency except the unexplained `3448 ms` parenthetical.
- **Exposing test / verification:** Measure with `time.monotonic()` around the call / include per-engine durations in the printed output (or configure and capture the provider duration log line), then record the actual command output.

### F6 · Major — `docs/tool-contract.md` tables/prose are not finished for the 4.0.0 fields and codes

- **Location:** `docs/tool-contract.md:11,373,436-441,465-474`.
- **Requirement / decision:** Phase 03 task 3.2 (finish `docs/tool-contract.md` for `fallback`, `request_id`, `error_code`, `retryable`, `upstream_status`, `blocked`, `extraction_blocked`, `fetch_failed`, `timeout`, `extraction_failed`, diagnostics footers, media-type rules, result_count/fallback semantics, date provenance); R9/D7.
- **Concrete failure scenario:** A consumer implementing from the reference tables gets a stale 3.0.0 contract: the Errors table omits `extraction_blocked`, `fetch_failed`, `timeout`, and `extraction_failed` as provider codes; its `search_failed` row says `details.engine_outcomes` carries only `{engine, role, status, result_count}` and omits `error_code`/`retryable`/`upstream_status` plus `details.fallback`/`details.request_id`; the `SummaryResponse` paragraph omits required `fallback`/`request_id`; the `PageContent` field table omits required `request_id`; and line 11 still says "Breaking changes from 2.0.0". A client generated from these tables can reject real 4.0.0 payloads or fail to recognize new provider errors.
- **Valid evidence:** `docs/tool-contract.md` lines 465-474 list no new single-page provider codes and line 468 names only the four 3.0.0 outcome fields; lines 436-441 have no `request_id` row while the example line 451 includes it; line 373 lists neither `fallback` nor `request_id`. `tests/test_contract_doc_examples.py` only validates JSON code blocks/envelopes, not tables or prose, so this drift passes.
- **Exposing test / verification:** Add a docs consistency test that every schema-required field appears in the field tables, every provider/schema error code appears in the Errors table, and the `search_failed` row names `error_code`/`retryable`/`upstream_status`/`fallback`/`request_id`; currently fails.

### F7 · Major — Tool instruction documents were never updated for 4.0.0

- **Location:** `features/web_search/instructions.md:18-21`, `features/web_search/instructions_summaries.md:16-20`,
  `features/web_search/instructions_single_page.md:74-78`; loaded at `features/web_search/tool.py:393,420,436`.
- **Requirement / decision:** Phase 03 task 3.2 ("and instructions for new fields/codes ... diagnostics footers, JSON/text/XML/binary/missing media-type rules, result_count/fallback semantics and date provenance"); D7 impact lists `features/web_search/instructions*.md`.
- **Concrete failure scenario:** The tool descriptions advertised via `@docstring_from` still describe only legacy formatted Markdown and vague error text, with no `fallback`/`request_id`/`error_code`/`retryable`/`upstream_status`, no diagnostics footer, no `blocked`/single-page provider codes, and no content-type routing. Hosts/clients relying on advertised tool instructions get a 3.0.0-era description that does not show the contract they must handle.
- **Valid evidence:** The three instruction files are unchanged in this diff (`git diff efca031..d9908c1 -- features/web_search/instructions*.md` empty) and contain the old Returns/Error Handling prose shown above; `tool.py` injects them as tool docstrings.
- **Exposing test / verification:** Add a docs/tool-description check asserting the instructions mention the new diagnostics/fields/codes/footer and media-type/blocked rules (or update the files and snapshot the advertised descriptions); currently fails.

### F8 · Major — Compatibility doc still tells a new consumer adapter to implement against 3.0.0

- **Location:** `docs/compatibility.md:169-174`.
- **Requirement / decision:** Phase 03 task 3.2 (3.0.0 → 4.0.0 migration); R9/D7.
- **Concrete failure scenario:** The `mx-knowledge` status section still says "implement the adapter against 3.0.0 using the steps above when the adapter is added." A consumer team adding the adapter now would target the superseded 3.0.0 contract and omit required `fallback`/`request_id`/engine diagnostic fields and new enums, causing strict-client breakage against the 4.0.0 server.
- **Valid evidence:** `docs/compatibility.md:171-174` states the 3.0.0 implementation instruction while the same document's release pairing and migration sections target 4.0.0 (lines 11, 26-62, 110-134).
- **Exposing test / verification:** Update the status section to target 4.0.0 (or state the 3.0.0 historical context correctly) and add a doc check that the current compatibility guide does not instruct implementing against 3.0.0.

### F9 · Nit — ADR index omits ADR-0004's superseded marker

- **Location:** `docs/adrs/README.md:11` — unlike ADR-0003, the ADR-0004 entry lacks "(superseded by ADR-0005)"; add it for consistency with task 3.6.

### F10 · Nit — Contract examples omit three new single-page provider codes

- **Location:** `docs/examples/tool-contract-examples.json` (`get_single_web_page_content` has only `extraction_blocked` among the new codes, no `fetch_failed`/`timeout`/`extraction_failed` examples despite task 3.2).

### F11 · Nit — Demo metadata does not follow the documented demo template

- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:3-15` — `Result` is a "Completed..." paragraph rather than the one-line pass/fail required by `docs/demos/README.md`, and `Machine` omits CPU info.
