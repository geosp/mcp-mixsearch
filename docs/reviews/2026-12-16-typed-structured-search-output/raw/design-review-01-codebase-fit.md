## Review · codebase fit · round 1

Reviewer lens: codebase fit. Reviewed the plan, phases 01–03, notes, both ADRs and AGENTS.md against the code and the installed libraries (`fastmcp` 4.1.4, `mcp-service-kit` **0.2.1** — the pinned version).

### What checks out (so the findings below are scoped)

- The three tool names, their signatures, and the hand-built Markdown all exist as the plan/notes describe: `full_web_search`, `get_web_search_summaries`, `get_single_web_page_content` in `features/web_search/tool.py:45,92,128`, each `-> str`.
- `SearchResult` is a stdlib `@dataclass` with a single `timestamp` and `fetch_status` defaulting to `"success"` (`features/web_search/models.py:16-28`); the service returns plain dicts `{query, results[], total_results, status}` (`features/web_search/service.py:113-118,126-140`). Matches notes D1's "internal results" description.
- `pyproject.toml` pins `mcp-service-kit @ git+…@v0.2.1` (line 36) and `fastmcp>=4.1.3` (line 27); installed FastMCP is 4.1.4. Matches D6.
- `engines` is part of the result shape and the tool text (ADR-0001) — `models.py:28`, `service.py:134`, `fusion.py:106`, `tool.py:28`. The plan keeps it. No ADR-0001 conflict; ADR-0002 (Docker) is untouched.
- notes D2's FastMCP mechanics are accurate against installed 4.1.4: `Tool.convert_result` at `fastmcp/tools/base.py:368`, `ToolResult` passthrough at `:374`, and the no-`{"result": …}` wrap unless `x-fastmcp-wrap-result` is set at `:437-443`. `ToolResult(content=…, structured_content=…, is_error=…)` matches the real constructor at `base.py:99-121`. Good evidence.

---

## Findings

### Blocker

**B1 · `published_date` cannot be populated from "metadata already returned" without changing engines — phase 02 task 3.1, R4, D3 (and the plan's own non-goal contradict it).**
Location: `phases/02-typed-output.md` task 3.1 + `delivers`; `plan.md` R4, D3, Non-goals.
What is wrong: D3/R4/task 3.1 require `published_date` = the engine's date/age when supplied, else null, with `retrieved_at` always set, while task 3.1 says "do not change engines or fusion" and `plan.md:55` says "No changes to engines … beyond reading metadata already returned." The engine date is *not* available to read: the engines fold it into the single `timestamp` field with a now-fallback — `features/web_search/engines.py:74` (`timestamp=item.get("age") or utc_now_iso()`) and `engines.py:88` (`timestamp=item.get("date") or utc_now_iso()`) — and `SearchResult` has no separate date field (`models.py:16-28`). The service returns `[r.to_dict() …]` so the tool-layer dict carries only `timestamp`, never an `age`/`date`/`published_date` key (`service.py:115`). So the builder cannot tell "engine supplied a date" from "engine supplied nothing and we stamped now"; R4's "published_date is null … retrieved_at set" is undeliverable as scoped. Satisfying it needs an engine/model change the plan forbids. Worse, the Verify for 3.1 ("a fixture with a Brave `age`/DDGS `date` yields `published_date`") is a dict shape the real service never produces, so it would pass while the production path can't meet R4 — it also undercuts the "tests validate real results" intent in `plan.md:185-186`/task 4.1. (Secondary: Brave `age` is a relative string like "2 days ago" while DDGS `date` is an ISO date; the model's `published_date` type/normalisation is undefined.)

### Major

**M1 · Annotating the boundary model while returning `ToolResult` fails the repo's strict `mypy` gate — D2, tasks 2.1–2.3.**
Location: `plan.md` D2; `phases/02-typed-output.md` tasks 2.1, 2.2, 2.3 ("annotate `-> SearchResponse`, return `ToolResult(...)`").
`pyproject.toml:81` sets `[tool.mypy] strict = true` over `features`, and `AGENTS.md` "Checks" requires `uv run mypy` to pass (phases 1.3 and 3.2 both claim "AGENTS.md checks pass"). A function annotated `-> SearchResponse` that `return`s a `ToolResult` is an incompatible-return error under strict mypy (`ToolResult` is a FastMCP `BaseModel`, not a subtype of the model — `fastmcp/tools/base.py:96`). D2 dismissed `-> ToolResult` as "advertises no schema," but the `@mcp.tool()` decorator accepts `output_schema=` (`fastmcp/server/server.py` tool decorators; `fastmcp/tools/function_tool.py:389-393`), so annotating `-> ToolResult` and passing `output_schema=SearchResponse.model_json_schema()` advertises the schema *and* type-checks. The plan should adopt that path (or otherwise reconcile the annotation) instead of the mypy-breaking one.

**M2 · notes D1's "verified" claim about dataclasses is untested and likely wrong — notes D1 / plan D1.**
Location: `notes.md` D1; `plan.md` D1.
notes D1 states "FastMCP derives … only from types it can serialize (pydantic models / typed dicts / scalars). A plain `@dataclass` return yields no schema … (verified: the `tuple_tool` probe returned `output_schema=NO`)." The probe tested a *tuple* (a deliberately-suppressed `_is_unconstrained_sequence` case, `fastmcp/tools/function_parsing.py:484-485`), not a dataclass. FastMCP actually builds the output schema from the return annotation through a pydantic `TypeAdapter` (`function_parsing.py:513-538`) and serialises through the same (`tools/base.py:89`), both of which support stdlib dataclasses — so `-> SearchResult` would very likely yield a schema. The cited "verification" does not test the claim it supports, which runs against `AGENTS.md` "Never claim an untested capability works / verify library behavior." (The decision to use pydantic boundary models is still defensible — the split fields and per-tool field sets aren't expressible in the internal dataclass — but the stated reason and the "verified" tag must be corrected or re-probed.)

**M3 · Phase 02 changes tool output but carries no CHANGELOG task — AGENTS rule.**
Location: `phases/02-typed-output.md` (tasks 1.1–4.1); `AGENTS.md:25`.
AGENTS: "A PR that changes behavior, configuration or tool output adds an entry under `Unreleased`." Phase 02 is the PR that changes the three tools' output (adds `outputSchema`/`structuredContent`), yet none of its tasks adds an `Unreleased` entry; the structured-output changelog wording is deferred to phase 03 task 3.2, a later PR. The per-PR rule is broken for the phase that actually changes the output contract.

**M4 · The discovery/validation contract is load-bearing for D5/R6/R8 but un-verifiable in this checkout — notes D5 / plan D5, R6, R8.**
Location: `plan.md` D5, R6, R8; `notes.md` D5 and "Contract reference (kit v0.4.0)".
The installed kit is 0.2.1 and contains none of `search_tools`, `call_tool`, `get_instructions`, `bootstrap_instructions`, or `MCP_TOOL_DISCOVERY` (a search of `mcp_service_kit/` finds nothing). Every dynamic-discovery assertion (default flip, `get_instructions`, "Kit startup refuses a service tool named `search_tools`/`call_tool`/`get_instructions`", `BaseMCPServer.bootstrap_instructions()`, server-side typed-output validation) is sourced from an external `docs/CONTRACT.md @v0.4.0` not present in the repo or venv. Phase 01 does verify after install, but D5/R6/R8 are written as settled owner-approved facts before the capability exists; the reserved-name-refusal and `bootstrap_instructions` claims in particular should be flagged as unverified-until-installed, not stated as fact, per `AGENTS.md` "verify … before relying on it."

**M5 · The dynamic-discovery tests aren't reachable from the described test harness — R6, R8; phase 01 task 1.3, phase 02 task 4.1.**
The existing tool tests build a bare `FastMCP("test")` + `register_tool` (`tests/test_tools.py:80-85`), which never goes through the kit server, so `MCP_TOOL_DISCOVERY` and the `search_tools`/`call_tool` discovery layer do not apply there. The only kit-server path is `tests/test_server.py:21` (`MixSearchServer(...).create_mcp_app()`), and it opens the client in `mode="legacy"` (`test_server.py:22`). Phase 01 task 1.3 ("discovers a tool by exact name via `search_tools` and calls it through `call_tool`") and phase 02 task 4.1 (R6 both-mode parity) require the kit server app in dynamic mode, but the plan never says to build it (as `test_server.py` does). Phase 01 task 1.2's "run them under `MCP_TOOL_DISCOVERY=eager`" is also moot for the bare-FastMCP client, which never sees dynamic mode at all. The plan should specify the kit-server harness (with an in-process FakeService, mirroring `test_tools.py`) for every dynamic-mode assertion.

**M6 · Task 2.3 omits R3 and its wording drops the single-page Markdown — phase 02 task 2.3.**
Task 2.3 delivers `[R2, R5, D2, D4]` (no R3) and says "return `PageContent` on success," whereas 2.1/2.2 say "return `ToolResult(...)`" to preserve the text. Read literally, returning the model on success makes the content a JSON dump and breaks R3's byte-for-byte requirement for `get_single_web_page_content` (whose text is asserted today at `tests/test_tools.py:159-162`). R3 is generic over all three tools (`plan.md:89-94`), so 2.3 both fails to deliver it and contradicts it; align 2.3 with the ToolResult pattern and tag R3.

### Nits

- `phases/02` D2/tasks: `ToolResult` is exported from `fastmcp.tools`, not the `fastmcp` root (`fastmcp/tools/__init__.py`; nothing for it in `fastmcp/__init__.py`), and `TextContent` has no stated import path (the repo never imports it today) — name the imports or implementers will guess.
- `notes.md` assumptions / task 1.1: the internal dict always carries `full_content=""`, `content_preview=""`, `word_count=0` via `to_dict()` (`models.py:22-24`, `service.py:115`), never absent; the `""` → null mapping the models assume is unspecified against R4's "never invented or dropped."
- `plan.md:205` Impact lists `config.py`, but no phase task edits it — the discovery default is a kit env var (`MCP_TOOL_DISCOVERY`), not a value this repo's `config.py` controls.
- `phases/02` task 3.1: `retrieved_at` should reuse the existing `utc_now_iso()` helper (`models.py:10`); the plan sets a new timestamp without referencing it.
- `docs/decision-log.md:11` rationale ("the tools return formatted text, so MCP clients see the `engines` list only if the text shows it") goes stale once `engines` is a structured field; the plan doesn't note updating it.
- `phases/01` `delivers: [R6]`: full R6 schema-parity is only demonstrable after phase 02 adds `outputSchema`s; phase 01 can only compare the `str`-wrapped `{result: …}` content, so R6 is at best partially delivered there.

### Ordering / deliverability summary

Phases build in a sound order (kit upgrade → typed output → docs), and across the three phases `delivers` cover R1–R8. Two real gaps remain: R4 is undeliverable as scoped (B1), and the single-page tool's R3 is dropped (M6); plus the mypy conflict (M1) blocks the chosen D2 mechanism at the CI gate, and the per-PR CHANGELOG rule is unmet for phase 02 (M3). Fixing B1, M1, M3 and M6 is required before the phase tasks can carry out their Decisions and pass `AGENTS.md` checks.
