---
phase: 1
title: Safe DDGS defaults and wrapper normalization
status: impl-reviewed
branch: feat/35-search-engine-recovery
base: b9421478e020c186419853ab7bb9a6c2ea08dfb0
delivers: [R1, R2, R3]
design_review: { status: passed, rounds: 1, last: 2026-12-19 }
impl_review: { status: passed, rounds: 1, last: 2026-12-19 }
approved: 2026-12-19
---

# Phase 01 · Safe DDGS defaults and wrapper normalization

## Goal

Unset or blank `DDGS_BACKEND` uses direct-URL `startpage` for web searches, DDGS protocol-relative
redirect URLs normalize and resolve, and docs/changelog/decision log state the defaults and remaining
limits.

## Tasks

### 1. Implementation and configuration

- [x] 1.1 Make `WebSearchConfig.ddgs_backend` optional (blank/whitespace treated as unset) and resolve
  defaults in `DdgsEngine`: web uses `startpage`, other sources use `auto`, explicit values pass
  through verbatim (R1, D1). Verify: new tests cover unset, `""`, whitespace and explicit values for
  web/news/images/videos; update `tests/test_service.py` wiring expectations if needed.
- [x] 1.2 Normalize protocol-relative DDGS result URLs in `convert_ddgs_result` by reusing
  `_preserve_ddg_redirect` for every result method (R2, D2). Verify: parameterized conversion tests
  cover `//duckduckgo.com/l/?uddg=...` and direct URLs over text/news/images/videos; existing
  resolver tests cover the normalized absolute wrapper, so add no duplicate resolver test.
- [x] 1.3 Update `README.md`, `.env.example` (do not ship `DDGS_BACKEND=auto` as the active example),
  `config.py` help text, `CHANGELOG.md` Unreleased and a `docs/decision-log.md` row (R3). Document
  optional/default/pass-through behavior, Brave `/go/v1/` url-cloak unresolvable over HTTP, DDGS
  internal throttling as `empty`, and unchanged two-attempt retry under sustained HTTP 202. Verify:
  inspect the diff against the content checklist in R3.

### 2. Verification and close

- [x] 1.4 Run the project checks and a live HTTP MCP check after building the branch image; record
  safe observations in `docs/demos/2026-12-19-search-engine-recovery/README.md` with all six fields
  from `docs/demos/README.md` (Result, Machine, Versions, Who ran it, Commands, Observations) and the
  PR link (R1, R2; manual check required for live search behavior). Verify: checks pass, live search
  has no relative URLs and reports engine outcomes safely.
