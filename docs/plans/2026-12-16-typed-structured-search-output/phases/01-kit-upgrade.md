---
phase: 1
title: Upgrade Service Kit to the contract release
status: draft
branch: null
base: null
delivers: [R6, R7, R8]
design_review: { status: none, rounds: 0, last: null }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 01 · Upgrade Service Kit to the contract release

## Goal

The server runs on Service Kit v0.4.0 with the tools still returning Markdown (no typed models yet), the
whole suite passes in both discovery modes, and the discovery-default change is recorded. This isolates the
migration risk before phase 02 adds output schemas.

## Tasks

### 1. Pin and prove the upgrade

- [ ] 1.1 Pin `mcp-service-kit @ git+...@v0.4.0` in `pyproject.toml`, regenerate `uv.lock`, and confirm the
      server starts and `/health` responds. (R7, D6) Verify: `uv sync --locked && uv run mcp-mixsearch
      --mode stdio` imports clean; `fastmcp` resolves inside the kit's `>=4.1.3,<4.3` cap.
- [ ] 1.2 Make existing tests discovery-agnostic: where they index the three tools from `list_tools`, run
      them under `MCP_TOOL_DISCOVERY=eager`; keep every prior assertion passing unchanged. (R8) Verify:
      `uv run pytest` green with no behavior changes to the tools.
- [ ] 1.3 Add a dynamic-mode smoke test that discovers a tool by exact name via `search_tools` and calls it
      through `call_tool`, asserting the proxied result equals the direct call's. (R6, R8) Verify: the new
      test passes and shows identical `content`/`structuredContent` for a direct and a proxied call.

### 2. Verify the dynamic-mode contract surface

- [ ] 2.1 Confirm detailed per-tool instructions still reach clients in both modes (tool `description` in the
      `search_tools` entry; server text via `get_instructions`) and that `bootstrap_instructions()` does not
      contradict `instructions*.md`; note any gap in `notes.md`. (D5) Verify: an assertion reads a tool's
      description in dynamic mode and matches the `instructions.md` text.

### 3. Record and gate

- [ ] 3.1 Run the manual check on stdio and Streamable HTTP in eager and dynamic modes against a live
      search, record it in `docs/demos/<date>-kit-upgrade/README.md`, and add a `BREAKING` `Unreleased`
      entry in `CHANGELOG.md` for the discovery default plus the pinned kit version. (R6) Verify: demo README
      lists machine, versions, commands, observed results; full `AGENTS.md` checks pass.

## Rollout

Lands as its own PR before phase 02. Revert is the whole PR. A deployment that needs today's catalog can set
`MCP_TOOL_DISCOVERY=eager` without code changes.
