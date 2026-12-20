---
title: Replace native search engines with SearXNG
status: closed
created: 2026-12-19
updated: 2026-12-20
risk: rigorous
triggers: [architecture, public-contract, migration, security]
design_review: { status: passed, rounds: 2, last: 2026-12-19 }
approved: 2026-12-19
adr_review: 2026-12-19
---

# Replace native search engines with SearXNG

## Summary

MixSearch currently queries the Brave API, DDGS and DuckDuckGo scrapers in parallel, fuses ranks by
reciprocal rank fusion, and falls back to browser scraping. Issue #36's trial shows SearXNG answered
10/10 queries with usable results (~1 s; baseline 9/10 at 4.7 s) with no API keys while already
owning provider integration, aggregation, ranking, deduplication and provider health. Replace the
engine layer with one small async SearXNG client at `SEARXNG_BASE_URL`, map its results, filters,
attribution and `unresponsive_engines` into the existing typed contract, keep MCP Service Kit,
discovery, authentication, extraction, URL safety and diagnostics, and remove the legacy stack.
Degraded responses keep provider errors while `status` separates fulfillment from provider
health (full-limit `success`; below-limit `partial` only with errors, `success` without; zero raw
`empty`/`partial` by errors); endpoint failures stay `search_failed`, fallback `not_configured`,
and `SEARXNG_BASE_URL`/`SEARXNG_TIMEOUT_SECONDS` replace legacy config plus a pinned private
SearXNG Compose service (`SEARXNG_SECRET` from env). Risks: filters, migration, single dependency.

## Why

Issue #36's completed study: SearXNG `2026.12.19-d32e8c0b9` returned usable results for all 10
queries, degraded gracefully on CAPTCHA/access-denied upstreams and used ~150 MB idle memory.
MixSearch still maintains parallel queries, browser fallback, wrapper/retry handling, RRF fusion
and DDGS dependencies. The two architectures duplicate work SearXNG already does and raise outbound
traffic, latency and maintenance burden. The current engine stack corresponds to ADR-0001's
parallel-engine RRF design; this migration replaces it and retires DDGS-specific work from #35.

## What changes

- SearXNG becomes the sole backend via a small async `httpx` client (`features/web_search/searxng.py`); requests use `GET <base>/search?format=json`; results keep SearXNG order, provider attribution, publication dates and the requested limit.
- Filters map to SearXNG `categories`, `time_range` and a normalized `language` locale; upstream
  differences (no standalone country parameter, engine-specific time/language support) are documented.
- `unresponsive_engines` becomes `engine_outcomes` error rows beside the primary `SearXNG` outcome;
  `status` stays `success`, `partial`, `empty` or `search_failed` (`details.reason="all_engines_failed"`).
- **BREAKING (deployment/config):** remove `BRAVE_API_KEY`, `DDGS_BACKEND`, `ENGINE_TIMEOUT_SECONDS`;
  add `SEARXNG_BASE_URL` (default `http://localhost:8080`) and `SEARXNG_TIMEOUT_SECONDS` (default 15).
  Operators must run SearXNG (Compose sets `http://searxng:8080`).
- Remove `engines.py`, `fusion.py`, browser search fallback, search-only anti-bot selector helpers
  (extraction marker helpers stay), DDGS dependency, legacy config and their exclusive tests.
- Compose adds a pinned SearXNG service, private by default, with committed non-secret settings
  (JSON API enabled, trial provider set) and `SEARXNG_SECRET` from the environment.

### Non-goals

- Optimizing the provider set; keep the trial list and inherited defaults for the first migration.
- Parsing SearXNG/container logs, adding provider-health state, Valkey (SearXNG's optional rate-
  limiter datastore, unused with limiter off) or another datastore.
- Changing MCP tool names, argument names, output schema fields/enums or dynamic discovery.
- Fixing legacy DDGS/DuckDuckGo behavior from #35; those engines are removed instead.

## Terms

- **MCP Service Kit**: existing dependency providing transports, config, discovery and errors; unchanged.
- **SearXNG**: self-hosted metasearch service at `SEARXNG_BASE_URL`; the only search backend.
- **SearXNG client**: async wrapper normalizing `/search?format=json` into results and unresponsive-provider pairs (`SearxngResponse` with raw/malformed counts).
- **SearXNG outcome**: aggregate primary `engine_outcomes` row named `SearXNG`.
- **Unresponsive provider**: `[engine_name, free_text_reason]` in `unresponsive_engines`; mapped to an error outcome.
- **Existing response contract**: `schemas.py` models with `status`, `total_results`, `engine_outcomes` rows `{engine, role, status, result_count, error_code, retryable, upstream_status}`, `fallback`, `request_id` and results; fields/enums stay unchanged.
- **Provider wrapper URL**: allowlisted provider redirect (DuckDuckGo `uddg`, Brave `/go/v1/`); handled by the guarded `ProviderURLResolver`.
- **URL guard**: existing public http(s) policy in `url_safety.py` (`URLGuard`).
- **Legacy search stack**: `engines.py`, `fusion.py` RRF, browser search engines, their config/dependencies/tests.
- **Degraded response**: `status="partial"` with positive below-limit accepted results or zero raw rows plus provider error rows.
- **Trial provider set**: engines in issue #36's `settings.yml` (duckduckgo, bing, startpage, qwant, mojeek, yahoo, wikipedia, wikidata, arxiv, github, github code, hackernews, stackexchange, pypi, docker hub; ahmia/torch disabled); other inherited SearXNG defaults stay enabled.
- **Shared helpers**: `row_validation.py` (row checks, canonical `normalize_url`, duplicate merge), `url_safety.py`, `extraction.py`/`browser.py`, `observability.py` (correlation/redaction), `block_markers.py` (extraction markers).
- **Instructions**: `features/web_search/instructions*.md`, model-visible descriptions for `full_web_search`, `get_web_search_summaries`, `get_single_web_page_content` in dynamic/eager discovery; byte-budgeted.
- **Existing error type**: `SearchEngineUnexpectedResponseError` in `models.py`; `details.reason="all_engines_failed"` is a retained legacy-compatible literal.

## Requirements

### R1 · SearXNG is the sole search backend

Search uses only the configured SearXNG JSON endpoint and preserves order, attribution and limit.
- **Given** `SEARXNG_BASE_URL`, **when** a search runs, **then** the only outbound search request is `GET <base>/search?format=json` with mapped params and no DDGS/Brave/DuckDuckGo call.
- **Given** ranked SearXNG results, **when** mapped, **then** order is kept after guarded URL resolution and canonical deduplication, and result `engines` preserves SearXNG `engines` (falling back to `engine`).
- **Given** a result row with `publishedDate` or legacy `pubdate`, **when** mapped, **then** `published_date` is that supplied string verbatim (empty/absent/null -> null); MixSearch still generates retrieval timestamps and `request_id`.
- **Given** requested limit N (clamped by existing `MAX_LIMIT=10`), **when** more accepted rows exist, **then** at most N results return and `total_results == len(results)`.

### R2 · Filters map to native SearXNG parameters

Filters map to SearXNG params, with differences documented and malformed rows isolated.
- **Given** `source=web|news|images|videos`, **when** mapped, **then** category is `general|news|images|videos`; unknown sources normalize to `web`.
- **Given** `recency_days` value, **when** mapped, **then** 1 -> `day`, 2-7 -> `week`, 8-30 -> `month`, 31-365 -> `year`; None/<=0/>365 omit `time_range`.
- **Given** `language` and/or `country`, **when** mapped, **then** explicit language base wins; valid two-letter country sets uppercase region (defaults: br=pt, cn=zh, de=de, es=es, fr=fr, it=it, jp=ja, kr=ko, mx=es, nl=nl, pl=pl, pt=pt, ru=ru, se=sv, else en; invalid omitted); docs state SearXNG has no separate country parameter and engine support varies.
- **Given** malformed result rows, **when** normalized, **then** each is skipped and counted in safe logs (raw/malformed counts retained internally for status), valid rows survive; non-JSON/non-object/invalid-`results` payloads fail with `unexpected_response`.

### R3 · Statuses and failure diagnostics stay honest

Responses separate search fulfillment from upstream provider health, distinguishing degraded
below-limit/zero-raw results, empty results and failures. Accepted results are counted after URL
validation, resolution, canonical deduplication and truncation to the normalized limit (an upper bound).
- **Given** accepted results at the normalized requested limit, with or without `unresponsive_engines`, **when** returned, **then** `status="success"`, the `SearXNG` outcome is `success` counting returned unique resolved rows (post-limit), and any provider error rows follow it in `engine_outcomes` in SearXNG order with mapped `error_code` (notes.md#d2), `retryable=false`, `upstream_status=null`. `status="success"` may therefore coexist with upstream provider error outcomes when the requested result limit is fulfilled.
- **Given** positive accepted results below the normalized requested limit and no `unresponsive_engines`, **when** returned, **then** `status="success"`, the `SearXNG` outcome is `success` with returned unique resolved rows (post-limit), and no error rows appear.
- **Given** positive accepted results below the normalized requested limit and non-empty `unresponsive_engines`, **when** returned, **then** `status="partial"` with the same outcome diagnostics as above.
- **Given** raw rows exist but none is accepted (malformed, rejected or unsafe), even with unresponsive engines, **when** returned, **then** SearXNG outcome is `error`/`invalid_result` (no success/empty outcome) and the tool returns `isError` `search_failed` with `details.reason="all_engines_failed"` and `details.engine_outcomes`.
- **Given** valid rows existed, resolution timed out and none was accepted, **when** returned, **then** SearXNG outcome is `error`/`timeout` and the same `search_failed` envelope applies.
- **Given** a SearXNG timeout, HTTP error, redirect (3xx), non-200 2xx or malformed JSON/object/`results`/`unresponsive_engines` field, **when** no usable outcome exists, **then** the client raises `SearchEngineUnexpectedResponseError` for malformed/redirect payloads with observed `upstream_status`, classification yields observed `error_code`/`upstream_status`, and the tool returns `isError` `search_failed` with `SearXNG` outcome (HTTP 4xx/5xx keep existing status/retryability classification; malformed/redirect are non-retryable `unexpected_response`).
- **Given** endpoint failures, **when** retried, **then** at most two attempts with capped backoff/`Retry-After` apply; timeouts and unresponsive providers are never retried and unresponsive provider rows carry no invented status/count; SearXNG endpoint outcome retains observed `upstream_status` and classification `retryable` after retries.
- **Given** any search response or `search_failed.details`, **when** returned, **then** `fallback={engine:null,status:"not_configured",reason:"no_fallback_engine"}`.

### R4 · URL safety and content extraction remain intact

Existing URL validation, provider-wrapper resolution, SSRF protection and content extraction must
not weaken for the trusted SearXNG endpoint.
- **Given** direct/provider-wrapper result URLs, **when** used, **then** existing guarded resolver validates/resolves them and drops private/loopback/link-local/malformed targets.
- **Given** private `SEARXNG_BASE_URL` (e.g. `http://searxng:8080`), **when** called, **then** the SearXNG client is separate, does not follow redirects (`follow_redirects=False`) and is unguarded, while extraction/resolver clients keep the URL guard; a 3xx/non-200 response is classified as a non-retryable `unexpected_response` endpoint failure with observed `upstream_status` and never followed.
- **Given** existing extraction behavior, **when** the search backend changes, **then** `full_web_search` extraction and `get_single_web_page_content` statuses/error codes are unchanged.

### R5 · Remove legacy search stack without breaking tools

Obsolete search code/dependencies/config/tests are removed while tool contracts stay compatible.
- **Given** SearXNG parity, **when** cleanup runs, **then** `engines.py`, `fusion.py`, browser search fallback, DDGS dependency, legacy `BRAVE_API_KEY`/`DDGS_BACKEND`/`ENGINE_TIMEOUT_SECONDS` config and their exclusive tests are gone with no imports.
- **Given** existing MCP clients, **when** they call the three tools in dynamic or eager discovery, **then** names, arguments, output schema fields/enums and error envelopes remain valid.
- **Given** updated `instructions*.md`, **when** measured, **then** DDGS/parallel-engine wording is replaced with concise SearXNG/upstream-provenance/diagnostics wording and total/per-file byte payload does not exceed current baselines (`instructions.md` 5194, `instructions_summaries.md` 4399, `instructions_single_page.md` 2990; total 12583), enforced by a focused test.
- **Given** removed legacy configuration, **when** documented, **then** README, `.env.example`, `config.py` docstring/Field help, changelog and compatibility explain migration to `SEARXNG_BASE_URL`/`SEARXNG_TIMEOUT_SECONDS` and new semantics.

### R6 · Docker deployment is minimal, pinned and private

Compose runs MixSearch and SearXNG, keeps SearXNG private by default and externalizes secrets.
- **Given** permanent Compose files, **when** started, **then** `mcp-mixsearch` uses `SEARXNG_BASE_URL=http://searxng:8080`, depends on a healthy `searxng`, and `searxng` publishes no host port and requires `SEARXNG_SECRET` from env.
- **Given** the SearXNG service, **when** inspected, **then** its image pins `2026.12.19-d32e8c0b9` digest `sha256:fef6fc765bbf465797b1aa22373b0f034ed2b92943f39ded6d91ab6a7704b84d`, JSON API is enabled, and trial settings are kept with `inactive:false` for startpage/mojeek/github code.
- **Given** the pinned image, **when** verified, **then** it runs Granian (`GRANIAN_*`; no ignored `UWSGI_*`), `/healthz` backs the Compose healthcheck, `settings.yml` is mounted read-only as a single file (no directory bind mount, so the host checkout keeps its owner and is not chowned to UID 977; mode not world-writable), `cap_drop: [ALL]` with `CHOWN/SETGID/SETUID` is kept, logging is bounded and no Valkey is added.
- **Given** local/prod Compose files themselves, **when** started, **then** their fixed project/container names may recreate MixSearch as intended; the live verification must use a separate Compose project, override container names and a free host port so existing running services are untouched; no secret is committed; host-run MixSearch defaults to an independent SearXNG at `http://localhost:8080` or needs an explicit endpoint/override port.

### R7 · Documentation and live verification

Document the new architecture/migration and verify replacement behavior with checks and live MCP.
- **Given** the repo docs, **when** reviewed, **then** README, Docker README, tool contract, compatibility, `.env.example`, changelog, decision log and demo explain SearXNG setup, filter limits, diagnostics semantics, retryability change (`retryable=false` for SearXNG-reported upstream errors even for `rate_limited`/`http_error`), config migration and 5.0.0 release pairing.
- **Given** issue #35, **when** this lands, **then** docs (`docs/decision-log.md` + changelog) and PR record its disposition: legacy DDGS-specific fixes are superseded, #35 stays open until replacement verification, and the PR uses `Closes #36` with `Related: #35`.
- **Given** project checks and a live Compose/MCP run (separate project/container/port override; existing containers untouched), **when** complete, **then** `uv sync --locked`, ruff, mypy, pytest and `sync_agents.py --check` pass, search/extraction smoke evidence is in `docs/demos/2026-12-19-searxng-migration/`, and the plan closes with the ADR review.

## Decisions

### D1 · Replace the engine layer with one SearXNG client

Search calls only `SearxngClient`; remove engine protocol, parallel orchestration, `engines.py`,
`fusion.py` RRF and browser fallback; reuse `SearchResult`, schemas, resolver, validation and
extraction. Move canonical `normalize_url` and duplicate merge into `row_validation.py`: preserve
first-occurrence order, first non-empty title, longest description, first supplied `published_date`,
and union `engines` in encounter order. Rejected: SearXNG beside DDGS, keeping RRF, exact-string dedup.

### D2 · Fit unresponsive providers into the existing outcome contract

Emit primary `SearXNG` outcome then one error outcome per unresponsive provider in SearXNG order.
Map reasons: captcha/access-denied -> `blocked`; too-many-requests -> `rate_limited`; timeout ->
`timeout`; network/connection/SSL/proxy -> `network_error`; HTTP error -> `http_error`;
parsing/protocol/crash -> `unexpected_response`; unknown/localized -> `execution_failed`.
Unresponsive rows carry `retryable=false`, `upstream_status=null`; the `SearXNG` endpoint outcome keeps
observed classification/status/retryability. Never expose raw reasons or invent counts/status;
fallback is always `not_configured`. Aggregate status separates fulfillment from provider health:
full-limit results are `success` even with provider errors; below-limit results are `success` without
provider errors and `partial` with them; zero raw rows are `empty`/`partial` by provider errors.
Rejected: new schema fields, raw reasons, claimed retryability.

### D3 · Map filters to native SearXNG parameters

Send `q`, `format=json`, `categories`, optional `time_range` and normalized `language` locale;
truncate accepted unique results to limit. Locale: language base wins; country sets uppercase region;
defaults in R2/notes.md#d3 (`jp`->`ja`, `kr`->`ko`, `mx`->`es`, `br`->`pt`, fallback `en`); invalid
omitted. Rejected: per-provider emulation, unsupported country params.

### D4 · Trust only the configured SearXNG endpoint; keep result URL guard intact

Use a separate `httpx` client with `follow_redirects=False`, no URL-guard hook, config timeout,
test injection and `aclose()`; keep guarded client for extraction and `ProviderURLResolver` for
result URLs. Rejected: unguarded redirects, private-host whitelisting, guarded SearXNG client.

### D5 · Replace legacy search config with SearXNG config

Remove `BRAVE_API_KEY`, `DDGS_BACKEND`, `ENGINE_TIMEOUT_SECONDS`; add `SEARXNG_BASE_URL` (default
`http://localhost:8080`, http/https host, no userinfo/query/fragment, trailing slash trimmed, optional
path prefix) and `SEARXNG_TIMEOUT_SECONDS` (default 15 s > 0, client and service deadline). Rejected:
legacy no-ops, hard-coded compose hostname, ignored timeout.

### D6 · Keep bounded retries only for the SearXNG endpoint

Reuse two-attempt backoff/`Retry-After` classification for endpoint failures; never retry timeouts or
upstream providers. Malformed/redirect responses are non-retryable `unexpected_response` with observed
`upstream_status`. Rejected: local provider retries, unbounded retries.

### D7 · Pin the trial setup with verified fixes

Add `docker/searxng/settings.yml` from the trial: JSON API, trial engines, `inactive:false` fixes,
private networking, `SEARXNG_SECRET`, `/healthz` healthcheck, Granian env (no ignored `UWSGI_*`).
Rejected: floating `latest`, Valkey, public port. Details: notes.md#d7

### D8 · Bound resolution work and keep canonical merge

Validate all rows, resolve at most `limit + 10` ranked valid rows, dedupe by canonical URL and truncate
to limit; `result_count` is the returned unique row count (post-limit, equals `total_results` on
success); rejected/malformed counts/reasons logged safely and raw counts drive all-invalid status.
Rejected: resolving all 29-45 raw rows, exact-string dedup.

### D9 · Record the replacement in ADR-0006 at close

Write `docs/adrs/0006-searxng-sole-search-backend.md` superseding ADR-0001/0005 with retained
diagnostics, retry, URL integrity, extraction, observability and URL-safety rules; update ADR index.
Rejected: leaving accepted ADRs contradicted, editing accepted ADR files.

### D10 · Ship as release 5.0.0

Bump `pyproject.toml`/`uv.lock`, version assertions, changelog `[5.0.0] - 2026-12-19`, tool-contract
version and compatibility pairing/migration; owner tags `v5.0.0` after merge. Rejected: unversioned
breaking migration at 4.0.0.

## Assumptions

- Pinned SearXNG JSON fields match issue #36; extra fields ignored; `publishedDate` preferred over
  legacy `pubdate`; empty/absent/null dates stay null; non-string invalid types make the row malformed.
- `unresponsive_engines` reasons are localized fixed buckets, optionally prefixed `Suspended: `;
  mapping is best-effort English keyword classification with `execution_failed` fallback; malformed
  `unresponsive_engines` field/entries fail the payload as `unexpected_response`.
- Existing `MAX_LIMIT=10` is retained; SearXNG returns one ranked/deduplicated page and client-side limit truncation covers 1-10.
- Pinned image uses Granian; default `inactive:true` overridden for startpage/mojeek/github code;
  active shortcuts have no duplicates including Yahoo `yh` and trial-added stackexchange.
- Fake-engine/fusion tests are obsolete; adapt remaining tests to fake `SearxngClient`/HTTP mock or
  delete exclusive ones; no dual architecture remains.

## Risks

- Different upstream filtering -> document and test mapping; tune SearXNG engines later.
- Unsafe/rejected/duplicate rows can reduce results -> preserve order, resolver, bounded lookahead,
  accepted count reported; tests cover limits/lookahead.
- Single-file read-only config mount -> verify host checkout ownership unchanged, container readability inside the image and non-world-writable mode; no directory bind mount/chown of the checkout.
- Lockfile/dependency removal -> `uv lock`/`uv sync --locked` check.
- SearXNG unavailable (single dependency) -> Compose `/healthz` readiness + `depends_on`,
  `search_failed` diagnostics; `/health` stays liveness; rollback plan.

## Rollout & rollback

Deploy order: keep existing legacy env/secret until the rollback window closes; export/generate
`SEARXNG_SECRET` before any Compose command (Compose interpolation requires it), start SearXNG
(`docker compose up -d searxng`) and wait for `/healthz`; then set MixSearch's `SEARXNG_BASE_URL`
(Compose internal `http://searxng:8080`) and start/restart MixSearch, run live smoke. Rollback: stop
MixSearch, redeploy previous image/Compose, restore legacy `BRAVE_API_KEY`/`DDGS_BACKEND`/
`ENGINE_TIMEOUT_SECONDS` if removed, remove new service/settings; no data migration. Owner tags
`v5.0.0` after merge (D10); issue #35 stays open until replacement behavior is verified.
Merging to `main` moves floating images per ADR-0002 (image holds app; `main`/`latest` move on
merge), so pin tags for production. Legacy DDGS fixes are not implemented; issue #35 stays open
until replacement behavior is verified.

## Open questions

- None

## Impact

- Packages / directories: `config.py`, `features/web_search/` (new `searxng.py`, edited service/
  filters/row_validation/block_markers/observability/instructions, removed search-engine helpers),
  `pyproject.toml`, `uv.lock`, `tests/`, `docker/`, `README.md`, `.env.example`, `CHANGELOG.md`,
  `docs/` (tool contract, compatibility, decision log, demos, plans, ADRs).
- Data: none.
- Jobs / APIs: MCP tool names/arguments/output schemas unchanged; search config env changes; Compose
  gains SearXNG.

## Links

- [Issue #36](https://github.com/geosp/mcp-mixsearch/issues/36) — feasibility study, captured
  SearXNG response schema, trial Compose/settings and acceptance criteria.
- [Issue #35](https://github.com/geosp/mcp-mixsearch/issues/35) — legacy DDGS wrapper handling,
  reassessed as superseded for removed components and kept open until live replacement verification.
- [Notes](notes.md) — verified digest/runtime/default-engine findings and decision mechanics.
- [ADR-0001](../../adrs/0001-fuse-parallel-engines-with-rrf.md) — current parallel-engine RRF
  architecture, superseded by this migration.
- [ADR-0002](../../adrs/0002-docker-image-holds-the-app.md) — Docker image holds the app; `main` and
  `latest` tags move on merge to `main` (production should pin tags).
- [ADR-0005](../../adrs/0005-search-reliability-diagnostics-and-url-integrity.md) — diagnostics,
  retry, URL integrity and extraction classification; engine-specific clauses superseded by ADR-0006.

## Phases

| Phase | Title | Status | Tasks |
| --- | --- | --- | --- |
| 01 | SearXNG backend migration, deployment and verification | done | 8/8 |

## Decision log

| Date | Change | Reason |
| --- | --- | --- |
| 2026-12-20 | Refined R3/D2 aggregate status semantics: status separates requested-limit fulfillment from upstream provider health using the normalized requested limit and final accepted result count after validation/resolution/deduplication/truncation. At-limit results are `success` with or without provider error rows; positive below-limit results without provider errors are `success`, with provider errors `partial`; zero raw rows without provider errors are `empty`, with provider errors `partial`; endpoint, all-invalid (`invalid_result`) and resolution-timeout (`timeout`) failures keep existing `search_failed` precedence. Provider outcomes, attribution, error classes, retryability, `upstream_status`, ordering, `fallback=not_configured` and the response schema/enums stay unchanged; ADR-0007 records the refinement and supersedes ADR-0006's status clause. | Live 5.0.0 verification returned every requested result on 10/10 queries while SearXNG reported upstream provider errors; the original any-provider-error -> `partial` rule made adequate searches look degraded. Refinement recorded before the 5.0.0 release. |
