# Review report — phase 01, plan `2026-12-19-search-engine-recovery`

Reviewed frozen revision `db714eb449661b1a4fb6c00144a7945373b175e5` against base `b9421478e020c186419853ab7bb9a6c2ea08dfb0`. I ran the relevant tests (`uv run pytest -q tests/test_engines.py tests/test_service.py`) and confirmed they pass (108 tests).

## 1. Promise inventory

### R1 — Safe default DDGS backends

| Promise | Enforced by | Test that fails if broken |
| --- | --- | --- |
| Unset `DDGS_BACKEND` → `None` | `config.py:37-43` | `tests/test_service.py:514-516` |
| `None`, `""`, whitespace → web uses `backend="startpage"` | `features/web_search/engines.py:227-235` (`_resolve_backend`) | `tests/test_engines.py:224-239` |
| `None`, `""`, whitespace → news/images/videos use `backend="auto"` | `features/web_search/engines.py:231` | `tests/test_engines.py:224-239` |
| Explicit nonblank value passes through for all four sources | `features/web_search/engines.py:227-230`; wiring `features/web_search/service.py:231` | `tests/test_engines.py:242-252`; service wiring `tests/test_service.py:485-501` |
| Blank/whitespace accepted from environment and treated as unset | `config.py:37-43` + `features/web_search/engines.py:228` | `tests/test_engines.py:224-239` covers engine; no end-to-end env test (see Nit 2) |
| D1 rule: web default `startpage`, other sources `auto`, overrides verbatim | Same as above | Same as above; whitespace-padded explicit values are trimmed (Nit 1) |

### R2 — Protocol-relative DDGS URLs normalized

| Promise | Enforced by | Test that fails if broken |
| --- | --- | --- |
| Leading `//` → `https:` for text `href`, news `url`, images `url`, videos `content` | `features/web_search/engines.py:354-358` (`_preserve_ddg_redirect`), called at `:185`, `:193`, `:198`, `:204` | `tests/test_engines.py:149-172` |
| Other URLs stay unchanged | Same helper returns `href` unchanged when not prefixed `//` | `tests/test_engines.py:124-146` (direct URLs across all methods) |
| D2: reuse `_preserve_ddg_redirect` so DDG HTML and DDGS share one rule | `features/web_search/engines.py:185,193,198,204`; existing `parse_ddg_html` call at `:378` | `tests/test_engines.py:149-172`; existing `tests/test_search_reliability.py:762-776` |
| Normalized `https://duckduckgo.com/l/?uddg=...` resolves via existing guarded `uddg` unwrapping | `features/web_search/url_safety.py:245-285` | Existing `tests/test_search_reliability.py:388-399` and `:762-785` |

### R3 — Documentation and decision log match behavior

| Promise | Enforced by | Test / verification |
| --- | --- | --- |
| README states optional override, defaults, pass-through, limits | `README.md:45-46, 103` | No automated test; diff inspection only (Finding F5) |
| `.env.example` is not pinned to `DDGS_BACKEND=auto` | `.env.example:12-14` | No automated test; inspection only (Finding F5) |
| `config.py` help states optional/default/pass-through | `config.py:37-43` | Help omits explicit pass-through (Finding F3); no test |
| CHANGELOG Unreleased entry documents change and limits | `CHANGELOG.md:12-16` | No automated test; omits sustained DuckDuckGo HTTP 202 (Finding F1) |
| Decision-log row documents change and limits | `docs/decision-log.md:7` | No automated test; omits sustained DuckDuckGo HTTP 202 and "(not retried)" (Finding F1); row 8 is corrupted (Finding F2) |
| D3: `RETRY_MAX_ATTEMPTS` stays 2 | `features/web_search/service.py:61,192` unchanged | Existing `tests/test_search_reliability.py:590-608` asserts two calls |
| D3: document sustained DuckDuckGo 202 upstream and DDGS throttling as `empty` | Partial: DDGS empty documented at `README.md:103`, `CHANGELOG.md:15-16`, `docs/decision-log.md:7`; sustained 202 upstream not documented | Finding F1; no test |
| Task 1.4: live HTTP MCP check after building branch image, six fields + PR link | `docs/demos/2026-12-19-search-engine-recovery/README.md:5-81` | Six fields present; branch image and PR link not evidenced (Finding F6) |

### Universal / exhaustive claims

- **R1 "every source"**: checked all DDGS entry points. `DdgsEngine.search` is the only DDGS invocation (`features/web_search/engines.py:233-262`), and it resolves the backend for every call at `:235`; `_build_engines` constructs the engine only at `features/web_search/service.py:231`. No missed source path.
- **R1 "explicit values pass through verbatim"**: all four branches receive `_resolve_backend(filters.source)`, but `:228` applies `.strip()` to explicit values too (Nit 1).
- **R2 "every result method"**: all four method branches in `convert_ddgs_result` call `_preserve_ddg_redirect`; the only other DDGS conversion entry point is `DdgsEngine.search` → `convert_ddgs_result` at `:262`. No missed conversion path. Existing `parse_ddg_html` also calls the same helper at `:378`.
- **D3 "two attempts across retryable failures"**: no retry logic changed in the diff; `service.py:61` and `:192` retain 2, and existing shared-path test `tests/test_search_reliability.py:590-608` pins it.
- **Docs "across" every listed file**: checked README, `.env.example`, `config.py`, CHANGELOG, decision-log; two content gaps found (Findings F1, F3) and a corrupted row (F2).
- **Plan triggers**: `plan.md:7` has `triggers: []`. The diff touches no architecture, security, public wire contract, migration, persistence, concurrency, or distributed side effect. URL normalization only changes scheme before the existing guarded resolver; config default behavior is explicitly in scope. No unlisted-trigger Major.

### Observability

- R1/R2 behavior is observable with the fake DDGS fixture and resolver tests; the backend string and URLs are asserted directly.
- R3 documentation is **not observable by any test**: no test reads `README.md`, `.env.example`, `CHANGELOG.md`, `docs/decision-log.md`, or the `config.py` field description. The missing sustained-202 sentence and the decision-log corruption passed CI, confirming this gap (Finding F5).
- The manual check record is the only live evidence; it was run against the checked-out source via `uv run` rather than a built branch image (Finding F6).

## 2. Findings

### F1 — Minor: R3 documentation omits sustained DuckDuckGo HTTP 202 as upstream behavior; decision log also omits "(not retried)"

- **Location:** `CHANGELOG.md:12-16`, `docs/decision-log.md:7`, `README.md:103`.
- **Requirement / Decision:** R3 third Given/Then (`plan.md:110`), Task 1.3 (`phases/01-safe-ddgs-defaults.md:33-37`), D3 (`plan.md:128-134`).
- **Evidence:** R3 requires the changelog and decision log to note "Brave `/go/v1/` wrappers cannot be resolved over HTTP and DDGS backend throttling appears as `empty` (not retried), while sustained DuckDuckGo HTTP 202 is upstream with the two-attempt retry unchanged." The changelog says only "the two-attempt retry policy is unchanged" without mentioning DuckDuckGo HTTP 202 or that sustained 202 is upstream throttling; the decision-log row says "ADR-0005's two-attempt retry policy stays unchanged" and "DDGS internal throttling appears as `empty`" without "not retried" or the sustained-202 statement. `README.md:103` documents DDGS throttling but also never mentions sustained DuckDuckGo HTTP 202.
- **Failure scenario:** An operator sees repeated DuckDuckGo `rate_limited`/HTTP 202 outcomes and cannot determine from the changed docs whether this is an expected upstream throttling limit with a fixed two-attempt policy or a regression requiring a retry increase; the decision-log record also implies DDGS throttling is merely `empty` without recording that it is deliberately not retried.
- **How to expose / fix:** Add an explicit sentence about sustained DuckDuckGo HTTP 202 being upstream throttling, its two-attempt retry being unchanged, and DDGS throttling being `empty`/not retried in `CHANGELOG.md`, `docs/decision-log.md`, and if desired `README.md`; add a documentation assertion test as suggested in F5.

### F2 — Minor: `docs/decision-log.md` row 8 is corrupted with duplicated content

- **Location:** `docs/decision-log.md:8` (base row at `b942147:7`).
- **Requirement / Decision:** R3 / Task 1.3 decision-log update; documentation integrity.
- **Evidence:** The frozen row 8 is a 5-column Markdown row: `| 2026-12-18 | Release 4.0.0 … | Issue #30 … | engine outcomes add … | Issue #30 … |`; the base row ended at `… timing evidence. |`. The diff shows the 2026-12-18 row being replaced with a line that appends a duplicated copy of its decision/reason text. The file table header has only 3 columns (`Date | Decision | Reason`).
- **Failure scenario:** A reader or Markdown renderer sees a malformed row with extra columns and duplicated stale history, corrupting the project-wide decision log. The new 2026-12-19 decision is adjacent to a visibly broken record, reducing trust in the log and potentially breaking any parser expecting three columns.
- **How to expose / fix:** Restore the 2026-12-18 row to end at `… timing evidence. |`, add a check that each table data row has exactly three cells, or compare the row against `b942147:docs/decision-log.md:7`.

### F3 — Minor: `config.py` help omits the explicit pass-through behavior required by R3

- **Location:** `config.py:37-43`.
- **Requirement / Decision:** R3 first Given (`plan.md:108`), Task 1.3.
- **Evidence:** The field description is `"ddgs backend override; unset or blank uses startpage for web and auto for news/images/videos"`. It states the override/defaults but does not state that explicit nonblank values pass through verbatim for all sources. R3 requires the reader of the docs and config help to see optionality, defaults, and explicit pass-through. `README.md:103` and `.env.example:13` state pass-through, but `config.py` help does not.
- **Failure scenario:** An operator reading only the generated config field help (`config.py` description / schema) cannot tell whether an explicit value such as `startpage,yahoo` is validated, ignored, or passed through for every source; the phases file's own checklist calls for documenting optional/default/pass-through behavior in `config.py` help.
- **How to expose / fix:** Extend the description to say explicit nonblank values pass through for all sources; assert the phrase in the docs test suggested in F5.

### F4 — Minor: R2 conversion test is narrower than the universal promise

- **Location:** `tests/test_engines.py:149-172` (new test), existing `tests/test_engines.py:124-146`.
- **Requirement / Decision:** R2 (`plan.md:95-101`), D2, Task 1.2.
- **Evidence:** The new parametrized test uses only `//duckduckgo.com/l/?uddg=...` inputs and asserts only `result.url.startswith("https://duckduckgo.com/l/?uddg=")`. It does not assert exact output preservation (e.g. encoded target, additional query parameters such as `&rut=`), and it does not exercise a non-DDG protocol-relative URL such as `//example.com/x`. A regression that special-cased the DuckDuckGo host or stripped extra query parameters while keeping the prefix would pass this test and the existing direct-URL test.
- **Failure scenario:** A future refactor of `_preserve_ddg_redirect` or `convert_ddgs_result` drops query parameters or only handles `duckduckgo.com`; all current tests pass, but DDGS rows with other provider-relative URLs or wrapper parameters are normalized incorrectly. The resolver tests use literal pre-normalized URLs, so they do not catch a conversion regression.
- **How to expose / fix:** Assert exact equality for the normalized wrapper (including the encoded `uddg` target and any extra params) and add a non-DDG protocol-relative case across at least one method; no duplicate resolver test is needed per D2.

### F5 — Minor: R3 documentation promises have no automated observer

- **Location:** no docs tests (repository-wide search); affected files `README.md:45-46,103`, `.env.example:12-14`, `config.py:37-43`, `CHANGELOG.md:12-16`, `docs/decision-log.md:7`.
- **Requirement / Decision:** R3, Task 1.3 ("Verify: inspect the diff against the content checklist in R3").
- **Evidence:** Existing tests exercise `WebSearchConfig` but never read the docs; no test asserts `.env.example` is not pinned to `DDGS_BACKEND=auto` or that the required limitation phrases are present. The missing sustained-202 sentence (F1) and corrupted decision-log row (F2) both survived `pytest`, lint, and `mypy`.
- **Failure scenario:** A future PR reverts `.env.example` to `DDGS_BACKEND=auto` or deletes the `/go/v1/` URL-cloak limitation from `README.md`/`CHANGELOG.md`/`decision-log.md`; the full check suite stays green. An operator copying `.env.example` then silently loses the safe default.
- **How to expose / fix:** Add a small documentation test that reads `.env.example`, `README.md`, `CHANGELOG.md`, `docs/decision-log.md`, and the `WebSearchConfig` field description, asserting that `.env.example` has no active `DDGS_BACKEND=auto` and that the required phrases/defaults are present.

### F6 — Minor: Task 1.4 demo record does not evidence a branch-image live check and defers the required PR link

- **Location:** `docs/demos/2026-12-19-search-engine-recovery/README.md:5-6,18-24,42-49`; Task 1.4 at `docs/plans/2026-12-19-search-engine-recovery/phases/01-safe-ddgs-defaults.md:41-45`.
- **Requirement / Decision:** Task 1.4: "Run the project checks and a live HTTP MCP check after building the branch image; record … with all six fields … and the PR link."
- **Evidence:** The Result says "live HTTP MCP repeat on the branch build," but Versions reports "Verified source tree … at commit `1ed46d0f…`" and "Container context: the local stack was running `ghcr.io/geosp/mcp-mixsearch:local-4.0.0` from main before this branch check"; Commands run `uv run mcp-mixsearch --mode http …` from the checkout, not from a built branch image. There is no branch-image tag/digest or PR link; line 19-20 says the PR link is added by the closing PR even though Task 1.4 requires it and the task is ticked `[x]`.
- **Failure scenario:** A Dockerfile or image-build regression (for example, missing a dependency such as `ddgs` in the image, or stale code baked into the image) is not covered by the recorded check, because only the source-tree server was run. The phase is marked complete while a PR link required by the task is absent.
- **How to expose / fix:** Build the branch image, run the HTTP MCP repeat against it, record the image tag/digest and command, and add the PR link (or explicitly mark the image check deferred in the record rather than saying it was performed).

### Nits

- **Nit — `features/web_search/engines.py:228-230`:** `_resolve_backend` applies `.strip()` before returning explicit values, so `DDGS_BACKEND=" auto "` reaches `ddgs` as `"auto"` rather than verbatim; blank/whitespace handling is correct, and trimming padded explicit values is likely harmless, but the R1 wording says verbatim.
- **Nit — `config.py:37-43` / `tests/test_service.py:514-516`:** the config test proves only the unset default (`WebSearchConfig().ddgs_backend is None`); `DDGS_BACKEND=""` and whitespace are covered only at the `DdgsEngine` unit layer, not through `WebSearchConfig` → `WebSearchService` → `DdgsEngine`, though the wiring is a direct pass-through.
- **Nit — `features/web_search/engines.py:354-358`:** the new `isinstance(href, str)` guard is redundant for current callers (`convert_ddgs_result` validates recognized string fields and `parse_ddg_html` coerces to `str`); it is harmless and does not violate R2.
- **Nit — `.env.example:14` / `README.md:46`:** the example values `DDGS_BACKEND=startpage` and `DDGS_BACKEND=startpage,yahoo` pass through to all four sources, while `startpage`/`yahoo` are text/news-oriented backend keys per `notes.md:26-30`; uncommenting the example can change non-web backend selection unexpectedly, though the surrounding comments state explicit pass-through.
- **Nit — `docs/plans/2026-12-19-search-engine-recovery/plan.md:190`:** the phase overview table still says `draft | 0/4` while `phases/01-safe-ddgs-defaults.md` is `status: in-progress` with all four tasks checked; tracking drift only.

## 3. Reuse and placement

| Added/changed item | Location | Reuse / placement check |
| --- | --- | --- |
| `DDGS_DEFAULT_WEB_BACKEND = "startpage"` | `features/web_search/engines.py:209` | No equivalent constant exists in the repo; placed beside `DdgsEngine`. It has one caller but is a named policy constant, not a redundant abstraction. |
| `DdgsEngine._resolve_backend` | `features/web_search/engines.py:227-231` | No existing backend-resolution helper found. Placement in `DdgsEngine` matches D1; config remains a plain optional value. No duplicate logic elsewhere. |
| `convert_ddgs_result` calls to `_preserve_ddg_redirect` | `features/web_search/engines.py:185,193,198,204` | Reuses the existing helper at `:354-358` exactly as D2 requires; no second `//` normalization rule was added. |
| `FakeDDGS.images` / `FakeDDGS.videos` | `tests/test_engines.py:197-203` | Extends the existing shared fake in the same file; no duplicate `FakeDDGS` or equivalent test fixture found elsewhere. |
| `test_convert_ddgs_result_normalizes_protocol_relative_urls` | `tests/test_engines.py:149-172` | New coverage; existing `test_convert_ddgs_result` covers direct URLs, so this is not a duplicate. |
| `test_ddgs_engine_unset_or_blank_backend_uses_safe_defaults` | `tests/test_engines.py:224-239` | New; covers all three blank forms and all four sources. No equivalent existing test. |
| `test_ddgs_engine_explicit_backend_passes_through_verbatim` | `tests/test_engines.py:242-252` | Slight overlap with `test_ddgs_engine_passes_real_ddgs_parameters` for web/news explicit `"auto"`, but adds images/videos and the custom `"startpage,yahoo"` value; not excess. |
| `test_ddgs_backend_defaults_to_unset` | `tests/test_service.py:514-516` | Overlaps `test_engine_order_depends_on_brave_api_key`'s `_backend is None` assertion at a different layer (config vs service wiring); acceptable. |
| Demo record module | `docs/demos/2026-12-19-search-engine-recovery/README.md` | Required by Task 1.4; no duplicate demo module for this issue. |

No reuse or placement defects found beyond the notes above.

## 4. Excess

- `docs/decision-log.md:8` duplicated old decision text is excess and corrupted content (Finding F2).
- The `isinstance(href, str)` guard at `features/web_search/engines.py:356` is redundant for current validated callers (Nit above); it hides nothing and can stay or be dropped.
- The demo record's direct `ddgs` probe observations (`docs/demos/2026-12-19-search-engine-recovery/README.md:72-78`) exceed the six required fields but support the R1/R2 evidence and are reasonable, not excess.
- No repeated tests, mocked behavior that hides the contract, log-text assertions, or unrequested abstractions were added. Tests pass; no excess requiring removal beyond F2.