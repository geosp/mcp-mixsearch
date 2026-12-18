---
status: accepted
date: 2026-12-18
supersedes: ADR-0003
plan: docs/plans/2026-12-17-structured-search-failure-semantics
---

# ADR-0004: Search tools expose explicit failure, partial and extraction states

## Context

ADR-0003 established explicit engine outcomes, search status, `search_failed` and schema-enforced
extraction states. Subsequent review of PR #29 found two gaps in those guarantees:

- DuckDuckGo HTML and the Brave browser engine returned `[]` for anti-bot/challenge, malformed or
  unrecognized pages, so the service could misclassify a blocked upstream response as a legitimate
  empty search.
- Failed extraction exposed the raw exception message in structured results and Markdown. Those
  messages can contain sensitive URLs, credentials or internal details.

Consumers still need a machine-readable extraction failure reason and a human-readable message, but
not raw exception text.

## Decision

Every configured primary engine and attempted fallback is reported in ordered `engine_outcomes`
(`{engine, role, status, result_count}` with `success|empty|error|timeout|unsupported`). Both search
tools return `status` `success|partial|empty`; when no applicable engine succeeds they return
`isError` `search_failed` with `details.reason` and outcomes. Scraping engines recognize genuine
no-match pages versus anti-bot/blocked, malformed or unrecognized responses: blocked/unrecognized
pages raise `SearchEngineBlockedError`/`SearchEngineUnexpectedResponseError` and are recorded as
`error`, never as legitimate `empty`.

Full-search extraction is a required schema enum `not_requested|success|empty|error` with
boundary-validated content/error consistency. Failed extraction carries a stable `error_code`
(`url_not_allowed|fetch_failed|timeout|extraction_failed`) and the fixed sanitized `error` message
mapped to that code in both structured output and Markdown. Raw exception messages are never exposed
in tool output; provider diagnostic logs retain only codes and exception class names. Provider
execution failures map only from `SearchExecutionError`; unexpected service/response-building errors
are safe `internal_error`; single-page URL rejections are `url_not_allowed` with the guard's safe
reason. Service Kit v0.4.1 supplies framework error normalization. Breaking contract changes ship as a
major version (3.0.0) with schema-validated examples and consumer migration guidance.

## Consequences

- Consumers branch on `isError`/`error.code`, `status`, `engine_outcomes`, and per-result
  `fetch_status`/`error_code`, without parsing Markdown or relying on exception text; 2.0.0 clients
  must migrate to the new required fields and vocabularies.
- Blocked or malformed scraping responses surface as degraded/failed searches, so genuine no-match
  remains cacheable only when engines can positively recognize it.
- Extraction failures are safe to expose and log; diagnostics rely on stable codes, outcomes and
  exception class names rather than exception messages.
- The provider must keep scraping-page recognition markers, output models, docs and examples in sync
  with the advertised schema and re-verify framework error codes on Service Kit upgrades.
