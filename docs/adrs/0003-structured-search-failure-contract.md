---
status: accepted
date: 2026-12-17
supersedes: null
plan: docs/plans/2026-12-17-structured-search-failure-semantics
---

# ADR-0003: Search tools expose explicit failure, partial and extraction states

## Context

Issue #28 showed that automation could not distinguish a search outage from a legitimate no-match,
detect degraded partial results, or tell skipped extraction from a successful fetch. Tool-level
implementation bugs were reported as `search_failed` with raw exception text, and framework errors
lacked structured codes. Consumers such as `mx-knowledge` need stable, schema-valid codes and states
without parsing Markdown, while ranking, provenance, URL safety and dynamic discovery must stay
unchanged.

Alternatives considered: keeping `status: "success"` and inferring failure from empty results (loses
outage/no-match distinction), adding an ad-hoc boolean degraded flag (less explicit), keeping free
string statuses (unvalidated), and duplicating framework error normalization in the provider
(duplicates Service Kit).

## Decision

Every configured primary engine and attempted fallback is reported in ordered `engine_outcomes`
(`{engine, role, status, result_count}` with `success|empty|error|timeout|unsupported`). Both search
tools return `status` `success|partial|empty`; when no applicable engine succeeds they return
`isError` `search_failed` with `details.reason` and outcomes. Full-search extraction is a required
schema enum `not_requested|success|empty|error` with boundary-validated content/error consistency and
preserved per-result extraction error text. Provider execution failures map only from
`SearchExecutionError`; unexpected service/response-building errors are safe `internal_error`;
single-page URL rejections are `url_not_allowed` with the guard's safe reason. Service Kit v0.4.1
supplies framework error normalization; provider errors/logs omit raw exception text and secrets.
Breaking contract changes ship as a major version (3.0.0) with schema-validated examples and consumer
migration guidance.

## Consequences

- Consumers branch on `isError`/`error.code` and `status`, without parsing Markdown; 2.0.0 clients
  must migrate to the new required fields and vocabularies.
- Engine/fallback degradation is observable, and unsupported engines are never counted as failures
  or successes; fusion still receives configured-order empty lists so RRF order is unchanged.
- Extraction failures stay per-result data; a skipped extraction can never look fetched, and a blank
  result has its own `empty` state.
- Provider errors are safe to surface in logs, but diagnostics rely on exception class names and
  structured outcomes rather than exception messages; raw provider exception messages are available
  only as per-result extraction `error` text.
- The provider must keep its output models and examples in sync with the advertised schema and
  re-verify framework error codes on future Service Kit upgrades.
