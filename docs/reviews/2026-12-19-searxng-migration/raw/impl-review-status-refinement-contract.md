# Implementation review — phase 01, contract lens

**Scope:** post-approval aggregate search status-semantics refinement (R3/D2/Task 2.2/Task 5.1).
**Reviewed diff:** `git diff b67443a..cc77f1e` (full phase diff `d031379..cc77f1e` read only as context).
**Repository:** `/home/geo/develop/projects/mcp-mixsearch`.

**Verdict:** FAIL / changes-requested — 1 Major open, 0 Blockers, 1 Minor, 4 Nits (6 findings).

R1, R2, R4, R5, R6 and R7 code paths are untouched by this diff; outside the reviewed diff, no Blocker or Major was found in the full phase context beyond the Major below (which is tied to the phase task changed in this diff).

---

## 1. Promises, enforcing code and tests

The refinement's promises are the R3 Given/When/Then scenarios, D2 rules, phase Task 2.2 status precedence, the Task 5.1 verification addendum, and the updated docs/contract examples.

| Promise (R3/D2/Task) | Enforcing code | Test that fails if broken |
| --- | --- | --- |
| R3: Accepted results at the normalized requested limit, with or without `unresponsive_engines` -> `status="success"`; `SearXNG` outcome `success` with returned post-limit unique count; provider error rows follow in SearXNG order with mapped `error_code`, `retryable=false`, `upstream_status=null`. | `features/web_search/service.py:360-363` (outcome with `len(results)`), `:374-375` (provider rows appended), `:379-384` (status success at limit even with provider rows); mapping/fields in `features/web_search/searxng.py:137-178`. | `tests/test_service.py:94-148` (`([result("Kept")], 1, "success")` case at `:97`, exact `engine_outcomes` at `:120-148`); `tests/test_search_reliability.py:516-523` (tool path, limit 1). |
| R3: Positive accepted results below the normalized limit and no `unresponsive_engines` -> `status="success"`, returned post-limit count, no error rows. | `features/web_search/service.py:375`, `:381-384` (`provider_outcomes` empty -> else `success`). | `tests/test_service.py:36-73` (below-limit 2 < 5, status success `:60`, exact single outcome `:63-73`); `tests/test_service.py:199-210` (partial acceptance below limit -> success); `tests/test_search_reliability.py:563-568`. |
| R3: Positive accepted results below the normalized limit with non-empty `unresponsive_engines` -> `status="partial"` with the same outcome diagnostics. | `features/web_search/service.py:374-375`, `:381-382` (`provider_outcomes and len(results) < filters.limit`). Count is post-validation/resolution/dedupe/truncation (`:333-336`). | `tests/test_service.py:94-148` (`([result("Kept")], 2, "partial")` `:98`; duplicate-after-dedupe case `:99-103`); `tests/test_structured_output.py:627-655`; `tests/test_protocol_compliance.py:188-194`. |
| R3: Raw rows exist but none accepted (malformed/rejected/unsafe), even with unresponsive engines -> `SearXNG` outcome `error/invalid_result`, no success/empty outcome, `search_failed` with `details.reason="all_engines_failed"` and `details.engine_outcomes`. | `features/web_search/service.py:360-378`; envelope in `features/web_search/tool.py:130-142` and usage at `:196`/`:294`. | `tests/test_service.py:176-197` (all malformed; invalid URL + unresponsive); `tests/test_service.py:605-624` (all unsafe). |
| R3: Valid rows existed, resolution timed out and none accepted -> `SearXNG` outcome `error/timeout` plus same `search_failed` envelope. | `features/web_search/service.py:366-369`, `:376-378`. | `tests/test_service.py:214-225`. |
| R3: SearXNG timeout, HTTP error, redirect (3xx), non-200 2xx, malformed payload/fields -> classification observed `error_code`/`upstream_status` and `search_failed` with `SearXNG` outcome (4xx/5xx keep status/retryability; malformed/redirect non-retryable `unexpected_response`). | `features/web_search/searxng.py:199-218`; `features/web_search/service.py:107-150` (`classify_engine_error`), `:437-532` (`_run_searxng`). | `tests/test_service.py:245-282` (302 not followed), `:321-360` (429 retry/classification, malformed 200), `:363-387` (timeouts); `tests/test_searxng.py:197-290`. |
| R3: Retries at most two attempts with capped backoff/`Retry-After`; timeouts and unresponsive providers never retried; endpoint keeps observed `upstream_status`/`retryable`. | `features/web_search/service.py:437-532`; `RETRY_*` constants `:50-54`. | `tests/test_service.py:321-360`, `:726-790`; `tests/test_search_reliability.py:133-201`. |
| R3: Every response and `search_failed.details` has `fallback={engine:null,status:"not_configured",reason:"no_fallback_engine"}`. | `features/web_search/service.py:62`, `:332`, `:378`, `:389`; `features/web_search/tool.py:130-142`. | `tests/test_service.py:74-78`; `tests/test_structured_output.py:656-659`; `tests/test_contract_doc_examples.py` fallback tests. |
| D2: Reason mapping (`captcha`/`access denied` -> `blocked`; rate limit -> `rate_limited`; timeout -> `timeout`; network/proxy/SSL -> `network_error`; HTTP error -> `http_error`; parsing/protocol/crash -> `unexpected_response`; else `execution_failed`); provider rows `retryable=false`, `upstream_status=null`, `result_count=0`; no raw reasons. | `features/web_search/searxng.py:137-178`. | `tests/test_searxng.py:136-166`; `tests/test_service.py:120-148`; `tests/test_search_reliability.py:449-490` (outcome schema). |
| D2: Aggregate status separates fulfillment from provider health; full-limit `success`, below-limit `success`/`partial` by provider errors, zero raw `empty`/`partial` by provider errors; all-invalid/timeout/endpoint keep `search_failed` precedence. | `features/web_search/service.py:360-384`. | `tests/test_service.py:94-225`; `tests/test_protocol_compliance.py:183-204`; `tests/test_structured_output.py:627-659`. |
| Task 2.2: status precedence as above implemented in `WebSearchService._search` (at-limit `success` with/without provider errors; below-limit `success`/`partial`; zero-raw `empty`/`partial`; all-invalid -> `invalid_result`; timeout -> `timeout`). | `features/web_search/service.py:360-384`. | Same tests as rows above; `tests/test_service.py:81-91` pins post-limit `success` (`result_count == total_results`). |
| Task 5.1 (as edited in this diff): "focused live MCP status addendum recorded". | **No enforcing code or record in the diff or repository** (only the task text at `docs/plans/2026-12-19-searxng-migration/phases/01-searxng-backend.md:104`); the existing demo record is stale. | **None** — see finding M1. |

Doc consistency promises (R3/D2 reflected in docs): README rules (`README.md:150-164`), tool contract table/prose (`docs/tool-contract.md:43-68`), compatibility (`docs/compatibility.md:46-52`), ADR-0006 decision 3 (`docs/adrs/0006-searxng-sole-search-backend.md:41-51`), CHANGELOG (`CHANGELOG.md:20-25`), decision log (`docs/decision-log.md:7`), plan/notes decision logs (`docs/plans/2026-12-19-searxng-migration/plan.md:290`, `notes.md:43-61`) are consistent with the code. The stale demo README (`docs/demos/2026-12-19-searxng-migration/README.md:78-99`) is the exception (M1).

---

## 2. Universal claims check

- **"Accepted results are counted after URL validation, resolution, canonical deduplication and truncation to the normalized limit" / "normalized requested limit":** enforced at `service.py:333-336` (`validate_rows`, lookahead slice, `_resolve_rows`, `dedupe_results`, `deduped[:filters.limit]`) and consumed at `:360-362` and `:381`; normalization happens at `filters.py:56-66` (`from_tool_args` via `tool.py:181`/`:284`). Every changed doc says post-validation/resolution/dedupe/truncation and normalized limit (`README.md:150-152`, `tool-contract.md:43-45`, `compatibility.md:46-50`, `ADR-0006:41-45`, `CHANGELOG.md:21-25`, `notes.md:43-46`, `decision-log.md:7`, `plan.md:290`). **Outside the diff**, the migration demo README records at-limit results with provider errors as `partial` (`docs/demos/2026-12-19-searxng-migration/README.md:78-89`, `:97-99`), contradicting the refined rule — M1.
- **"with or without `unresponsive_engines` ... status success ... provider error rows follow it in `engine_outcomes` in SearXNG order with mapped `error_code`, `retryable=false`, `upstream_status=null`":** `service.py:374-384` appends provider rows after `[outcome]`; `searxng.py:167-178` emits mapped error code, `retryable=False`, `upstream_status=None`; tests exact-list at `test_service.py:120-148`. All updated docs state the same.
- **"below-limit results are `success` without provider errors and `partial` with them":** `service.py:381-384`; tests `test_service.py:98-103`, `:199-210`. Docs consistent; `plan.md:25` summary abbreviates it as "below-limit or zero-raw provider errors `partial`" (does not contradict; states condition on provider errors).
- **"zero raw rows are `empty`/`partial` by provider errors":** `service.py:364-365`, `:379-380`; tests `test_service.py:151-173`. Docs consistent.
- **"all-invalid / timeout / endpoint failures keep `search_failed` precedence" (even with provider errors):** `service.py:360-378` raises when no outcome is success/empty, independent of provider rows; tests `test_service.py:176-197`, `:214-225`. Docs consistent (`tool-contract.md:61-68`, `README.md:160-162`, `compatibility.md:50-52`, `ADR-0006:46-48`, `notes.md:54-57`).
- **"`status='success'` may coexist with upstream provider error outcomes":** `service.py:379-384`; `test_service.py:97` and `test_search_reliability.py:516-523`; schema accepts it (passed protocol/tool tests). Docs consistent (`tool-contract.md:55-57`, `README.md:154-156`).
- **"Never edit an accepted ADR":** guidance rule `docs/adrs/README.md:5`; the diff edits accepted ADR-0006 (`status: accepted`, `docs/adrs/0006-searxng-sole-search-backend.md:2`, changed `:41-51`) — m1.

---

## 3. Observability

The refinement is observable at the service layer (`WebSearchService.search_summaries` / `search_and_extract` return structured dicts with `status` and `engine_outcomes`) and at the MCP tool/protocol layer (`test_structured_output.py`, `test_protocol_compliance.py`). Tests use the real service with `FakeSearxng` and real `SearchFilters`; `FakeSearxng` supplies `raw_result_count`, `malformed_count` and `unresponsive_engines`, so every status branch is observable. No mocked clock/database concern applies. `tests/test_service.py:94-148` observes final accepted count using a canonical-duplicate URL (`?utm_source=x`), so dedupe-before-count is observable. What is **not** observed anywhere is the post-refinement live MCP status behavior required by Task 5.1; the only live record is from the old semantics (M1). No new test is needed for the documented rule itself beyond the existing service tests; a live MCP addendum is required for Task 5.1.

---

## 4. Reuse and placement

The diff adds **no** new functions, classes, fixtures or modules. It modifies:
- `WebSearchService._search` status block (`features/web_search/service.py:374-384`), placed where the prior status logic lived and reusing existing `unresponsive_outcomes`, `SearchFilters.limit`, and already-computed `results`.
- Existing tests: `tests/test_service.py:94-148` extends/reuses existing `result`, `FakeSearxng`, `make_service`; `tests/test_protocol_compliance.py:188-194` and `tests/test_structured_output.py:627-655` adapt existing scenarios; `tests/test_search_reliability.py:516-523` and `:566` add assertions to existing tests.
- Docs changed in place as required by R7/Task 3.2.

No equivalent existing status helper exists elsewhere in the repository; no duplicated status logic was added. The status rules are intentionally restated in several docs (README, tool-contract, compatibility, ADR, changelog, decision log, plan/notes) because R7/Task 3.2 require each; the only drift found is the stale demo README (M1). No reuse finding.

---

## 5. Excess

- `README.md:154-156` repeats "without provider errors" in the first and third `success` clauses (N1).
- `tests/test_search_reliability.py:566` repeats the shared below-limit-no-provider `success` assertion already pinned by `tests/test_service.py:60-63` and `:199-210`; harmless but adds no new branch protection (N2).
- `tests/test_service.py:62` is a trivial fixture precondition (`2 < 5`); harmless (N2).
- `plan.md:25` summary leaves out the below-limit-without-provider-errors `success` case spelled out in R3/D2 (N3).
- `docs/tool-contract.md:255` partial example does not state the requested limit, so its "fewer accepted results than the requested limit" condition cannot be verified from the example (N4).
Nothing else in the diff is excess relative to the phase tasks.

---

## Findings

### M1 — Major: Refined status behavior has no recorded live MCP status addendum and the only manual-check record contradicts it
- **Location:** `docs/plans/2026-12-19-searxng-migration/phases/01-searxng-backend.md:104` (the Task 5.1 Verify line changed in this diff) and `docs/demos/2026-12-19-searxng-migration/README.md:78-89`, `:97-99` (unchanged stale record).
- **Requirement/decision:** R3/D2; phase Task 5.1; R7 live verification.
- **Concrete failure scenario:** After this refinement, `get_web_search_summaries` with `limit=3` returning 3 accepted results and provider errors (`qwant`/`startpage`/`wikidata`) must return `status="success"`; the same applies to the recorded `full_web_search` `limit=2` (2 results) and news `limit=3` (3 results) calls. The only recorded live check reports `status="partial"` for all three (`docs/demos/2026-12-19-searxng-migration/README.md:78-89`) and states in limitations that degraded providers "are reported as `partial`" (`:97-99`). No "focused live MCP status addendum" exists anywhere in the repository (the changed task text is the only occurrence), yet Task 5.1 is ticked and the phase is `done`. A reviewer or consumer reading the phase's live verification sees the old contract, and the refined behavior has not been verified over live MCP.
- **Evidence:** Diff only changes phase Task 5.1 Verify to "focused live MCP status addendum recorded" (`phases/01-searxng-backend.md:104`); `git diff b67443a..cc77f1e --stat` contains no demo/verification file; `grep -rn addendum` matches only the phase file; decision log `docs/decision-log.md:8` says replacement behavior is verified by the live check recorded in that demo directory.
- **How to expose:** Rerun the focused live MCP smoke against a separate Compose project/names/free port for the refined build and record the status addendum (at least an at-limit result set with provider errors returning `status="success"` and retained provider error rows) in the demo record, and update or annotate the stale `partial` observations/limitations so the record no longer contradicts R3/D2. The smallest check is one tool call with `limit=N` returning `N` results plus an `unresponsive_engines` entry, asserting `status="success"` and provider error rows; record it.

### m1 — Minor: Accepted ADR-0006 was edited in place instead of being superseded/amended
- **Location:** `docs/adrs/0006-searxng-sole-search-backend.md:1-6` (`status: accepted`, `date: 2026-12-19`) and `:41-51` (Decision 3 text changed in this diff).
- **Requirement/decision:** `docs/adrs/README.md:5` ("Never edit an accepted ADR. A changed decision gets a new ADR that supersedes it."); plan D9 rejected "editing accepted ADR files".
- **Concrete failure scenario:** A reader auditing ADR-0006 as accepted on 2026-12-19 sees different Decision 3 text than was accepted; there is no new ADR or amendment marker, so the audit trail cannot distinguish the accepted decision from the post-approval refinement. The decision log records the refinement, but the ADR rule is still violated.
- **Evidence:** `docs/adrs/0006-searxng-sole-search-backend.md:2` says `status: accepted`; the reviewed diff replaces lines 41-51 with the new status semantics; `docs/adrs/README.md:5` forbids editing accepted ADRs.
- **How to expose:** Compare `git show 566707a:docs/adrs/0006-searxng-sole-search-backend.md` with current HEAD; add a new superseding/amending ADR (or record owner acceptance of the amendment in `reviews.md`/decision log if the project treats pre-release ADRs as amendable), per the rule.

### N1 — Nit: Duplicate `success` clause in README status rules
- **Location:** `README.md:154-156`.
- **What/why:** "accepted results returned without provider errors" and the final "or positive below-limit results with no provider errors" state the same case twice; wording only, no behavior risk.

### N2 — Nit: Added assertions repeat already-pinned shared success path
- **Location:** `tests/test_search_reliability.py:566` and `tests/test_service.py:62`.
- **What/why:** `:566` adds `status == "success"` for a no-provider-error below-limit result already covered by `tests/test_service.py:60-63`/`:199-210`; `test_service.py:62` asserts the fixture's trivial `2 < 5` precondition; harmless, no new branch protection.

### N3 — Nit: Plan summary omits below-limit-without-provider-errors `success`
- **Location:** `docs/plans/2026-12-19-searxng-migration/plan.md:25`.
- **What/why:** "full-limit `success`; below-limit or zero-raw provider errors `partial`" omits the explicit below-limit/no-provider-errors `success` case that R3/D2 define; a summary-only reader could pause, though the contract sections are correct.

### N4 — Nit: Partial example cannot demonstrate its own condition
- **Location:** `docs/tool-contract.md:255-256` (and its JSON example `:258-...`) and `docs/examples/tool-contract-examples.json:60-...`.
- **What/why:** The heading says "fewer accepted results than the requested limit" but neither the prose nor the JSON states the requested limit; readers cannot verify the example satisfies the partial rule from the example alone, and no example shows the newly allowed `success` response containing provider error outcome rows.
