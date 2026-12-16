---
phase: 1
title: Upgrade Service Kit to the contract release
status: draft
branch: null
base: null
delivers: [R7, R8]
design_review: { status: changes-requested, rounds: 1, last: 2026-12-16 }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 01 · Upgrade Service Kit to the contract release

## Goal

The server runs on Service Kit v0.4.0 with the tools still returning Markdown (no typed models yet), the
whole suite passes, and the discovery-default change is recorded. This isolates the migration risk before
phase 02 adds output schemas, and it is where the kit-v0.4.0 behaviors assumed in `notes.md#d5` get confirmed
against the installed source.

## Tasks

### 1. Pin and prove the upgrade

- [ ] 1.1 Pin `mcp-service-kit @ git+...@v0.4.0` in `pyproject.toml`, regenerate `uv.lock`, confirm the server
      starts and `/health` responds, and confirm `fastmcp` resolves inside the kit's `>=4.1.3,<4.3` cap.
      (R7, D6) Verify: `uv sync --locked && uv run mcp-mixsearch --mode stdio` imports clean.
- [ ] 1.2 Keep the existing `tests/test_tools.py` behavior tests passing as-is: they build a bare
      `FastMCP("test")` and index the three tools directly, which stays eager regardless of the kit toggle, so
      add no toggle there and change no assertion. (R8) Verify: `uv run pytest tests/test_tools.py` green.
- [ ] 1.3 Add a kit-server dynamic test that builds the discovery surface the kit installs —
      `MixSearchServer(...).create_mcp_app()` with an in-process fake `WebSearchService` (mirror the fixtures in
      `tests/test_server.py` and `tests/test_tools.py`) — and, in dynamic mode, discovers `full_web_search` by
      exact name via `search_tools`, calls it through `call_tool`, and asserts the proxied `content` and
      `structuredContent` are identical to an eager-mode direct call, with no `{"result": …}` re-wrap.
      (R6, R8) Verify: the new test passes in dynamic mode and shows proxied == direct, unwrapped.

### 2. Confirm the kit-v0.4.0 contract surface

- [ ] 2.1 Using the same kit-server app, confirm dynamic mode advertises `search_tools`/`call_tool`/`get_
      instructions`, per-tool `description` still carries the `instructions*.md` text, and server instructions
      reach the client via `get_instructions` without `bootstrap_instructions()` contradicting it; note any gap
      in `notes.md`. (D5) Verify: an assertion reads a tool description in dynamic mode and matches `instructions.md`.

### 3. Record and gate

- [ ] 3.1 Run the manual check on stdio and Streamable HTTP in eager and dynamic modes against a live search,
      record it in `docs/demos/<date>-kit-upgrade/README.md`, and add a `BREAKING` `Unreleased` `CHANGELOG.md`
      entry for the discovery default plus the pinned kit version. (R6, R8) Verify: demo README lists machine,
      versions, commands, observed results; full `AGENTS.md` checks pass.

## Rollout

Lands as its own PR. After it ships, the safe rollback of the discovery change is the `MCP_TOOL_DISCOVERY=eager`
env toggle (no code); the kit version itself is not independently rollback-able once phase 02 typed output
lands, because that output relies on the v0.4.0 validator.
