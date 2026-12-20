---
status: accepted
date: 2026-12-19
supersedes: [ADR-0001, ADR-0005]
plan: docs/plans/2026-12-19-searxng-migration
---

# ADR-0006: SearXNG is the sole search backend

## Context

ADR-0001 made MixSearch query Brave API, DDGS, DuckDuckGo HTML and a Brave browser fallback in
parallel and fuse ranks with reciprocal rank fusion. ADR-0005 added diagnostics, retries, guarded
URL resolution, extraction classification and observability to that architecture. Issue #36's
feasibility study showed SearXNG `2026.12.19-d32e8c0b9` returns usable results on 10/10 trial queries
(~1 s mean, no API keys), degrades gracefully when upstream providers fail and already owns provider
integrations, aggregation, ranking/deduplication and provider health/suspension. Maintaining both
stacks duplicates work, dependencies and tests. Keeping the new response schema was required for
`mx-knowledge` and other strict 4.0.0 clients.

## Decision

1. **Sole backend.** MixSearch sends one `GET {SEARXNG_BASE_URL}/search?format=json` request through a
   small async `httpx` client (`features/web_search/searxng.py`) with redirects disabled and a
   configurable deadline. Remove Brave API, DDGS, DuckDuckGo HTML, Brave browser search fallback, RRF
   fusion, `ddgs`/`primp` search dependencies and legacy search config
   (`BRAVE_API_KEY`/`DDGS_BACKEND`/`ENGINE_TIMEOUT_SECONDS`). New config is `SEARXNG_BASE_URL` (default
   `http://localhost:8080`) and `SEARXNG_TIMEOUT_SECONDS` (default 15 s).
2. **Contract mapping.** Keep tool names, arguments, output schema fields/enums and dynamic/eager
   discovery unchanged. Results preserve SearXNG order, upstream provider attribution in `engines`,
   verbatim `publishedDate`/`pubdate` dates and the requested limit after validation and canonical
   deduplication (`normalize_url`/merge moved into `row_validation.py`; first-occurrence order,
   first non-empty title, longest description, first supplied date, unioned engines). `engine_outcomes`
   is the aggregate primary `SearXNG` outcome (returned post-limit unique accepted count) followed by
   non-retryable `error` outcomes for `unresponsive_engines` in SearXNG order. Reasons map
   conservatively to existing `error_code` values (`blocked`, `rate_limited`, `timeout`,
   `network_error`, `http_error`, `unexpected_response`, `execution_failed`), with `retryable=false`
   and `upstream_status=null`; raw advice/reasons are never exposed and no provider status/count is
   invented. `fallback` is always `{engine: null, status: "not_configured", reason:
   "no_fallback_engine"}` in responses and `search_failed.details`.
3. **Status semantics.** Aggregate status separates requested-limit fulfillment from upstream
   provider health using the normalized requested limit and final accepted result count after URL
   validation, resolution, canonical deduplication and truncation. At-limit results are `success`
   with or without unresponsive-provider error rows retained in `engine_outcomes`; positive
   below-limit results are `success` without provider errors and `partial` with provider errors; zero
   raw rows are `empty` without provider errors and `partial` with provider errors; endpoint failures,
   all-invalid rows (`invalid_result`) and valid-row resolution timeouts with no accepted rows
   (`timeout`) keep `search_failed` (`all_engines_failed`) precedence; `no_applicable_engine` stays
   in the schema but is not emitted by the shipped config. Endpoint retries remain at most two
   non-timeout attempts with capped backoff/`Retry-After`; timeouts, redirects/malformed responses and
   upstream provider rows are not retried.
4. **Filter mapping.** `source` -> SearXNG `categories` (`web` -> `general`), `recency_days` ->
   `time_range` (`day|week|month|year` buckets), and `language`/`country` -> normalized `language`
   locale (e.g. `fr-CA`, `ja-JP`; invalid values omitted). SearXNG has no separate country parameter
   and engines vary in time/locale support; limits are client-side (existing `MAX_LIMIT=10`).
5. **Retained ADR-0005 rules.** Keep the structured diagnostics contract and `search_failed` envelope;
   keep `URLGuard` and `ProviderURLResolver` for all result/extraction URLs (direct and allowlisted
   provider wrappers), keeping private/loopback/link-local rejection; keep content extraction state
   machine, media-type routing, blocked/challenge `blocked` detection, browser fallback rules and
   fixed sanitized extraction messages; keep request-correlated stage logs/durations, safe URL
   identifiers and redaction of `httpx`/`httpcore` URL logs/tracebacks; keep tool instructions
   concise and no larger in model-visible payload.
6. **Deployment and version.** Compose runs a pinned private `searxng` service
   (`searxng/searxng:2026.12.19-d32e8c0b9@sha256:fef6fc765bbf465797b1aa22373b0f034ed2b92943f39ded6d91ab6a7704b84d`)
   with committed non-secret `docker/searxng/settings.yml` mounted read-only as a single file
   (no directory chown of the checkout), JSON API enabled, trial engines with `inactive:false` fixes,
   `/healthz` healthcheck, required `SEARXNG_SECRET` env, Granian defaults (no ignored `UWSGI_*`),
   no published SearXNG port and no Valkey. MixSearch uses `SEARXNG_BASE_URL=http://searxng:8080`.
   Ship as **5.0.0**; owner tags `v5.0.0` after merge.

## Consequences

- The codebase has one search architecture with far fewer dependencies and tests; SearXNG upgrades and
  provider tuning happen in SearXNG configuration, not MixSearch.
- SearXNG becomes the single search dependency; Compose healthcheck/depends_on and structured
  `search_failed` diagnostics cover outages, and rollback restores the 4.0.0 image with its legacy
  environment.
- Upstream filter behavior changes (no standalone country filter; engine-specific time/locale
  support; one page truncated client-side); docs describe the limits and SearXNG provider selection
  can be tuned later.
- Unresponsive provider status/retryability are absent by construction; consumers must branch on
  `retryable=false`/`upstream_status=null` and the aggregate `SearXNG` outcome for endpoint health.
- `mx-knowledge` and strict 4.0.0 consumers can validate the unchanged schema but must stop relying on
  fallback attempts/legacy engine labels and post-limit-to-pre-limit `result_count` assumptions;
  compatibility/migration docs and examples describe the behavior.
