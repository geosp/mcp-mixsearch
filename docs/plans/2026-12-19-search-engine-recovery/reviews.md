# Reviews · Recover web search from DDGS wrapper links and DuckDuckGo throttling

## 2026-12-19 · design-review · plan · round 1 · changes-requested
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅
Revision: `f262aebd066b25ce6bf8bc73471809e52439f324`
Reports: [fresh reader](../../reviews/2026-12-19-search-engine-recovery/raw/design-review-01-fresh-reader.md), [codebase fit](../../reviews/2026-12-19-search-engine-recovery/raw/design-review-01-codebase-fit.md), [zoom out](../../reviews/2026-12-19-search-engine-recovery/raw/design-review-01-zoom-out.md)

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| F1 | Major | fresh reader, codebase fit, zoom out | Raising `RETRY_MAX_ATTEMPTS` to 3 contradicts ADR-0005's max-2-attempt decision and published compatibility wording; no superseding ADR was planned, and the Summary said "three bounded retry attempts" vs "three total attempts." | fixed: dropped the retry-budget change; D3 keeps `RETRY_MAX_ATTEMPTS = 2` per ADR-0005, documents sustained 202 as upstream and DDGS internal throttling as `empty`; summary/requirements/notes updated |
| F2 | Major | codebase fit, zoom out | `startpage,yahoo` keeps Yahoo, the known merged-title source behind the first logged `merged_title` rejections, in the safe web default. | fixed: default web backend changed to `startpage` only; Yahoo remains an explicit `DDGS_BACKEND` override and the limitation is documented |
| F3 | Major | zoom out | DDGS internal backend throttling is masked by ddgs as `DDGSException("No results found.")` -> `DdgsEngine` returns `empty`, so retries/rate-limit diagnostics claimed in Assumptions do not apply; Assumptions overstated it. | fixed: Assumptions/Risks/R3/notes now state DDGS throttling appears as `empty` (not retried) and relies on other primaries/below-limit Brave fallback; evidence added from ddgs internals |
| F4 | Major | fresh reader | Summary "three bounded retry attempts" can mean three retries after the first call, conflicting with R3 "three total attempts." | fixed: retry change dropped; Summary states two-attempt retry policy unchanged |
| F5 | Major | fresh reader | R3 rate-limit framing conflicts with raising the shared retry constant (also affects other retryable failures). | fixed: retry change dropped; no constant change |
| F6 | Minor | fresh reader, codebase fit, zoom out | Blank/whitespace `DDGS_BACKEND` and explicit non-web pass-through were promised in Assumptions but absent from requirements/tests. | fixed: R1 and Task 1.1 treat blank/whitespace as unset, cover explicit values for web/news/images/videos, and note pydantic empty-string behavior |
| F7 | Minor | fresh reader, codebase fit, zoom out | R2 "every result method" was not meaningfully tested; conversions across text/news/images/videos need `//...` coverage. | fixed: Task 1.2/notes require parameterized `//` and direct tests over all four URL fields; reused helper named |
| F8 | Minor | fresh reader, codebase fit, zoom out | R4/R3 docs acceptance criteria omitted decision-log content and left `.env.example` with `DDGS_BACKEND=auto`; contract/example tests do not read these docs. | fixed: R3 and Task 1.3 list all docs, require `.env.example` not pinned to `auto`, describe required content, and use diff inspection against the R3 checklist |
| F9 | Minor | fresh reader, codebase fit, zoom out | Rollout presented `DDGS_BACKEND=auto` as full rollback though it only reverses backend selection. | fixed: labeled partial rollback of backend selection; full rollback is reverting the PR/redeploying the previous image |
| F10 | Minor | fresh reader, codebase fit, zoom out | Task 1.5 demo record omitted required demo fields (`Result`, `Who ran it`) and PR link. | fixed: Task 1.4 requires all six fields from `docs/demos/README.md` and the PR link |
| F11 | Minor | fresh reader | Terms omitted `ProviderURLResolver`, guarded `uddg` unwrapping, fusion, fallback/diagnostics, "safe", and "result method" definitions; R2/D2 relied on unstated resolver guard rules. | fixed: Terms now defines result method, resolver/guard rules, guarded `uddg`, fusion, fallback, partial and the empty sentinel; resolver compatibility is tied to existing tests |
| F12 | Minor | fresh reader | R1 opening sentence bundled three rules and could read non-web `auto` as unconditional; explicit images/videos missing from Givens. | fixed: split R1 into one rule sentence and per-scope Givens covering web/news/images/videos |
| F13 | Minor | fresh reader | Summary omitted config boundary (news/images/videos stay `auto`, explicit pass-through) and residual risks; readability issues in Summary/Why/Risks/R4 were flagged. | fixed: Summary states the boundary and limits; Why/Risks rewritten; R1/R3 bullets split |
| F14 | Minor | zoom out | R3 verification did not assert 202 outcome/logging; evidence did not show a third attempt recovers additional cases and adds outbound load. | fixed: retry change dropped; notes document observed attempt-2 recovery, sustained 202 with no `Retry-After`, and ADR-0005's two-attempt policy |
| N1 | Nit | fresh reader, codebase fit, zoom out | Name/reuse `_preserve_ddg_redirect`; avoid duplicate resolver test; mention affected tests; Risks wording/arrow fragment; frontmatter trigger wording; "primary coverage" undefined. | fixed: helper named in tasks/notes, resolver test duplication avoided, test impacts listed in notes.md#tests, Risks/common terms reworded; frontmatter triggers stay empty because no ADR/public-contract change remains |

All Major findings fixed; no owner acceptance/deferral needed. Design review status set passed. Next: approve plan.

## 2026-12-19 · approved · plan
Approved: plan and phase 01 (design review passed).

## 2026-12-19 · started · phase 01
Branch: `feat/35-search-engine-recovery`, base `b9421478e020c186419853ab7bb9a6c2ea08dfb0`.


## 2026-12-19 · impl-review · phase 01 · round 1 · passed
Diff base: `b9421478e020c186419853ab7bb9a6c2ea08dfb0`; commit reviewed: `db714eb449661b1a4fb6c00144a7945373b175e5` (frozen committed revision).
Reviewer: contract ✅
Report: [raw/impl-review-01-contract.md](../../reviews/2026-12-19-search-engine-recovery/raw/impl-review-01-contract.md)

Mechanical check: plan check 0 errors/0 warnings; 0 unticked tasks; all delivered requirements defined with scenarios.

| ID | Sev | Finding | Resolution |
| --- | --- | --- | --- |
| F1 | Minor | Docs omitted sustained DuckDuckGo HTTP 202 as upstream throttling and decision log omitted DDGS "(not retried)". | fixed: README, CHANGELOG and decision-log row now state DDGS empty not retried and sustained DuckDuckGo 202 upstream with two-attempt retry unchanged; docs test added |
| F2 | Minor | `docs/decision-log.md` 2026-12-18 row was corrupted with duplicated content. | fixed: rebuilt row from base and verified three-column rows with a corrected 2026-12-19 entry |
| F3 | Minor | `config.py` help omitted explicit pass-through behavior. | fixed: description now states explicit nonblank values pass through for all sources |
| F4 | Minor | Protocol-relative conversion test asserted only prefix, not exact URL or non-DDG host. | fixed: exact normalized URL with encoded target/params and non-DDG `//example.com` cases across methods |
| F5 | Minor | R3 documentation promises had no automated observer. | fixed: `tests/test_configuration_docs.py` checks optional/pass-through wording, `.env.example` not pinned to `DDGS_BACKEND=auto`, and required limitation phrases in README/CHANGELOG/decision log |
| F6 | Minor | Demo record lacked branch-image evidence and PR link. | fixed: built `ghcr.io/geosp/mcp-mixsearch:local-4.0.0-recovery` (ID `sha256:a262901...`), ran HTTP MCP repeat against it, recorded tag/ID/commands/outcomes; PR link added in the closing PR |
| N1 | Nit | `_resolve_backend` stripped padded explicit values instead of verbatim pass-through. | fixed: returns nonblank raw value verbatim; padded explicit test added |
| N2 | Nit | Blank env coverage stopped at engine layer. | fixed: service test covers whitespace `DDGS_BACKEND` through `WebSearchService().engines[0]` |
| N3 | Nit | `isinstance(href, str)` guard redundant. | accepted: harmless defensiveness for optional dict fields; keeps helper total without changing behavior |
| N4 | Nit | Example override values are text/news-oriented. | fixed: comments already state pass-through and non-web behavior; `.env.example`/README wording checked by docs test |
| N5 | Nit | Plan phases table said draft 0/4 while phase in progress with 4/4 tasks. | fixed: table updated to current status |

All findings fixed/accepted; no Blocker/Major open; reviewer completed; tests for fixes pass. `impl_review.status: passed`.

## 2026-12-19 · done · phase 01
All tasks checked, impl review passed, full checks and branch-image live check recorded. Next: close plan and open PR.

## 2026-12-19 · ADR review
ADRs in force reviewed: ADR-0001 (fusion/RRF), ADR-0002 (Docker image holds the app), ADR-0005 (search reliability diagnostics/URL integrity; supersedes 0004). Created ADRs: none needed. The default `startpage` backend, protocol-relative normalization and empty-outcome documentation are tactical configuration/documentation decisions recorded in `docs/decision-log.md`; ADR-0005's retry policy and URL-integrity contract remain in force unchanged.
