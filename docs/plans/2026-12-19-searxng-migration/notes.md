# Notes · Replace native search engines with SearXNG

Evidence and mechanics behind `plan.md`. The plan stays readable without this file.

## d1 · Verified SearXNG behavior and pinned image

- Issue #36 trial: SearXNG `2026.12.19-d32e8c0b9` returned usable results on 10/10 queries (mean
  ~0.97 s vs MixSearch v4.0.0 9/10 at 4.70 s; 29-45 raw rows vs capped 10; no API keys; ~150 MB
  idle).
- Verified Docker Hub tag digest for `docker.io/searxng/searxng:2026.12.19-d32e8c0b9`:
  `sha256:` digest `fef6fc765bbf465797b1aa22373b0f034ed2b92943f39ded6d91ab6a7704b84d`
  (multi-arch index: amd64 `sha256:87082e8c...`, arm64 `sha256:fffd513a...`, arm/v7
  `sha256:a09a46f9...`).
- Captured JSON (`searx/webutils.py` at d32e8c0b9): `query`, `results` (`rc.get_ordered_results()`),
  `answers`, `corrections`, `infoboxes`, `suggestions`, `unresponsive_engines`
  (`get_translated_errors`). Result rows include `url`, `title`, `content`, `engine`, `engines`,
  `positions`, `score`, `category`, `publishedDate`, `pubdate`; `publishedDate` serializes via
  isoformat, `pubdate` is the legacy `%Y-%m-%d %H:%M:%S%z` string.
- `searx/webadapter.py` request parsing accepts `q`, `format` (`json` enabled in settings), `pageno`,
  `safesearch`, `time_range` (`day|week|month|year`), `timeout_limit`, `language` matching
  `^[a-z]{2,3}(-[a-zA-Z]{2})?$` or `auto`, `categories`/`category_*`, `engines`. There is no
  standalone country parameter.
- `searx/webapp.py` exposes `/healthz` returning `OK` (plain text); use it for the Compose
  healthcheck. Limiter is disabled in the trial config.
- `searx/webutils.py` `unresponsive_engines` reasons are localized fixed labels/exception buckets:
  `timeout`, `parsing error`, `HTTP protocol error`, `network error`, `SSL error...`,
  `unexpected crash`, `HTTP error`, `HTTP connection error`, `proxy error`, `CAPTCHA`,
  `too many requests`, `access denied`, `server API error`, optionally prefixed `Suspended: `.

## d2 · Classification mapping for unresponsive engines

`unresponsive_engines` `[engine, reason]` -> `EngineOutcome`:
`engine` = engine name, `role="primary"`, `status="error"`, `result_count=0`,
`error_code` mapped from lowercased reason (after stripping `Suspended: `):
- `captcha` / `access denied` / `blocked` / `forbidden` -> `blocked`
- `too many requests` / `rate limit` / `throttl` -> `rate_limited`
- `timeout` / `timed out` -> `timeout`
- `network error` / `connection error` / `dns` / `proxy error` / `ssl` / `certificate` ->
  `network_error`
- `http error` (not `http protocol error`) -> `http_error`
- `parsing error` / `protocol error` / `unexpected crash` -> `unexpected_response`
- everything else -> `execution_failed`
Aggregate status separates search fulfillment from upstream provider health, using the normalized
requested limit and the final accepted result count after URL validation, resolution, canonical
deduplication and truncation. The requested limit is an upper bound, not a guaranteed number of
relevant results.
- Accepted results at the normalized limit, with or without unresponsive providers -> `success`;
  provider error outcomes remain in `engine_outcomes` after the `SearXNG` outcome.
- Positive accepted results below the limit without unresponsive providers -> `success`.
- Positive accepted results below the limit with unresponsive providers -> `partial`.
- Zero raw result rows without unresponsive providers -> `empty` with an `empty` SearXNG outcome.
- Zero raw result rows with unresponsive providers -> `partial` with zero results, `empty` SearXNG
  outcome and provider error rows.
- Raw rows exist but none accepted, endpoint failure, or valid rows whose resolution timed out with
  none accepted -> `search_failed` (`all_engines_failed`) with existing precedence: all-invalid rows
  map to SearXNG `error/invalid_result` even with unresponsive entries; resolution timeout with no
  accepted rows maps to `error/timeout`; endpoint failures keep observed classification.
SearXNG aggregate outcome is named `SearXNG`, counts returned unique resolved rows after limit
(equal to `total_results` on success), and is emitted first; unresponsive-provider error rows follow
in SearXNG order with `retryable=false` and `upstream_status=null`. Malformed `search_failed.details`
fallback is `{engine:null,status:"not_configured",reason:"no_fallback_engine"}`.

## d3 · Filter mapping and result resolution

| Tool filter | SearXNG parameter | Notes |
| --- | --- | --- |
| `source` | `categories` | `web`->`general`, `news`/`images`/`videos` same |
| `recency_days` | `time_range` | 1 -> `day`; 2-7 -> `week`; 8-30 -> `month`; 31-365 -> `year`; None/<=0/>365 omit |
| `language` + `country` | `language` locale | explicit language base wins; country sets region |

Language normalization:
- Lowercase/strip; parse `^([a-z]{2,3})(?:[-_]([a-z]{2}))?$`; language must be present or derived;
  country must match `^[a-z]{2}$` (otherwise ignored).
- Default language by country: `br:pt`, `cn:zh`, `de:de`, `es:es`, `fr:fr`, `it:it`, `jp:ja`,
  `kr:ko`, `mx:es`, `nl:nl`, `pl:pl`, `pt:pt`, `ru:ru`, `se:sv`, fallback `en`.
- Region is the uppercase country code (no `gb`->`uk` alias): `country=gb` -> `en-GB`;
  `country=jp` -> `ja-JP`; `country=kr` -> `ko-KR`; `country=mx` -> `es-MX`; `country=br` -> `pt-BR`.
  If language carries a region and country is absent, use that region uppercase (e.g. `en-us` ->
  `en-US`); if country is also given, country wins. If language is absent and country is absent,
  omit. Invalid/unsupported values are omitted rather than sent.
- SearXNG has no standalone country parameter; engines support `time_range`/locale variably.

Resolution bound: validate all normalized rows with `validate_rows`, then select at most
`filters.limit + 10` valid rows in ranked order for concurrent resolution (one bounded lookahead
window). Deduplicate resolved rows by canonical `normalize_url` (moved from `fusion.py` to
`row_validation.py`), keeping first-occurrence order; duplicate merge keeps first non-empty title,
longest description, first supplied `published_date`, and unions `engines` in encounter order. Truncate
to `filters.limit`; accepted count reports returned rows. A resolution timeout with valid rows and no
accepted rows reports `error/timeout`; otherwise no accepted rows with raw rows reports
`error/invalid_result`. Counts/reasons for malformed/rejected rows are logged safely (no raw values).

## d4 · Client trust, redirects and lifecycle

- `SearxngClient` owns a separate `httpx.AsyncClient` (`follow_redirects=False`, timeout from
  `SEARXNG_TIMEOUT_SECONDS`), with no `URLGuard` hook because the configured SearXNG endpoint is
  trusted infrastructure; tests can inject an `httpx.AsyncClient` or fake backend. `WebSearchService.aclose()`
  closes the SearXNG client, guarded extraction/resolver client and browser.
- Redirects are never followed. `raise_for_status()` handles 4xx/5xx (existing classifier status/
  retryability); 3xx and non-200 2xx, malformed JSON/body/shape/`results`/`unresponsive_engines`
  raise `SearchEngineUnexpectedResponseError(upstream_status=response.status_code)` -> classified
  `unexpected_response`, non-retryable, observed status; no request to `Location`.
- Result URLs remain untrusted and pass through `ProviderURLResolver`/`URLGuard` (DuckDuckGo
  `uddg`, Brave `/go/v1/` allowlisted resolution unchanged).

## d5 · Config migration

- Remove: `BRAVE_API_KEY`, `DDGS_BACKEND`, `ENGINE_TIMEOUT_SECONDS` (pydantic `extra="ignore"` means
  stale env vars are ignored silently; docs state removal).
- Add: `SEARXNG_BASE_URL` (default `http://localhost:8080`), `SEARXNG_TIMEOUT_SECONDS` (default 15,
  > 0). Base URL validation requires http/https, host, no userinfo/query/fragment; trailing slash
  trimmed; path prefix allowed (e.g. `http://host/searxng/` -> request `http://host/searxng/search`).
  Applied to both httpx client timeout and service deadline. Release ships as `5.0.0` (D10).
- Compose sets `SEARXNG_BASE_URL=http://searxng:8080`; host-run MixSearch defaults to localhost:8080
  and therefore needs an independently running SearXNG or an explicit endpoint/override port.
- Keep: `MAX_CONTENT_LENGTH`, `MAX_CONCURRENT_REQUESTS`, `ALLOW_PRIVATE_URLS`, Service Kit settings.

## d7 · Container runtime and config verification

- Pinned image Dockerfile: runs Granian (`exec /usr/local/searxng/.venv/bin/granian
  searx.webapp:app`), files owned 977:977; env `GRANIAN_PROCESS_NAME`, `GRANIAN_INTERFACE=wsgi`,
  `GRANIAN_HOST=::`, `GRANIAN_PORT=8080`, `GRANIAN_WEBSOCKETS=false`, `GRANIAN_BLOCKING_THREADS=4`,
  `GRANIAN_WORKERS_KILL_TIMEOUT=30s`, `GRANIAN_BLOCKING_THREADS_IDLE_TIMEOUT=5m`. Trial
  `UWSGI_WORKERS`/`UWSGI_THREADS` are ignored; use Granian env/defaults, avoid extra workers per
  upstream advice.
- `use_default_settings: true` merges user engine entries into defaults by name
  (`searx/settings_loader.py:update_settings`), retaining `inactive: true` unless user sets
  `inactive: false`. Trial config set only `disabled:false` for startpage, mojeek and github code,
  so they stayed inactive; permanent config sets `inactive:false` for those. Trial-added
  `stackexchange` extends missing default name with default categories `general`; active shortcut
  set (including Yahoo `yh`, `stackexchange` default `-`) has no duplicates at d32e8c0b9.
- Trial engine list: duckduckgo, bing, startpage, qwant, mojeek, yahoo, wikipedia, wikidata, arxiv,
  github, github code, hackernews, stackexchange, pypi, docker hub, plus ahmia/torch disabled.
  Inherited active defaults include Google CSE/news/videos, bing images/news/videos, etc.; keep them
  per API scope, verify effective config in live container.
- Entrypoint creates `settings.yml` from template only if missing; if `/etc/searxng` shown from the
  image is owned `searxng:searxng` (UID 977), no chown is needed. Delivery mounts the committed
  `../searxng/settings.yml` read-only as a single file at `/etc/searxng/settings.yml`, not the
  directory, so the host checkout keeps its owner and is never chowned; `SEARXNG_SECRET` overrides
  `server.secret_key`; mode is 644, dir 755 (not world-writable), and live check verifies host
  ownership unchanged and container readability/owner of `/etc/searxng`.
- Compose: SearXNG has no published port, Granian env verified against the pinned image (e.g.
  `GRANIAN_BLOCKING_THREADS=4`; no `UWSGI_*`/extra workers), healthcheck on
  `http://127.0.0.1:8080/healthz`, json-file logging 10m/3, restart unless-stopped; MixSearch
  `depends_on: searxng: condition: service_healthy` and `SEARXNG_BASE_URL=http://searxng:8080`.
  `/health` stays liveness; search failures report `search_failed` until SearXNG recovers. Live test
  uses a separate compose project, override container names and free host port (e.g. 3010) so the
  existing `mcp-mixsearch` on 3002 is untouched.

## Test disposition and verification

- Keep: `test_url_safety.py`, `test_extraction.py`, `test_ci_gate.py`, `test_server.py`;
  adapt `test_protocol_compliance.py`, `tests/_protocol_support.py` and `protocol_stdio_*.py`
  to a controlled fake SearXNG client/HTTP seam.
- Adapt: `test_filters.py`, `test_service.py`, `test_search_reliability.py` (resolver/validation/
  observability tests kept; fake-engine tests rewritten to fake `SearxngClient`/mock transport),
  `test_structured_output.py`, `test_discovery_contract.py`, `test_tools.py`,
  `test_contract_doc_examples.py`, `test_extraction_integrity.py` (uses old engine seam),
  `test_live.py`, `test_docker_publish.py`.
- Remove: `tests/test_engines.py`, `tests/test_fusion.py`; move only needed canonical dedupe/merge
  tests to `tests/test_searxng.py`/row-validation coverage.
- Add focused coverage: normalization/attribution/date/malformed rows/all-malformed ->
  `invalid_result`; malformed payload classification; redirect 302+JSON not followed; client timeout wiring;
  filter/locale mapping boundaries; resolution lookahead bound; degraded/empty/failed +
  retry-bound/no-provider-retry; URL wrapper safety; instruction byte budget; Compose/settings
  invariants (digest, no host port, secret interpolation, JSON format, inactive flags, no UWSGI,
  caps, non-world-writable files).
- Live check uses independent Compose project with override names/port; record all fields from
  `docs/demos/README.md` (Result, Machine, Versions, Who ran it, Commands, Observations) plus PR link.
