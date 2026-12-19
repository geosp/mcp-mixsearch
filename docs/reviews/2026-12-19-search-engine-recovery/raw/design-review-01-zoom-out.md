# Design review — `docs/plans/2026-12-19-search-engine-recovery`

**Verdict:** The wrapper fixes are plausible, but the plan needs changes before approval: it changes the accepted retry contract without a superseding ADR, keeps a known-bad Yahoo parser in the “safe” web default, and overstates how throttling from the newly selected DDGS backends will be diagnosed and retried.

## 1. Root cause

The default-backend change and conversion normalization address the Brave `/go/v1/` and protocol-relative `uddg` wrapper causes. The merged-title failure and the 202 throttling are not fully addressed; see Major findings below.

## 2. Simplicity

No unnecessary framework, migration, or future-facing component is added. The smallest issue is the retry verification and duplicate resolver coverage noted below. A smaller fix for the default would exclude Yahoo rather than include a backend known to produce rows the validator rejects.

## 3. Placement

Placement is appropriate: conversion normalization belongs beside `convert_ddgs_result` and `_preserve_ddg_redirect` in `features/web_search/engines.py`; source-dependent backend selection belongs in `DdgsEngine`; the attempt constant belongs in `features/web_search/service.py`. The only placement-related issue is naming/reusing the existing helper (Nit below).

## 4. Failure modes

The plan does not account for DDGS backend HTTP throttling being converted by `ddgs`/`DdgsEngine` into an `empty` result instead of a retryable `rate_limited` error, and it leaves the demonstrated Yahoo merged-title failure in the default path. Retries remain stateless and safe to repeat, and overlapping searches share no new mutable state, but the third attempt increases outbound requests under sustained 202 responses without a load-monitoring or rollback trigger.

## 5. Rollout

Rollout and rollback are incomplete: the env-var rollback is only a partial rollback, and the plan does not state an operational trigger for increased retry load or how pinned deployments are identified after merge.

---

## Findings

### Major

**Major — D3 contradicts accepted ADR-0005 and the documented retry contract.**
- **Location:** `plan.md` D3 (lines 119–124), Non-goals (line 56), Links (lines 172–173); `phases/01-safe-ddgs-defaults.md` Task 1.3 (lines 32–35); `docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md:27-30`; `docs/compatibility.md:42`; `docs/adrs/README.md:5`.
- **What is wrong:** The plan raises `RETRY_MAX_ATTEMPTS` from 2 to 3 while calling ADR-0005 “current search reliability contract, unchanged” and listing editing ADR-0005 as a non-goal. ADR-0005 Decision item 2 explicitly fixes the policy at “max 2 attempts”, and the repository rule says “Never edit an accepted ADR. A changed decision gets a new ADR that supersedes it.” `docs/compatibility.md:42` also publishes “Retryable non-timeout engine failures retry at most twice”. `docs/compatibility.md` is not in the plan’s Impact or tasks, and Task 1.4 only asks for a decision-log row for the DDGS default.
- **Evidence:** `plan.md:121` “Raise `RETRY_MAX_ATTEMPTS` from 2 to 3…”; `plan.md:56` “or editing ADR-0005”; `plan.md:172-173` “[ADR-0005] — current search reliability contract, unchanged”; `docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md:27-30`; `docs/compatibility.md:42`.
- **Required fix:** Add a new ADR superseding ADR-0005 (or obtain an explicit owner decision under Open questions), update `docs/compatibility.md`, and record the retry-policy decision in `docs/decision-log.md` and the plan’s Impact list.

**Major — The “safe web default” includes Yahoo, the known source of the merged-title failure that caused DDGS `accepted=0` in the first logged search.**
- **Location:** `plan.md` Summary (lines 17–24), Why (lines 29–35), Non-goals (lines 54–55), Terms “Safe web default” (lines 66–67), R1/D1 (lines 73–79, 106–111), Risks (lines 138–139); `notes.md` Evidence lines 10–11 and 41–42; `.venv/lib/python3.13/site-packages/ddgs/engines/yahoo.py:28-33`; `features/web_search/row_validation.py:25-31`.
- **What is wrong:** The first logged request had “DDGS accepted 0 rejected 8 with `validation_reasons=merged_title` (row shape rejected before resolution)” (`notes.md:10-11`). The plan itself identifies the Yahoo parser as the unresolvable merged-title source (`plan.md:54-55`), yet it chooses `startpage,yahoo` as the unset web default and only verifies that those backends return direct URLs (`notes.md:41-42`), not that their rows pass `validate_rows`. If startpage is throttled or empty, Yahoo can again fill DDGS with merged-title rows that `row_validation.py` rejects, reproducing DDGS `accepted=0` under the new default. The Risk mitigation “the Brave browser fallback remains and the limitation is documented” does not prevent dropped DDGS rows, and no fallback exists for news/images/videos.
- **Evidence:** `plan.md:66-67` “Safe web default: `startpage,yahoo`, the installed ddgs 9.16.1 text backends observed returning direct destination URLs”; `notes.md:10-11`; `ddgs/engines/yahoo.py:28-33` broad item XPath; `plan.md:54-55` “Fixing the upstream `ddgs` Yahoo merged-title parser”.
- **Smallest fix:** Exclude Yahoo from the unset web default (for example `startpage`, or another backend validated against `validate_rows`), or add a live/offline check proving accepted rows survive Yahoo’s parser; document why a known-failing backend remains selected.

**Major — DDGS backend throttling is masked as `empty`, so R3 retries and the promised partial diagnostics do not apply to the new default backends.**
- **Location:** `plan.md` Summary (lines 23–25), Assumptions (lines 128–130), Risks (lines 138–139); `phases/01-safe-ddgs-defaults.md` Task 1.1/1.3; installed `ddgs` source; `features/web_search/engines.py:232-234`; `features/web_search/service.py:686-703`.
- **What is wrong:** The Assumptions state that `startpage`/`yahoo` “can still throttle, and fallback/partial diagnostics apply.” In installed `ddgs` 9.16.1, `BaseSearchEngine.request()` returns `None` for every non-200 status (`base.py:65-70`), `BaseSearchEngine.search()` returns `None` (`base.py:120-121`), and `_search_sync` raises `DDGSException(err or "No results found.")` when no rows result (`ddgs.py:203-224`). `DdgsEngine.search` maps the exact `"No results found."` sentinel to `[]` (`engines.py:232-234`), which `_run_engine` records as `status: "empty"`, not `error/rate_limited`. Therefore an HTTP 202 or 429 from startpage/yahoo is neither retried by R3 nor reported as rate-limited; if DuckDuckGo HTML succeeds, the search may be `success` rather than `partial`, and diagnostics show DDGS as legitimately empty. The claimed fallback/partial mitigation is not what the code does.
- **Evidence:** `plan.md:129-130` “they can still throttle, and fallback/partial diagnostics apply”; `plan.md:24-25` “provider throttling can still produce partial results, covered by the existing fallback and diagnostics”; `ddgs/base.py:65-70,120-121`; `ddgs/ddgs.py:203-224`; `engines.py:232-234`; `service.py:686-703`.
- **Smallest fix:** Either classify an all-backends-failed DDGS call as a retryable failure (where ddgs exposes it), or explicitly state and document that DDGS internal backend throttling appears as `empty`, is not retried, and relies only on the below-limit Brave fallback; add a test/fixture for that behavior and correct the Assumptions/Summary.

### Minor

**Minor — Blank/whitespace `DDGS_BACKEND` and explicit non-web pass-through are promised but not tied to acceptance tests.**
- **Location:** `plan.md` Assumptions (lines 131–132), R1 (lines 75–79); `phases/01-safe-ddgs-defaults.md` Task 1.1 (lines 25–28); `features/web_search/filters.py:91-98`; `.env.example:13`.
- **What is wrong:** The Assumptions say an “unset or blank value means the safe default”, but Task 1.1 only specifies `None` when unset and asks for three backend-selection tests. With pydantic-settings, `DDGS_BACKEND=` yields `""` (or whitespace), not `None`; passing that verbatim to `ddgs` makes ddgs treat it as an invalid backend and fall back to `auto`, reintroducing the Brave wrappers. R1’s Givens also test explicit values only for web/news, not images/videos. No test covers blank/whitespace or explicit non-web pass-through.
- **Evidence:** `plan.md:131-132` “an unset or blank value means the safe default”; `plan.md:77-79`; `filters.py:91-98`; `.env.example:13` currently `DDGS_BACKEND=auto`.
- **Smallest check:** Normalize blank/whitespace to the safe default in config or `DdgsEngine`, and test `DDGS_BACKEND=""`, `"   "`, and explicit values for web/news/images/videos.

**Minor — R2 “every result method” is not meaningfully verified by the planned conversion tests.**
- **Location:** `plan.md` R2 (lines 81–87); `phases/01-safe-ddgs-defaults.md` Task 1.2 (lines 29–31); `tests/test_engines.py:110-147`; `features/web_search/engines.py:169-200`.
- **What is wrong:** `convert_ddgs_result` has four field-specific branches (`text`/`href`, `news`/`url`, `images`/`url`, `videos`/`content`). Task 1.2 only says “conversion tests cover `//...` and direct URLs”; it does not say parameterize the `//...` case across all four methods. A builder could normalize only the text branch and still pass the stated test.
- **Evidence:** `plan.md:83-84` “for every result method”; `task 1.2:29-31`; existing `test_convert_ddgs_result` parametrizes all methods only for direct URLs.
- **Smallest check:** Parametrize the `//duckduckgo.com/l/?uddg=...` and direct-URL cases over all four methods/fields.

**Minor — R3 verification does not assert the 202 outcome/logging guarantee, and the third-attempt change is not backed by evidence of a case that needs it.**
- **Location:** `plan.md` R3 (lines 89–95), D3 (lines 119–124); `phases/01-safe-ddgs-defaults.md` Task 1.3 (lines 32–35); `notes.md:12-16,24-26`; `tests/test_search_reliability.py:178-209`; `tests/test_engines.py`.
- **What is wrong:** R3 requires “then the outcome is `success` and three attempts are logged”, but Task 1.3 only says to add a “two-failures-then-success test for HTTP 202” and “keep the deadline/Retry-After tests passing”; existing log coverage asserts only `attempt 2 started` and uses a fake 429 engine. Also the evidence shows the observed 202s succeeded on attempt 2, while live probes still show persistent 202s with no `Retry-After`; the plan gives no evidence that a third attempt (after 0.5 s and 1.0 s) recovers additional cases, and under sustained throttling it adds up to 50% more outbound requests per search.
- **Evidence:** `plan.md:93` “outcome is `success` and three attempts are logged”; `task 1.3:33-35`; `notes.md:12-16` (attempt 2 accepted), `notes.md:24-26` (GET and POST both 202, no Retry-After).
- **Smallest check:** In the new test assert `calls == 3`, success outcome, and caplog contains three attempt-started records (at least `attempt 3 started`), plus a non-rate-limited retryable case if the shared constant changes; justify the third attempt with evidence or keep the change scoped to observed need.

**Minor — R3’s rate-limit framing is narrower than the shared constant it changes.**
- **Location:** `plan.md` R3 (lines 89–95) versus D3 (lines 119–124) and What changes (lines 44–45); `features/web_search/service.py:120-156,577-600`.
- **What is wrong:** R3 is titled and worded around “a throttled engine” / “rate-limited engine failures”, but D3 raises the shared `RETRY_MAX_ATTEMPTS` constant, which also gives a third attempt to HTTP 408/5xx, `network_error`, and `execution_failed` outcomes classified as retryable. No acceptance scenario states or tests that broader effect. (This is a scope/clarity gap; the operational change is still bounded by the deadline.)
- **Evidence:** `plan.md:91` “Rate-limited engine failures must be retried up to three total attempts”; `plan.md:121` raising the shared constant; `service.py:120-156`.
- **Smallest fix:** State explicitly that all retryable non-timeout failures receive three attempts, or narrow the mechanism to the intended error categories, and add coverage for the broadened scope.

**Minor — R4 documentation acceptance criteria are under-specified and could leave the example config selecting the old default.**
- **Location:** `plan.md` R4 (lines 97–102), What changes (lines 46–47); `phases/01-safe-ddgs-defaults.md` Task 1.4 (lines 36–38); `README.md:45,102`; `.env.example:12-13`.
- **What is wrong:** R4’s prose requires README, `.env.example`, `config.py` help, changelog, and decision log to state the unset default and Brave limitation, but its Given/Then criteria cover only README/`.env.example`/`config.py` and a vague changelog note; there is no acceptance criterion for the decision-log row or its content. `.env.example` currently has `DDGS_BACKEND=auto`; copying the updated example with `=auto` explicitly disables the new safe default, and Task 1.4’s verification (“docs match `DdgsEngine` behavior and contract/example tests stay green”) is not a check of these docs because contract/example tests do not read README, `.env.example`, or config help.
- **Evidence:** `plan.md:99-102`; `task 1.4:36-38`; `.env.example:13`; `README.md:45`.
- **Smallest check:** Specify that `.env.example`/README show `DDGS_BACKEND` commented out or blank (or clearly state the default), state the required changelog/decision-log content, and add either a small documentation assertion or an explicit review checklist covering `startpage,yahoo`, optionality, pass-through, and `/go/v1/`.

**Minor — Rollout & rollback presents the env-var fallback as a full rollback and omits load/deployment details.**
- **Location:** `plan.md` Rollout & rollback (lines 146–150); Risks (lines 140–143); `docs/adrs/0002-docker-image-holds-the-app.md:23-38`.
- **What is wrong:** “Rollback: revert the PR or set `DDGS_BACKEND=auto` to restore previous backend selection” is only a partial rollback: the env setting does not undo R2 protocol-relative normalization or the R3 retry-limit change. It should be labeled partial or paired explicitly with reverting the PR. The section also says “rebuild local/pinned images after merge” without naming the digest/tag identity or stating that merging moves floating `:main`/`:latest` images per ADR-0002, and it gives no monitoring/rollback trigger for the added retry load under sustained throttling (the Risk mitigation only bounds per-search latency, not aggregate provider requests).
- **Evidence:** `plan.md:149-150`; `plan.md:140-141`; `docs/adrs/0002-docker-image-holds-the-app.md:23-27`.
- **Smallest fix:** Label the env-var action as a backend-selection-only rollback, state the full rollback requires reverting the PR/redeploying the prior image, and add a deployment/load trigger or monitoring note.

**Minor — Task 1.5’s manual-check record omits required fields from the project format.**
- **Location:** `phases/01-safe-ddgs-defaults.md` Task 1.5 (lines 42–46); `docs/demos/README.md:5-12`; `docs/reviews/README.md:41`.
- **What is wrong:** Task 1.5 requires “machine/versions/commands/observations” but `docs/demos/README.md` requires **Result**, **Machine**, **Versions**, **Who ran it**, **Commands**, and **Observations**; Result and Who ran it are missing. The phase-close rule also requires the PR that closes the phase to link the record.
- **Evidence:** `task 1.5:45-46`; `docs/demos/README.md:5-12`.
- **Smallest fix:** Require all six fields and the PR link in Task 1.5’s verification clause.

### Nits

- **Nit — `plan.md:23` (Summary) vs `plan.md:91` (R3):** “three bounded retry attempts” can mean three retries after the initial call (four calls total); say “three total attempts” to match `RETRY_MAX_ATTEMPTS` from 2 to 3.
- **Nit — `plan.md:75-79` (R1):** The opening sentence can read as “non-web searches must keep `auto`” unconditionally, conflicting with the next Given that explicit news values pass through verbatim; split the rules and include explicit images/videos in the Givens.
- **Nit — `phases/01-safe-ddgs-defaults.md:29-31`, `notes.md:66-69`:** The plan says “the existing `https:` rule” but does not name `_preserve_ddg_redirect` at `features/web_search/engines.py:339`; name and reuse or rename the helper so the two parsers share one rule.
- **Nit — `plan.md:140-141` (Risks):** “up to ~1.5 s latency” omits the third attempt’s runtime (the added backoff is 1.0 s, and the total is bounded only by the 10 s deadline), and the arrow fragment has no verb.
- **Nit — `plan.md:144` (Risks):** “Tests expecting two attempts invert” is unclear and refers to unnamed tests; name the affected tests or say they must be updated.
- **Nit — `phases/01-safe-ddgs-defaults.md:31`, `tests/test_search_reliability.py:351-353,762-785`:** The planned resolver test for the normalized `uddg` wrapper largely duplicates existing resolver coverage of `https://duckduckgo.com/l/?uddg=...`; the new guarantee is the DDGS conversion output, so avoid duplicating resolver tests at an unchanged layer.
- **Nit — `plan.md:6-7` (frontmatter):** `risk: standard` and `triggers: []` while changing the retry decision recorded in ADR-0005; record the rationale or mark the appropriate trigger.