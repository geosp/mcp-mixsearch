## Impl review · phase 01 · failure · round 1

**Lens:** failure / resume — what happens when the code stops partway and runs again.
**Scope:** `git diff b67aaef..2cb984d` only. Deliverables judged: R7, R8, plan Decisions (D5, D6), phase Tasks 1.1–3.1.
**Read-only:** no repo file touched except this report.

### 1. Long-running units in the diff

The diff adds **no production long-running unit**: no `async` tool, no batch loop, no queue, no persistence, no retry wrapper. The only new runtime code is `_default_server_config()` (config.py:45-55), which is synchronous and has no `await`, no I/O and no side effect beyond reading `os.environ`.

The only side-effect-bearing sequence the change actually participates in is **process startup**, which is the correct "stop partway and run again" analogue for a config decision + dependency pin. Production runs go through `main = create_main_with_modes(...)` (server.py:79-85), whose `main()` order is:

1. `parser.parse_args()` (kit server.py:570)
2. `load_dotenv()` (kit server.py:577) — populates `os.environ` from `.env`; python-dotenv does **not** overwrite vars already in `os.environ`.
3. `apply_cli_args_to_environment(args)` (kit server.py:578; impl 500-523) — sets `os.environ["MCP_TOOL_DISCOVERY"]` only when `--tool-discovery` was given (518-519), so CLI overrides `.env`.
4. `config_factory()` → `AppConfig()` → `_default_server_config()` (config.py:65 default_factory, invoked at instance construction, not at import).
5. `create_mcp_app()` reads `self.config.tool_discovery` (kit server.py:221).

There is no "first save / last save / partial write" for steps 1–5: nothing is persisted. A crash at any step is recovered by simply restarting, and a restart rebuilds config deterministically from environment + CLI. No file, cache, queue or DB key is read or written.

### 2. Resume / partial-write / prior-run-under-same-key / cancellation / overlap

- **Persisted state:** none. The diff introduces no storage, so there is no prior-run value under any key to read back, and no partial write to repair. **No findings for retry/resume/persistence.**
- **Cancellation / overlap:** each server is an independent OS process; the Docker `ENTRYPOINT ["mcp-mixsearch"]` runs the CLI (`main`), so two starts never share mutable state. **No findings.**
- **Environment as shared external state (the relevant "same key" here):** the override's decision depends on `os.environ["MCP_TOOL_DISCOVERY"]`, so a *re-run of the same binary under a different environment* yields a different discovery mode. This is intended and is analyzed below — it is correct on the production path.

### 3. The eager-override ↔ `load_dotenv` / CLI ordering interaction (the flagged risk) — verdict: sound

The prompt's concern is that `_default_server_config()` reads `os.environ` directly rather than through pydantic-settings, so it could disagree with what the kit actually loads. It does **not** disagree on the production path, for two verified reasons:

1. **Ordering is correct.** `load_dotenv()` (server.py:577) and `apply_cli_args_to_environment()` (server.py:578) both run **before** `config_factory()` (server.py:580). So by the time the `os.environ.get("MCP_TOOL_DISCOVERY") is None` check (config.py:53) runs, both `.env` and CLI have populated `os.environ`. The check therefore sees exactly the value `BaseServerConfig()` would otherwise read.
2. **No hidden settings source.** `BaseServerConfig` has `env_prefix="MCP_"` and no `env_file` (kit config.py:96), and no `env_file` is set in `config.py` either — so pydantic-settings reads `MCP_TOOL_DISCOVERY` only from `os.environ`, the same place the override inspects. There is no separate dotenv source the override cannot see, which is the usual way such an override silently diverges.
3. **Late-bound default.** `default_factory=_default_server_config` (config.py:65) defers the `os.environ` read to `AppConfig()` construction (step 4, after dotenv/CLI), not to module import. A module-level default would have read env too early and forced eager over a real `dynamic`; the factory form avoids that.

Empirical confirmation against the venv (no network needed, config build is pure pydantic):
- unset → `AppConfig().server.tool_discovery == "eager"` (transitional default honored).
- `MCP_TOOL_DISCOVERY=dynamic` → `"dynamic"` (explicit env wins — matches the config.py:51 docstring claim).
- The eager catalog / dynamic catalog / `/health` behaviors are exercised in `tests/test_discovery_contract.py` and the manual matrix in `docs/demos/2026-12-16-kit-upgrade/README.md`.

So the headline failure hypothesis is a **no-finding**: the override is deterministic and consistent with the kit's load path on the CLI/Docker entrypoint, which is what the `:main` image runs.

### 4. Requirement checks (R7, R8) under this lens

- **R7 (exact pin, runs on v0.4.0, reuse kit mechanisms):** pin is `git+...@v0.4.0` (pyproject.toml), `uv.lock` records the git sha `a90a076...`; kit metadata caps `fastmcp>=4.1.3,<4.3` and `uv.lock` keeps `fastmcp 4.1.4` (uv.lock:591-592) in range; no parallel discovery/validation mechanism is added. Passes.
- **R8 (dynamic default + eager opt-out):** phase 01 deliberately ships **eager** as the transitional default, with the dynamic flip sequenced into phase 02 by the plan's *Rollout & rollback* and the phase Goal. This inverts R8's literal "defaults to dynamic" — but as an explicitly plan-authorized deviation, not a defect. The eager opt-out path works (env `MCP_TOOL_DISCOVERY=eager` honored via the override's `is None` branch), and dynamic remains reachable via env/CLI. See Nit N1.

### Findings

**F1 — Low — startup hard-fails on `MCP_TOOL_DISCOVERY=` (present-but-empty).**
- **Location:** `config.py:53-55` (`if os.environ.get("MCP_TOOL_DISCOVERY") is None` → else `BaseServerConfig()`).
- **Requirement:** R8 / config correctness (the "treat absence as eager" contract of the override).
- **Failure scenario:** An operator "clears" discovery with `MCP_TOOL_DISCOVERY=` (a `.env` line `MCP_TOOL_DISCOVERY=`, or `docker run -e MCP_TOOL_DISCOVERY=`). `os.environ.get(...)` returns `""`, which `is not None`, so the override takes the `BaseServerConfig()` branch; the non-Optional `tool_discovery` `Literal` (kit config.py:116-122) rejects `""` and the process exits 1 at config build — a crash-loop, not the promised eager default.
- **Evidence:** `MCP_TOOL_DISCOVERY= uv run python -c "from config import AppConfig; AppConfig().server.tool_discovery"` → `ValidationError: Input should be 'dynamic' or 'eager' [input_value='']`. (unset → `eager`, `dynamic` → `dynamic`, both correct.)
- **Notes / why only Low:** partly pre-existing — the plain kit default would also read `""` and fail identically, so the override does not introduce a new failure *class*; it only fails to absorb it. The boundary is drawn at `is None` instead of falsy, so the common "empty means use default" idiom is not covered. **No test exposes this** (no assertion in `tests/test_discovery_contract.py` for empty value).

### Nits (one line each)

- **N1 (Nit):** R8's literal "defaults to dynamic" is not met in phase 01 (shipped default is eager) — acceptable because the plan *Rollout & rollback* and the phase Goal explicitly sequence the dynamic flip into phase 02 to protect the auto-published `:main` image.
- **N2 (Nit):** `test_default_shipped_discovery_is_eager_for_this_release` (tests/test_discovery_contract.py:76) is not env-isolated — under an ambient `MCP_TOOL_DISCOVERY=dynamic` it fails spuriously (verified: assertion `-eager +dynamic`); use `monkeypatch.delenv("MCP_TOOL_DISCOVERY", raising=False)`.
- **N3 (Nit):** the override's second branch (`return BaseServerConfig()`, config.py:55 — "explicit env wins", the docstring promise at config.py:51) is never asserted by any test; only the eager branch is covered, so the env-override-wins behavior is unguarded against regression.
- **N4 (Nit):** `uv.lock` `revision` regressed `5 → 3` (uv.lock:2), i.e. the lock was regenerated with uv 0.9.4 while the `ci-ok` gate pins uv 0.13.5 (ci-gate.yml:32). I verified this does **not** break the gate: `uv lock --locked` tolerates any revision under `--locked` (tested revision 1 and 9 both pass with uv 0.9.4, no rewrite), so the gate's `uv sync --locked` is fine — but a future non-`--locked` `uv sync`/`uv lock` under a newer uv will bump the revision back, producing an unrelated diff. Non-idempotent across uv versions; cosmetic only.
- **N5 (Nit):** the override couples the "default" decision to `os.environ` already being populated, which only holds on the CLI/Docker path; any programmatic `AppConfig()` without the kit's `load_dotenv()` (e.g. the new tests) ignores a `.env`-provided `MCP_TOOL_DISCOVERY=dynamic` and forces eager. Intended here, but worth a comment so a later import-time `AppConfig()` consumer isn't surprised.
- **N6 (Nit, design scope):** dynamic mode advertises only `search_tools`/`call_tool`, not `get_instructions`, because `MixSearchServer` sets no server-level `instructions` (server.py has no `instructions` override → `has_detailed=False` at kit server.py:222,255). The phase 01 finding box documents this; it conflicts with the `notes.md`/task-2.1 wording that lists `get_instructions`. Out of the failure lens, flagged only because R8's "sees ... get_instructions" G/W cannot hold.

### Summary for the failure lens

There is nothing to fail-retry for the bulk of this phase: it is a dependency pin + a one-line config default + tests, with no persisted state, no queue, no loop, and no shared key — I confirmed that reasoning in §1–§2. The one genuinely risk-bearing interaction (the eager-default override vs `load_dotenv`/CLI ordering at startup) is **sound**: ordering (kit server.py:577-580), absence of any `env_file` settings source, and late-bound `default_factory` make the override consistent with the kit's own read path, verified empirically. The only concrete startup failure is F1 (empty-value crash-loop, Low, partly pre-existing, untested); the rest are Nits (test isolation, coverage, a cosmetic lockfile-revision downgrade that I confirmed does not fail the gate, and the plan-sanctioned R8 transitional deviation).
