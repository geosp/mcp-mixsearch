## Review · zoom out · round 1

Lens: zoom out (root cause, simplicity, placement, failure modes, rollout). No prior
conversation context; reviewer read the plan, the three phases, notes.md, both ADRs, the
code under `features/`, the tests, and the installed libraries (`mcp_service_kit` 0.2.1,
`fastmcp` 4.1.4) read-only.

### Summary judgment

The plan attacks the real cause (prose-only tool output that forces an LLM to parse text for
`mx-knowledge#9`), and the core mechanism — separate pydantic boundary models returned as a
`ToolResult` so the exact Markdown and a validated object schema coexist — is the smallest
sound design and is the *only* one FastMCP supports here (verified). Placement is mostly right.
Two problems stop it as written: the owner-approved date split (D3/R4/task 3.1) is **not
implementable without changing the engines**, which the plan lists as a Non-goal (Blocker), and
the structured error envelope (D4/R5) is promised for *all* tool failures but wired for only one
tool (Major). Several load-bearing kit behaviours (discovery default flip, server-side output
validation, the reserved-name refusal, `bootstrap_instructions()`, the CONTRACT.md error shape)
cannot be checked against this repo's pinned environment because the installed kit predates all
of them (Major). Rollback conflates a safe config toggle with an unsafe whole-PR revert (Major).

### 1. Root cause

Fixes the cause, not a symptom. The Why (`plan.md:35-38`) is that the tools hand-build Markdown
(`tool.py:70-88`) so a program needs an LLM to read them. Giving each tool an `outputSchema`
plus schema-valid `structuredContent` while keeping the human text removes that dependency at the
source rather than, say, bolting an external parser onto the prose. The decision to derive both
renderings from one model (`plan.md:44-45`, `notes.md` D2) is the right lever: it makes text and
structured agreement structural rather than a thing to test. No symptom-only shortcuts found.

### 2. Simplicity / over-building

- D1 and D2 are minimal. Returning the `SearchResult` dataclass yields no schema, and `return
  model` would turn the content into JSON and drop the Markdown — both confirmed by the installed
  FastMCP (`base.py:428-429`: a non-content return is serialized to JSON text; `base.py:374` ToolResult
  passthrough; `base.py:437-443` object results are emitted unwrapped). The `ToolResult` passthrough is
  genuinely the only way to keep both. Rejected alternatives are correctly rejected.
- I found no speculative machinery built for an unstated future need: the per-tool models, the shared
  `ErrorDetail`, and the exact pin (D6) are all justified by stated requirements.
- One genuine simplicity/efficiency concern that nobody stated — see **M6**: the plan keeps the full
  Markdown AND adds a full structured copy of potentially very large page content on every call, which
  is the opposite of what a "no LLM, structured ingest" consumer wants.

### 3. Placement

- Good: new boundary models go in `features/web_search/models.py`, where `SearchResult` already lives
  (`notes.md` D1); rendering logic stays in `tool.py`; engines/fusion untouched as required.
- The service-dict → boundary-model **builder** has no stated home; similar shaping already lives in
  `tool.py`, so say so (Nit N2).

### 4. Failure modes (what I checked)

- Zero results: service returns `status:"success"`, `results:[]` (`service.py:188-190`); the Markdown
  loop emits the header only (`tool.py:74-85`); empty-list `structuredContent` validates. Covered by R2.
- One engine fails: per-engine `try/except` returns `[]` and logs (`service.py:200-205`); unchanged. Fine.
- Some extraction fails: per-result `fetch_status="error"` with `error` set, call stays success
  (`service.py:229-232`); matches R2/R5. Fine.
- Typed result breaks its own schema: the **FastMCP client's direct path** validates `structured_content`
  against the advertised schema and errors on mismatch (`fastmcp/client/mixins/tools.py:402-410`), which
  is a useful net for the unit tests; the kit adds a server-side layer that cannot be checked here.
- Tool with no schema: after phase 02 all three tools are typed; the only no-schema tools are the kit's
  reserved `search_tools`/`call_tool`/`get_instructions`, which the contract excludes from validation. N/A.
- Dynamic vs eager, stdio vs HTTP: both are exercised (phase 01 task 3.1 manual matrix; phase 03 task 1.1
  protocol test over both transports). Coverage is adequate — *provided* the kit behaviours exist.
- Run-twice / overlap: the tools are stateless reads, safe to retry. `retrieved_at` set per call is fine.
  Pre-existing note only: each call builds its own extraction semaphore (`service.py:216`), so N concurrent
  searches can exceed `max_concurrent_requests`; out of scope but should not regress.

### 5. Rollout

Phase order (kit → typed → docs) is the safest sequencing, and isolating the breaking discovery-default
change in phase 01 before typed models land is the right call. The eager opt-out and the BREAKING changelog
entry are correct. But the rollback text is internally inconsistent (M5) and it does not say whether each
phase ships as its own tagged release (so users may hit the breaking discovery change with no structured
benefit in the interim).

---

## Findings

### Blocker

**B1 — The date split (D3 / R4 / task 3.1) is not implementable under the plan's own Non-goal.**
Location: `plan.md` Decisions D3 (lines 148-151), Requirement R4 (96-100), Non-goals (line 55: "No
changes to engines ... beyond reading metadata already returned"); phase 02 task 3.1 ("Populate
`published_date` from an engine-provided date/age when present, else null ... do not change engines or
fusion"). What is wrong: by the time the tool layer reads a result, the engine's publication date has
already been **overwritten into the single `timestamp` field** and is heterogeneous — it is not a field
that can be read separately. Evidence: `engines.py:74` `timestamp=item.get("age") or utc_now_iso()` (Brave
API), `engines.py:88` `timestamp=item.get("date") or utc_now_iso()` (DDGS), `models.py:25` (the dataclass has
one `timestamp` and no `published_date`), and `models.py:30-32` `to_dict()` is `asdict(self)` — so the service
dicts the tool consumes carry **only** `timestamp`, never `age`/`date`. A result therefore cannot be split
into (`published_date`, `retrieved_at`) on the read path without either changing the engines (Non-goal
violation) or heuristic-parsing one field that mixes a relative age string ("2 days ago") and an ISO retrieval
stamp with no flag to tell them apart. Consequence: as written, `published_date` is null for *every real
result* — including exactly the Brave/DDGS cases D3 is built around — defeating the decision; or the implementer
must change the engines, which the plan forbids. task 3.1's own verify ("a fixture with a Brave `age`/DDGS `date`
yields `published_date`") papers over this by injecting a key the real pipeline never emits (see also Risk 2,
whose fixture-based mitigation has the same hole). The plan must either lift the Non-goal so engines keep a
separate `published_date`, or redefine D3 to record that no current engine's date survives to the contract, and
log the change in `docs/decision-log.md`.

### Major

**M1 — Structured error envelope is promised for every tool failure but wired for only one tool.**
Location: `plan.md` D4 (153-157) and R5 (102-109): "A tool-level failure returns `isError` with a structured
`{code, message, details}` envelope"; phase 02 wires it only in task 2.3 (`get_single_web_page_content`). What
is wrong: `full_web_search` and `get_web_search_summaries` (`tool.py:45-124`) have no `try/except` and no error
codes. Any exception from `search_and_extract` / `search_summaries` / `SearchFilters.from_tool_args` (e.g. a
fusion bug, an httpx error outside the per-engine/per-extraction guards, a filter edge case) surfaces as
FastMCP's default prose-only `ToolError`, not the envelope — so `mx-knowledge#9`, which R5 says branches on
`structuredContent.error.code`, gets a prose error it cannot branch on. Either narrow R5/D4 to the single-page
tool or add error codes + an envelope branch to the two search tools.

**M2 — The discovery tests bypass the kit layer that produces the discovery surface.**
Location: phase 01 tasks 1.2 and 1.3; `tests/test_tools.py:80-85`. What is wrong: the existing `client` fixture
builds a bare `FastMCP("test")` and registers tools directly (`register_tool` via `tests/test_tools.py:82-83`);
the kit's discovery toggle and the `search_tools`/`call_tool`/`get_instructions` tools are installed by the
kit's server layer, reached only through `MixSearchServer.register_mcp_tools`/`create_mcp_app` (`server.py:43-45`,
`mcp_service_kit/server.py:170-212`). `MCP_TOOL_DISCOVERY=eager` on a bare `FastMCP` may have no effect, and task
1.3's dynamic smoke test needs a `search_tools`/`call_tool` that a bare `FastMCP` does not provide. Task 1.2 also
says "keep every prior assertion passing unchanged" / "no behavior changes," which rules out the fixture change
these tests appear to require. The plan must state how discovery is toggled in the unit-test harness (instantiate
the kit server vs a different mechanism) and reconcile that with "no behavior changes."

**M3 — Load-bearing kit behaviours are unverifiable in this repo's pinned environment.**
Location: D2 (141-146), D4, D5, R6, R8, and `notes.md` D5 + protocol recipe + "Contract reference." What is wrong:
the installed dependency is `mcp_service_kit-0.2.1` (`pyproject.toml:36` pins `@v0.2.1`), which contains **no**
`MCP_TOOL_DISCOVERY`, `search_tools`/`call_tool`/`get_instructions`, `bootstrap_instructions()`, server-side
output validation, or `docs/CONTRACT.md` — a grep of `mcp_service_kit/` for those terms returns nothing, and
`mcp_service_kit/config.py:86-118` (`BaseServerConfig`) has no discovery field. The whole discovery-default
narrative (D5), the validation-on-success premise, the error-envelope shape D4 borrows, and the "validation never
runs on error results / search_tools/call_tool in dynamic mode" contract quote are all asserted against v0.4.0,
which is not installed. `AGENTS.md` requires verifying library/API behaviour "against current docs or installed
source" and "Never claim an untested capability works." Contrast the FastMCP D2 probe, which *is* verifiable
(FastMCP 4.1.4 is installed; `base.py:374`, `437-443` confirm passthrough and unwrapped structured output). The
kit-side claims must be re-verified against v0.4.0 before approval.

**M4 — R6 parity over the proxied call path rests on a path FastMCP treats differently.**
Location: `plan.md` R6 (111-116), phase 01 task 1.3, `notes.md` protocol recipe ("the `.data` helper ... differs
between call paths"). What is wrong: the proxied `search_tools`→`call_tool` result is produced by the kit calling
the real tool internally; FastMCP's provider/proxy relay path deliberately **skips** output-schema revalidation that
the direct path performs (`fastmcp/server/providers/proxy.py:87`, `fastmcp/client/transports/base.py:52`,
`fastmcp/client/client.py:1464`), and FastMCP's wrapping decision keys on `x-fastmcp-wrap-result`/`meta`
(`base.py:437-443`). If the kit's `call_tool` re-feeds the inner `CallToolResult` through FastMCP, an object-shaped
result risks re-wrapping to `{"result": {...}}` in dynamic mode, silently breaking R6 and task 1.3. The plan's
assertion that proxied equals direct (task 1.3) is the right mitigation, but the plan should state the no-re-wrap
requirement explicitly rather than leave it to be discovered.

**M5 — Rollback conflates a safe config toggle with an unsafe whole-PR revert.**
Location: `plan.md` Rollout (191-196): "Revert is the whole PR" (phase 01 Rollout, lines 49-52) **and** "phase 01's
default change can be reverted in config without touching phase 02's models." What is wrong: "revert is the whole
PR" for phase 01 downgrades the kit back to v0.2.1, removing the discovery tools and the output-validation the
typed/contract work (phases 02/03) relies on. After phases 02/03 are merged, reverting the phase-01 PR yields a
broken build; only the `MCP_TOOL_DISCOVERY=eager` config toggle is safe, and the plan never says the kit version
itself is not independently rollback-able once typed output ships. It also does not say whether each phase is its
own tagged release (which would expose the breaking discovery change to clients before the structured-output
benefit lands). State the one safe rollback and the release granularity.

**M6 — Always returning both full Markdown and a full structured copy is large and unnecessary for the stated consumer.**
Location: `plan.md` What changes (42-46) and D2; `config.py:28` (`max_content_length` default 500000); `tool.py:80-81`
(full page content embedded in the Markdown); `Risks` (181-189, no mention). What is wrong: `full_web_search` now
serializes potentially several hundred KB per result **twice** — once as Markdown text and once in
`structuredContent.full_content` — and the kit then validates that large model server-side on every call. For the
plan's own motivating consumer (`mx-knowledge#9`, "ingest, dedupe ... without parsing formatted text," Why 35-38) the
Markdown is dead weight that doubles a possibly multi-MB payload on stdio and HTTP. Consider a documented option to
omit or trim the human text for programmatic callers, or at least add the payload/latency cost and a validation-cost
note under Risks.

### Nit

- **N1** — `notes.md` D2 cites `base.py:374` (correct) and `base.py:437` for wrap logic (actual wrap decision is
  `base.py:437-443`); line-number citations to site-packages will drift on the next FastMCP bump — prefer naming
  the function.
- **N2** — The service-dict → boundary-model builder has no stated file; rendering already lives in `tool.py`, so
  name the target module to avoid it landing split across `tool.py`/`models.py`.
- **N3** — `plan.md` Assumptions line 179 ("`full_content`, `content_preview` and `word_count` exposed where
  present") is imprecise against `SearchResult` defaults `full_content=""`/`word_count=0` (`models.py:22-24`):
  after extraction they are always present, so reconcile "present" with R4's null-vs-empty wording.
- **N4** — Overlapping calls each create their own extraction semaphore (`service.py:216`), so concurrent searches
  can exceed `max_concurrent_requests`; pre-existing and out of scope, but the phase-02 full-suite re-run should
  confirm the new per-call `retrieved_at`/validation do not change timing-sensitive assertions.
- **N5** — The summary fixture in `tests/test_tools.py:60-63` returns a result with no `engines` key; ensure the
  `SummaryItem` model defaults `engines` to `[]` so server-side validation (post-upgrade) does not reject it, since
  `search_summaries` always emits `engines` (`service.py:134`) but hand-built dicts may not.

### Risks coverage check

Risk 1 (discovery flip / malformed typed output → errors): discovery half is mitigated by landing phase 01 alone and
running both modes, but "malformed typed output" only bites in phase 02, which phase 01 cannot catch (Risk 2 covers it
partly). Risk 2 (validation rejects drift): mitigated by schema-validating tests, but those tests use fixtures carrying
a separate `age`/`date` key the real pipeline never produces — the mitigation masks real defect B1. Risk 3 (Markdown
drift): byte-for-byte assertion (R3) works. Risk 4 (FastMCP cap): `uv.lock` pin keeps CI in range; works.
