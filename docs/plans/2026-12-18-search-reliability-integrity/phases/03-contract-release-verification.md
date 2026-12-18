---
phase: 3
title: Contract release 4.0.0, verification and live repeat research
status: done
branch: feat/30-search-reliability-integrity
base: efca0317b8b8f4ab9ea1c1040ba32758a492bc27
delivers: [R9, R10]
design_review: { status: passed, rounds: 2, last: 2026-12-18 }
impl_review: { status: passed, rounds: 1, last: 2026-12-18 }
approved: 2026-12-18
---

# Phase 03 · Contract release 4.0.0, verification and live repeat research

## Goal

The repository reflects the breaking 4.0.0 contract consistently (version, changelog, contract and
migration docs, examples, tests), deterministic verification maps every issue finding to a test, and
a manual live repeat check records before/after evidence and limitations without CI network dependency.

## Tasks

### 1. Release packaging and documentation

- [x] 3.1 Bump `pyproject.toml`/`uv.lock` to 4.0.0, update version assertions and date the 4.0.0
  changelog section; confirm Service Kit stays 0.4.1 or record a linked kit issue (R9, D7).
  Verify: fresh locked sync reports 4.0.0; version tests pass.
- [x] 3.2 Finish `docs/tool-contract.md`, `docs/compatibility.md` (3.0.0 → 4.0.0 migration),
  `docs/examples/tool-contract-examples.json`, `README.md` and instructions for new fields/codes
  (`fallback`, `request_id`, `error_code`, `retryable`, `upstream_status`, `blocked`,
  `extraction_blocked`, `fetch_failed`, `timeout`, `extraction_failed`), diagnostics footers,
  JSON/text/XML/binary/missing media-type rules, result_count/fallback semantics and date provenance
  (R9, D7). Verify: all doc-example tests and schema validations pass.

### 2. Verification and live repeat

- [x] 3.3 Record `Result`, `Machine`, `Versions` (commit, image digest/tag, dependencies, engine config
  without secrets), `Who ran it` and exact sanitized `Commands` in
  `docs/demos/2026-12-18-search-reliability-integrity/README.md` (R10). Verify: record contains every
  demo-format field and no secrets/raw tokens.
- [x] 3.4 Audit deterministic coverage against every issue #30 finding/supplemental criterion (total
  failure, partial, fallback decisions, relative redirects, duplicate URLs, merged snippets, blocked
  extraction, dates, truncation, JSON/text/XML/binary/missing content types, retries/Retry-After/deadline,
  request ID/result_index stage logs, primp/ddgs suppression, direct/dynamic protocol); add missing tests
  and run project checks from a clean checkout (`uv sync --locked`, `ruff check .`,
  `ruff format --check`, `mypy`, `pytest`, `sync_agents.py --check`) (R9). Verify: all checks pass and
  finding-to-fixture map is recorded.
- [x] 3.5 Repeat issue-recorded research queries verbatim where safe, or documented sanitized
  equivalents when needed, against the 4.0.0 build (HTTP MCP, direct and dynamic discovery); record
  before/after outcomes, latency, blocked/JSON/redirect/date behavior and rate-limit/limitations in the
  demo; keep CI offline (R10). Verify: observations/limitations in demo and tests stay offline.
- [x] 3.6 Update `docs/decision-log.md` with the 4.0.0 decision, create `docs/adrs/0005-*.md` with
  `supersedes: ADR-0004` at plan close without editing ADR-0004, update `docs/adrs/README.md`, and update
  `AGENTS.md` active-plan/status text when the plan closes (R9, D9). Verify: decision log/ADR/AGENTS
  changes are present and consistent.

## Rollout

Same feature branch/PR release flow as plan Rollout; owner tags `v4.0.0` after merge. Deploy server
4.0.0 first or with a dual-shape/tolerant consumer schema; strict-4.0 consumers never precede the
server. The manual live check is evidence only and not a CI gate.
