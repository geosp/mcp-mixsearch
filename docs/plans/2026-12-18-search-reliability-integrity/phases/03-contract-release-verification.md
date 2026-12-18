---
phase: 3
title: Contract release 4.0.0, verification and live repeat research
status: draft
branch: null
base: null
delivers: [R9, R10]
design_review: { status: passed, rounds: 1, last: 2026-12-18 }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 03 · Contract release 4.0.0, verification and live repeat research

## Goal

The repository reflects the breaking 4.0.0 contract consistently (version, changelog, contract and
migration docs, examples, tests), deterministic verification maps every issue finding to a test, and
a manual live repeat check records before/after evidence and limitations without CI network dependency.

## Tasks

### 1. Release packaging and documentation

- [ ] 3.1 Bump `pyproject.toml`/`uv.lock` to 4.0.0, update version assertions and date the 4.0.0
  changelog section; confirm Service Kit stays 0.4.1 or record a linked kit issue (R9, D7).
  Verify: fresh locked sync reports 4.0.0; version tests pass.
- [ ] 3.2 Finish `docs/tool-contract.md`, `docs/compatibility.md` (3.0.0 → 4.0.0 migration),
  `docs/examples/tool-contract-examples.json`, `README.md` and instructions for new fields/codes
  (`fallback`, `request_id`, `error_code`, `retryable`, `upstream_status`, `blocked`,
  `extraction_blocked`), diagnostics footers, JSON/text representation and result_count/fallback
  semantics (R9, D7). Verify: all doc-example tests and schema validations pass.

### 2. Verification and live repeat

- [ ] 3.3 Record `Result`, `Machine`, `Versions` (commit, image digest/tag, dependencies, engine config
  without secrets), `Who ran it`, exact sanitized `Commands` in
  `docs/demos/2026-12-18-search-reliability-integrity/README.md` (R10). Verify: record contains every
  demo-format field and no secrets/raw tokens.
- [ ] 3.4 Audit deterministic coverage against every issue #30 finding/supplemental criterion (total
  failure, partial, fallback decisions, relative redirects, duplicates, merged snippets, blocked
  extraction, dates, truncation, JSON/text content type, retries/deadlines, request ID/stage logs,
  direct/dynamic protocol); add missing tests and run project checks from a clean checkout
  (`uv sync --locked`, `ruff check .`, `ruff format --check`, `mypy`, `pytest`,
  `sync_agents.py --check`) (R9). Verify: all checks pass and finding-to-fixture map is recorded.
- [ ] 3.5 Repeat the original issue research queries where safe (sanitized equivalents, no
  secrets/private data) against the 4.0.0 build (HTTP MCP, direct and dynamic discovery), recording
  before/after outcomes, latency, blocked/JSON/redirect/date behavior and rate-limit/limitations in the
  demo; keep CI offline (R10). Verify: observations/limitations are in the demo and tests stay offline.
- [ ] 3.6 Update `docs/decision-log.md` with the project-wide 4.0.0 decision, create
  `docs/adrs/0005-*.md` with `supersedes: ADR-0004` at plan close without editing ADR-0004, update
  `docs/adrs/README.md` and update `AGENTS.md` active-plan/status text when the plan closes (R9, D9).
  Verify: decision log/ADR/AGENTS changes are present and consistent.

## Rollout

Same feature branch/PR release flow as plan Rollout; owner tags `v4.0.0` after merge. The manual live
check is evidence only and not a CI gate.
