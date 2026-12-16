# Independent review: PR #27 (issue #26, typed structured search output)

- **Reviewer:** fresh-context independent reviewer; no prior review reports were read.
- **Lens:** holistic. Covers all five goals in the brief: wire contract, regressions, test quality,
  security/deps/release, and project rules.
- **Reviewed:** `git diff origin/main...HEAD` (merge-base `685415e`), head `44d5e86`, which is also the PR
  head. Full files were read for every changed source file and for the installed kit v0.4.0
  (`discovery.py`, `validation.py`, `server.py`, `config.py`), plus the MCP SDK client
  (`validate_tool_result`) and the FastMCP error-masking defaults.
- **Date:** 2026-12-16

**Verdict:** no blocker. There are two Major findings: errors raised by the framework carry no structured
error code, and fusion drops an available `published_date`. Both should be fixed or explicitly documented
before the 2.0.0 tag, because the advertised schema and the docs become the downstream pin target.

## Checks run (exact commands and results)

| Command | Result |
| --- | --- |
| `uv sync --locked` | rc=0 ("Resolved 103 packages", "Audited 100 packages") |
| `uv run ruff check . && uv run ruff format --check .` | rc=0 ("All checks passed!", "106 files already formatted") |
| `uv run mypy` | rc=0 ("Success: no issues found in 14 source files") |
| `uv run pytest` | rc=0 ("240 passed, 4 deselected in 8.67s"; the deselected tests are `-m live`) |
| `uv run .agents/sync_agents.py --check` | rc=0 ("ok: 0 generated agent file(s) up to date") |
| `gh pr checks 27` | all green (ci-ok, tests, types, lint, licenses, links, secrets, workflows, agents-sync, build-and-push, test) |

Local uv is 0.9.4. CI and the Dockerfile pin uv 0.13.5 (`UV_VERSION` in `ci-gate.yml`); see N1.

## Independent evidence (probes I wrote and ran myself, outside the repo)

1. **Markdown is byte-for-byte unchanged.** I loaded `origin/main:features/web_search/tool.py` next to the
   new `tool.py` and called both through FastMCP with the same fake service. The `content` text was
   identical in all four cases: full search with a success row, an empty-`full_content` error row and an
   error row with text; full search with an empty query and `include_content=False`; summaries; and a
   single page with irregular whitespace. Separately, a mutation of the `Description:` label is caught by
   the unchanged `tests/test_tools.py` (R3 holds).
2. **The advertised schema matches the output.** Every success payload validates with `jsonschema` against
   the advertised `outputSchema`, in eager and dynamic modes, over stdio and HTTP
   (`test_protocol_compliance.py`). I also confirmed that kit v0.4.0's `OutputValidationMiddleware` turns a
   malformed result into `output_validation_failed` in **both** modes. The proof is mutation M6 below: the
   dynamic-mode tests fail when the output breaks the schema.
3. **Error results and client validation.** The MCP SDK client (`mcp/client/session.py:1101`) skips
   `validate_tool_result` when `is_error` is set, and the kit middleware skips error results too. So the
   `{"error": …}` envelope is never checked against the success schema. That is correct.
4. **The URL guard is still enforced on the real path.** Through the real `WebSearchService` (no network),
   `file:///etc/passwd`, `http://127.0.0.1:1/`, `http://169.254.169.254/…` and `gopher://x` each return
   `isError` with `url_not_allowed`.
5. **The discovery default and eager opt-out work end to end.** The kit's `create_main_with_modes` runs
   `load_dotenv()` before `config_factory()`, so `MCP_TOOL_DISCOVERY=eager` in a `.env` file reaches
   `os.environ` before `_default_server_config` reads it. The eager opt-out works from the CLI, the
   environment and `.env`.
6. **Dependencies.** `jsonschema` is a dev-group dependency of this project. Note that kit v0.4.0 already
   pulls in `jsonschema>=4.20` at runtime (kit METADATA), so the runtime closure does not change. The
   FastMCP range `>=4.1.3,<4.3` in `docs/compatibility.md` is enforced by the kit's `Requires-Dist`.
7. **Project rules.** No `Co-Authored-By`, "Generated with" or tool attribution in the 15 commit messages or
   the PR body (the only grep hit is the checklist line "Generated agent files in sync"). Authors are the
   owner. No secrets in the diff, and the `*.log` files in the root are git-ignored. The decision log has
   three new entries that match the constraint changes.

### Mutation checks (run in a `git archive` copy; the repo was not touched)

| # | Mutation | Killed? | Tests that failed |
| --- | --- | --- | --- |
| M1 | `fusion._merge` drops the `published_date` carry | yes | `test_real_engine_date_survives_*`, `test_real_service_output_passes_kit_validator_{eager,dynamic}` |
| M2 | DDGS news: `published_date=item.get("date") or utc_now_iso()` (fabricates a date) | **no** | none (240 passed) |
| M3 | Brave: `published_date=item.get("age") or utc_now_iso()` | yes | `test_engines.py::test_brave_api_web_search` |
| M4 | `url_not_allowed` → `internal_error` | yes | protocol stdio/http, `test_single_page_unsafe_url_code` |
| M5 | Markdown `Description:` → `Desc:` | yes | `test_tools.py::test_full_web_search_formats_results_and_errors` |
| M6 | structured `total_results` emitted as the string `"1"` | yes | kit-validator eager **and dynamic**, proxied/direct parity, protocol stdio/http |
| M7 | the unset default becomes eager | yes | three discovery-default tests |
| M8 | summaries `search_failed` → `internal_error` | yes | `test_summaries_failure_returns_structured_envelope` |
| M9 | `retrieved_at` filled from `published_date` | yes | `test_real_service_output_validates` |
| M10 | `search_summaries` drops `published_date` | yes | `test_real_engine_date_survives_full_and_summary_projections` |

The tests are deterministic and need no network: the HTTP protocol tests bind uvicorn to `127.0.0.1`, and
the stdio tests spawn local scripts that use a fake service.

## Findings (highest severity first)

### Major 1: errors raised by FastMCP itself return `isError` with no `structuredContent.error`, which contradicts R5 and the contract doc

- **Where:** `docs/tool-contract.md:111-124` ("A tool-level failure sets `isError` … and returns
  `structuredContent.error`"); plan R5 ("A tool-level failure on **any** tool is an error result with a
  structured error envelope"); `features/web_search/tool.py` covers only failures raised inside the
  function bodies.
- **Failure scenario (reproduced in both modes):**
  - Missing `query` (`full_web_search` with `{}`) returns `isError=true`, `structuredContent=null`, text
    "1 validation error for call[full_web_search] … Missing required argument".
  - A wrong-typed argument (`get_single_web_page_content` with `max_content_length:"big"`) returns
    `isError=true`, `structuredContent=null`.
  - In dynamic mode, `call_tool` with `name:"no_such_tool"` returns `isError=true`,
    `structuredContent=null`, text "Error calling tool 'call_tool': Unknown tool: …".

  A client that follows the documented recipe ("branch on `isError`, then read `error.code` — never the
  text"), such as the reference pattern in `tests/test_protocol_compliance.py`
  (`result.structured_content["error"]["code"]`), raises `TypeError: 'NoneType' object is not
  subscriptable`. A deterministic consumer such as mx-knowledge#9 crashes instead of branching.
- **Suggested fix:**
  - At minimum, state in `tool-contract.md` and `compatibility.md` that argument-validation and unknown-tool
    failures come from the framework with `isError` and **no** structured envelope. Clients must treat
    `structuredContent` being absent or lacking `error` as a generic failure. Add a test that pins this
    behavior.
  - Better: map them to a documented code such as `invalid_arguments` / `unknown_tool`. Issue #26 says to
    report shared framework gaps upstream rather than patch locally, so this belongs in a kit middleware;
    open a kit issue for it.

### Major 2: fusion discards an available `published_date` when the top-ranked duplicate has none

- **Where:** `features/web_search/fusion.py:106` (`published_date=best.published_date`).
- **Failure scenario (reproduced):** Brave returns `https://x.example/a` at rank 2 with `age="2 days ago"`.
  DDGS returns the same URL at rank 1 with no date (DDGS `text`/web results never carry one, and nor does
  DuckDuckGo HTML). The fused result is `engines=['BraveAPI','DDGS']`, `published_date=None`. On web
  search, Brave is the only dated engine, so the date is lost whenever another engine ranks the URL above
  Brave, which is the ordinary multi-engine case.
  - The issue asks to include the publication date "where applicable and available" and to preserve
    "available source provenance".
  - The decision-log rationale ("without the carry published_date was always null on the real path") is
    only partly met.
  - `_merge` already takes the first non-empty `title` across occurrences, so dates are handled
    inconsistently with titles.
  - This is not a regression against `main`, which folded the date into `timestamp` and lost it the same
    way, but it undercuts the headline field.
- **Suggested fix:** `published_date=next((o.result.published_date for o in ordered if
  o.result.published_date), None)`. This takes the date of the best-ranked occurrence that has one, so it
  is still verbatim and never fabricated. Add a two-engine fusion test (dated engine ranked lower) and
  amend the decision-log line.

### Minor 1: a total engine outage looks the same as "no results", and `search_failed` is effectively unreachable

- **Where:** `features/web_search/service.py:201-206` (`_run_engine` swallows every engine exception);
  `docs/tool-contract.md:120` ("`search_failed` | The search itself failed").
- **Failure scenario (reproduced):** every engine raises (for example a Brave 429 and a DDGS block). The
  result is `isError=false`, `{"results": [], "total_results": 0, "status": "success"}`. A consumer reading
  the contract would conclude "no matches" and may cache that negative result or skip a retry. One of three
  engines failing is also invisible. In practice `search_failed` only fires on programming errors. This is
  pre-existing behavior, but the new doc describes it wrongly.
- **Suggested fix:**
  - Now: correct the doc so that `search_failed` reads as "the search pipeline raised", and state that
    engine failures are absorbed and show up as fewer or zero results.
  - Follow-up issue: return `search_failed` when **every** engine errored (as opposed to returning nothing),
    and/or add an `engines_failed`/`status:"degraded"` field. That is additive, so it can ship in 2.x.

### Minor 2: the advertised schema does not require fields the doc and R4 say are always present

- **Where:** `features/web_search/schemas.py:18-30, 39-45`. `model_json_schema()` defaults to validation
  mode, so `SearchResultItem.required` is only `['title','url','description','retrieved_at']`.
- **Failure scenario:** the doc and R4 promise that `engines` is always present (`[]` if none),
  `published_date` is present and null, and so on. A future change that omits `published_date` or
  `engines` still passes the kit's server-side validator and the protocol tests. A client that generates
  types from `outputSchema` gets everything optional and must code defensively. The schema is the contract
  mx-knowledge will pin, so tightening it after 2.0.0 is a breaking change for any schema-diffing consumer.
- **Suggested fix (verified):** `model_config = ConfigDict(json_schema_serialization_defaults_required=True)`
  plus `model_json_schema(mode="serialization")` gives
  `required=['title','url','description','engines','published_date','retrieved_at','full_content','content_preview','word_count','fetch_status','error']`.
  Apply it to all three item and response models before tagging, and regenerate the examples.

### Minor 3: a broad `except Exception` labels internal bugs as `search_failed`

- **Where:** `features/web_search/tool.py:74-105` and `124-146`. The `try` wraps the Markdown builder and
  `build_*_response` as well as the service call.
- **Failure scenario:** a service row with `word_count: None` or `fetch_status: None` (a future service
  change), or a `KeyError` in the Markdown loop, makes pydantic or Python raise. The client gets
  `search_failed` for a successful search, along with the raw `ValidationError` text, and may retry a
  deterministic bug forever.
- **Suggested fix:** wrap only the `web_search_service.*` call in `search_failed`, and map builder or
  formatting exceptions to `internal_error` (the same split `get_single_web_page_content` already uses).

### Minor 4: test gaps (one surviving mutant; one ticked task only partly covered)

- **Where:**
  - `tests/test_engines.py:141`: M2 survived. Nothing asserts that a DDGS result with no `date` gives
    `published_date is None`, so the "never fabricated" rule is unguarded for DDGS.
  - Phase 02 task 3.1 is ticked and says real `WebSearchService` output is validated "against **each**
    advertised schema in eager and dynamic modes via the kit-server harness". Only `full_web_search` goes
    through the kit harness (`tests/test_discovery_contract.py:87-118`). Real `search_summaries` output is
    driven only through a bare FastMCP with no kit validator and is never schema-validated. Real
    `extract_single_page` success is not covered.
  - `tests/_protocol_support.py:63-72` reimplements the scheme guard instead of using `URLGuard`. That is
    acceptable for a wire test, and I checked the real guard separately (evidence 4), but the protocol test
    does not prove it.
- **Suggested fix:** add `assert convert_ddgs_result({}, "news").published_date is None`. Extend
  `_make_app_real` cases to `get_web_search_summaries` in both modes with `jsonschema.validate` against the
  advertised schema.

### Minor 5: migration notes overstate one breaking change and do not label the real one

- **Where:**
  - `docs/compatibility.md:41`: "If you called tools by name directly: add a `search_tools` + `call_tool`
    step". In dynamic mode a direct call by name still works, and
    `test_direct_call_by_name_in_dynamic_matches_proxied` proves it. What breaks is reading the catalog
    from `tools/list`.
  - `docs/compatibility.md:23` (and `tool-contract.md`): "byte-for-byte identical between modes". It is not
    identical: `retrieved_at` differs, and the tests strip it.
  - `CHANGELOG.md:26`: the discovery-default flip sits under "Changed" without the **Breaking** label used
    for the Docker entry. Phase 03 task 3.2's verify step says the changelog names "the breaking discovery
    default".
- **Suggested fix:** reword to "clients that enumerate tools via `tools/list` must use `search_tools` or
  set eager; direct calls by known name keep working". Say "identical except `retrieved_at`". Prefix the
  changelog entry with **Breaking for clients that list tools:**. Also mention that error *text* changed:
  failures in the search tools were previously "Error calling tool 'full_web_search': …" and are now the
  bare message. Clients that string-match the text are affected.

### Nit 1: `uv.lock` format downgraded from revision 5 to 3

- **Where:** `uv.lock:2`. The lock was regenerated with local uv 0.9.4. `main`'s lock was written by a
  newer uv (the project pins 0.13.5). CI accepts it, but the next Dependabot or pinned-uv lock will flip it
  back and add diff noise.
- **Suggested fix:** re-lock with the pinned uv (`uvx uv@0.13.5 lock`).

### Nit 2: `retrieved_at` is a build-time stamp taken separately for each item

- **Where:** `features/web_search/schemas.py:76, 102`. Each item gets its own `utc_now_iso()` value, so the
  values differ within one response. For summaries, no page was ever fetched. The doc says "this is when
  *we* fetched it". `SearchResult.timestamp` is now a true retrieval stamp but is ignored.
- **Suggested fix:** stamp once per response (or use `timestamp`), and say "time this response was built"
  in the doc.

### Nit 3: the lowercase discovery env var is ignored by the override

- **Where:** `config.py:53`. pydantic-settings is case-insensitive; `os.environ.get` is not.
- **Failure scenario (reproduced):** with `mcp_tool_discovery=eager`, `BaseServerConfig()` gives eager but
  `AppConfig()` gives dynamic, because the init kwarg wins.
- **Suggested fix:** check case-insensitively, or catch only the blank-value case,
  e.g. `if not (os.environ.get("MCP_TOOL_DISCOVERY") or "").strip()`, and document that the uppercase name
  is canonical. This is an edge case.

### Nit 4: Brave `published_date` is the relative `age`

- **Where:** `features/web_search/engines.py:75`. The value is a relative string such as "2 days ago".
  Brave's API also returns an absolute `page_age`. D3 deliberately chose the verbatim value, and the value
  stays verbatim and is never fabricated, so this is not a defect.
- **Suggestion:** consider preferring `page_age` when present, or adding it as a separate field later.
  **Not verified:** no live Brave call was made; the `page_age` claim comes from my knowledge of Brave's
  API docs.

### Nit 5: changelog links point at tags that do not exist yet

- **Where:** `CHANGELOG.md` link refs `[Unreleased]: …compare/v2.0.0...HEAD` and
  `[2.0.0]: …v1.1.0...v2.0.0`. Both resolve only after the owner pushes `v2.0.0`. Dating the section
  follows plan phase 03 task 3.2, so this is consistent with the plan; `[Unreleased]` is now empty, as
  intended.

### Nit 6: the HTTP protocol harness has small flake risks

- **Where:** `tests/test_protocol_compliance.py:41-88`. Between `_free_port()` closing its socket and
  uvicorn binding, another process can take the port. The `/health` poll spins without sleeping when it
  gets a non-200. Shutdown uses a fixed `sleep(0.2)` on daemon threads. Not observed failing.

## Prior decisions I agree with, and the independent evidence for each

- **D2, `ToolResult` with `output_schema=`.** The Markdown is unchanged (differential probe), and the
  structured content is unwrapped in dynamic mode (`"result" not in …` passes over the real transports).
- **D4 envelope shape.** It matches the kit's own `output_validation_error` shape (`validation.py`), and the
  SDK client does not validate error results against the success schema.
- **D5, dynamic default with eager opt-out.** Verified against kit `server.py` (`load_dotenv` runs before
  the config is built) and by mutation M7.
- **D6, pin kit v0.4.0.** `uv.lock` resolves `a90a076…` at `rev=v0.4.0`.
- **Fusion change.** Ranking is untouched: only the `published_date=` line was added to `_merge`. Scoring,
  grouping and ordering are unchanged in the diff.

## Not verified

- No live search was run. The demo README records a live run by the implementer, but I did not reproduce
  it (no network use by design).
- HTTP auth-aware discovery with auth **enabled** was not exercised. The tests run HTTP without auth. The
  diff does not touch auth code.
- The Docker image build was not run locally; CI `build-and-push` passed.
- The Brave `page_age` field (Nit 4) is not verified against the live API.
