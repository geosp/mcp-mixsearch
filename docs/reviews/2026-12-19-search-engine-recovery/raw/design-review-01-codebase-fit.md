# Plan review — `docs/plans/2026-12-19-search-engine-recovery`

## Findings

**Major — Decision D3 contradicts in-force ADR-0005 and the documented retry contract.**
- **Location:** `plan.md` D3 (lines 119–124), Non-goals (line 56), Links (lines 172–173), Open questions (lines 152–154); `phases/01-safe-ddgs-defaults.md` Task 1.3 (lines 32–35).
- **What is wrong:** D3 raises `RETRY_MAX_ATTEMPTS` from 2 to 3, while ADR-0005 Decision item 2 explicitly fixes the policy at “max 2 attempts”. The plan calls ADR-0005 “current search reliability contract, unchanged”, lists editing it as a non-goal, and leaves Open questions as `None`. Repository rule `docs/adrs/README.md:5` says “Never edit an accepted ADR. A changed decision gets a new ADR that supersedes it.” `docs/compatibility.md:42` also states “Retryable non-timeout engine failures retry at most twice”.
- **Evidence:** `plan.md:121` “Raise `RETRY_MAX_ATTEMPTS` from 2 to 3…”; `plan.md:172-173` “[ADR-0005] — current search reliability contract, unchanged”; `docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md:27-30` “Retry only retryable non-timeout engine failures (max 2 attempts…)”; `docs/compatibility.md:42`.
- **Required:** Add a new ADR superseding ADR-0005 for the retry change (or record the conflict under Open questions and obtain the decision), update `docs/compatibility.md`, and record the change in `docs/decision-log.md`. Task 1.4 currently only plans a decision-log row for the DDGS default.

**Minor — Blank `DDGS_BACKEND` is promised as the safe default but absent from tasks and acceptance tests.**
- **Location:** `plan.md` Assumptions (lines 131–132), R1 (lines 75–79); `phases/01-safe-ddgs-defaults.md` Task 1.1 (lines 25–28); `notes.md` D1 (lines 55–62).
- **What is wrong:** The Assumptions say an “unset or blank value means the safe default”, but Task 1.1 only specifies `WebSearchConfig.ddgs_backend` becomes `None` “when unset” and asks for three backend-selection tests. With pydantic-settings, `DDGS_BACKEND=` produces `""` (and `"   "` produces spaces), not `None`, even for `Optional[str] = None`. `filters.ddgs_kwargs` passes that value straight to `ddgs` (`features/web_search/filters.py:91-98`); ddgs then treats the invalid/empty backend as no valid engine and falls back to `auto`, reintroducing the Brave `/go/v1/` wrappers the plan is fixing. This is likely to appear when `.env.example` is updated to show `DDGS_BACKEND` as optional.
- **Plausible failure:** A user copies `.env.example` with `DDGS_BACKEND=` or has a blank environment value; an implementation checking `if backend is None` passes `""` verbatim instead of choosing `startpage,yahoo`. Existing `tests/test_engines.py:173-186` only exercises explicit `"auto"`; no test covers `None`, empty, or whitespace.
- **Smallest check:** Normalize blank/whitespace to `None` in config or `DdgsEngine`, and test `DDGS_BACKEND=""` / `"   "` (and `DdgsEngine(None)`) for web → `startpage,yahoo` and news/images/videos → `auto`.

**Minor — R2 “every result method” is not meaningfully verified by the planned conversion tests.**
- **Location:** `plan.md` R2 (lines 81–87); `phases/01-safe-ddgs-defaults.md` Task 1.2 (lines 29–31); `tests/test_engines.py:110-147`.
- **What is wrong:** `convert_ddgs_result` has four field-specific branches: text uses `href`, news and images use `url`, and videos uses `content` (`features/web_search/engines.py:169-205`). Task 1.2 only says “conversion tests cover `//...` and direct URLs”; the existing parametrization at `tests/test_engines.py:110-147` covers all four methods only for direct URLs.
- **Guarantee at risk:** R2 requires normalization “for every result method”. A plausible implementation mistake is normalizing only the text `href` branch (the default return) or only the `url` field, leaving `videos` `content` or other branches unwrapped. Existing tests miss this because they never pass a `//...` URL through `news`, `images`, or `videos`.
- **Smallest check:** Parametrize the `//duckduckgo.com/l/?uddg=...` and direct-URL cases over all four methods/fields (`text`/`href`, `news`/`url`, `images`/`url`, `videos`/`content`) and assert normalized vs unchanged results.

**Minor — R3’s logging assertion and 202 path lack direct verification coverage.**
- **Location:** `plan.md` R3 (lines 89–95); `phases/01-safe-ddgs-defaults.md` Task 1.3 (lines 32–35); `tests/test_search_reliability.py:178-209`; `tests/test_engines.py:326-334`.
- **What is wrong:** R3 requires “then the outcome is `success` and three attempts are logged” for two `rate_limited` HTTP 202 failures followed by success. Task 1.3 only says to add a “two-failures-then-success test for HTTP 202”. Existing log coverage (`test_retryable_rate_limit_retries_and_correlates_logs`) uses a fake 429 engine and asserts only `"attempt 2 started"`; the 202 test in `test_engines.py` only checks that the engine raises `SearchEngineRateLimitError` with `upstream_status=202`.
- **Plausible failure:** The new test asserts `calls == 3` but not that three attempts are logged, or the service-level 202 classification/log path regresses while engine-only tests still pass.
- **Smallest check:** In the new 202 two-failure test assert `calls == 3`, `status == "success"`/engine outcome success, and caplog contains three attempt-started records (at minimum `attempt 3 started`).

**Minor — R4 leaves the decision-log/changelog content and acceptance criteria under-specified.**
- **Location:** `plan.md` R4 (lines 97–102), What changes (lines 46–47); `phases/01-safe-ddgs-defaults.md` Task 1.4 (lines 36–38); `tests/test_contract_doc_examples.py`.
- **What is wrong:** R4 requires the README, `.env.example`, `config.py` help, changelog, and decision log to state both the unset default and the Brave `/go/v1/` limitation, but its Given/Then criteria cover only README/`.env.example`/`config.py` and a vague “concise behavior note” for `CHANGELOG.md`; there is no acceptance check for the decision-log row, and Task 1.4 only says to add a row “for the configuration-default decision (R4)”. `tests/test_contract_doc_examples.py` validates only tool-contract examples, so no test checks these docs.
- **Plausible failure:** The decision-log row or changelog omits the Brave wrapper limitation, or README keeps `DDGS_BACKEND=auto` while the new default is documented; nothing in the verification plan catches it.
- **Smallest check:** Specify the required content for the changelog and decision-log row, and add either a small documentation test or an explicit review checklist asserting `startpage,yahoo`, optional `DDGS_BACKEND`, and `/go/v1/` are present in the four docs.

**Minor — Rollout & rollback presents `DDGS_BACKEND=auto` as a full rollback when it only reverses the default selection.**
- **Location:** `plan.md` Rollout & rollback (lines 146–150).
- **What is wrong:** The text says: “Rollback: revert the PR or set `DDGS_BACKEND=auto` to restore previous backend selection”. Setting the environment variable does not undo the R2 protocol-relative normalization or the R3 retry-limit change; if either code change causes trouble, an operator following this alternative has not rolled back the release.
- **Smallest fix:** Label this a partial rollback limited to backend selection, or pair it explicitly with reverting the PR.

**Minor — R3’s rate-limit framing conflicts with D3’s shared retry constant.**
- **Location:** `plan.md` R3 (lines 89–95) vs D3 (lines 119–124) and What changes (lines 44–45); `features/web_search/service.py:120-152, 584-590`.
- **What is wrong:** R3 is titled and worded around “a throttled engine” / “rate-limited engine failures”, but D3 raises the shared `RETRY_MAX_ATTEMPTS` constant from 2 to 3, which also gives a third attempt to HTTP 408/5xx, `network_error`, and `execution_failed` outcomes classified as retryable at `service.py:120-152`. No acceptance scenario states or tests that broader effect.
- **Smallest fix:** State explicitly that all retryable non-timeout failures receive three attempts, and add coverage for a non-rate-limited retryable error (or narrow the mechanism if only 202/rate limits are intended).

**Minor — Task 1.5’s demo record omits required fields from the project manual-check format.**
- **Location:** `phases/01-safe-ddgs-defaults.md` Task 1.5 (lines 42–46); `docs/demos/README.md:5-12`.
- **What is wrong:** Task 1.5 says the record states “machine/versions/commands/observations”, but `docs/demos/README.md:5-12` requires **Result**, **Machine**, **Versions**, **Who ran it**, **Commands**, and **Observations**. Result and Who ran it are missing from the task’s required content.
- **Smallest fix:** Require all six fields in Task 1.5’s verification line.

## Nits
- **Nit — `plan.md:75-79` (R1):** The opening sentence can be read as “non-web searches must keep `auto`” unconditionally, and explicit images/videos searches are missing from the Givens even though the prose requires verbatim pass-through; split the rule and cover all sources.
- **Nit — `plan.md:23-24` (Summary):** “three bounded retry attempts” contrasts with “three total attempts” in Terms/R3/D3; use “three total attempts” to avoid a retries-vs-attempts ambiguity.
- **Nit — `phases/01-safe-ddgs-defaults.md:29-31` / `notes.md:66-69`:** The plan references “the existing `https:` rule” but does not name `_preserve_ddg_redirect` at `features/web_search/engines.py:339`; reuse or rename that helper so the two parsers share one normalization rule.
- **Nit — `plan.md:6-7`:** Frontmatter declares `risk: standard` and `triggers: []` while changing the retry policy recorded in ADR-0005 and `docs/compatibility.md`; state why no `public-contract`/failure-handling trigger applies or mark the plan accordingly.

## Claim checks
All named code and evidence references checked out: `config.py:37-39` still defaults `ddgs_backend` to `"auto"`; `features/web_search/service.py:61-64` holds the retry constants; `service.py:231` constructs `DdgsEngine(config.ddgs_backend)`; `service.py:651` computes `rejected_count` as described; `features/web_search/engines.py:169` defines `convert_ddgs_result`, `:339` defines `_preserve_ddg_redirect`, and `:405` raises the 202 rate-limit error; the named retry tests exist and match the notes; the installed `ddgs` 9.16.1 registry matches the text/news/images/videos backend lists in `notes.md`; and `ProviderURLResolver` behaves as claimed for `/go/v1/` and `uddg` wrappers. No nonexistent files, functions, tables, jobs, or endpoints were found beyond artifacts explicitly created by the phase.