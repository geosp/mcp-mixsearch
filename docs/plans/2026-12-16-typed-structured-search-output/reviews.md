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
| G1 | Major | codebase-fit | Task 2.3's new error `ToolResult` drops the human prose, so `test_single_page_unsafe_url_is_a_tool_error` (asserts a prose substring) would break | open — fix: keep the message in `content` and in `error.message`; update or keep that test in phase 02 |
| G2 | Major | zoom-out | `search_summaries` projection drops `published_date`, so `SummaryItem.published_date` is always null (contradicts R1/R4/D3) | open — fix: forward `published_date` in the summaries dict (phase 02 1.1/2.2) |
| G3 | Major | zoom-out | Single-page non-`UnsafeURLError` failure is prose-only; `internal_error` code is documented but never emitted | open — fix: wrap other page-tool exceptions as `internal_error` (phase 02 2.3) |
| G4 | Major | zoom-out | The auto `main`/`latest` image flips discovery at the phase-01 merge before phase 02, before the benefit — "single release" guard misses the image channel (ADR-0002, docker-publish.yml) | open — fix: decide publish gating for this breaking release (tag-only publish, or state `:main` carries the break first + eager opt-out) |
| G5 | Major | fresh-reader | Summary "lands alone in phase 01" reads as shipping 01 before 02; Rollout says ship together | open — fix: Summary wording = "its own PR, shipped in one release with 02" |
| G6 | Major | fresh-reader | `ToolResult`, `call_tool`, `max_content_length` used but not defined | open — fix: add Terms entries |
| G7 | Major | fresh-reader | Risks bullet says "no re-wrap requirement is stated in D2/phase 01", self-defeating; the requirement IS in R6/phase 01/notes | open — fix: reword to point at R6/phase 01 |
| G8 | Major | fresh-reader | Field inventory lives in `notes.md`, not plan.md, so plan-only readers can't verify R1 | contested: writing.md puts mechanics in `notes.md` and R1 links `notes.md#fields`; codebase-fit r2 verified every field against real service output. Plan stays human-sized by design |
| G9 | Nit | codebase-fit | `TextContent` snippet is positional; must be `TextContent(text=...)` | open — fix snippet in D2/notes |
| G10 | Nit | codebase-fit | notes D2 attributes unwrapping to the `x-fastmcp-wrap-result` branch; a returned `ToolResult` is passed through before that branch | open — fix notes wording (mechanism = passthrough) |
| G11 | Nit | codebase-fit | `jsonschema` used in the phase-03 compliance test but not in `pyproject` deps | open — fix: add `jsonschema` to the `dev` group |
| G12 | Nit | codebase-fit | Phase 01 task 1.1 checks `/health` in stdio; `/health` is HTTP-only | open — fix: check `/health` in http mode / via `test_server.py` |
| G13 | Nit | zoom-out | Boundary models + builder have no module; `models.py` should stay wire-free | open — fix: place in `features/web_search/schemas.py` |
| G14 | Nit | zoom-out | Error envelope hand-repeated; factor an `error_envelope()` helper | open — fix: helper in phase 02 |
| G15 | Nit | zoom-out | R1 "every field it can return" is false for the error shape (success schema only) | open — fix: R1/phase-03 = "every success field"; error shape documented separately |
| N7 | Nit | zoom-out | Dual full-content payload | accepted (unchanged): mandated by issue; Risks note covers cost |

Outcome: `design_review` stays `changes-requested` (round 2, the final round). G1–G7 (Majors) and the Nits
are refinements within the approved intent; the one genuine external decision is **G4** (how the breaking
discovery default reaches the auto-published `main`/`latest` image). Per the skill, a review does not pass
with Majors open — apply the fixes (or accept/waive) then approve.
