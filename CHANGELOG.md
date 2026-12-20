# Changelog

Notable changes for people who run or call mcp-mixsearch. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Add an entry under `Unreleased` in every pull request
that changes behavior, configuration or tool output.

## [Unreleased]

## [5.0.0] - 2026-12-19

### Added

- SearXNG is the sole search backend via a small async JSON client configured by
  `SEARXNG_BASE_URL` and `SEARXNG_TIMEOUT_SECONDS`; SearXNG owns provider integrations, aggregation,
  ranking, deduplication and provider health. (#36)
- Native filter mapping: `source` -> SearXNG `categories`, `recency_days` -> `time_range`, and
  `language`/`country` -> a normalized SearXNG `language` locale; upstream differences (no separate
  country parameter, engine-specific time/locale support) are documented. (#36)
- `unresponsive_engines` entries map to compatible non-retryable `engine_outcomes` error rows after
  the aggregate `SearXNG` primary outcome; aggregate `status` separates requested-limit fulfillment
  from provider health: full-limit results are `success` even with provider errors (diagnostics
  retained), below-limit results are `partial` only with provider errors, zero raw rows are `partial`
  with provider errors and `empty` without, and endpoint/all-invalid/timeout failures keep
  `search_failed` precedence. (#36)
- Compose now runs a pinned private `searxng` service
  (`searxng/searxng:2026.12.19-d32e8c0b9@sha256:fef6fc765bbf465797b1aa22373b0f034ed2b92943f39ded6d91ab6a7704b84d`)
  with committed non-secret `docker/searxng/settings.yml`, JSON API enabled, `/healthz` healthcheck,
  `SEARXNG_SECRET` required from the environment, read-only single-file settings mount and no host
  port; MixSearch uses `SEARXNG_BASE_URL=http://searxng:8080`. (#36)

### Changed

- **Breaking (deployment/config):** removed `BRAVE_API_KEY`, `DDGS_BACKEND` and
  `ENGINE_TIMEOUT_SECONDS`; configure `SEARXNG_BASE_URL` (default `http://localhost:8080`) and
  optional `SEARXNG_TIMEOUT_SECONDS` (default 15 s). Operators must deploy SearXNG with the JSON API
  enabled; host runs need an independently running SearXNG or explicit endpoint. (#36)
- **Behavior:** `fallback` is always
  `{engine: null, status: "not_configured", reason: "no_fallback_engine"}`; `engine_outcomes` uses
  `SearXNG` plus unresponsive provider names; `result_count` for the SearXNG success outcome is the
  returned unique resolved row count after `limit` (equal to `total_results`); unresponsive provider
  rows are `retryable=false` with `upstream_status=null`; SearXNG endpoint failures keep observed
  HTTP status/retryability with at most two non-timeout attempts. Tool names, arguments, output
  schema fields/enums and discovery remain unchanged. (#36)
- Search results preserve SearXNG order, provider attribution and verbatim `publishedDate`/`pubdate`
  dates; canonical duplicate merge and URL validation/resolution stay in MixSearch, with URL guard
  and content extraction unchanged. (#36)
- Tool instructions and documentation now describe SearXNG provenance and parameters without
  increasing instruction payload; version bumped to **5.0.0** (Service Kit remains `v0.4.1`). (#36)

### Removed

- Direct Brave API, DDGS, DuckDuckGo HTML and Brave browser search engines, the `ddgs` dependency,
  reciprocal rank fusion and browser search fallback, search-only blocked-page selectors, legacy
  search configuration and their exclusive tests. (#36)
- Issue #35's DDGS-specific fixes are superseded by this migration and issue #35 was closed by the
  owner as superseded; replacement search/extraction behavior is verified by the 5.0.0 live check. (#36)

## [4.0.0] - 2026-12-18

### Added

- Per-engine diagnostics (`error_code`, `retryable`, `upstream_status`) and a required explicit
  `fallback` decision on both search tools; result counts reflect accepted resolved rows, with
  deterministic `invalid_result`/`timeout` outcomes for rejected/resolution-timeout rows. (#30)
- Request IDs in success payloads and provider error details, provider stage-duration logs with
  redacted query/URL identifiers, and diagnostics footers in search Markdown plus diagnostics in
  provider error text. (#30)
- Bounded retries/backoff honoring `Retry-After` within the per-engine deadline (timeouts never
  retried), DDGS exception classification and safe engine-code mappings. (#30)
- Guarded URL resolution for allowlisted provider redirects (`/l/?uddg=`, relative `/go/v1/...`),
  structural merged-row rejection and canonical duplicate fusion preserving engine provenance. (#30)
- DDGS video `published` mapped to `published_date`; explicit engine dates ordered by rank/engine
  order. (#30)

- Extraction `error_code` adds `blocked` for challenge/consent/denial pages; content-type routing
  pretty-prints JSON, returns raw text/XML, rejects binary/malformed content, skips browser fallback
  after explicit denials, checks browser navigation status and maps single-page extraction failures to
  `extraction_blocked`/`fetch_failed`/`timeout`/`extraction_failed`. (#30)

### Changed

- **Breaking:** contract moves to 4.0.0: required `fallback`/`request_id`/engine diagnostic fields,
  new search Markdown diagnostics footer, provider error `details.request_id`, and URL/row validation
  semantics. Update strict clients from the advertised schema; see `docs/compatibility.md`. (#30)
- Provider logs correlate tool/engine/fallback/validation stages by request ID with durations and
  redact raw query/URL secrets; third-party `primp`/`ddgs` INFO URL/exception logs are suppressed or
  anonymized. (#30)

## [3.0.0] - 2026-12-17

### Added

- `engine_outcomes` on `full_web_search` and `get_web_search_summaries`: one ordered
  `{engine, role, status, result_count}` record per configured primary engine plus an attempted
  fallback. Statuses are `success`, `empty`, `error`, `timeout`, and `unsupported`; unsupported
  engines are not called and do not count as search success or failure. (#28)
- Explicit search `status`: `success`, `partial` (at least one applicable engine failed/timed out,
  available results kept) and `empty` (all applicable engines succeeded with no matches). (#28)
- Structured `search_failed` error with `details.reason` (`all_engines_failed` or
  `no_applicable_engine`) and `details.engine_outcomes` when no applicable engine succeeds. (#28)
- Extraction `fetch_status` vocabulary `not_requested | success | empty | error` with
  schema-enforced enum and boundary-model validation of matching content/preview/word-count/error
  fields; extraction failures carry stable `error_code` and sanitized messages per result. (#28)
- Service Kit v0.4.1, which normalizes framework tool-execution failures into structured
  `invalid_arguments`, `unknown_tool`, `tool_error`, `authorization_error` and `internal_error`
  envelopes. (#28)

### Changed

- **Breaking:** search `status` is no longer always `"success"`; all-engine failure now returns
  `isError` with `search_failed` instead of an empty success; response models require
  `engine_outcomes`. Update consumers to branch on `isError`/`error.code` and `status` before caching
  or ingesting. See `docs/compatibility.md` for the 2.0.0 → 3.0.0 migration. (#28)
- **Breaking:** full-search `include_content=False` now reports `fetch_status: "not_requested"` (not
  `"success"`), `success` requires non-null non-empty content, a blank extraction reports `"empty"`,
  and failed extraction reports a stable `error_code` and fixed sanitized `error` message with null content. (#28)
- **Breaking:** provider errors are classified and redacted: search execution failure is
  `search_failed` with safe details, unexpected service/formatting/model-building failures are
  `internal_error` with a fixed safe message, and `url_not_allowed` keeps only the URL guard's safe
  domain reason. Raw exception text/tracebacks are no longer exposed in tool errors, provider logs
  or per-result extraction errors; extraction failures expose stable `error_code` values and
  sanitized messages. Framework errors now carry
  `structuredContent.error.code` via Service Kit v0.4.1 instead of bare text. (#28)
- Version bumped to **3.0.0** for the breaking search/extraction/error contract; Service Kit pinned to
  `v0.4.1` in `pyproject.toml` and `uv.lock`. (#28)

### Fixed

- All applicable search engines failing no longer masquerades as `status: "success"` with zero
  results; legitimate no-match is `status: "empty"`, and mixed success/failure is `partial` with
  outcomes preserved. (#28)
- Response-building, formatting and boundary-validation bugs no longer report `search_failed` with
  raw exception text; they return safe `internal_error` distinct from search execution failure. (#28)
- `SearchResponse`/`SummaryResponse` reject undocumented `status`/`fetch_status` strings via the
  advertised schema, and extraction-state field combinations are validated before serialization.
  (#28)
- The protocol compliance fixture binds owned sockets before serving, uses daemon server threads
  with startup-failure capture and bounded joins, and drives a real `WebSearchService` with
  controlled engines/extractor across stdio, Streamable HTTP, eager and dynamic modes. (#28)
- Engine attempts returning a non-list result or raising their own `TimeoutError` are recorded as
  `error` outcomes instead of turning the call into `internal_error` or a provider timeout;
  `timeout` is reserved for the provider's per-engine time limit. Contract docs/examples define
  timeout precisely, show realistic engine sets including
  `DuckDuckGo`, and note that `no_applicable_engine` requires custom engine configurations. (#28)
- DuckDuckGo HTML and Brave browser scraping now recognize genuine no-match pages versus
  anti-bot/blocked, malformed or unrecognized responses. Blocked/unrecognized pages raise engine
  errors (`error` outcomes, partial or `search_failed`) rather than masquerading as legitimate empty
  results; deterministic tests cover each page class through engine and service paths. (#28)
- Provider extraction failures expose stable `error_code` values
  (`url_not_allowed`, `fetch_failed`, `timeout`, `extraction_failed`) and fixed sanitized `error`
  messages; raw exception text is retained only as class names/codes in server-side logs. (#28)

## [2.0.0] - 2026-12-16

### Added

- All three web-search tools (`full_web_search`, `get_web_search_summaries`,
  `get_single_web_page_content`) now advertise a documented `outputSchema` and return native,
  schema-valid `structuredContent` — title, url, description, contributing `engines`,
  `published_date` (engine-provided, else null), `retrieved_at`, and for full search the
  `full_content`/`content_preview`/`word_count`/`fetch_status`/`error` per result. The existing
  human-readable Markdown is returned unchanged alongside it. A tool-level failure returns
  `isError` with a structured `{code, message}` error (`url_not_allowed`, `search_failed`,
  `internal_error`). This lets programmatic clients (e.g. `mx-knowledge`) ingest results without
  parsing Markdown. (#26)

### Changed

- **Breaking for catalog-reading clients:** upgraded the Service Kit to v0.4.0, which validates typed
  tool output and defaults to dynamic tool discovery. `tools/list` now returns only `search_tools` and
  `call_tool`, so clients that enumerate the catalog to find tools must call `search_tools` first; set
  `MCP_TOOL_DISCOVERY=eager` to restore the direct catalog. (Invoking a tool by its exact name still
  works in dynamic mode.) (#26)
- **Breaking for Docker deployments:** the Docker image now holds the app, installed at build time
  from `uv.lock`, so an image tag pins the code it runs and startup downloads nothing. The
  image's entrypoint is `mcp-mixsearch` (it was `uvx`), and it serves HTTP by default
  (`MCP_TRANSPORT=http`). To migrate, remove `command:` from your compose file, or keep only the
  server's options, for example `command: ["--port", "3001"]`. (#14)
- The image's Firefox is installed by the Playwright version locked in `uv.lock`; the Dockerfile
  no longer pins Playwright separately. (#14)
- `latest` is pushed only from `main`, and `main` and `latest` only from the tip of `main`.
  Release tags no longer move `latest`. (#14)
- The dev compose file (`docker/mcp/`) builds and runs the image without mounting the source;
  rebuild it to pick up code changes. (#14)

### Fixed

- `/health` and the MCP server info report the installed package version. They reported `1.0.0`
  on v1.1.0. (#14)

## [1.1.0] - 2026-11-17

### Added

- Search results are merged from several engines. The Brave Search API (when `BRAVE_API_KEY` is
  set), DDGS and DuckDuckGo HTML are queried in parallel. Their results are ranked by reciprocal
  rank fusion, and duplicate URLs are merged. (#11)
- Each result in `full_web_search` and `get_web_search_summaries` has an `Engines:` line naming
  the engines that returned it, for example `Engines: BraveAPI, DDGS`. The line follows
  `Description:`, and every other line is unchanged. (#11)
- `ENGINE_TIMEOUT_SECONDS` (default `10`): how long to wait for each engine queried in parallel.
  An engine that fails or times out is logged and skipped. (#11)

### Changed

- The Brave browser engine (headless Firefox) runs only as a fallback, when a web search returns
  fewer results than `limit`. Before, it was the third engine tried on every search that reached
  it. (#11)
- News, image and video searches no longer fall back to the DuckDuckGo HTML page or the Brave
  browser engine. Those returned plain web pages for every source. If DDGS fails, such a search
  now returns no results. (#11)
- A typical search now waits for the slowest engine queried in parallel, up to
  `ENGINE_TIMEOUT_SECONDS`, and sends more requests per search to the search engines. (#11)

### Removed

- The word-overlap quality check that picked one engine's results. (#11)

## [1.0.0]

The version in `pyproject.toml` before the first tagged release. It was never tagged.

- MCP tools `full_web_search`, `get_web_search_summaries` and `get_single_web_page_content`, over
  stdio or streamable HTTP, built on mcp-service-kit.
- Engines tried one at a time: the Brave Search API (with a key), DDGS, the Brave browser engine
  and DuckDuckGo HTML. The first result set that passed a quality check was used.
- Page content extraction with trafilatura. A shared headless Firefox renders pages that need
  JavaScript.
- Only public http(s) URLs are fetched.

[Unreleased]: https://github.com/geosp/mcp-mixsearch/compare/v4.0.0...HEAD
[5.0.0]: https://github.com/geosp/mcp-mixsearch/compare/v4.0.0...v5.0.0
[3.0.0]: https://github.com/geosp/mcp-mixsearch/compare/v2.0.0...v3.0.0
[2.0.0]: https://github.com/geosp/mcp-mixsearch/compare/v1.1.0...v2.0.0
[1.1.0]: https://github.com/geosp/mcp-mixsearch/releases/tag/v1.1.0
