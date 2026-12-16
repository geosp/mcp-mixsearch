---
phase: 1
title: Upgrade Service Kit to the contract release
status: done
branch: feat/26-typed-structured-output
base: b67aaefdc9d7fb3aae4f6bed4ea89c499ca3c23d
delivers: [R7, R8]
design_review: { status: passed, rounds: 2, last: 2026-12-16 }
impl_review: { status: passed, rounds: 1, last: 2026-12-16 }
approved: 2026-12-16
---

# Phase 01 · Upgrade Service Kit to the contract release

## Goal

The server runs on Service Kit v0.4.0 with the tools still returning Markdown (no typed models yet), the
whole suite passes, and the kit-v0.4.0 behaviors assumed in `notes.md#d5` are confirmed against the installed
source. The shipped discovery default stays **eager** in this phase (a transitional pin) so the auto-published
`:main` image behaves as today; phase 02 flips it to dynamic with the structured benefit.

## Tasks

### 1. Pin and prove the upgrade

- [x] 1.1 Pin `mcp-service-kit @ git+...@v0.4.0` in `pyproject.toml`, regenerate `uv.lock`, and confirm
      `fastmcp` resolves inside the kit's `>=4.1.3,<4.3` cap. Set the shipped discovery default to **eager**
      (via the app/server config so it is deterministic, not relying on ambient env), so `:main` behavior is
      unchanged from today. (R7, R8, D5) Verify: `uv sync --locked` clean; a default-initialized server shows
      the eager catalog.
- [x] 1.2 Keep the existing `tests/test_tools.py` behavior tests passing as-is: they build a bare
      `FastMCP("test")` and index the three tools directly, which stays eager, so change no assertion there.
      (R8) Verify: `uv run pytest tests/test_tools.py` green.
- [x] 1.3 Add a kit-server dynamic test that builds the discovery surface the kit installs —
      `MixSearchServer(...).create_mcp_app()` with an in-process fake `WebSearchService` (mirror the fixtures in
      `tests/test_server.py` and `tests/test_tools.py`), with discovery forced to dynamic for the test —
      discovers `full_web_search` by exact name via `search_tools`, calls it through `call_tool`, and asserts
      the proxied `content` and `structuredContent` match an eager-mode direct call with no `{"result": …}`
      re-wrap. (R6, R8) Verify: the new test passes and shows proxied == direct, unwrapped.

### 2. Confirm the kit-v0.4.0 contract surface

- [x] 2.1 Using the kit-server app (discovery forced to dynamic), confirm it advertises
      `search_tools`/`call_tool`/`get_instructions`, per-tool `description` still carries the `instructions*.md`
      text, and server instructions reach the client via `get_instructions` without `bootstrap_instructions()`
      contradicting it; note any gap in `notes.md`. (D5) Verify: an assertion reads a tool description in
      dynamic mode and matches `instructions.md`.
- [x] 2.2 Confirm the eager-shipped-default and the `/health` route over HTTP via the kit HTTP app (as
      `tests/test_server.py` does), not the stdio import check. (R7) Verify: `uv run pytest tests/test_server.py`
      green and `MCP_TRANSPORT=http` server answers `/health`.

### 3. Record and gate

- [x] 3.1 Run the manual check on stdio and Streamable HTTP in eager and dynamic modes against a live search,
      record it in `docs/demos/<date>-kit-upgrade/README.md`, and add a `CHANGELOG.md` `Unreleased` entry noting
      the kit v0.4.0 pin and that dynamic discovery arrives in the next release (default stays eager here).
      (R6, R8) Verify: demo README lists machine, versions, commands, observed results; full `AGENTS.md` checks
      pass.

> Finding during implementation: this server sets no server-level instructions, so the kit does not add
> `get_instructions` — dynamic mode advertises only `search_tools` and `call_tool`, and detailed per-tool
> text reaches clients via each tool's `description` (verified in `tests/test_discovery_contract.py`).
> Phase 02's protocol test will not assert a `get_instructions` tool.

## Rollout

Lands as its own PR; the shipped discovery default stays eager, so the auto-published `:main`/`latest` image
does not carry the breaking change yet. The dynamic default flips in phase 02 alongside `structuredContent`.
