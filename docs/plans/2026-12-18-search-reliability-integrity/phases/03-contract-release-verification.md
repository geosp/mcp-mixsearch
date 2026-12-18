---
phase: 3
title: Contract release 4.0.0, verification and live repeat research
status: draft
branch: null
base: null
delivers: [R9, R10]
design_review: { status: none, rounds: 0, last: null }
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
  `docs/examples/tool-contract-examples.json`, `README.md` and instructions for new fields/codes,
  request ID, content representation and fallback semantics (R9, D7). Verify: all doc-example tests
  and schema validations pass.
- [ ] 3.3 Record deployed image digest/version, dependencies, engine configuration (no secrets), machine
  and commit in `docs/demos/2026-12-18-search-reliability-integrity/README.md` (R10). Verify: record
  contains every required field and no secrets/raw tokens.

### 2. Verification and live repeat

- [ ] 3.4 Audit deterministic coverage against every issue #30 finding/supplemental criterion (total
  failure, partial, fallback decisions, relative redirects, duplicate URLs, merged snippets, blocked
  extraction, dates, truncation, JSON/text content type, retries/deadlines, request ID/stage logs,
  direct/dynamic protocol); add missing tests and run the project checks from a clean checkout
  (`uv sync --locked`, ruff check/format, mypy, pytest, `sync_agents.py --check`) (R9). Verify: all
  checks pass and the finding-to-fixture map is recorded in notes/demo.
- [ ] 3.5 Repeat the original research queries where practical against the 4.0.0 build (HTTP MCP,
  direct and dynamic discovery), recording before/after outcomes, latency, blocked/JSON/redirect/date
  behavior and rate-limit/limitations; do not commit raw provider tokens or make CI depend on live
  results (R10). Verify: observations and limitations are in the demo record and tests stay offline.

## Rollout

Same feature branch/PR release flow as plan Rollout; owner tags `v4.0.0` after merge. Manual live check
is evidence only and not a CI gate.
