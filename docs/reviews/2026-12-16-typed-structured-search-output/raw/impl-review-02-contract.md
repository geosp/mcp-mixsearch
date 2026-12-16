## Impl review · phase 02 · contract · round 1

Lens: the contract — does the code keep every promise, everywhere it applies, and reuse what the repo
already has. Scope: `git diff c55d475..4f637d1` only. Phase delivers R1, R2, R3, R4, R5, R8; judged
against those Given/When/Then scenarios, Decisions D1–D6, and the phase's Tasks. Read-only; the full
suite was run (`219 passed, 4 deselected`) but no repository file was modified.

### Verdict

The wire contract is largely met: all three tools advertise an `outputSchema`, return unwrapped
schema-valid `structuredContent` beside byte-for-byte-unchanged Markdown, emit the structured error
envelope on the tool error paths that are wired, and the shipped discovery default flips to dynamic.
`test_tools.py` (unchanged) passes, so R3 holds for all three tools. **No Blocker** — no promise is
broken on the wire today.

Three **Major** findings concern (a) a Decision the code does not actually implement and a
decision-log line that misstates it, (b) R4's engine→wire verbatim path having no enforcing test,
and (c) task 3.1's named risk-mitigation (real-service output validated against the advertised schema
through the kit harness in both modes) not being automated. The rest are Nits (code correct, thin
coverage). No surface outside the plan's triggers (`public-contract`, `migration`, `architecture`) is
touched; see the trigger note at the end.

---

## 1. Every promise: enforcing code + the test that would fail without it

| Promise | Enforcing code | Enforcing test | Status |
| --- | --- | --- | --- |
| R1 advertise a documented `outputSchema` naming every success field | `tool.py:55` (`output_schema=SearchResponse.model_json_schema()`), `tool.py:107` (Summary), `tool.py:148` (PageContent); field sets `schemas.py:18-29,32-36,39-45,48-52,55-59` | `test_structured_output.py:66-67` (full: present + `results` prop); `test_discovery_contract.py:126` (full: schema == eager) | full enforced; **summaries + single-page schema presence untested → N1** |
| R2 success → schema-valid `structuredContent` (empty / non-empty / partial) | `tool.py:99-102,140-143,174-177` (`structured_content=model.model_dump(mode="json")`) | `test_structured_output.py:62-71,74-89,92-95,129-136,150-155,169-176` | non-empty/partial/empty(summaries) enforced; **full-empty not validated → N4**; real-service vs advertised schema via kit harness absent → **M3** |
| R3 human Markdown byte-for-byte, all three tools | `tool.py:82-95` (full), `tool.py:127-134` (summaries), `tool.py:169-170` (single) — builders unchanged | unchanged `test_tools.py:113-162` (full + summaries substring; single-page exact-equality) | **enforced for all three tools** (suite green) |
| R4 missing metadata present as null/empty, never invented; engine value verbatim | `schemas.py:62-64,75,77-81,101` (`_blank_to_none`, `or None`, `engines` default `[]`, `retrieved_at=utc_now_iso()`); engine wiring `engines.py:75,90`; summary forward `service.py:134` | `test_full_search_result_carries_explicit_metadata:74-89`, `test_summaries_schema_published_date_and_defaults:129-136`, `test_real_service_output_validates:209-218` (null case) | null/empty/verbatim-from-fake enforced; **engine→wire verbatim path has no test → M2**; `engines.py` fold not removed → **M1** |
| R5 tool failure on ANY tool → `isError` + `{code,message,details?}`; partial success stays success | `schemas.py:124-133` (`error_envelope`); `tool.py:103-105` (full→search_failed), `tool.py:144-146` (summaries→search_failed), `tool.py:160-162` (single→url_not_allowed), `tool.py:163-165` (single→internal_error) | `test_search_failure_returns_structured_envelope:98-102`, `test_single_page_unsafe_url_code:181-188`, `test_single_page_internal_error_code:191-196`, `test_search_is_not_an_error_when_one_result_failed:92-95` | 4/5 paths enforced; **summaries error path wired but untested → N2** |
| R6 (task 3.1 slice) proxied result unwrapped, equals direct | tool returns `ToolResult` (kit `convert_result` passthrough, `notes.md#d2`) | `test_discovery_contract.py:149-151` (`without_clock(...) == ...`, `"result" not in structured_content`) | enforced for full_web_search success |
| R8 dynamic is default, eager opt-out works | `config.py:53-55` (`if not os.environ.get("MCP_TOOL_DISCOVERY"): tool_discovery="dynamic"`) | `test_default_shipped_discovery_is_dynamic:79-84`, `test_default_shipped_server_uses_dynamic_catalog:87-99`, `test_discovery_env_optout_wins:102-106`, `test_empty_discovery_env_falls_back_to_dynamic:109-112` | dynamic-default enforced; get_instructions not asserted → N5; eager "three tools" only indirect → N6 |
| D1 separate pydantic boundary models; `models.py` stays wire-free | `schemas.py` (new module); `models.py` only gains the internal dataclass field `published_date` (`models.py:26`) | `test_structured_output.py` validates the models; D1 structural | enforced |
| D2 `output_schema=` + `-> ToolResult`, one object two renderings, unwrapped | `tool.py:55,67` + `tool.py:99-102` etc.; annotations `-> ToolResult` (`tool.py:67,117,152`) | unwrapped: `test_proxied_call_equals_direct_call:151`; `model_validate` on each success test | enforced; "both from one model" is by shared source, not rendering text from the model → N7 |
| D3 engines carry engine date in `published_date`, null when absent, **instead of folding into `timestamp`**; `retrieved_at` stamped at build | wiring `engines.py:75,90`, `service.py:134`; build `schemas.py:76,102,120` | null case `test_real_service_output_validates:218`; retrieved_at set in each success test | **fold NOT removed (M1); engine wiring untested (M2)** |
| D4 envelope codes `url_not_allowed`/`search_failed`/`internal_error`(+kit `output_validation_failed`) | `schemas.py:124-133`; call sites `tool.py:105,146,162,165` | three codes asserted (`:101,:188,:196`) | codes exercised (search_failed once, not per search tool → N2); `details` branch never passed → N8 |
| D5 adopt kit's dynamic default | `config.py:53-55` | R8 tests above | enforced |
| D6 pin kit `v0.4.0` | not in this diff (phase 01) | phase 01 | out of scope for this diff |

---

## 2. Universal claims — checked at every site

**"a tool-level failure on ANY tool carries the envelope" (R5/D4).** Sites = 3 tools, and both search
tools have error paths:
- `full_web_search` → `except Exception` → `search_failed` (`tool.py:103-105`). **Tested** (`:98-102`).
- `get_web_search_summaries` → `except Exception` → `search_failed` (`tool.py:144-146`). Code correct,
  **no test** — if this `except` were deleted nothing fails. → **N2** (and see M2 pattern below).
- `get_single_web_page_content` → `UnsafeURLError`→`url_not_allowed` (`tool.py:160-162`, **tested**
  `:181-188`); any other extract failure→`internal_error` (`tool.py:163-165`, **tested** `:191-196`).
- Asymmetry: for the two search tools `build_*` and `model_dump` run *inside* the `try`, so a
  serialization bug is mislabeled `search_failed` (they never emit `internal_error`); for the single-page
  tool the success-path `build_page_content`/`model_dump` run *outside* the `try` (`tool.py:167-177`), so a
  (non-realistic, content is always `str`) serialization raise there would leave FastMCP to emit a
  text-only error **without** the envelope. → **N3**.

**"human text unchanged, byte for byte" (R3) across all three tools.** All three text builders are the
pre-change code, now wrapped as `TextContent(type="text", text=response_text)` (`tool.py:82-95,127-134,
169-176`); clients read `content[0].text`. All three are asserted by the unchanged `test_tools.py`
(`:113-162`), and the suite is green, so the claim holds at every site.

**"every tool advertises a schema listing every success field" (R1).** All three are wired
(`tool.py:55,107,148`) and the field sets match `notes.md#fields` by construction (schema derived from
the model). Only `full_web_search`'s presence is asserted (`test_structured_output.py:66`); the other
two are not, so a dropped `output_schema=` on summaries/single-page escapes every test. → **N1**.

**"every result carries its extraction status/error" (R2 partial).** Enforced via
`test_full_search_result_carries_explicit_metadata:74-89` on a fixture that mirrors the real dict; the
real extraction-failure path is service-level (`service.py:230-233` sets `fetch_status`/`error` per
result without raising), exercised elsewhere and out of this diff's scope.

---

## 3. Observability — can tests observe each promise at its scope?

- **R4 across all field types:** mostly yes — the explicit-null/empty result (`:74-89`) covers
  `engines=[]`, `published_date=None`, `full_content=None`, `error` string, `fetch_status="error"`.
  The **engine→wire verbatim** leg is the blind spot: the only value that reaches the wire verbatim in
  a test comes from a *fake* service dict (`FullService`/`SummaryService`), which bypasses
  `engines.py`; the one real-service test (`test_real_service_output_validates`) uses an engine that
  sets **no** date, asserting only the null case. → **M2**.
- **R2 real service output vs the *advertised* schema, both modes, via the kit harness (task 3.1):**
  not automated. `test_real_service_output_validates` drives the real `WebSearchService` through a bare
  `FastMCP` (`_app`) and `model_validate`s the model's **own** `model_dump(mode="json")` — a circular
  self-consistency check that cannot catch a divergence between the dump and `model_json_schema()`.
  The kit-server harness (`test_discovery_contract.py::_make_app`) does run the server-side validator
  against the advertised schema, but only with `FakeService`. No test drives real service output through
  the kit validator in either mode; the README's live run is a manual check, not a test. → **M3**.
- **R6 no-re-wrap:** now directly observable and asserted (`"result" not in proxied.structured_content`,
  `:151`). Good.
- **R8:** dynamic default and eager config opt-out observable at config level (`:79-84,:102-106`) and at
  the kit app (`:87-99`). `get_instructions` is never asserted (server sets no instructions), and eager
  mode's "advertises the three tools" is only incidental. → N5, N6.

---

## 4. Reuse / placement

- New module `features/web_search/schemas.py` holds all boundary models + `build_*` + `error_envelope`.
  This matches the plan (D1: keep `models.py` wire-free) — `models.py` only gains an internal dataclass
  field. Placement is correct.
- `error_envelope` (`schemas.py:124-133`) is the single shared shape for all three tools — good reuse,
  no parallel mechanism (replaces the old `ToolError` raise).
- `engines_line` (`tool.py:40-43`) stays the single shared text helper used by both search tools — not
  duplicated. The diff did not introduce cross-tool text duplication (each builder was already separate
  and is unchanged).
- `retrieved_at` reuses `models.utc_now_iso()` (`schemas.py:15,76,102,120`) per the plan's Assumption.
- **Duplication nit:** `build_page_content` recomputes `word_count=len(content.split())`
  (`schemas.py:119`) which `tool.py:167` already computes for the Markdown; two sources for the same
  number, currently always equal. → **N9**.
- No equivalent model/helper existed in the repo to reuse (search for `BaseModel`/schema helpers
  returns only the new module and `config.py` settings); the new boundary layer is the first, so no
  reinvention.

---

## Findings

### Major

**M1 — D3 "stop folding the date into `timestamp`" is not implemented, and the new decision-log line
states it was.** Requirement: D3 / R4 / task 1.1. Location: `features/web_search/engines.py:74` (Brave
`timestamp=item.get("age") or utc_now_iso()` **and** `published_date=item.get("age")`),
`engines.py:89` (DDGS news `timestamp=item.get("date") or utc_now_iso()` **and**
`published_date=item.get("date")`); `docs/decision-log.md` (added line: "Engines keep a raw
`published_date` field ... **instead of folding the date into `timestamp`**").
Evidence: the fold is retained (the date is now stored twice), `features/web_search/fusion.py:105`
still consumes `best.timestamp` as the date, and existing tests actively lock the old behavior in —
`test_engines.py:64` (`assert results[1].timestamp == "2 days ago"`) and `test_engines.py:138-139`
(`test_convert_ddgs_news_keeps_date` asserts `.timestamp == "2026-10-01"`). So honoring D3 would have
required removing the fold and updating those tests + fusion; the phase instead kept the fold and
recorded a decision-log entry that says the opposite.
Failure scenario: a maintainer or downstream reading the decision-log trusts that `timestamp` no longer
carries the engine date and either repurposes it as a retrieval stamp or drops fusion's date use,
silently mis-dating fused results; conversely anything reading internal `SearchResult.timestamp` gets a
relative engine string ("2 days ago"), not retrieval time.
Enforcing test: none — no test asserts `published_date` and `timestamp` are distinct, and the tests
that would need to change to honor D3 currently assert the fold.
Fix: either complete the split (engines set `timestamp=utc_now_iso()` / a real retrieval stamp, move
fusion + `test_engines.py:64/:139` onto `published_date`), or correct the decision-log to say the fold
is retained for fusion compatibility.

**M2 — R4 "engine value verbatim" reaches the wire only through a fake service; the engine→wire path
is untested.** Requirement: R4 (second scenario) / D3 / task 1.1 Verify ("a fixture engine result with
`age`/`date` yields `published_date` in both the full and summary projections"). Location:
`engines.py:75,90` wiring; `service.py:113-141`; `schemas.py:75,101`. Evidence: every test that asserts
a verbatim value (`test_full_search_result_carries_explicit_metadata:82`,
`test_summaries_schema_published_date_and_defaults:134`) supplies `published_date` directly in a fake
service dict, bypassing `engines.py`. The only real-service test (`test_real_service_output_validates`)
uses `_OneEngine`, which returns a `SearchResult` with no `published_date`, so it asserts the null case
only. No test in `test_engines.py` (untouched by this diff) asserts that Brave/DDGS set
`published_date` from `age`/`date`.
Failure scenario: `published_date=item.get("age")` is deleted or refactored out of `engines.py`; the
full/summary wire output silently becomes `published_date=null` for dated results, violating R4; no
test fails (`test_engines.py` still passes on `timestamp`; the structured tests use fakes).
Enforcing test: none. Fix: add an engine-level (or real-service-with-dated-engine) assertion that a
Brave `age`/DDGS `date` becomes `published_date` (and a no-date fixture yields null) on both projections.

**M3 — task 3.1's named risk-mitigation (real service output validated against the advertised schema
via the kit-server harness, eager + dynamic) is not automated.** Requirement: R2 / task 3.1; plan Risk
("tests validate real service output (not only fixtures) against the advertised schema"). Location:
`tests/test_structured_output.py:204-219` (bare `FastMCP` + `model_validate` of the model's own
`model_dump(mode="json")`), `tests/test_discovery_contract.py:59-64,131-151` (kit harness, `FakeService`
only). Evidence: the kit's server-side validator (which is what enforces the advertised schema) is only
ever exercised against `FakeService`; real `WebSearchService` output is exercised only against a bare
FastMCP client where the validator does not run, and `model_validate(dump(model))` is a tautology that
cannot detect dump↔`model_json_schema()` drift. No test drives real output through the kit in dynamic
mode. The README (`docs/demos/.../README.md`) ran it live, but that is a manual check.
Failure scenario: the real `search_and_extract` dict produces a value whose JSON dump violates the
advertised `outputSchema` (e.g. a type pydantic coerces on dump that the schema disallows); in
production the kit raises `output_validation_failed`, the whole tool call errors, and the suite is
green. Fix: add a kit-harness test that calls `full_web_search`/summaries/single-page with a real
`WebSearchService` (fake engines, incl. a dated engine) in both modes and asserts the result is not an
`output_validation_failed` error, validating `structuredContent` against `model_json_schema()`.

### Nit

- **N1 — R1 schema presence unenforced for 2 of 3 tools.** `output_schema=SummaryResponse…`/`PageContent…`
  (`tool.py:107,148`) are correct but untested; only `full_web_search`'s `output_schema` presence is
  asserted (`test_structured_output.py:66`). Dropping either escapes every test. Code correct; test
  coverage only.
- **N2 — summaries error envelope wired but never exercised.** `tool.py:144-146` returns
  `search_failed`, but no test drives `get_web_search_summaries` to that path (only `full_web_search`
  failure is tested at `:98-102`). Same `error_envelope` helper, so low risk; add a summary-service
  failure test.
- **N3 — single-page success serialization is outside the try.** `build_page_content`/`model_dump`
  (`tool.py:173-176`) are not under any handler, unlike the search tools where build+dump are inside the
  `try`; a serialization raise there (not realistically reachable since content is always `str`) would
  bypass `error_envelope`. Unobservable today.
- **N4 — full_web_search empty-results path not directly validated.** `test_empty_results_validate_as_empty_list`
  exercises `get_web_search_summaries` only; `EmptyService.search_and_extract` exists but is not called.
  Empty-list validation holds for the summaries leg; add the full leg for symmetry.
- **N5 — R8 `get_instructions` never asserted.** The scenario lists `search_tools`/`call_tool`/
  `get_instructions`, but `test_default_shipped_server_uses_dynamic_catalog:94` checks only the first
  two, and `server.py` sets no server instructions, so `get_instructions` is likely absent (kit-
  conditional, phase-01 territory). Acceptable but unverified.
- **N6 — eager opt-out "advertises the three tools" only indirectly.** After the rename, no test
  initializes an eager kit-server client and asserts the three tools; enforcement is config-level
  (`test_discovery_env_optout_wins`) plus incidental (`test_search_finds_tool…:118` reads
  `eager_tools["full_web_search"]`, which would `KeyError` only for that one tool).
- **N7 — "both renderings come from one boundary model" (R3/D2) is satisfied by a shared source dict,
  not by rendering text from the model.** The Markdown builder is deliberately unchanged (task 2.1), and
  the model is built in parallel from the same dict (`tool.py:82-98`), so they agree where both surface a
  field but could drift in principle. Acceptable because byte-for-byte (R3) forces the legacy builder.
- **N8 — `error_envelope` `details` is never passed and never tested.** `schemas.py:127-128` supports
  `details` but all four call sites use the 2-arg form, so the documented `details?` shape (notes.md#fields,
  D4) is unexercised. Harmless.
- **N9 — `word_count` computed twice.** `tool.py:167` and `schemas.py:119` both do
  `len(content.split())`; equal today but two sources of truth for the single-page word count.
- **N10 — `published_date=result.get("published_date") or None` (`schemas.py:75,101`) turns a
  legitimate but falsy engine string into null.** Only `""` is falsy for a `str`, so real `age`/ISO dates
  are safe; it silently drops an empty-string "verbatim" value. Acceptable.

---

## Triggers / out-of-plan surfaces

The diff touches `config.py` (discovery default — the declared `migration`/`public-contract` trigger),
`tool.py`/`schemas.py` (tool output contract — `public-contract`), `engines.py`/`service.py` (the D3
engine touch — `architecture`). Concurrency (`service.py:_extract_content_concurrent`), persistence
(none), distributed side-effects (none) and security (URL guard is still enforced via
`extract_single_page`→`UnsafeURLError`, message preserved; only the error *shape* changed from
`ToolError` to `error_envelope`) are not changed beyond the plan's declared triggers. **No Major risk
area outside the triggers was introduced.** (M1 is filed as Major on its own merits — a Decision the
code violates and a decision-log line that misstates it — not as an untriggered surface.)
