---
phase: 1
title: Safe DDGS defaults, wrapper normalization and 202 retries
status: draft
branch: null
base: null
delivers: [R1, R2, R3, R4]
design_review: { status: none, rounds: 0, last: null }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 01 · Safe DDGS defaults, wrapper normalization and 202 retries

## Goal

Unset `DDGS_BACKEND` produces usable web results through direct-URL backends, DDGS protocol-relative
redirect URLs normalize and resolve, rate-limited engines get a bounded third attempt, and docs,
changelog and evidence match the behavior.

## Tasks

### 1. Implementation and configuration

- [ ] 1.1 Make `WebSearchConfig.ddgs_backend` optional (`None` when unset) and resolve defaults in
  `DdgsEngine`: web uses `startpage,yahoo`, other sources use `auto`, explicit values pass through
  verbatim (R1, D1). Verify: new tests assert the three backend selection cases and update
  `tests/test_service.py` wiring expectations.
- [ ] 1.2 Normalize protocol-relative DDGS result URLs in `convert_ddgs_result` using the existing
  `https:` rule for every method (R2, D2). Verify: conversion tests cover `//...` and direct URLs,
  plus a resolver test showing the normalized `uddg` wrapper resolves to its public target.
- [ ] 1.3 Raise `RETRY_MAX_ATTEMPTS` from 2 to 3 in `features/web_search/service.py` without changing
  delay caps, `Retry-After` or deadline behavior (R3, D3). Verify: update
  `test_retries_stop_at_max_attempts_for_shared_provider_failures`, add a two-failures-then-success
  test for HTTP 202, and keep the deadline/Retry-After tests passing.
- [ ] 1.4 Update `README.md`, `.env.example`, `config.py` help text and `CHANGELOG.md` Unreleased;
  add a `docs/decision-log.md` row for the configuration-default decision (R4). Verify: docs match
  `DdgsEngine` behavior and contract/example tests stay green.

### 2. Verification and close

- [ ] 1.5 Run the project checks and a live HTTP MCP check after building the branch image; record
  safe observations in `docs/demos/2026-12-19-search-engine-recovery/README.md` (R1, R2, R3; manual
  check required for live search behavior). Verify: checks pass, live search returns DDGS rows (or
  documented partial outcomes) with no relative URLs, and the demo record states machine/versions/
  commands/observations.
