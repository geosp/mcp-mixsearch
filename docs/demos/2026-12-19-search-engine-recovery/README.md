# Manual check · Issue #35 DDGS defaults and wrapper normalization

## Result

Result: PASS - deterministic checks pass, and the branch image live HTTP MCP repeat returned safe
structured results with no relative URLs and no wrapper-literal results. DDGS outcomes were `empty`
during the image check because its selected/scraped backends returned no rows/throttled (the
documented empty-signal behavior); one live query also exercised the documented upstream DuckDuckGo
HTTP 202 `rate_limited` outcome (`status=partial`, fallback attempted and timed out). DuckDuckGo HTML
carried the successful result sets.

## Machine

- Host: `Linux 7.1.7-200.fc44.x86_64` (local development checkout)
- CPU/GPU: 16 CPUs; no GPU required
- Docker: local Docker daemon on the same host
- Python for checks/live repeat client: 3.13.9 (image runtime: python:3.14-slim)

## Versions

- **Verified build:** branch image `ghcr.io/geosp/mcp-mixsearch:local-4.0.0-recovery`
  (ID `sha256:a262901aea9370bb20c2a50f2025594efaa7785c10472eda26efead783cc0639`) built from
  branch `feat/35-search-engine-recovery` code at commit
  `1ed46d0f88de1b3141ddbc8665c49039216be5c4` (later commits in the branch are docs/tests fixes).
  Package `mcp-mixsearch 4.0.0`; `mcp-service-kit 0.4.1`; FastMCP `4.1.4`; `ddgs 9.16.1`;
  trafilatura `2.3.1`; Playwright `1.65.2`; no Brave API key; `DDGS_BACKEND` unset (web default
  `startpage`).
- **Container command:** `docker run -d --rm --name mcp-mixsearch-recovery -p 3003:3000 -e
  MCP_AUTH_ENABLED=false ghcr.io/geosp/mcp-mixsearch:local-4.0.0-recovery` (image tag above).
- **Container context:** the local stack container was still running
  `ghcr.io/geosp/mcp-mixsearch:local-4.0.0` from main before this branch check.
- **PR link:** added by the pull request that closes #35 (this record is linked from its body).

## Who ran it

Kilo agent session on 2026-12-19 at the owner's request, in the local checkout and local Docker.

## Commands

Checks:

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -q
uv run .agents/sync_agents.py --check
```

Build and live HTTP MCP check against the branch image:

```bash
docker build -t ghcr.io/geosp/mcp-mixsearch:local-4.0.0-recovery .
docker run -d --rm --name mcp-mixsearch-recovery -p 3003:3000 \
  -e MCP_AUTH_ENABLED=false ghcr.io/geosp/mcp-mixsearch:local-4.0.0-recovery
curl -sS http://127.0.0.1:3003/health

uv run python docs/demos/2026-12-18-search-reliability-integrity/live_repeat.py \
  http://127.0.0.1:3003/mcp

# one-off MCP query through the same container:
# full_web_search(query="python asyncio tutorial", limit=5, include_content=False)
```

An earlier source-tree HTTP MCP run used
`uv run mcp-mixsearch --mode http --host 127.0.0.1 --port 4010 --no-auth --tool-discovery dynamic`
with the same `live_repeat.py` client. Direct `ddgs` probes used safe public queries such as
`DDGS(timeout=8).text("python asyncio tutorial", max_results=5, backend="startpage")`.

## Observations

- **Checks:** `uv sync --locked` completed; `ruff check`/`format --check` reported 171 files
  formatted; `mypy` reported no issues in 17 source files; `pytest -q` passed 467 tests (2 skipped,
  4 deselected); `sync_agents.py --check` reported 0 generated agent files out of date.
- **Branch image health:** `/health` returned
  `{"status":"healthy","service":"mixsearch","version":"4.0.0"}`.
- **Branch image live HTTP MCP repeat:** searches returned (in order)
  1. `status=success`, 8 results, DDGS `empty` (0), DuckDuckGo `success` (8), fallback `not_needed`.
  2. `status=partial`, 0 results, DDGS `empty` (0), DuckDuckGo `error` `rate_limited`
     `upstream_status=202`, fallback `Brave` `attempted` with `timeout`. This is the documented
     upstream-throttling limitation; the two-attempt retry policy is unchanged.
  3. `status=success`, 5 results, DDGS `empty` (0), DuckDuckGo `success` (5), fallback `not_needed`.
  All three reported `relative_urls=0`; no result advertised a relative or wrapper URL. Single-page
  checks returned GitHub API JSON as text (292 words) and Stack Overflow 403 as `extraction_blocked`
  with a request ID. The one-off `python asyncio tutorial` search returned `success`, 5 results,
  DDGS `empty`, DuckDuckGo `success` 5, `relative_urls=0`.
- **Direct ddgs probes:** earlier on the same host, `backend="startpage"` returned 5 direct
  `https://...` rows passing `validate_rows`; `backend="brave"` returned `/go/v1/<token>` rows that
  `ProviderURLResolver` rejected with `UnsafeURLError: provider redirect did not redirect` because
  Brave returns HTTP 200 url-cloak HTML. During the later image check all ddgs backends returned
  `"No results found."`/empty (provider throttling), matching the documented DDGS empty-outcome
  limitation; no relative or wrapper URLs were advertised.
- **Deterministic guarantees:** tests cover unset/blank `DDGS_BACKEND` selecting `startpage` for web
  and `auto` for news/images/videos, explicit override pass-through, protocol-relative normalization
  across text/news/images/videos, and documentation consistency; existing resolver tests cover
  guarded `uddg` unwrapping.
