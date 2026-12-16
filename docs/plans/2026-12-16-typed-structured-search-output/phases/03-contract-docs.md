---
phase: 3
title: Contract docs and protocol-level compliance
status: in-progress
branch: feat/26-typed-structured-output
base: 59adc43
delivers: [R6, R7]
design_review: { status: passed, rounds: 2, last: 2026-12-16 }
impl_review: { status: passed, rounds: 1, last: 2026-12-16 }
approved: 2026-12-16
---

# Phase 03 · Contract docs and protocol-level compliance

## Goal

A program can discover, invoke and validate each tool without an LLM or text parsing in both modes and
transports, the field semantics and errors are documented with example responses, and the release carries
migration notes for `mx-knowledge#9` to pin.

## Tasks

### 1. Prove the contract programmatically

- [x] 1.1 Add a protocol-level compliance test adapted from the kit's `examples/contract_client.py`: detect
      mode, find each tool by exact name, invoke (direct or proxied), branch on `isError` then
      `structured_content.error.code`, and `jsonschema.validate` the success payload — across eager and dynamic
      modes and stdio and Streamable HTTP — asserting the proxied object result is unwrapped and equals the
      direct call, and parsing no `content` text. Add `jsonschema` to the `pyproject.toml` `dev` group (the
      test imports it directly; today it is only transitive). (R6) Verify: the test drives all three tools
      end-to-end and passes over both transports.

### 2. Document the contract

- [x] 2.1 Document each tool's success-schema fields (semantics, optionality, `published_date` vs
      `retrieved_at`, `fetch_status`/`error`, `engines`) and, separately, the error envelope and its codes
      (`url_not_allowed`, `search_failed`, `internal_error`, and the kit's `output_validation_failed`), plus
      text/structured compatibility, with one example success response and one example error response per tool.
      (R1, R2, R5) Verify: doc success examples validate against the advertised schemas.

### 3. Release for downstream pinning

- [x] 3.1 Record the pinned kit version and provider contract compatibility/versioning in `docs/`, and write
      migration notes (discovery default, new structured fields, error shape) for `geosp/mx-knowledge#9`. (R7)
      Verify: a reader can see which kit release pairs with this provider and what changed.
- [x] 3.2 Bump the version in `pyproject.toml` and date the `CHANGELOG.md` `Unreleased` section (its entries
      were added in phases 01 and 02) so the owner can push the provider tag; leave tagging to the owner. (R7)
      Verify: `AGENTS.md` checks pass and the changelog names the structured-output feature and the breaking
      discovery default.
