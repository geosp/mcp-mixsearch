---
phase: 1
title: SearXNG backend migration and deployment
status: done
branch: feat/36-searxng-migration
base: d0313794e678716d170bc81f96b506809b151bfe
delivers: [R1, R2, R3, R4, R5, R6, R7]
design_review: { status: passed, rounds: 2, last: 2026-12-19 }
impl_review: { status: passed, rounds: 2, last: 2026-12-19 }
approved: 2026-12-19
---

# Phase 01 · SearXNG backend migration and deployment

## Goal

MixSearch searches only the configured SearXNG JSON API, preserves the structured tool contract,
content extraction and URL safety, removes legacy DDGS/Brave/DuckDuckGo code, ships a pinned private
Compose deployment, and records live verification.

## Tasks

### 1. SearXNG client and config (additive)

- [x] 1.1 Add `SEARXNG_BASE_URL` (default `http://localhost:8080`) and `SEARXNG_TIMEOUT_SECONDS`
  (default 15, >0) to `WebSearchConfig`; validate http/https host, reject
  userinfo/query/fragment, trim trailing slash and retain optional path prefixes; keep legacy
  fields until task 2.2 (R1, R5, D5). Verify: env tests cover defaults/override/trailing slash,
  path-prefix request URL (`/searxng/search`), invalid values and non-positive timeout.
- [x] 1.2 Add `features/web_search/searxng.py`: async `SearxngClient` on a separate `httpx` client
  (`follow_redirects=False`, config timeout, injectable, `aclose()`), `parse_searxng_response`/row
  normalization and unresponsive reason mapping. Send `GET {base}/search?format=json`; preserve
  order/`engines`/`publishedDate`/`pubdate`; count raw/malformed rows; raise
  `SearchEngineUnexpectedResponseError(upstream_status=...)` for redirect/non-200/malformed payloads
  or malformed `unresponsive_engines`; `raise_for_status()` for 4xx/5xx; map unknown/localized
  reasons to `execution_failed` (R1-R4, D1-D4). Verify: focused `tests/test_searxng.py` covers
  normalization/attribution/dates, malformed rows/all-malformed counts, malformed payload fields,
  302+JSON not followed (one request, no Location fetch), 4xx/5xx propagation, path-prefix URL,
  timeout wiring, localized fallback and malformed unresponsive entries.

### 2. Filters, service refactor and legacy removal (atomic green change)

- [x] 2.1 Add SearXNG filter/param mapping to `filters.py`: category map, `time_range` buckets,
  normalized locale from language/country per D3/notes.md#d3; keep legacy helpers until 2.2 (R2, D3).
  Verify: tests cover sources, recency boundaries, country defaults/region/explicit conflicts and
  omitted invalid values.
- [x] 2.2 Refactor `WebSearchService` to use only `SearxngClient`: validate/resolve with existing
  `validate_rows`/`ProviderURLResolver`, resolve at most `limit + 10` ranked valid rows, move
  canonical `normalize_url`/duplicate merge from `fusion.py` to `row_validation.py`, truncate to
  limit, emit `SearXNG` outcome first (returned post-limit unique count) then unresponsive error rows
  in SearXNG order, implement status precedence (at-limit `success` with/without provider errors; below-limit
  `success`/`partial` by provider errors; zero-raw `empty`/`partial` by errors; all-invalid -> `invalid_result`; resolution timeout -> `timeout`),
  `fallback=not_configured`, bounded endpoint retries (4xx/5xx observed status/retryability;
  malformed/redirect `unexpected_response` non-retryable; timeouts never retried), and close the
  SearXNG client in `aclose()` (R1, R3, R4; D1-D4, D6, D8). In the same change remove `engines.py`,
  `fusion.py`, browser search fallback, legacy config/filter helpers, DDGS dependency, search-only
  block markers and `ddgs`/`primp` redaction references; regenerate `uv.lock`; clean stale docstrings
  (`service.py`, `block_markers.py`, `browser.py`, `__init__.py`, `pyproject.toml`); adapt tests per
  notes.md test disposition (including `_protocol_support.py`/`protocol_stdio_*.py`) (R3-R5, D1, D2).
  Verify: `uv sync --locked` and pytest pass; tests cover status precedence/all-malformed/timeout, 503
  retryability, unresponsive non-retryable/null, retry bounds, wrapper/private URLs, lookahead, dedupe/
  merge, `result_count == total_results`, extraction unchanged; no legacy imports/config.

### 3. Documentation, instructions and release 5.0.0

- [x] 3.1 Update `instructions*.md` for concise SearXNG/provenance/diagnostics wording and add a
  focused byte-budget test against baselines (5194/4399/2990; total 12583) (R5, D2). Verify: test
  fails if total/per-file payload grows.
- [x] 3.2 Update `docs/tool-contract.md` (5.0.0; post-limit `result_count`; retained-but-unreachable
  `no_applicable_engine`; unresponsive `retryable=false`; fallback always `not_configured`),
  `docs/compatibility.md` (4.0.0 -> 5.0.0), examples, `README.md`, `docker/README.md`, `.env.example`,
  `CHANGELOG.md` (`[5.0.0] - 2026-12-19`), `docs/decision-log.md` (#35 disposition), and bump
  `pyproject.toml`/`uv.lock`/version assertions to 5.0.0; update `config.py` help (R5, R7; D2, D3,
  D5, D10). Verify: contract/example/version tests pass; current doc sections have no stale
  DDGS/Brave/RRF claims (historical entries/ADRs/plans/demos exempt); no legacy env names in
  `config.py` help; PR uses `Closes #36`, `Related: #35`.

### 4. Docker deployment

- [x] 4.1 Add `docker/searxng/settings.yml` from issue #36 trial (JSON API, trial engines,
  `inactive:false` for startpage/mojeek/github code, valid contact URL, no hardcoded secret). Add
  pinned `searxng` service to both Compose files: version `2026.12.19-d32e8c0b9` digest
  `sha256:fef6fc765bbf465797b1aa22373b0f034ed2b92943f39ded6d91ab6a7704b84d`, single-file read-only mount
  `../searxng/settings.yml:/etc/searxng/settings.yml:ro`, required
  `SEARXNG_SECRET=${SEARXNG_SECRET:?set a deployment secret}`, `/healthz` healthcheck,
  `mcp-mixsearch` `depends_on: searxng: condition: service_healthy`, MixSearch
  `SEARXNG_BASE_URL=http://searxng:8080`, verified Granian env (no `UWSGI_*`/extra workers), no
  published SearXNG port, `cap_drop: [ALL]` + `CHOWN/SETGID/SETUID`, bounded logging, no
  Valkey/Redis service/volume; update `docker/README.md` incl. host-run endpoint (R6, D7). Verify:
  Compose parses; `test_docker_publish.py` asserts digest, no ports, secret interpolation, endpoint
  env, JSON format, inactive flags, no UWSGI, caps, read-only single-file mount, `/healthz` +
  `service_healthy`, logging bounds and no Valkey/Redis; live check verifies host ownership unchanged,
  container readability, effective enabled engines/shortcut collisions.

### 5. Verification, demo and close

- [x] 5.1 Run checks (`uv sync --locked`, `ruff check .`, `ruff format --check .`, `mypy`, `pytest`,
  `uv run .agents/sync_agents.py --check`) and live HTTP MCP smoke test against a separate Compose
  project/override names/free port: search summaries, full extraction and single page; existing
  services untouched. Record `docs/demos/2026-12-19-searxng-migration/README.md` with all
  `docs/demos/README.md` fields plus PR link, versions/digest, config findings and limitations. Write
  `docs/adrs/0006-searxng-sole-search-backend.md` superseding ADR-0001/0005 with retained rules,
  update ADR README, decision log, plan/AGENTS status and #35 disposition (R7; D9, D10). Verify:
  checks pass, focused live MCP status addendum recorded, ADR/docs consistent, owner tags `v5.0.0` after merge, #35 stays open.

## Rollout

Export `SEARXNG_SECRET` before Compose (interpolation), start SearXNG and wait `/healthz`, then set
MixSearch `SEARXNG_BASE_URL` and deploy/restart; keep legacy env for rollback and restore it when
rolling back; no data migration. Live checks use a separate project/names/free port.
