# Reviews · Typed structured MCP search output

## 2026-12-16 · design-review · whole plan · round 1 · changes-requested

Commit `50f4a0c`. Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (raw reports in
`docs/reviews/2026-12-16-typed-structured-search-output/raw/`). Full-lens round per policy (rigorous).

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| F1 | Blocker | codebase-fit/zoom-out | `published_date` (D3/R4/task) unreadable on the read path; engines fold date into `timestamp`, Non-goal forbids touching them | fixed: Non-goals/D3/R4/Impact + phase 02 task 1.1 (engine carries `published_date`); notes.md#d3; decision-log at impl |
| F16 | Blocker | fresh-reader | Empty `## Decision log` heading reads as dropped content | fixed: explanatory note under the heading |
| F2 | Major | codebase-fit | `-> Model` returning `ToolResult` fails repo `mypy strict` | fixed: D2 → `output_schema=` + `-> ToolResult` (verified); notes.md#d2 |
| F3 | Major | zoom-out | Error envelope promised for every tool but wired for one | fixed: D4/R5 cover all tools; phase 02 2.1/2.2 add `search_failed` |
| F4 | Major | codebase-fit | notes D1 "verified: dataclass yields no schema" claim was tested on a tuple, is wrong | fixed: re-probed (dataclass DOES schema); D1/notes reason corrected |
| F5 | Major | codebase-fit | Phase 02 changes tool output but has no CHANGELOG task | fixed: phase 02 task 4.1 |
| F6 | Major | codebase-fit/zoom-out | Kit-v0.4.0 behaviors stated as settled fact, unverifiable in pinned v0.2.1 | accepted: sourced from kit release notes/CONTRACT.md; re-verified in phase 01 (D5, Assumptions, notes.md#d5) |
| F7 | Major | codebase-fit/zoom-out | Dynamic tests bypass the kit layer (bare `FastMCP`) | fixed: phase 01 1.3/2.1 build kit-server app; notes.md#d5 |
| F8 | Major | zoom-out | Proxied call may re-wrap an object result to `{"result": …}` | fixed: R6 + phase 01 1.3 assert no re-wrap; notes recipe |
| F9 | Major | codebase-fit | Task 2.3 drops the single-page Markdown and omits R3 | fixed: phase 02 2.3 uses ToolResult, adds R3 |
| F10 | Major | zoom-out | Rollback conflates safe config toggle with unsafe whole-PR revert | fixed: Rollout & rollback rewritten (safe toggle + release granularity) |
| F11 | Major | fresh-reader | No consolidated field inventory; R1/R2 goals with no mechanism | fixed: notes.md#fields; R1 links it |
| F12 | Major | fresh-reader | Terms used but undefined (Service Kit, FastMCP, get_instructions, instructions*.md, transports, SearchResult) | fixed: Terms section + inline |
| F13 | Major | fresh-reader | R3 "byte for byte" has no stated baseline source | fixed: R3 cites current `tests/test_tools.py` assertions as golden |
| F14 | Major | fresh-reader | Error-code namespace undefined | fixed: codes in D4 + notes.md#fields |
| F15 | Major | fresh-reader | Dynamic-instruction channel (get_instructions vs per-tool) not shown | fixed: notes.md#d5 + phase 01 2.1 verify |
| F17 | Major | fresh-reader | Summary omits client-migration consequence and empty/partial validation | fixed: Summary updated |
| N1 | Nit | codebase-fit | `ToolResult`/`TextContent` import paths unnamed | accepted: implementer names `fastmcp.tools` / `mcp.types` |
| N2 | Nit | codebase-fit | `config.py` in Impact though not edited | fixed: removed from Impact |
| N3 | Nit | codebase-fit/zoom-out | Empty-string vs null mapping unspecified | fixed: Assumptions + phase 02 1.2 |
| N4 | Nit | codebase-fit | `retrieved_at` should reuse `utc_now_iso()` | fixed: Assumptions + phase 02 1.2 |
| N5 | Nit | codebase-fit | `docs/decision-log.md` engines rationale goes stale | fixed: phase 02 4.1 logs the change |
| N6 | Nit | codebase-fit | Phase 01 `delivers` claimed R6 it can only partly show | fixed: phase 01 delivers R7,R8 |
| N7 | Nit | zoom-out | Dual full-content payload + validation cost | accepted: dual output mandated by issue; Risks note added |
| N8 | Nit | zoom-out | Overlapping calls can exceed concurrency (pre-existing) | accepted: out of scope |
| N9 | Nit | fresh-reader | Readability: long/duplicated Summary & risk sentences | fixed: trimmed; `-> ToolResult` phrasing fixed in D1/D2 |
| N10 | Nit | fresh-reader | R8 bundled three rules | fixed: reduced to two testable rules |

Round 1 set `design_review: changes-requested` (Blockers/Majors fixed in-session; a confirmation round with
fresh full-lens reviewers is due).

## 2026-12-16 · design-review · whole plan · round 2 · changes-requested

Commit `c1ab8eb`. Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (raw reports
`design-review-02-*.md`). Final round (policy `round_limit: 2`); no new Blocker. All round-1 fixes held; no
fixed finding came back. Open Majors below are refinements to apply before approval.

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| G1 | Major | codebase-fit | Task 2.3's new error `ToolResult` drops the human prose, breaking `test_single_page_unsafe_url` | fixed: phase 02 2.3 keeps "URL not allowed: …" in `content` and `error.message`, test stays green |
| G2 | Major | zoom-out | `search_summaries` projection drops `published_date` → always null for summaries | fixed: phase 02 1.1 forwards `published_date` through the summaries dict; notes.md#d3 |
| G3 | Major | zoom-out | Single-page non-`UnsafeURLError` prose-only; `internal_error` documented but never emitted | fixed: phase 02 2.3 wraps other extract failures as `internal_error`; covered in 3.1 |
| G4 | Major | zoom-out | Auto `main`/`latest` image flips discovery at phase-01 merge before phase 02 | fixed: owner chose sequencing the default flip into phase 02 (phase 01 pins eager, phase 02 flips dynamic) — no CI change; Rollout updated |
| G5 | Major | fresh-reader | Summary "lands alone in phase 01" read as shipping 01 before 02 | fixed: Summary "its own PR, shipped in one release with phase 02" |
| G6 | Major | fresh-reader | `ToolResult`, `call_tool`, `max_content_length` used but undefined | fixed: Terms bullets added |
| G7 | Major | fresh-reader | Risks line "no re-wrap requirement is stated …" was self-contradicting | fixed: reworded to point at R6 + phase 01 1.3 |
| G8 | Major | fresh-reader | Field inventory lives in `notes.md`, not plan.md | contested: writing.md keeps mechanics in `notes.md`; R1 links `notes.md#fields`; codebase-fit r2 verified every field against real service output |
| G9 | Nit | codebase-fit | `TextContent` snippet positional; must be `TextContent(text=...)` | fixed: notes.md#d2 + phase 02 snippets |
| G10 | Nit | codebase-fit | notes D2 blamed the wrap branch; returned `ToolResult` passes through earlier | fixed: notes.md#d2 mechanism corrected |
| G11 | Nit | codebase-fit | `jsonschema` used in phase-03 test but not declared | fixed: phase 03 1.1 adds `jsonschema` to `dev` group |
| G12 | Nit | codebase-fit | Phase 01 1.1 checks `/health` in stdio; it's HTTP-only | fixed: phase 01 2.2 checks `/health` over the HTTP app |
| G13 | Nit | zoom-out | Boundary models/builder module unnamed; `models.py` should stay wire-free | fixed: phase 02 1.2 + notes place them in `features/web_search/schemas.py` |
| G14 | Nit | zoom-out | Error envelope hand-repeated; factor a helper | fixed: phase 02 1.3 `error_envelope()` helper |
| G15 | Nit | zoom-out | R1 "every field" false for the error shape (success schema only) | fixed: R1/phase 03 wording = "successful result"; error documented separately |
| N7 | Nit | zoom-out | Dual full-content payload | accepted: mandated by issue; Risks note covers cost |

Outcome: all round-2 Majors fixed or contested; no Blocker/Major open. `design_review` set to `passed`
(rounds 2, the final round). G4's external decision (breaking default vs the auto-published `:main` image)
was resolved by the owner as sequencing the default flip into phase 02, needing no CI change.

## 2026-12-16 · approved · whole plan

`gate approve` PASS (design review `passed`). Approved the plan and all three phases (each `design_review`
status `passed`). Owner decisions recorded in D3, D4, D5 and the round-2 G4 resolution.

## 2026-12-16 · impl-review · phase 01 · round 1 · passed

Diff base `b67aaef..2cb984d`. Reviewers: contract ✅ · failure ✅ · scope ✅ (raw reports
`impl-review-01-*.md`). Mechanical check: 0 errors, 0 unticked tasks, R7/R8 have scenarios. Full suite green.

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| C1 | Major | contract | `MCP_TOOL_DISCOVERY` opt-out (the plan's only named rollback + public contract) untested; env branch dead in suite | fixed: `test_discovery_env_optout_wins` + delenv-isolated default test |
| F1 | Low | failure | empty `MCP_TOOL_DISCOVERY=` (cleared .env/compose) crashes instead of eager fallback | fixed: falsy check in `config.py`; `test_empty_discovery_env_falls_back_to_eager` (mutation-checked) |
| S1 | Nit | scope | dynamic-hiding asserted at one-tool scope, not whole catalog | fixed: assert all three service tools hidden |
| S2 | Nit | scope | eager default asserted as a field, not the advertised catalog | fixed: `test_default_shipped_server_advertises_eager_catalog` |
| S3 | Nit | contract/scope | default test not env-isolated → CI flake | fixed: `monkeypatch.delenv` |
| S4 | Nit | contract | `/health` test in the discovery-contract file | accepted: it covers the kit `create_mcp_app` path the old bare-FastMCP health test did not |
| S5 | Nit | contract | test-local `FakeService` duplicates `test_tools.py` | accepted: reduced fixture; no shared-helper need |
| S6 | Nit | failure/scope | `uv.lock` revision regressed 5→3 under local uv | accepted: `uv sync --locked` clean under CI's uv 0.13.5 (reviewers verified); cosmetic |
| S7 | Nit | contract/scope | stdio transport not covered in automation | accepted: protocol matrix is phase 03 (task 1.1, both transports) |
| S8 | Nit | contract | object-result no-re-wrap unobservable (tools still `-> str`) | accepted: observable in phase 02 |
| S9 | Nit | contract/failure/scope | `get_instructions` not advertised (no server-level instructions) | accepted: documented; phase 03 protocol test must not assert it |
| S10 | Nit | contract | override reads `os.environ` (couples to load ordering) | accepted: ordering verified by failure/scope reviewers (CLI/`.env`/env precedence holds) |

All three reviewers completed; the sole Major (C1) is fixed with a test, no Blocker, remaining items are
Nits. A round-2 re-check is **waived** (logged reason): the only Major was missing test coverage, the fix
added tests and a defensive guard with no change to the reviewed shipped behavior, and all three lenses
reported the behavior itself correct. `impl_review` set `passed`; phase 01 → `impl-reviewed`.

## 2026-12-16 · impl-review · phase 02 · round 1 · findings

Diff base `c55d475..4f637d1`. Reviewers: contract · failure · scope (raw reports `impl-review-02-*.md`).
Full suite green at the reviewed commit. The three lenses converged on one Blocker and the same Majors.

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| B1 | Blocker | failure/scope | `fusion._merge` rebuilt `SearchResult` without `published_date`, so the engine date was silently nulled on the real full+summary path; no test caught it (real-service test used a date-less engine) | fixed: `_merge` carries `published_date`; completed the D3 split (engines stamp `timestamp`=retrieval time, engine date only in `published_date`); new `test_real_engine_date_survives_full_and_summary_projections` + dated-engine real-service tests |
| M1 | Major | contract/scope | D3 "instead of folding into timestamp" not implemented and the decision-log line misstated it (fold retained) | fixed: completed the split in `engines.py`, so the code now matches D3 and the decision-log; `test_engines.py` assertions moved to `published_date` |
| M2 | Major | contract/failure | engine→wire verbatim path untested (only fake service dicts asserted `published_date`) | fixed: `test_engines.py` Brave/DDGS `published_date` assertions (verbatim + null) |
| M3 | Major | contract/failure | real `WebSearchService` output never validated against the advertised schema on the real kit server in either mode (only fixtures passed the kit validator) | fixed: `test_real_service_output_passes_kit_validator_eager`/`_dynamic` drive a real fused service through `create_mcp_app` |
| M4 | Major | failure | a single null/None-metadata row flipped the whole call to `search_failed`, discarding good rows + Markdown; builder error mislabeled | fixed: builders coerce null title/url/description to `""` (R4); `test_null_metadata_row_stays_a_success` |
| M5 | Major | failure | direct-by-name call in dynamic mode untested (R6 direct leg only ran eager) | fixed: `test_direct_call_by_name_in_dynamic_matches_proxied` |
| N1 | Nit | contract | `outputSchema` presence asserted for only 1 of 3 tools | fixed: `test_all_three_tools_advertise_output_schema` |
| N2 | Nit | contract | summaries error envelope wired but unexercised | fixed: `test_summaries_failure_returns_structured_envelope` |
| N3 | Nit | failure/scope | single-page model build outside the try → a post-extract bug bypassed the envelope; `word_count` computed twice | fixed: build moved inside the try, single source via `model.word_count` |
| N4 | Nit | contract | full-search empty path not validated (summaries only) | fixed: `test_full_search_empty_validates_as_empty_list` |
| N5 | Nit | contract/scope | eager opt-out "three tools" only indirect | fixed: `test_eager_mode_advertises_all_three_service_tools` |
| N6 | Nit | contract/failure | `get_instructions` not advertised (no server instructions) | accepted: unchanged from phase 01; phase 03 protocol test must not assert it |
| N7 | Nit | contract | text + structured built from one dict in parallel, not text-from-model | accepted: R3 byte-for-byte forces the unchanged Markdown builder |
| N8 | Nit | failure/scope | `error_envelope` `details` never populated | accepted: optional per D4/notes; harmless |
| N9 | Nit | failure | invalid non-empty `MCP_TOOL_DISCOVERY` crashes at load | accepted: fails loudly on a typo; plan promised only empty handling |
| N10 | Nit | contract/failure | empty-string engine value collapses to `null` via `or None` | accepted: empty-as-absent is R4-consistent |

Round 1: 1 Blocker + 5 Majors + 10 Nits. All Blocker/Major and N1–N5 fixed with exposing tests
(228 passed, `ruff`/`mypy` clean). N6–N10 accepted with reason. Round-2 confirmation review pending.

## 2026-12-16 · impl-review · phase 02 · round 2 · passed

Fix commit `3203f52`; full phase-02 diff `c55d475..3203f52`. Fresh confirmation reviewer
(`impl-review-02-round2-confirmation.md`): **B1 and M1–M5 all RESOLVED**, each backed by an exposing
test that fails without the fix; no new Blocker/Major; R3 byte-for-byte, fusion ranking and wire fields
unregressed; suite 228 passed, mypy/ruff clean. One new low Nit (multi-engine date-merge priority sourced
from `best`, mirroring the existing `best`-sourced fields) accepted. `impl_review` set `passed`; phase 02 →
`impl-reviewed`.

## 2026-12-16 · impl-review · phase 03 · round 1 · passed

Diff base `59adc43..aab4bac`. Fresh three-lens reviewer (`impl-review-03-all.md`). **0 Blockers, 0
Majors, 5 Nits**; R6 delivered (real stdio subprocess + real uvicorn Streamable-HTTP, both modes,
`jsonschema.validate`, `isError`→`error.code`, unwrapped proxied==direct, no content parsing) and R7
delivered (pinned kit `v0.4.0`, compatibility/migration doc, dated 2.0.0 the owner can tag). Suite
240 passed, mypy/ruff clean.

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| C-1 | Nit | contract | test branches on configured label, not detected-from-wire mode | fixed: `_is_direct` detects from live `list_tools`, branch driven by detection |
| C-2 | Nit | contract | doc-example test catches dropped/required + wrong-type drift, not extra/renamed fields | accepted: advertised-schema check in the protocol test is the stronger guarantee; `extra=forbid` optional |
| F-6 | Nit | failure | `_free_port` release→bind race; sync readiness poll blocks loop | accepted: loopback ephemeral ports, 15s deadline; low CI risk |
| S-3 | Nit | scope | inline full_web_search doc example showed `total_results: 2` with one item | fixed: inline example now `total_results: 1` (two-item case lives in the validated JSON) |
| S-4 | Nit | scope | changelog compare links stale after dating 2.0.0 | fixed: added `[2.0.0]` compare link, repointed `[Unreleased]` to `v2.0.0...HEAD` |

Nits C-1/S-3/S-4 fixed and re-verified (12 protocol+doc tests pass); C-2/F-6 accepted with reason.
`impl_review` set `passed`; phase 03 → `impl-reviewed`.

## 2026-12-16 · closed · whole plan

All three phases `impl-reviewed` and `done` (19/19 tasks). ADR review: implementation-time decisions
(completed D3 date-split, the fusion `published_date` carry that reconciled the "keep fusion unchanged"
non-goal, and the dynamic-default flip) are recorded in `docs/decision-log.md`. `plan.md` status `done`,
`adr_review` 2026-12-16; `AGENTS.md` status line updated (no active plan). Version bumped to 2.0.0 with a
dated CHANGELOG entry and `docs/compatibility.md` migration notes for `geosp/mx-knowledge#9`. Full checks
green: `ruff check`, `ruff format --check`, `mypy`, `pytest` (240 passed, 4 deselected),
`sync_agents.py --check`. Delivery (push + PR) is the owner-facing outward step.
