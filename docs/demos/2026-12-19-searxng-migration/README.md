# Manual check · SearXNG migration live verification

- **Result:** pass
- **Machine:** 16 vCPU AMD Ryzen 9 8945HS w/ Radeon 780M Graphics, no GPU used, Fedora Linux 44 Workstation (kernel `7.1.7-200.fc44.x86_64`)
- **Versions:**
  - Commit checked: `6d438c2` (`feat/36-searxng-migration`, code fixes after the initial implementation commits `a6de977`, `6ff9cf8`, `566707a`)
  - `mcp-mixsearch` 5.0.0, `mcp-service-kit` 0.4.1, FastMCP 4.1.4, httpx 0.28.1, trafilatura 2.3.1, playwright 1.65.2
  - SearXNG `docker.io/searxng/searxng:2026.12.19-d32e8c0b9@sha256:fef6fc765bbf465797b1aa22373b0f034ed2b92943f39ded6d91ab6a7704b84d` (Granian runtime)
  - Docker 29.6.2, Docker Compose 5.3.1, uv 0.9.4
- **Who ran it:** Kilo agent, delegated by the owner
- **PR:** https://github.com/geosp/mcp-mixsearch/pull/38 (Closes #36; Related: #35)

## Commands

Live stack was started from the repository root with a temporary override that changed only container
names and the host port, in a separate Compose project (the existing `mcp-mixsearch` service on host
port 3002 was left running). `SEARXNG_SECRET` was generated locally for the check and is not recorded.

```bash
export MCP_HOST_PORT=18080
export SEARXNG_SECRET=<local random value>
cat > /tmp/kilo/searxng-migration-override.yml <<'YAML'
services:
  mcp-mixsearch:
    container_name: mcp-mixsearch-searxng-check
  searxng:
    container_name: searxng-mixsearch-check
YAML
docker compose -p mcp-mixsearch-searxng-check \
  -f docker/mcp/docker-compose.yml \
  -f /tmp/kilo/searxng-migration-override.yml up --build -d
```

Ownership/permissions before and after start:

```bash
stat -c '%u:%g %a %n' docker/searxng docker/searxng/settings.yml
docker exec searxng-mixsearch-check sh -c 'stat -c "%U:%G %a %n" /etc/searxng /etc/searxng/settings.yml; test -r /etc/searxng/settings.yml && echo settings_readable'
```

Effective SearXNG configuration and health inside the container:

```bash
docker inspect searxng-mixsearch-check --format '{{.State.Health.Status}}'
docker exec searxng-mixsearch-check python -c "import json, urllib.request; cfg=json.load(urllib.request.urlopen('http://127.0.0.1:8080/config', timeout=5)); engines={e['name']:e for e in cfg.get('engines',[])}; names=['duckduckgo','bing','startpage','qwant','mojeek','yahoo','wikipedia','wikidata','arxiv','github','github code','hackernews','stackexchange','pypi','docker hub','google cse','reuters']; print('enabled', sum(not engines[n].get('disabled',False) for n in names if n in engines)); sc={}; [sc.setdefault(e.get('shortcut'),[]).append(e['name']) for e in engines.values() if not e.get('disabled',False) and e.get('shortcut')]; print('duplicate_shortcuts', {k:v for k,v in sc.items() if len(v)>1}); print(urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=5).read().decode())"
```

A Python script using `fastmcp.Client("http://127.0.0.1:18080/mcp")` called:

- `get_web_search_summaries` with `{"query": "Python programming language", "limit": 3}`
- `full_web_search` with `{"query": "Python programming language", "limit": 2, "include_content": true}`
- `get_web_search_summaries` with `{"query": "world news", "source": "news", "recency_days": 7, "language": "en", "limit": 3}`
- `get_single_web_page_content` with `{"url": "https://example.com/"}`
- `get_single_web_page_content` with `{"url": "file:///etc/passwd"}`

Teardown and non-interference check:

```bash
docker compose -p mcp-mixsearch-searxng-check \
  -f docker/mcp/docker-compose.yml \
  -f /tmp/kilo/searxng-migration-override.yml down -v
docker ps --format '{{.Names}}\t{{.Status}}'
docker port mcp-mixsearch
```

## Observations

> Note: the status values in this original 2026-12-19 run predate the 2026-12-20 aggregate-status
> refinement. See the Addendum below: at-limit results accompanied by upstream provider errors now
> return `status="success"` with the provider error rows retained.

- Compose built `mcp-mixsearch` 5.0.0 and started `searxng-mixsearch-check` (healthy) before
  `mcp-mixsearch-searxng-check`; `/healthz` returned `OK`; the SearXNG healthcheck drove
  `service_healthy`. No host port was published for SearXNG.
- Host checkout ownership/mode stayed `1000:1000 755 docker/searxng` and `1000:1000 644
  docker/searxng/settings.yml` before and after start (single-file read-only mount; no host chown).
  Inside the container `/etc/searxng` remained `searxng:searxng 755`, the mounted settings file was
  readable (`644`), and the entrypoint ran Granian with the verified image defaults (no `UWSGI_*`).
- Effective config: 265 engines loaded; all 15 trial-provider entries enabled, including
  `startpage`, `mojeek` and `github code` (the trial `inactive:true` defaults were overridden); no
  duplicate active shortcuts (including Yahoo `yh`).
- `get_web_search_summaries` (`Python programming language`, limit 3): `isError=false`,
  `status="partial"`, 3 results in SearXNG order with upstream `engines` including
  `google cse`, `duckduckgo`, `bing`, `yahoo`; `engine_outcomes = [SearXNG success result_count=3,
  qwant error blocked, startpage error unexpected_response, wikidata error blocked]`, all provider
  rows `retryable=false` and `upstream_status=null`; `fallback = {engine:null,
  status:"not_configured", reason:"no_fallback_engine"}`; `request_id` present.
- `full_web_search` (`Python programming language`, limit 2, `include_content=true`):
  `isError=false`, `status="partial"`, same degraded-provider diagnostics; extractions succeeded for
  both results (`python.org` 176 words and Wikipedia 11,551 words; `fetch_status="success"`).
- News filter (`source=news`, `recency_days=7`, `language=en`, limit 3): `isError=false`,
  `status="partial"`, 3 results in SearXNG order with `bing news` attribution; `engine_outcomes =
  [SearXNG success result_count=3, reuters error http_error retryable=false upstream_status=null]`.
- `get_single_web_page_content` for `https://example.com/`: `isError=false`, extracted 25 words,
  `request_id` present. `file:///etc/passwd`: `isError=true`, `error.code="url_not_allowed"` with
  safe scheme message and `request_id` (no file content).
- Issue #35 was closed by the owner as superseded by the new backend; this live run verifies the
  replacement search, degraded-provider diagnostics, extraction and blocked-URL behavior.
- Teardown removed the temporary project/network/containers; the pre-existing `mcp-mixsearch`
  container remained up on host port `3002` throughout.
- Limitations observed: upstream provider availability varies by run (the pinned trial config can
  report degraded providers such as qwant/startpage/wikidata/reuters); these are reported as
  `partial` with non-retryable provider diagnostics rather than invented retry/status data.
  Filters follow SearXNG semantics: no separate country parameter, engine-dependent time/locale
  support, and client-side truncation to `limit` after validation/deduplication.

## Addendum · 2026-12-20 aggregate status refinement live MCP verification

- **Result:** pass
- **Machine:** same host as the manual check above (16 vCPU AMD Ryzen 9 8945HS w/ Radeon 780M, Fedora Linux 44 Workstation, kernel `7.1.7-200.fc44.x86_64`)
- **Versions:**
  - Commit checked: `cc77f1e` (`feat/36-searxng-migration`, aggregate status refinement)
  - `mcp-mixsearch` 5.0.0, `mcp-service-kit`, FastMCP, httpx and trafilatura as above
  - SearXNG `docker.io/searxng/searxng:2026.12.19-d32e8c0b9@sha256:fef6fc765bbf465797b1aa22373b0f034ed2b92943f39ded6d91ab6a7704b84d`
  - Docker 29.6.2, Docker Compose 5.3.1, uv 0.9.4
- **Who ran it:** Kilo agent, delegated by the owner
- **PR:** https://github.com/geosp/mcp-mixsearch/pull/38

### Commands

Isolated stack built from the refined working tree in a separate Compose project with overridden
container names and host port `18080`; the pre-existing `mcp-mixsearch` service on host port `3002`
and its `searxng` service were left untouched. `SEARXNG_SECRET` was generated locally and not
recorded.

```bash
export MCP_HOST_PORT=18080
export SEARXNG_SECRET=<local random value>
cat > /tmp/kilo/searxng-status-override.yml <<'YAML'
services:
  mcp-mixsearch:
    container_name: mcp-mixsearch-status-check
  searxng:
    container_name: searxng-status-check
YAML
docker compose -p mcp-mixsearch-status-check \
  -f docker/mcp/docker-compose.yml \
  -f /tmp/kilo/searxng-status-override.yml up --build -d --wait
uv run python /tmp/kilo/status_live_check.py
```

The Python script used `fastmcp.Client("http://127.0.0.1:18080/mcp")` to call:

- `get_web_search_summaries` with `{"query": "Python programming language", "limit": 3}`
- `full_web_search` with `{"query": "Python programming language", "limit": 2, "include_content": false}`
- `get_web_search_summaries` with `{"query": "world news", "source": "news", "recency_days": 7, "language": "en", "limit": 3}`

Teardown and non-interference check:

```bash
SEARXNG_SECRET=<local random value> docker compose -p mcp-mixsearch-status-check \
  -f docker/mcp/docker-compose.yml -f /tmp/kilo/searxng-status-override.yml down -v
docker ps --format '{{.Names}}\t{{.Status}}\t{{.Ports}}'
docker port mcp-mixsearch
```

### Observations

- All three live MCP calls returned `isError=false`, `status="success"`, `total_results == limit`,
  `request_id` present, and `fallback = {engine:null, status:"not_configured", reason:"no_fallback_engine"}`.
- `get_web_search_summaries` (`Python programming language`, limit 3): 3 accepted results;
  `engine_outcomes` kept the aggregate `SearXNG success result_count=3` first, followed by retained
  provider error rows (`duckduckgo blocked`, `qwant blocked`, `startpage unexpected_response`,
  `wikidata blocked`), all `retryable=false` and `upstream_status=null`.
- `full_web_search` (`Python programming language`, limit 2, `include_content=false`): 2 accepted
  results; `engine_outcomes` kept `SearXNG success result_count=2` first and the same retained provider
  error rows.
- News filter (`source=news`, `recency_days=7`, `language=en`, limit 3): 3 accepted results;
  `engine_outcomes` kept `SearXNG success result_count=3` first and `reuters error http_error`
  (`retryable=false`, `upstream_status=null`).
- This confirms the refined semantics live: requested-limit fulfillment is `success` while upstream
  provider errors remain visible in diagnostics. The pre-existing `mcp-mixsearch` container remained
  up on host port `3002` (`3000/tcp -> 0.0.0.0:3002`) before, during and after the check; the isolated
  project and containers were removed afterward.
