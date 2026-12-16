---
phase: 3
title: Contract docs and protocol-level compliance
status: draft
branch: null
base: null
delivers: [R6, R7]
design_review: { status: none, rounds: 0, last: null }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 03 · Contract docs and protocol-level compliance

## Goal

A program can discover, invoke and validate each tool without an LLM or text parsing in both modes and
transports, the field semantics and errors are documented with example responses, and the release carries
migration notes for `mx-knowledge#9` to pin.

## Tasks

### 1. Prove the contract programmatically

- [ ] 1.1 Add a protocol-level compliance test adapted from the kit's `examples/contract_client.py`: detect
      mode, find each tool by exact name, invoke (direct or proxied), branch on `isError` then
      `structured_content.error.code`, and `jsonschema.validate` the success payload — across eager and dynamic
      modes and stdio and Streamable HTTP, with no parsing of `content` text. (R6, downstream AC) Verify: the
      test drives all three tools end-to-end and passes over both transports.

### 2. Document the contract

- [ ] 2.1 Document each tool's fields (semantics, optionality, `published_date` vs `retrieved_at`,
      `fetch_status`/`error`, `engines`), the structured error envelope and codes, and text/structured
      compatibility, with one example MCP response per tool. (R1, R2, R5) Verify: doc examples validate against
      the advertised schemas.

### 3. Release for downstream pinning

- [ ] 3.1 Record the pinned kit version and provider contract compatibility/versioning in `CHANGELOG.md`
      `Unreleased` and `docs/`, and write migration notes (discovery default, new structured fields, error shape)
      for `geosp/mx-knowledge#9`. (R7) Verify: a reader can see which kit release this provider pairs with and
      what changed.
- [ ] 3.2 Bump the version in `pyproject.toml` and date the `CHANGELOG.md` section so the owner can push the
      provider tag; leave tagging to the owner. (R7) Verify: `AGENTS.md` checks pass and the changelog section
      names the structured-output feature and the breaking discovery default.
