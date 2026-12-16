## Impl review · phase 03 · contract+failure+scope · round 1

Reviewed diff: `git diff 59adc43..aab4bac` (single commit `aab4bac`, 551 insertions / 6 deletions, no app-code changes). Read: plan.md (R1/R2/R5/R6/R7, Given/When/Then), phases/03-contract-docs.md (tasks + Verify), Decisions D1–D6, AGENTS.md; cross-checked against `features/web_search/schemas.py`, `features/web_search/tool.py`, `features/web_search/url_safety.py`, `server.py`, `config.py`, `CHANGELOG.md`, `pyproject.toml`, `uv.lock`.
Empirically ran: `uv run pytest tests/test_protocol_compliance.py tests/test_contract_doc_examples.py -q` → **12 passed**; `uv run ruff check .` → pass; `uv run mypy` → pass; plus an in-process probe of the advertised catalog in each discovery mode.

### Verdict

No Blockers, no Majors. Phase 03 satisfies R6 and R7 as written. The protocol test genuinely drives real stdio subprocesses and a real uvicorn-served Streamable HTTP endpoint across both discovery modes, validates live results against the server-advertised `outputSchema`, branches `isError`→`error.code`, asserts the proxied result is unwrapped and equal to the direct call, and reads no `content` text. The doc-examples test loads the exact JSON file the doc references. Version bump, dated CHANGELOG and compatibility doc together satisfy task 3.1/3.2 Verify. Findings below are all Nits.

---

### CONTRACT lens

**C-1 (Nit) — "detect mode" is supplied, not detected from the wire.** `tests/test_protocol_compliance.py:216-220` / `560-568` select the call path from the `mode` the test itself configured, rather than detecting the live server's mode (e.g. by testing whether `search_tools` is in `list_tools()`), which is what the kit `contract_client.py` pattern and task 1.1 wording ("detect mode") imply. *Requirement:* R6 / task 1.1. *Failure scenario:* on its own this would not flag a mode-misconfigured server — but it effectively still does, because the eager branch calls the tool by name and requires it in `list_tools()`, and the dynamic branch invokes the reserved `call_tool`/`search_tools`; either call fails if the server is actually in the other mode. So the guarantee is caught despite the cosmetic deviation. *Exposing test:* the two branch helpers would error under a swapped server; none added. Acceptable.

**C-2 (Nit) — doc-examples drift detection is type/required only.** `tests/test_contract_doc_examples.py:30-31` validates `docs/examples/tool-contract-examples.json` against `Model.model_json_schema()`. Pydantic v2 does not emit `additionalProperties:false` and these models set no `extra="forbid"`, and fields with defaults (`engines`, `published_date`, `full_content`, `content_preview`, `word_count`, `fetch_status`, `error`) are not in `required`. So the test catches a *dropped required field* or a *wrong value type*, but would NOT catch an *extra/renamed field* or a *dropped optional field* in a drifted example. *Requirement:* task 2.1 Verify ("doc success examples validate against the advertised schemas"). *Failure scenario:* a future example gains a stale field the server no longer emits — the test still passes. Note `fetch_status` is documented (`tool-contract.md` §Errors / field tables) as only `"success"`/`"error"` but the schema types it as plain `string`, so an out-of-enum doc example also passes. *Exposing test:* none. Acceptable as a reference test; the advertised-schema check in the protocol test (C/F below) is the stronger guarantee.

**C-3 (satisfies) — task 1.1 sub-claims.** detect/branch mode (C-1); find by exact name (`_advertised_schema` matches `e["name"]==name` / `t.name`); direct vs proxied invoke (`_invoke`); `isError`→`error.code` (`test_tool_failure...:134-143`); `jsonschema.validate` success (`:123`); eager+dynamic AND stdio+HTTP (`:618`/`:632`/`:646` param × the in-test mode loop); proxied unwrapped + equals direct (`test_proxied...:149-151`, strips `retrieved_at` then asserts equality and `"result" not in`); parses no `content` text — confirmed: the test never reads `result.content`/`.text`, so content-parsing is impossible by construction (enforced, not merely absent). R6 Given/Then is exercised directly.

**C-4 (satisfies) — R7 / task 3.1 / 3.2.** `docs/compatibility.md` names the pinned kit `v0.4.0`, the FastMCP range, and what a programmatic client must change (discovery flip, new fields, error envelope) with a migration recipe — a reader can see the kit↔provider pairing and what changed. `pyproject.toml` and `uv.lock` both move 1.1.0→2.0.0; `CHANGELOG.md` keeps an empty `## [Unreleased]` above the dated `## [2.0.0] - 2026-12-16`, whose Added names the structured-output feature and whose Changed names the breaking discovery default. `SERVICE_VERSION` (`server.py:26`) reads the installed package, so `/health`/info now report 2.0.0. Verify satisfied.

**C-5 (satisfies) — major-version choice consistent with the breaking set.** The 2.0.0 (was-Unreleased) set carries the discovery-default flip (breaking for catalog-reading clients) and the #14 Docker entrypoint change `uvx`→`mcp-mixsearch` + HTTP-by-default ("Breaking for Docker deployments"). Two genuine breaking changes justify a SemVer major; 1.x→2.0.0 is correct.

---

### FAILURE / REALNESS lens

**F-1 (satisfies) — real transports, not in-memory.** stdio path (`:563-569`) hands `Client()` a path to a real `.py` entry script (`protocol_stdio_eager.py`/`protocol_stdio_dynamic.py`), so FastMCP spawns a stdio subprocess that builds the kit app via `build_app(mode).run(transport="stdio")`. HTTP path (`:571-592`) starts a real `uvicorn.Server` over `build_app(mode).http_app()` on a loopback port and connects over `http://…/mcp`. If a transport were silently downgraded to an in-process `Client(app)`, the HTTP branch (real socket + `/health` readiness) and the stdio subprocess (separate interpreter) would still hold; the test as written cannot be satisfied by an in-memory shortcut.

**F-2 (satisfies) — stdio is deterministic / no network.** `tests/_protocol_support.py:ProtocolFakeService` returns fixed dicts; `extract_single_page` raises locally without I/O. No engine calls. Confirmed by the 6.68s run.

**F-3 (satisfies) — fake error path is faithful to the real guard.** `ProtocolFakeService.extract_single_page` raises `UnsafeURLError` imported from `features.web_search.url_safety` — the *same class* `tool.py:28` imports and catches at `tool.py:170` → `url_not_allowed`. The fake's message format `scheme '{...}' is not allowed, only http and https` matches the real `URLGuard.check` (`url_safety.py:74-77`) verbatim for a `file` scheme, and `tool.py:172` wraps it as `URL not allowed: {e}` — which is exactly the message shown in `docs/tool-contract.md`/the JSON error example. So the error-branch test exercises the real `except` clause with the real message shape; it is meaningful, not a tautology.

**F-4 (satisfies) — proxied re-wrap would be caught twice.** A re-wrapped `{"result": …}` from `call_tool` would both (a) fail `jsonschema.validate` against the `SearchResponse` schema (top-level required `query`/`results` missing) and (b) trip `assert "result" not in …structured_content`. The failure-branch test likewise proves the reserved `call_tool` preserves inner `is_error` and the unwrapped `{error:{code,…}}` envelope in dynamic mode.

**F-5 (satisfies) — `jsonschema.validate` actually enforces.** It raises `ValidationError` on any non-match; verified mentally and by construction: a wrong-typed `total_results`, a missing required `retrieved_at`, or a re-wrapped result all raise. The success test would not silently pass a malformed payload.

**F-6 (Nit) — HTTP fixture has a port-reuse race and blocks the loop.** `_free_port()` (`:544-549`) binds port 0, releases it, and hands the number to uvicorn; another process can grab it between release and uvicorn's bind, surfacing as "HTTP server did not start on port …" after the 15s readiness deadline. Shutdown relies on `should_exit=True` + `time.sleep(0.2)` on daemon threads — graceful but not join-verified, so a server can momentarily linger past teardown. The readiness probe also uses synchronous `httpx.get` + `time.sleep` inside the async CM, briefly blocking the test loop. *Requirement:* task 1.1 (test must pass reliably). *Failure scenario:* rare CI flake on a busy shared runner. *Exposing test:* none (flakes are non-deterministic). Low risk given loopback + ephemeral ports.

---

### SCOPE lens

**S-1 (satisfies) — stayed in lane.** The diff touches only docs, the three test files, `pyproject.toml` (version + one `dev`-group dep) and `uv.lock`. No edits to `server.py`, `config.py`, `features/web_search/*`, `pyproject` runtime deps. `jsonschema` is added to the `dev` group only (`pyproject.toml:42`, `uv.lock` requires-dev); the runtime path uses pydantic/kit validation, not jsonschema. Correct.

**S-2 (satisfies) — docs match the actual schemas.** Field names/optionality in `docs/tool-contract.md` and `docs/compatibility.md` match `schemas.py`: `title`/`url`/`description` are required `str` (never null); `engines` defaults `[]`; `published_date` is `Optional[str]=None` (verbatim or null, never a retrieval time); `retrieved_at` is a required `str` stamped at build (`utc_now_iso()`); `full_content`/`content_preview` `Optional[str]`; `word_count` `int`; `error` `Optional[str]`; `SummaryItem` omits content fields exactly as documented. Error codes table (`url_not_allowed`, `search_failed`, `internal_error`, kit `output_validation_failed`) matches `tool.py:105,146,172,175` and D4; `internal_error` is correctly scoped to `get_single_web_page_content` (the two search tools map broad `Exception`→`search_failed`, so they never emit `internal_error`). The dynamic catalog claim "advertises only `search_tools` and `call_tool`" is **accurate** against the pinned kit — an in-process probe of `build_app('dynamic')` lists exactly `['call_tool','search_tools']` (the plan's `get_instructions` is not advertised by this v0.4.0 build, so the docs are right to omit it).

**S-3 (Nit) — inline doc example is internally inconsistent / abridged vs the validated file.** `docs/tool-contract.md` "full_web_search — Success example" shows `total_results: 2` with a single result object, whereas the file the doc points to and the test validates (`docs/examples/tool-contract-examples.json`) carries two results for `total_results: 2`. The test only reads the JSON file, and the schema has no `total_results == len(results)` invariant, so neither catches the inline discrepancy. *Requirement:* task 2.1 (one example per tool, validated). *Failure scenario:* a reader copies the inline block and sees a count that doesn't match its items. *Exposing test:* none. Cosmetic; fix the inline count to 1 or show both items.

**S-4 (Nit) — CHANGELOG compare-link hygiene after dating.** `CHANGELOG.md` adds `## [2.0.0] - 2026-12-16` but no `[2.0.0]: …compare/v1.1.0…` reference link at the bottom, and `[Unreleased]: …/compare/v1.1.0...HEAD` still spans from 1.1.0. *Requirement:* task 3.2 (owner can push the tag). Not wrong today — the owner tags later — but the links go stale once `v2.0.0` is tagged. *Exposing test:* none. Nit.

---

### Summary

| Lens | Blocker | Major | Nit |
| --- | --- | --- | --- |
| Contract | 0 | 0 | C-1, C-2 (C-3/C-4/C-5 satisfy) |
| Failure/realness | 0 | 0 | F-6 (F-1–F-5 satisfy) |
| Scope | 0 | 0 | S-3, S-4 (S-1/S-2 satisfy) |

Phase 03 delivers R6 (real-transport, both-mode, both-transport contract proof with unwrapped proxied equality and no content parsing) and R7 (pinned kit + compatibility/version docs + dated major release the owner can tag). The 2.0.0 bump is justified by the two breaking changes in the release set. Recommend tick-approve; the five Nits are optional polish (stronger doc-example assertions, a non-ephemeral-port or bound-then-listen startup, `extra="forbid"` on the models if example drift matters, inline doc example count, and post-tag compare links).
