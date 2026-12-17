# Design review · Zoom out · structured-search-failure-semantics

Reviewed plan commit `39952dad5a1ec7821865be4094b10e69f4c0bcfa`
(`docs/plans/2026-12-17-structured-search-failure-semantics/`), against the repository code.

## Answers to the five questions

1. **Root cause.** Yes, the plan fixes the cause, not just the symptom. The defect is that
   `_run_engine` collapses every engine failure/timeout/unsupported source into `[]`
   (`features/web_search/service.py:193-211`) and the service emits a hard-coded
   `"status": "success"` (`service.py:113-118`, `126-141`), while the tool catches all exceptions as
   `search_failed` with `str(e)` (`tool.py:103-105`, `144-146`). Recording per-engine
   `EngineOutcome`, skipping unsupported sources before calling, classifying `success|partial|empty`
   and raising `SearchExecutionError` at the point where the information exists fixes the conflation;
   the extraction state and boundary vocabulary changes fix the other two gaps in `Why`. The only
   root-cause documentation gap is that `Why` does not mention the framework-error gap that motivates
   the Service Kit upgrade (finding N3).
2. **Simplicity.** Appropriately scoped; no feature is built for an unstated future need. All model
   additions (`supported_sources`, `EngineOutcome`, `SearchExecutionError`, the status enums) map to
   explicit requirements, and reusing Service Kit v0.4.1's `ErrorNormalizationMiddleware` avoids a
   local normalizer. The only excess coupling is the duplicated source-support truth (N1).
3. **Placement.** Fits existing boundaries: engine execution/outcomes and timeouts in `service.py`
   beside `_run_engine`/`_multi_engine_search`; boundary validation and builder defaults in
   `schemas.py` where the pydantic boundary models live; error-envelope mapping in `tool.py` beside the
   existing handlers; `UnsafeURLError` wording in `url_safety.py`; protocol fixture mechanics in
   `tests/_protocol_support.py` and `tests/test_protocol_compliance.py`. Two minor notes: engine
   capability belongs in `engines.py` but should not be a second copy of the check inside `search`
   (N1), and the timeout limitation sits at the engine boundary (N2).
4. **Failure modes.** Volumes are bounded (search results are capped by `filters.limit` ≤ 10 via
   `filters.py:10,52`; outcomes are one per engine plus fallback). Extraction failures are isolated
   per result; a malformed row or build failure now maps to safe `internal_error`; overlapping runs
   share no new mutable outcome state; tool calls are read-only and safe to retry. Every `Risks` item
   has a plausible mitigation, with one caveat: the pinned-client/rollback mitigation depends on a
   `2.0.0` tag that the plan's own assumptions say does not exist (B1). One timeout behavior is only
   observational rather than actually stopping work (N2).
5. **Rollout.** Incomplete and internally inconsistent. `Rollout & rollback` names the right shape
   (one PR, version 3.0.0, Docker image from `uv.lock` with smoke gate, no data migration, rollback
   both sides together), but it pins and rolls back to a `2.0.0` tag that does not exist (B1), and it
   does not state that merging the PR already publishes the breaking image to `main`/`latest` before
   the owner tags (B2). No data migration/backfill load exists, so nothing more is needed there; the
   conditional future-cache instruction is harmless but currently speculative because no consumer
   adapter exists.

## Findings

### Blocker

- None.

### Major

- **B1 · Rollout & rollback references a non-existent `2.0.0` tag.** Where:
  `plan.md:178` ("any pinned 2.0.0 deployment keeps running its 2.0.0 tag until migrated",
  "Rollback returns the provider tag and consumer together to 2.0.0"). What is wrong: the plan's own
  assumption at `plan.md:163` says "2.0.0 has no published git tag (latest release is v1.1.0)"; the
  repository has only `v1.1.0` (`git tag --list`), though `CHANGELOG.md` dates a `[2.0.0]` section.
  A 3.0.0-aware consumer therefore has no published provider tag/image tag to pin to before migrating
  and no `2.0.0` tag to roll back to; rollback would land on `v1.1.0`, which lacks the structured
  output contract entirely. Evidence: `plan.md:163` vs `plan.md:178`; `CHANGELOG.md` `[2.0.0]`;
  `.github/workflows/docker-publish.yml` semver tags only from pushed `v*.*.*` tags. The rollout must
  name the real rollback artifact (for example publish/tag `v2.0.0` first, or record the current
  `main` image/sha tag/digest as the rollback target) and give consumers a concrete pre-3.0.0 pin.

- **B2 · Deploy order omits that merge to `main` publishes the breaking image before the owner's
  release tag.** Where: `plan.md:178` ("Deliver as one PR on a feature branch, version 3.0.0; owner
  tags after review. ... CI's Docker build/smoke path validates the image before publish."). What is
  wrong: `.github/workflows/docker-publish.yml` runs on `push: branches: [main]` and pushes `:main`
  and `:latest` (plus a sha tag) from the tip of `main`; the owner's `v3.0.0` tag only adds semver
  tags. Merging the PR therefore deploys/moves floating tags to the breaking 3.0.0 contract before
  the release tag exists, and "Rollout & rollback" neither states this nor tells floating-tag users
  how to stay on 2.0.0 until the tag is published. Evidence: `.github/workflows/docker-publish.yml`
  triggers and `type=raw,value=latest,enable={{is_default_branch}}`; `plan.md:178` supplies no merge-
  vs-tag deploy sequence or pinned image reference.

### Nit

- **N1 · Engine source-support capability is duplicated.** Where: `notes.md:5-14`, `plan.md:138`
  (`supported_sources` on engines) vs `features/web_search/engines.py:56`, `:161`, `:224` (each engine
  still encodes its own source check and returns `[]`). Two sources of truth can drift (e.g., adding a
  source to one and not the other), so make `supported_sources` the single capability declaration or
  have `search` derive its guard from it.
- **N2 · Timeout is recorded but does not stop blocking engine work.** Where: `plan.md:138`,
  `notes.md:19` and `features/web_search/service.py:194-206` with
  `features/web_search/engines.py:124` (`asyncio.to_thread(run)`). `asyncio.wait_for` cancels the
  await, but the DDGS thread continues running, and retries/overlapping runs can accumulate blocked
  work on the shared default executor also used by extraction (`features/web_search/extraction.py:104`,
  `:113`); state this as a known limitation or bound it, rather than treating `timeout` as the end of
  the work.
- **N3 · `Why` omits the framework-error gap that motivates the Service Kit upgrade.**
  Where: `plan.md:28` (lists the five gaps, none about framework errors) vs `plan.md:17`, `:37`,
  `:99`, `:113-118` (Service Kit v0.4.1 framework normalization is a contract change). Add the
  missing gap to `Why` or state that the upgrade is required to normalize framework errors alongside
  provider errors.
- **N4 · `R5` wording still conflicts with preserved extraction error text.** Where:
  `plan.md:99` ("Error content and structured errors omit raw exception text...") vs `plan.md:95`
  (R4 preserves "the result's actual extraction error text") and the Assumptions scope at
  `plan.md:165`; scope R5 explicitly to provider error responses/logs, not per-result extraction
  `error` strings.
- **N5 · `success` outcomes can contradict `status: "empty"`.** Where: `notes.md:17-33`
  (`success` = non-empty engine results, raw `result_count`; `empty` = fused results empty) and
  `features/web_search/fusion.py:134` (rows with missing/blank URLs are dropped). An engine that
  returns only unusable rows yields `EngineOutcome(status="success", result_count>0)` with response
  `status="empty"`; document this case or count usable results so the wire fields do not contradict
  each other.
