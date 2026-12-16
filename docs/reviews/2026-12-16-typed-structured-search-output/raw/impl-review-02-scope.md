## Impl review · phase 02 · scope · round 1

Lens: scope and simplicity. Diff reviewed: `git diff c55d475..4f637d1`. The change largely stays in its
lane: it adds a pydantic boundary layer (`schemas.py`), wires `output_schema=` + `-> ToolResult`, replaces
`ToolError` with `error_envelope`, flips the shipped discovery default, and carries `published_date`. It
does **not** touch fusion/ranking behavior, engine selection, network behavior, `server.py`, or version
files (`pyproject.toml`/`uv.lock` are untouched), and the Markdown builders are unchanged (R3 holds, see
Q3 below). Two Major findings are both consequences of phase 02 following the plan's "keep search/fusion
logic unchanged" boundary and D3's wording; they are not out-of-lane edits, but they leave the feature
partly non-functional and the decision log partly inaccurate.

---

### Findings

**F1 — Major — D3 silent deviation + decision-log/code inconsistency**
- Location: `features/web_search/engines.py:74` and `features/web_search/engines.py:89`; claim in
  `docs/decision-log.md:5`.
- Requirement/Decision: D3, task 1.1, plan Non-goals, decision-log entry.
- D3/task 1.1/non-goal say the engine should carry the date in a new `published_date` field **instead of
  folding it into `timestamp`**. The code instead keeps the fold *and* adds the field:
  `timestamp=item.get("age") or utc_now_iso()` (Brave) and `timestamp=item.get("date") or utc_now_iso()`
  (DDGS news) are unchanged, with `published_date=item.get("age"/"date")` merely added beside them.
  `decision-log.md:5` states the engines keep the raw field "instead of folding the date into `timestamp`",
  which the shipped code does not do.
- Concrete failure scenario: the internal `SearchResult.timestamp` still carries a mixed-format engine
  string — relative (`"2 days ago"`, Brave) vs ISO (`date`, DDGS news) vs `utc_now_iso()` when absent —
  which is exactly the ambiguity D3 set out to remove. An internal consumer of the service dict still
  cannot tell an engine-supplied date from a stamped-now value.
- Evidence: plan D3 ("...instead of folding it into `timestamp`"); task 1.1 ("...instead of folding it into
  `timestamp`"); Non-goal ("Engines change only to carry a date they already fetch, as a separate field,
  instead of folding it into the timestamp"); `engines.py:74,89` retain the fold; `decision-log.md:5`
  asserts the fold was replaced.
- Exposing test: none. No test asserts the engines stop putting the engine value into `timestamp`, so the
  deviation is uncaught.
- Note (acceptable alternative): keeping the fold is the lower-risk choice and no current test/consumer
  depends on the change, so on its own it could be a Nit; it is raised to Major only because the plan
  mandates it as written **and** the decision log now misstates the shipped behavior.

**F2 — Major — R4/D3 not realized end-to-end: `published_date` is dropped by fusion and is always null for
real service output**
- Location: `features/web_search/fusion.py:101-107` (`_merge` rebuilds a `SearchResult` without
  `published_date`); consequence at `features/web_search/service.py:115` (`to_dict` for full) and
  `features/web_search/service.py:134` (summaries forwards the already-null `r.published_date`); model
  `features/web_search/schemas.py:18`.
- Requirement/Decision: R4, D3; scope boundary "Keep search/fusion logic unchanged" (task 1.1) / Non-goal
  "No changes to search, ranking or fusion logic".
- Every search result passes through `fuse_results` → `_merge`, which constructs a fresh
  `SearchResult(title, url, description, timestamp=best.timestamp, engines=…)` and omits `published_date`,
  so it resets to `None`. The engine-set value, the `to_dict`/summaries plumbing (task 1.1) and the
  boundary field are therefore dead for any real full/summary result: `published_date` is always null,
  while the engine date leaks only into `timestamp`, which the boundary model never reads. The only
  one-line fix (carry `published_date=best.published_date` in `_merge`) is a "change to fusion logic" that
  the plan's scope boundary forbids — so the lane-keeping produces a non-functional field.
- Concrete failure scenario: R4's second Given/When/Then ("a result whose engine gave a date (`age`/`date`)
  → `published_date` is that engine value verbatim") fails for every real search result. Verified:
  an engine `SearchResult` with `published_date='2 days ago'` returns `published_date=None` after
  `fuse_results` (and `timestamp='2 days ago'`), so `to_dict()['published_date']` is `None`.
- Evidence: empirical run of `fuse_results([('BraveAPI',[SearchResult(..., published_date='2 days
  ago')])])` → `published_date: None`; `_merge` body at `fusion.py:101-107`.
- Exposing test: none. `test_tools.py::FakeService` and `test_structured_output.py::FullService`/
  `SummaryService` inject canned dicts that bypass fusion, and
  `test_structured_output.py::test_real_service_output_validates` uses a date-less engine, so no test drives
  a `published_date`-bearing engine through the real `WebSearchService`. A test that did would show null.
- Owner decision needed: either permit a one-line `published_date` carry in `_merge` (the plan's
  "no fusion logic change" then needs a decision-log note), or explicitly scope `published_date` to the
  non-fused case and acknowledge full/summary results currently never carry an engine date.

**F3 — Nit — `error_envelope` `details` is plan-mandated but never populated**
- Location: `features/web_search/schemas.py:124` (`details: Optional[...] = None`); callers
  `tool.py:105,146,162,165` never pass it.
- Requirement/Decision: R5/D4. Removing `details` would only desync the `{code, message, details?}` shape
  defined in `notes.md#fields`/D4, so it is acceptable as-is, not speculative — but no caller sets it today.

**F4 — Nit — `except Exception` on the search tools wraps more than "the search call"**
- Location: `features/web_search/tool.py:103` and `:144` (whole handler body in `try`).
- Requirement/Decision: R5/D4, task 2.1 ("wrap unexpected failures from the search call"). A post-search
  `KeyError`/pydantic `ValidationError` in `build_*_response`/`model_dump` would surface as `search_failed`
  (the only code wired for these two tools — `internal_error` is not used here), potentially masking a
  contract bug that the kit's server-side validator would otherwise reject. Acceptable because the plan
  defines no other code for search-tool serialization, but it is broader than the task text.

**F5 — Nit — page `word_count` computed twice, outside the boundary model**
- Location: `features/web_search/tool.py:167` (for Markdown) vs `schemas.py:118` (`build_page_content`).
- Requirement/Decision: D2 ("both renderings come from one boundary model"). Two independent
  `len(content.split())` expressions: a future divergence would make the text and structured `word_count`
  disagree. Acceptable today (same expression).

**F6 — Nit — `schemas.py` hosts a non-schema helper and near-duplicate builders**
- Location: `schemas.py:124` (`error_envelope`), `schemas.py:64-113` (two near-duplicate `build_*`
  functions differing only by the content-field block). Naming is broader than the filename. Acceptable:
  task 1.3 fixes no file for the helper, and the field sets legitimately differ.

**F7 — Nit — `status` is always `"success"`; `engines` default `[]` is mutable on the pydantic model**
- Location: `schemas.py:24,41` (`engines: List[str] = []`); only producer sets `status="success"`
  (`service.py:117,140`). Acceptable: both are in the `notes.md#fields` inventory, so they are
  contract-mandated, not speculative. Flagging the mutable default only as a stylistic observation.

**F8 — Nit — demo directory slug and CHANGELOG edit are slightly out of pattern**
- `docs/demos/2026-12-16-typed-structured-output/` slug differs from the plan directory
  `…-search-output`; harmless. `CHANGELOG.md` edits the phase-01 "Upgraded the Service Kit" entry text —
  acceptable and necessary because that line ("dynamic discovery arrives in the next release") became
  stale now that phase 02 ships the flip.

**F9 — Nit — test name now slightly stale**
- `tests/test_tools.py:165 test_single_page_unsafe_url_is_a_tool_error` now asserts an error *result*
  (`is_error` + prose) rather than a raised `ToolError`. Behavior is exactly what task 2.3/R5 require; only
  the name is now imprecise. Acceptable.

---

### Q1 — Out-of-scope changes?
None found. No fusion/ranking logic, engine-selection, network, or `server.py` change; no premature version
bump (`pyproject.toml`/`uv.lock` untouched, correctly deferred); the discovery flip (`config.py`) is the
intended phase-02 completion of phase 01's gate (rollout section), not a violation of the phase-01 pin's
purpose. `engines.py` adds only a field; `service.py` only forwards it. The one boundary *tension* (not a
violation) is that honoring "keep fusion unchanged" leaves `published_date` dead — see F2.

### Q2 — Speculative generality / YAGNI?
Nothing rises above the Nits above. `details` (F3), `status` (F7) and the per-model field subsets are all
mandated by `notes.md#fields`/D4, so removing them desyncs the documented contract rather than being pure
YAGNI. The boundary models are not 1:1 dict mirrors: `SearchResultItem`/`SummaryItem` add build-time
`retrieved_at` and map empty text to null; `PageContent` adds `retrieved_at`. `MCP_TOOL_DISCOVERY=eager`
is exercised by tests. No config nobody sets, no second caller-less abstraction.

### Q3 — Does the diff keep R3 byte-for-byte by not touching the text builders?
Yes. `engines_line` (`tool.py:40-43`) and the single-page builder (`tool.py:169-170`) are unchanged. The
full/summary Markdown loops are byte-identical to the pre-change code; the only edits inside them are the
`try`-block re-indent and collapsing the parenthesized `response_text = ( f"..." )` initializer onto one
line (`tool.py:82`, `tool.py:127`), which yields the identical string. The existing assertions in
`tests/test_tools.py` (e.g. `test_full_web_search_formats_results_and_errors`,
`test_single_page_content`) are untouched and still pass against the new return shape, which is the
exposing test for R3.

### Q4 — Smallest layer that satisfies R1–R4? D1/D2/D3/D4 followed or silently deviated?
`features/web_search/schemas.py` (separate from `models.py`) is the placement the plan ruled in (D1, task
1.2) and was followed; `output_schema=Model.model_json_schema()` + `-> ToolResult` returning
`ToolResult(content=[TextContent(...)], structured_content=model.model_dump(mode="json"))` follows D2
exactly, including `TextContent(type="text", …)`; `error_envelope` follows D4. No simpler placement
(reusing `models.py`) was taken, as required. **Silent deviation from D3**: the engine fold into
`timestamp` is retained (F1) and, compounded by fusion dropping `published_date`, R4's engine-date
verbatim case is never actually delivered for real service output (F2). These are the deviations to
resolve before approval.

### Q5 — Naming/placement consistency
`models.py` stays wire-free (only the `published_date` dataclass field added) and the wire shapes live in
`schemas.py` — consistent with the D1 convention. `error_envelope`'s `{code, message, details?}` matches
D4/`notes.md#fields` (there is no prior envelope convention, since the old path raised `ToolError`). Minor
placement/naming nits: the helper/builders living in `schemas.py` (F6) and the demo directory slug (F8).

---

Summary: scope is clean; no out-of-lane edits. Blockers: none. Major: F1 (D3 fold retained + decision-log
misstates the code) and F2 (`published_date` dropped by fusion → R4 engine-date case unmet for real
output; the fix is blocked by the plan's "keep fusion unchanged" boundary and needs an owner decision).
Nits F3–F9 are acceptable-as-is. The diff's R3 Markdown promise is intact.
