## Impl review · phase 02 · round 2 · confirmation

Lens: confirmation re-review of the round-1 fixes. Diff: `git diff c55d475..3203f52`
(the fix commit is `3203f52`). Phase delivers R1–R5, R8 against plan.md, phases/02-typed-output.md,
notes.md. Read-only: no repository file modified except this report. `uv run pytest -q` →
**228 passed, 4 deselected**; `uv run mypy` → **no issues in 14 source files**; `uv run ruff check .` →
**all checks passed**. Each round-1 Blocker/Major was re-verified against the code and its exposing test;
the fix diff was re-swept for regressions.

### Verdict

All six round-1 findings (B1, M1–M5) are **RESOLVED**, each backed by an exposing test that fails without
the fix. No regression to R3 byte-for-byte Markdown, fusion ranking, or any wire field was found. **No new
Blocker or Major** in the fixed diff; only the accepted round-1 Nits and one new low-severity Nit (see the
end). Recommend phase 02 proceed to `impl-reviewed`.

---

## Per-finding confirmation

### B1 (Blocker) — `_merge` silently dropped `published_date` — RESOLVED

`features/web_search/fusion.py:106` now carries `published_date=best.published_date` into the rebuilt
`SearchResult` inside `_merge` (`fusion.py:95-108`). Both projections route through fusion: `search_and_extract`
(`service.py:108`) and `search_summaries` (`service.py:124`) both call `_multi_engine_search`, which always
returns `[_merge(...) for ...]` (`fusion.py:146`), so the engine date set by the engines survives fusion to
`to_dict()`/the summary projection (`service.py:115`, `service.py:134`) and into the boundary model
(`schemas.py:75`, `schemas.py:101`).

Exposing test: `tests/test_structured_output.py:268
test_real_engine_date_survives_full_and_summary_projections`. It drives a real `WebSearchService` built from
`_DatedEngine` (a `SearchResult` with `published_date="5 days ago"`, `test_structured_output.py:239-251`)
through the real tool, then asserts **both** `full_web_search` and `get_web_search_summaries` return
`published_date == "5 days ago"` (`:277-278`). If the `published_date=best.published_date` line were
removed, `_merge` would rebuild with the dataclass default `None` (`models.py:26`), so the fused result's
`published_date` is null, the boundary builder maps it to null, and **both** assertions fail. Two further
tests would also fail on that removal — `test_real_service_output_passes_kit_validator_eager` and
`_dynamic` (`test_discovery_contract.py:95`, `:107`), which assert `published_date == "3 days ago"` from a
real fused service. Confirmed by reading the tests (no mutation performed). The date now reaches
`structuredContent` on both tools through the real service.

### M1 (Major) — D3 fold into `timestamp` retained + decision-log misstated — RESOLVED

The fold is gone. Brave now sets `timestamp=utc_now_iso()` and `published_date=item.get("age") or None`
(`features/web_search/engines.py:74-75`); DDGS news sets `timestamp=utc_now_iso()` and
`published_date=item.get("date") or None` (`engines.py:89-90`). `timestamp` is a pure retrieval stamp and the
engine date lives only in `published_date`. `docs/decision-log.md:7` states exactly this ("Engines keep a
raw `published_date` field (null when the engine gave none) instead of folding the date into `timestamp`;
`retrieved_at` is stamped at response build") and now matches the shipped code. The round-1 lock-in tests
were moved onto the new field: `test_engines.py:66` asserts the Brave engine date via `published_date`, and
`test_convert_ddgs_news_keeps_date` (`test_engines.py:141-144`) asserts `published_date == "2026-10-01"`
**and** `timestamp != "2026-10-01"`, so the split itself is enforced.

R3 (byte-for-byte Markdown) still holds: the boundary builders never read `timestamp` — the full/summary
Markdown loops read only `title`/`url`/`description`/`full_content`/`fetch_status`/`error` plus
`engines_line` (`tool.py`, unchanged text in the diff), and the single-page text is unchanged. The unchanged
`tests/test_tools.py` assertions (`test_full_web_search_formats_results_and_errors:113`,
`test_single_page_content:157` exact-equality) pass in the suite, confirming R3 for all three tools. Fusion
ranking is unaffected: `fuse_results` orders by RRF score/rank/engine_index (`fusion.py:142-146`), never by
`timestamp`, so changing `timestamp` to a constant stamp does not perturb order.

### M2 (Major) — engine→wire verbatim path untested — RESOLVED

Engine-level assertions now exist for both engines and the null case:
- Brave: `test_engines.py:64` `results[0].published_date is None` (raw item has no `age` → null, not
  invented) and `:66` `results[1].published_date == "2 days ago"` (the raw `age` verbatim).
- DDGS: `test_convert_ddgs_news_keeps_date` `test_engines.py:141-144` asserts `published_date ==
  "2026-10-01"` verbatim from `convert_ddgs_result(..., "news")`, plus the non-fold guard on `timestamp`.

Deleting the engine wiring (`published_date=item.get("age")`/`item.get("date")`) now fails `test_engines.py:66`
and `:143`, which previously asserted only `timestamp`. The DDGS no-date→null leg is not asserted at the
convert level in isolation, but the Brave no-age→null leg (`:64`) covers the same `or None` behavior in the
shared wiring, so M2's "verbatim AND the null case" requirement is met.

### M3 (Major) — real service output never validated against the advertised schema on the real kit server — RESOLVED

Two tests drive a **real** `WebSearchService` (not fixtures) through the kit server `create_mcp_app()` via
`_make_app_real` (`test_discovery_contract.py:87-92`) in both modes:
- `test_real_service_output_passes_kit_validator_eager` (`test_discovery_contract.py:95`): eager direct call;
  asserts `not result.is_error` (an `output_validation_failed` would set `is_error`) and
  `SearchResponse.model_validate(result.structured_content)`. This runs the kit's `OutputValidationMiddleware`
  against the advertised schema on real fused output.
- `test_real_service_output_passes_kit_validator_dynamic` (`test_discovery_contract.py:107`): dynamic proxied
  `call_tool`; asserts `not is_error`, the date survives (`published_date == "3 days ago"`) and
  `"result" not in structured_content` (no re-wrap).

Both use a dated engine, so the path also re-proves B1 end-to-end through the kit. Note (acceptable, not a
finding): per notes.md `CONTRACT` reference the kit does not run the validator on the reserved `call_tool`
dispatch in dynamic mode, so the dynamic test confirms accepted/unwrapped real output while the **eager** test
is the one that actively exercises the validator; together they satisfy the round-1 ask (real service output,
both modes, kit server).

### M4 (Major) — one null-metadata row flipped the whole call to `isError` — RESOLVED

`build_search_response`/`build_summary_response` now coerce missing/None required metadata to empty strings:
`title=result.get("title") or ""`, `url=... or ""`, `description=... or ""`
(`features/web_search/schemas.py:68-70`, `:96-98`), and `engines=... or []`. A single row with
`title/url/description = None` therefore builds a valid item instead of raising (KeyError / pydantic
"Input should be a valid string"), so it no longer trips the `except Exception → error_envelope("search_failed")`
around the whole tool body (`tool.py`).

Exposing test: `tests/test_structured_output.py:296 test_null_metadata_row_stays_a_success` — a service
returns `{"title": None, "url": None, "description": None}` and the test asserts `not result.is_error` plus
the row's fields are `""` and `published_date is None`. If the `or ""` coercion were removed, the builder
would raise and the tool would return `is_error`, failing the assertion. Partial success is preserved.

### M5 (Major) — direct-by-name call in dynamic mode untested — RESOLVED

`tests/test_discovery_contract.py:208 test_direct_call_by_name_in_dynamic_matches_proxied` opens a dynamic
kit app and calls `full_web_search` **by its own name** directly (not via `call_tool`), then asserts it is not
an error, its text matches the proxied call, `"result" not in direct.structured_content` (unwrapped), and
`SearchResponse.model_validate(direct.structured_content)`. This is the previously-missing direct-in-dynamic
leg of R6; it now confirms a hidden-but-registered service tool is directly callable and unwrapped in dynamic
mode.

---

## Regressions

No prior promise regressed:
- **R3 text**: unchanged `tests/test_tools.py` (full, summaries, single-page exact) all pass; builders do not
  read `timestamp` or `retrieved_at`.
- **Fusion ranking**: ordering still RRF score → best rank → engine order (`fusion.py:142-146`); the
  `published_date` addition and the `timestamp` change are inert to it. `test_engines.py`/fusion tests green.
- **Wire fields**: `SearchResponse`/`SearchResultItem`/`SummaryResponse`/`SummaryItem`/`PageContent`
  (`schemas.py:16-60`) still match `notes.md#fields`; no field renamed, dropped or re-typed. `total_results`,
  `status`, `query`, `engines`, `retrieved_at` all preserved. Discovery-default flip (`config.py`) and the
  single-page build-inside-try/`model.word_count` single-source (round-1 N3) carry no behavior change to text.

Suite pass count: **228 passed, 4 deselected**; mypy and ruff clean.

---

## New findings in the fixed diff

**No new Blocker or Major.**

Nit (new, low, acceptable): `_merge` sources `published_date` from `best.published_date` — the single
top-ranked occurrence (`fusion.py:97,106`). If the best-ranked duplicate carries no date but a lower-ranked
duplicate of the same URL does, the merged `published_date` is null even though a date existed in the group.
This mirrors the pre-existing convention for the other `best`-sourced fields (`url`/`timestamp` already came
from `best`), and `title` deliberately uses "first non-blank" instead; it is not a regression and matches the
plan's minimal engine/fusion touch. Exposing test: none — the dated tests use a single engine, so the
cross-engine date-merge priority is unverifiable today. Mark acceptable/unverifiable as Nit.

Carried-over Nits still open and acceptable (no change): N6 `get_instructions` not advertised (no server
instructions; phase 03 must not assert it); N7 text+structured share a source dict rather than text-from-model
(byte-for-byte forces the legacy builder); N8 `error_envelope` `details` never populated (optional per D4);
N9 invalid non-empty `MCP_TOOL_DISCOVERY` crashes at load (fails loudly, plan promised only empty); N10
empty-string engine value collapses to null via `or None` (empty-as-absent is R4-consistent); the still-forwarded
`"timestamp"` key in the summary projection (`service.py:133`) is now a harmless retrieval-stamp leftover
(round-1 failure NIT-6). None of these block approval.
