## Impl review · phase 01 · contract · round 1

Lens: the contract. Reviewed only `git diff b67aaef..2cb984d` against R7/R8 (and the R6/R3/D5/D6 promises the phase Tasks invoke), the plan Decisions, and the phase Tasks. I ran the suite and the `AGENTS.md` checks locally, and reproduced the R7 dependency scenarios with the CI/Docker-pinned uv (0.13.5), not just the local uv (0.9.4).

Headline: every gate is green (`pytest` 205 passed / 4 deselected; `ruff check`, `ruff format --check`, `mypy`, `sync_agents.py --check` all pass), the kit is pinned to the tagged v0.4.0 in `pyproject.toml` and `uv.lock`, and the shipped default is held at eager by a deterministic config override with an enforcing test. Two contract issues remain: the `MCP_TOOL_DISCOVERY` env precedence — the designated public-contract opt-out and the *only* rollback the plan names — is implemented but has **no test that exercises it** (Major), and the R8 "dynamic is the default" half plus `get_instructions` are not met in this phase (sanctioned, intentional, documented). No Blocker.

Verification performed (evidence):
- `uv sync --locked` clean under local uv 0.9.4.
- `uv lock --locked` clean under **uv 0.13.5** (the pin in `.github/workflows/ci-gate.yml:32` and `Dockerfile:40`) → the `uv.lock` `revision` 5→3 downgrade in this diff does **not** break CI/Docker `uv sync --locked`; `EXIT=0`.
- Direct-vs-proxied probe through the kit app: `full_web_search` returns the scalar wrap `{"result": "<markdown>", ...}` and the proxied `call_tool` result is byte-identical to the direct call (no `{"result": {"result": …}}` double-wrap). `search_tools` entry `outputSchema` == eager tool `.output_schema` (both the scalar-wrap schema with `x-fastmcp-wrap-result: true`).
- Installed kit re-confirmed: `mcp_service_kit/config.py:116-122` (`tool_discovery` default `"dynamic"`, reads `MCP_TOOL_DISCOVERY`); `mcp_service_kit/server.py:221,255,273-277,280` (discovery transform, `get_instructions` gated on `has_detailed`, `OutputValidationMiddleware` wired by `create_mcp_app`); `mcp_service_kit/server.py:136-145,220` (`instructions` default `None` → this server never sets detailed instructions).

---

### 1. Promise ledger (enforcing code + test that fails without it)

**R7 · pin the contract-capable kit exactly; reuse its mechanisms**
- Pin: `pyproject.toml:36` (`mcp-service-kit @ git+…@v0.4.0`); `uv.lock` `source = { git = "…?rev=v0.4.0#a90a076f…" }`. Enforces the pin.
- "reuse discovery/dispatch/validation/error handling, no parallel mechanism": `server.py:63-76` adds no `create_mcp_app` override; discovery + validation come from kit `server.py:230,273-280`. Nothing in the repo re-implements them (`grep` finds no other discovery code). Enforces reuse.
- Scenario "fresh `uv sync --locked` → runs on v0.4.0": verified clean under both uv 0.9.4 and CI's 0.13.5. Enforcing test (behavioral): `tests/test_discovery_contract.py:65-71` (`test_dynamic_mode_hides_catalog_behind_search_and_call`) — on kit v0.2.1 there is no `search_tools`/`call_tool` transform, so this fails. No direct version-string assertion test exists (Nit-5).

**R8 · dynamic default with an eager opt-out**
- Shipped-default-is-eager: `config.py:45-55` (`_default_server_config`) + `config.py:65` (`default_factory`). Enforcing test: `tests/test_discovery_contract.py:73-76` (`test_default_shipped_discovery_is_eager_for_this_release`) fails if the default is dynamic.
- Dynamic still works (capability): `tests/test_discovery_contract.py:55-62,65-71,78-101` build the kit app forced to `dynamic`. Would fail if the kit didn't install the transform.
- Eager opt-out via `MCP_TOOL_DISCOVERY` env: `config.py:53` (if env set → `BaseServerConfig()` reads it, `mcp_service_kit/config.py:96,116`). **No test sets the env var** → the `return BaseServerConfig()` branch (`config.py:55`) is never run by the suite. See Major-1.
- R8 scenario 1 ("no setting → sees `search_tools`/`call_tool`/`get_instructions`"): **not met in phase 01** — no setting yields eager (three tools). Intentional transitional pin; see Nit-1. `get_instructions` is never advertised at all (server sets no `instructions`; kit gates it on `has_detailed`, `mcp_service_kit/server.py:255`) — see Nit-2.

**R6 · contracts/results match across modes/transports; proxied never re-wraps (cited by Tasks 1.3/3.1)**
- content + structuredContent equality, no double-wrap: `tests/test_discovery_contract.py:92-101` (`test_proxied_call_equals_direct_call`). Probe confirms equality on `{"result": …}`, no re-wrap. Enforced.
- outputSchema parity dynamic↔eager: `tests/test_discovery_contract.py:78-90` (line 88). Enforced.
- "over both transports": automated tests use the in-memory `Client`/ASGI `TestClient` only; **stdio is not covered by any test** (manual demo only). See Nit-3.
- "never re-wraps an **object** result": no object result exists yet (scalar `-> str` → `{"result": …}`), so the object-re-wrap bug is unobservable this phase. See Nit-4.

**R3 · Markdown preserved byte-for-byte, no assertion changes (Task 1.2)**
- `tool.py:70-88,110-124,144-145` text building is untouched by the diff; `tests/test_tools.py` is absent from the diff (assertions unchanged, e.g. `:120-124,159-162`) and passes. Enforced.

**D6 · pin tagged v0.4.0 in pyproject + uv.lock; fastmcp stays in kit cap `>=4.1.3,<4.3`**
- Enforced by `pyproject.toml:36` + `uv.lock`; resolved `fastmcp` is 4.1.4 (in range), kit cap present in `uv.lock` deps. Enforcing test: `uv sync --locked`/`uv lock --locked` (no automated repo test; Nit-5/Nit-6).

**D5 · adopt kit dynamic default; kit refuses reserved-name collisions; none collide**
- Reserved-name refusal is kit-side (`mcp_service_kit/discovery.py:129-188`), active only in dynamic mode (`server.py:226-235,279-280`). Tool names (`tool.py:45,92,128`) don't collide with `search_tools`/`call_tool`/`get_instructions`. The dynamic test's `Client(...)` connect runs the lifespan → would catch a collision. "keep eager tested" → `test_default_shipped_discovery_is_eager_for_this_release`. "ship with dynamic" deliberately deferred to phase 02 (Nit-1).

**Task 2.1 · per-tool `description` carries `instructions*.md`; bootstrap must not contradict**
- `tool.py:44` `@docstring_from("instructions.md")` injects the file (4731 bytes) as the tool description (unchanged code path). The test asserts dynamic↔eager description parity (`:88`) and `len > 100` (`:91`), but never compares the text to `instructions.md` itself — see Nit-11. `bootstrap_instructions` only advertises `get_instructions` when `has_detailed` (`mcp_service_kit/discovery.py:114-118`), and this server has none, so bootstrap does not advertise a tool that doesn't exist → no contradiction. Acceptable.

---

### 2. Universal claims — each site checked

- R7 "reuse … rather than adding a parallel mechanism": the only discovery/validation code paths are kit-side (`grep` over `*.py` found no repo discovery code besides the config default). The single new repo mechanism is the eager-default override (`config.py:45-55`) — not a parallel discovery/dispatch/validation engine. Holds.
- R8 "still supports `MCP_TOOL_DISCOVERY=eager`" + "explicit env still wins": applies at `config.py:53` (env-present branch) and through the kit's `--tool-discovery` CLI → `os.environ` (`mcp_service_kit/server.py:518-519`) and `load_dotenv()` ordering (`mcp_service_kit/server.py:576-580`). Code is correct by trace, but the env-present branch is exercised **nowhere** → Major-1.
- R6 "identical … over **both transports**" and "across modes": eager↔dynamic automated; eager↔dynamic for direct-vs-proxied automated; stdio vs Streamable HTTP not automated → Nit-3.
- D5/D6 "**the** tagged release … recorded in pyproject.toml and uv.lock": both recorded; verified `uv sync --locked` honors it under CI's uv. Holds.

### 3. Observability of promises

- Eager shipped default — observable (config test).
- Dynamic capability / dispatch / parity — observable (kit-server tests + probe).
- **Env `MCP_TOOL_DISCOVERY` precedence — NOT observable: no test sets the env, so a regression that hard-codes eager (ignoring the operator's opt-out/rollback) or drops the eager override (flipping `:main` early) would not fail any test.** → Major-1.
- "both transports" — not observable in automation (manual demo only). → Nit-3.
- Object-result no-re-wrap — not observable in phase 01 (no object results). → Nit-4.
- `get_instructions` presence — observable as *absent*; its absence is asserted-by-consequence (the dynamic test asserts only `search_tools`/`call_tool`), matching the documented phase-01 finding. → Nit-2.

### 4. Reuse & placement

- `_default_server_config` (`config.py:45-55`): no pre-existing repo equivalent (`grep` confirms the old `default_factory=BaseServerConfig` was the sole prior mechanism). Placement correct (config module). No duplication.
- `tests/test_discovery_contract.py::FakeService` (`:8-52`) duplicates `tests/test_tools.py::FakeService` (`:8-72`) with a reduced result shape. Acceptable test-local fake, but two near-copies → Nit-8.
- `tests/test_discovery_contract.py::test_health_reports_version_over_kit_http_app` (`:103-110`) overlaps `tests/test_server.py::test_health_reports_installed_version` (`:10-16`). It does add coverage the old test lacks (health over the **kit** `create_mcp_app`, not a bare `FastMCP("test")`), which Task 2.1/2.2 asked for; but the overlap and the placement of a `/health` test inside a "discovery contract" file are minor → Nit-8/Nit-9.

---

### Findings

**MAJOR-1 — Public-contract opt-out / designated rollback (`MCP_TOOL_DISCOVERY`) is unexercised.**
- Severity: Major (public-contract + rollback surface; also an architecture touch: this diff introduces the repo-side discovery-default override on top of the kit's new default).
- Location: `config.py:45-55` (the `return BaseServerConfig()` env-present branch at `:55`) reached only via `config.py:65`; not covered by any test in `tests/`.
- Requirement/decision: R8 ("still supports `MCP_TOOL_DISCOVERY=eager`"), plan Rollout ("The one safe rollback after 01 and 02 are shipped is the `MCP_TOOL_DISCOVERY=eager` config toggle"), D5.
- Failure scenario: a later change makes the eager override unconditional (drops the env check) → an operator/CI running `MCP_TOOL_DISCOVERY=dynamic` (the whole point of phase 02) is silently ignored, and after phase 02 the named rollback `MCP_TOOL_DISCOVERY=eager` silently fails to restore the old catalog; conversely, dropping the eager override flips `:main` to dynamic before `structuredContent` lands — the exact plan Risk ("a phase-01-only merge would flip discovery on `:main` before phase 02's benefit"). Either regression ships green: `test_default_shipped_discovery_is_eager_for_this_release` never sets the env var, so the `config.py:55` branch is dead in the suite. The real startup path (`create_main_with_modes` → `load_dotenv()` → `apply_cli_args_to_environment` → `AppConfig()`, `mcp_service_kit/server.py:576-583`) is likewise never run by a test; only the in-process default is.
- Evidence: `config.py:53` (`os.environ.get("MCP_TOOL_DISCOVERY") is None`); grep of `*.py` shows no test sets `MCP_TOOL_DISCOVERY`; kit reads it at `mcp_service_kit/config.py:96,116`.
- Exposing test: missing. Add `monkeypatch.setenv("MCP_TOOL_DISCOVERY", "dynamic")` → assert `AppConfig().server.tool_discovery == "dynamic"`, and `="eager"` → `"eager"`, plus an unset case asserting `"eager"` (monkeypatch.delenv for isolation).

**NIT-1** — R8's "server defaults to dynamic" is intentionally **not** met in phase 01: the shipped default is eager (`config.py:53-55`), sanctioned by plan Rollout and the phase Goal ("shipped discovery default stays eager… phase 02 flips it"); only the eager half + dynamic capability land here, so R8 is fully satisfied only after phase 02.

**NIT-2** — `get_instructions` is never advertised (server sets no `instructions`; kit registers it only when `has_detailed`, `mcp_service_kit/server.py:255`), so R8 scenario 1's `search_tools/call_tool/get_instructions` triple is literally unmet even in dynamic mode; this is an accurate, documented phase-01 finding and `bootstrap_instructions` correctly omits it (`mcp_service_kit/discovery.py:114-118`) → no client is misled. Acceptable.

**NIT-3** — R6 "over both transports" is not observable in automation: the new tests use the in-memory `Client` and ASGI `TestClient` (`test_discovery_contract.py`), not stdio; stdio is only the manual demo (`docs/demos/2026-12-16-kit-upgrade/README.md`). Acceptable — the protocol-level matrix is phase 03.

**NIT-4** — R6/D2 "proxied never re-wraps an **object** result" is unobservable this phase: tools still return `-> str`, so results are the scalar wrap `{"result": …}` (probe: direct==proxied, no double-wrap). The real object-re-wrap guard only becomes exercisable when phase 02 emits object `structuredContent`. Acceptable for a no-structured-output phase.

**NIT-5** — No test asserts the kit version is `0.4.0` by string; R7 is covered only behaviorally (`test_dynamic_mode_…` fails on a kit lacking the transform) plus the `pyproject.toml`/`uv.lock` pins. Optional: a one-line `importlib.metadata` version assert would make the pin explicit and self-documenting.

**NIT-6** — `uv.lock` `revision` is downgraded 5→3 (`uv.lock:2`), i.e. regenerated by a uv older than the project/CI pin. Verified safe: `uv lock --locked` is `EXIT=0` under uv 0.13.5, so CI (`ci.yml:24`, `ci-gate.yml:50/63/75`) and Docker (`Dockerfile:51,60`) `uv sync --locked` are unaffected; flagged as tool-version drift only (regenerate the lock with the pinned uv to avoid future churn).

**NIT-7** — `test_default_shipped_discovery_is_eager_for_this_release` (`test_discovery_contract.py:73-76`) reads ambient env through `AppConfig()`; if a shell/CI job ever exports `MCP_TOOL_DISCOVERY`, it fails spuriously. Wrap with `monkeypatch.delenv("MCP_TOOL_DISCOVERY", raising=False)`.

**NIT-8** — Test duplication: `test_discovery_contract.py::FakeService` (`:8-52`) largely re-implements `test_tools.py::FakeService` (`:8-72`), and `test_health_reports_version_over_kit_http_app` (`:103-110`) overlaps `test_server.py::test_health_reports_installed_version` (`:10-16`). The health-over-kit-app variant does add the `create_mcp_app` path Task 2.2 asked for, so it isn't pure duplication, but a shared fixture/helper would reduce copies.

**NIT-9** — Placement: a `/health` check (`test_discovery_contract.py:103-110`) lives in a file scoped to the *discovery* contract; it belongs in `test_server.py` (where the sibling health/version tests are).

**NIT-10** — `_default_server_config` decides precedence by reading `os.environ` directly (`config.py:53`), relying on `create_main_with_modes` running `load_dotenv()`/`apply_cli_args_to_environment()` before `config_factory()`. Correct by trace, but see Major-1 — the ordering-coupled behavior is untested at the real CLI path.

**NIT-11** — Task 2.1's verify "an assertion reads a tool description in dynamic mode and matches `instructions.md`" is met only indirectly: `test_discovery_contract.py:88,91` assert dynamic↔eager description parity and `len > 100`, never comparing the text to `instructions*.md` content, so "carries the `instructions*.md` text" isn't pinned to that file. Acceptable because `tool.py:44` `@docstring_from` is unchanged code, but a direct equality against the loaded instruction text would actually enforce the task.
