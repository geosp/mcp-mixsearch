# MCP MixSearch

A Model Context Protocol (MCP) server for web search with structured results and content extraction,
backed by one configured [SearXNG](https://github.com/searxng/searxng) instance.

## Features

- **SearXNG Search Backend**: SearXNG owns provider integrations, multi-engine execution, result
  aggregation/ranking/deduplication and provider health. MixSearch sends one JSON search request and
  preserves SearXNG's ranked order, upstream provider attribution and result limit
- **Structured Diagnostics**: one aggregate `SearXNG` outcome plus compatible error outcomes for
  SearXNG `unresponsive_engines`; `status` separates requested-limit fulfillment from upstream
  provider health (`success`, `partial`, `empty` and `search_failed`), so a full result set can be
  `success` while provider error diagnostics are retained; request IDs and retrieval timestamps are
  MixSearch-generated and publication dates are passed through verbatim from SearXNG only when
  supplied
- **Advanced Filtering**: source/category, recency/time-range, language and country-locale filters
  mapped to native SearXNG parameters (see [Filter behavior](#filter-behavior-and-upstream-differences))
- **Full Content Extraction**: Main-content extraction with [trafilatura](https://trafilatura.readthedocs.io); JSON media types pretty-print as text, raw text/XML stays raw, binary content fails safely, and a shared headless Firefox is used only for unblocked client-rendered HTML shells (blocked/challenge pages are reported as `blocked` and never rendered)
- **Safe Fetching**: Only public http(s) result/extraction URLs are fetched (see [Security](#security));
  result URLs (including provider-wrapper URLs) pass through the existing guarded resolver
- **Two Transports**: MCP over stdio or streamable HTTP, built on [mcp-service-kit](https://github.com/geosp/mcp-service-kit)
- **Structured Results**: typed `outputSchema`/`structuredContent` with explicit status, outcome
  diagnostics (`error_code`, `retryable`, `upstream_status`), required `fallback`, `request_id`,
  schema-enforced extraction states including `blocked`, content-type-aware routing, and diagnostics
  footers/error text visible to text-only hosts. See [docs/tool-contract.md](docs/tool-contract.md)
  and [docs/compatibility.md](docs/compatibility.md)

## Quick Start

SearXNG must be running and its JSON API enabled. Docker Compose starts both services for you.

### Docker Compose (recommended)

```bash
# In docker/mcp (builds locally) or docker/prod (published image)
cd docker/mcp
SEARXNG_SECRET="$(openssl rand -hex 32)" docker compose up --build -d
```

MixSearch connects internally to `http://searxng:8080`; SearXNG publishes no host port. Set
`MCP_HOST_PORT` (default `3000`) to change the MCP host port. See [docker/README.md](docker/README.md).

### Host Install and Run

```bash
uv sync

# Start an independently deployed SearXNG with JSON enabled, or point at one:
export SEARXNG_BASE_URL=http://localhost:8080

# Run in MCP stdio mode (default)
uv run mcp-mixsearch

# Run in MCP HTTP mode (local use: no auth)
uv run mcp-mixsearch --mode http --no-auth
```

## Configuration

Set environment variables in a `.env` file or export them. CLI flags take precedence over `.env`.
The legacy `BRAVE_API_KEY`, `DDGS_BACKEND` and `ENGINE_TIMEOUT_SECONDS` variables are removed and
ignored; see [Migration from legacy DDGS configuration](#migration-from-legacy-ddgs-configuration).

```env
# Server Configuration (mcp-service-kit)
MCP_TRANSPORT=stdio     # or 'http'  (--mode)
MCP_HOST=0.0.0.0        # (--host)
MCP_PORT=3000           # (--port)
MCP_AUTH_ENABLED=false  # (--no-auth)

# Web Search Configuration
SEARXNG_BASE_URL=http://localhost:8080  # trusted SearXNG base URL (Compose uses http://searxng:8080)
SEARXNG_TIMEOUT_SECONDS=15              # SearXNG request deadline including bounded retries
MAX_CONTENT_LENGTH=500000               # default per-page content limit (characters)
MAX_CONCURRENT_REQUESTS=5               # concurrent page extractions
ALLOW_PRIVATE_URLS=false                # true allows private/loopback URLs for extraction (trusted networks only)
```

`SEARXNG_BASE_URL` must be an http/https base URL without credentials, query or fragment; trailing
slashes are trimmed and an optional path prefix is retained. `SEARXNG_TIMEOUT_SECONDS` must be > 0.
The endpoint is trusted infrastructure, so the SearXNG client does not follow redirects and does not
use the extraction URL guard; result URLs still do.

## Running Modes

### MCP Stdio Mode (Default)

```bash
uv run mcp-mixsearch --mode stdio
# Or just run without flags
uv run mcp-mixsearch
```

### MCP HTTP Mode

```bash
uv run mcp-mixsearch --mode http --port 3000 --no-auth
# Or via the environment
MCP_TRANSPORT=http MCP_AUTH_ENABLED=false uv run mcp-mixsearch
```

The server has no auth provider, so HTTP mode needs `--no-auth` (`MCP_AUTH_ENABLED=false`);
without it the server refuses to start. Put an authenticating gateway in front of it if it is
reachable by others.

In HTTP mode the server runs on `http://localhost:3000` with:
- MCP endpoint: `http://localhost:3000/mcp`
- Health check (liveness): `http://localhost:3000/health`

Search remains a separate call dependency: if SearXNG is unavailable, search tools return a
structured `search_failed` error with `details.request_id` and `engine_outcomes`; extraction tools
are unaffected.

Run `uv run mcp-mixsearch --help` for all options, including `--log-level`.

## Available Tools

1. **full_web_search**
   - SearXNG search with content extraction
   - Results preserve SearXNG ranked order and list upstream providers on each result's `Engines:` line
   - **Advanced filtering**: time, language/locale, content type filters
   - Args: query, limit (1-10), include_content, max_content_length, top_n, recency_days, source, language, country

2. **get_web_search_summaries**
   - Lightweight search returning only summaries
   - Same filtering capabilities as full_web_search
   - Args: query, limit (1-10), top_n, recency_days, source, language, country

3. **get_single_web_page_content**
   - Extract content from a specific URL
   - Args: url, max_content_length

## Search behavior and diagnostics

SearXNG performs the multi-provider search and ranking. MixSearch validates result rows, resolves
their URLs through the URL guard and provider-wrapper resolver, merges canonical duplicates in
first-occurrence order (preserving `engines`, first non-empty title, longest description and first
supplied `published_date`), and applies the requested `limit`.

`engine_outcomes` contains the aggregate `SearXNG` primary outcome first, followed by one non-retryable
`error` outcome per SearXNG `unresponsive_engines` entry in SearXNG order. Free-text upstream reasons
are mapped conservatively to existing `error_code` values; raw reason text is never exposed and
unresponsive rows carry `retryable=false` and `upstream_status=null` because SearXNG supplies neither
HTTP status nor retryability. `fallback` is always the required
`{engine: null, status: "not_configured", reason: "no_fallback_engine"}` decision. SearXNG endpoint
failures keep observed HTTP status/retry classification with at most two non-timeout attempts;
timeouts, malformed/redirect payloads and upstream provider rows are not retried.

Status rules use the normalized requested limit and the final accepted result count after URL
validation, resolution, canonical deduplication and truncation (the limit is an upper bound, not a
guarantee of relevant results):

- `success`: accepted results returned without provider errors; accepted results reaching the
  normalized requested limit even with unresponsive-provider error outcomes retained; or positive
  below-limit results with no provider errors
- `partial`: positive accepted results below the requested limit with unresponsive-provider error
  outcomes, or zero raw result rows with unresponsive-provider error outcomes (results may be zero)
- `empty`: SearXNG returned no raw result rows and no unresponsive providers
- `search_failed` (`isError`): SearXNG endpoint timeout/HTTP/malformed failure, all returned rows
  rejected as invalid/unsafe (`invalid_result`) or valid-row resolution timeout with no accepted rows
  (`timeout`), keeping existing precedence even when provider errors are present
- `result_count` for the `SearXNG` success outcome equals the number of returned unique resolved
  results after `limit` (equal to `total_results`)

### Filter behavior and upstream differences

- `source`: maps `web` -> SearXNG `categories=general`, and `news`/`images`/`videos` to the same
  category names; unknown sources normalize to `web`. Category coverage depends on the engines enabled
  in SearXNG.
- `recency_days`: `1` -> `time_range=day`, `2-7` -> `week`, `8-30` -> `month`, `31-365` -> `year`;
  other values omit the filter. SearXNG engines support time filters variably.
- `language`/`country`: sent as a normalized SearXNG `language` locale (for example
  `language=fr, country=CA` -> `fr-CA`; `country=jp` -> `ja-JP`; `country=br` -> `pt-BR`; defaults in
  `filters.py`). SearXNG has no separate country parameter; engines treat locale as a hint and may
  ignore it. Unsupported/invalid values are omitted rather than sent malformed.
- `limit` (clamped 1-10) is applied client-side after validation/resolution/deduplication; SearXNG
  supplies one ranked page of results. Duplicate upstream URLs or safety rejections can reduce the
  final count below `limit`.

Page content is fetched over HTTP and extracted with trafilatura. Pages that need JavaScript
or return a bot check are rendered in one shared headless Firefox, with a new browser context
per page.

## Security

The extraction and result-URL paths fetch URLs chosen by search results or the model, so they only
fetch **public http(s) URLs**. `file://` and other schemes are rejected, and so are hosts that resolve
to loopback, private, link-local (including cloud metadata such as `169.254.169.254`) or other
non-public addresses. The check runs before the fetch, on every HTTP redirect, and on every request
the browser makes. Result provider-wrapper URLs (DuckDuckGo `uddg`, Brave `/go/v1/`) are resolved only
through allowlisted guarded hops.

The configured `SEARXNG_BASE_URL` is trusted infrastructure and uses a separate HTTP client with
redirects disabled (so `http://searxng:8080` works on the private Compose network without weakening
the result URL guard). Set `ALLOW_PRIVATE_URLS=true` only on trusted networks where fetching internal
sites is intended.

Known limitation: DNS rebinding (a host that resolves to a public address when checked and a
private one when connected) is not prevented.

## Usage Examples

**Basic search:**
```json
{"query": "AI developments", "limit": 5}
```

**Advanced filtering:**
```json
{"query": "climate policy", "country": "FR", "language": "fr", "recency_days": 30, "source": "news"}
```

## Migration from legacy DDGS configuration

- Before 5.0.0, MixSearch queried Brave API, DDGS, DuckDuckGo HTML and a Brave browser fallback in
  parallel and fused ranks with reciprocal rank fusion.
- 5.0.0 removes those engines, search-specific blocked-page helpers, fusion, the `ddgs` dependency and
  the `BRAVE_API_KEY`, `DDGS_BACKEND` and `ENGINE_TIMEOUT_SECONDS` settings.
- Set `SEARXNG_BASE_URL` (default `http://localhost:8080`, Compose uses `http://searxng:8080`) and
  optional `SEARXNG_TIMEOUT_SECONDS`, and deploy SearXNG with JSON enabled. Compose includes a pinned
  private `searxng` service requiring `SEARXNG_SECRET`; see [docker/README.md](docker/README.md).
- Legacy DDGS-specific work (issue #35) is superseded by the SearXNG backend and was closed by the
  owner as superseded; the replacement search/extraction behavior is verified by the 5.0.0 live
  check recorded in [docs/demos/2026-12-19-searxng-migration/README.md](docs/demos/2026-12-19-searxng-migration/README.md).

## Project Structure

```
mcp-mixsearch/
├── features/             # Feature implementations
│   └── web_search/       # Web search feature
│       ├── __init__.py
│       ├── service.py    # SearXNG orchestration, URL resolution and content extraction
│       ├── searxng.py    # Trusted async SearXNG JSON client and response normalization
│       ├── extraction.py # HTTP + trafilatura extraction with browser fallback
│       ├── browser.py    # Shared headless Firefox
│       ├── filters.py    # Normalized search filters and native SearXNG parameters
│       ├── row_validation.py # Row checks, canonical URL normalization and duplicate merge
│       ├── url_safety.py # Public http(s) URL guard and provider wrapper resolver
│       ├── models.py     # SearchResult and diagnostics models
│       ├── schemas.py    # Structured output models
│       ├── tool.py       # MCP tool registrations
│       ├── instructions.md          # Full web search documentation
│       ├── instructions_summaries.md # Search summaries documentation
│       └── instructions_single_page.md # Single page extraction documentation
├── docker/               # Compose files and SearXNG settings (searxng/settings.yml)
├── tests/                # pytest suite (offline by default)
├── config.py             # Configuration management
├── server.py             # Main server entry point
├── pyproject.toml        # Project configuration
├── uv.lock               # Dependency lock file
├── README.md
└── LICENSE
```

## Development

### Testing

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest
uv run pytest -m live  # live tests against a real SearXNG instance (SEARXNG_BASE_URL) and websites
uv run .agents/sync_agents.py --check
```

Browser-based paths need Firefox for Playwright: `uv run playwright install firefox`.
CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs ruff, mypy, pytest and agent sync on
pull requests and pushes to `main`.

### Building

```bash
uv build
```

## Dependencies

- **mcp-service-kit**: MCP server infrastructure (transports, CLI, config)
- fastmcp: MCP protocol implementation
- **SearXNG** (external service): web search backend, deployed via Compose or independently
- httpx: HTTP client for SearXNG search requests and content extraction
- trafilatura: Main-content extraction
- playwright: Browser automation for dynamic content (the Docker image installs Firefox with the version locked in `uv.lock`)
- beautifulsoup4: HTML parsing
- fake-useragent: Random user agents

## License

See LICENSE file.
