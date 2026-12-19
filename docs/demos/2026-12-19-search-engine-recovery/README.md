# Manual check · Issue #35 DDGS defaults and wrapper normalization

## Result

Result: PASS - deterministic checks pass, and the live HTTP MCP repeat on the branch build returned
safe structured results with no relative URLs; DDGS outcomes were `empty` during the repeat because
`startpage` returned no rows/throttled (the documented empty-signal behavior), while DuckDuckGo HTML
carried the result sets.

## Machine

- Host: `Linux 7.1.7-200.fc44.x86_64` (local development checkout)
- CPU/GPU: 16 CPUs; no GPU required
- Python: 3.13.9

## Versions

- **Verified source tree:** `mcp-mixsearch 4.0.0` at commit
  `1ed46d0f88de1b3141ddbc8665c49039216be5c4` (branch `feat/35-search-engine-recovery`, PR link added
  by the closing PR for #35); `mcp-service-kit 0.4.1`; FastMCP `4.1.4`; `ddgs 9.16.1`;
  trafilatura `2.3.1`; Playwright `1.65.2`; no Brave API key; `DDGS_BACKEND` unset (web default
  `startpage`).
- **Container context:** the local stack was running `ghcr.io/geosp/mcp-mixsearch:local-4.0.0` from
  main before this branch check.

## Who ran it

Kilo agent session on 2026-12-19 at the owner's request, in the local checkout.

## Commands

Checks:

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -q
uv run .agents/sync_agents.py --check
```

Live HTTP MCP repeat on the branch server (dynamic discovery, prints only whitelisted safe fields):

```bash
# terminal 1
uv run mcp-mixsearch --mode http --host 127.0.0.1 --port 4010 --no-auth --tool-discovery dynamic

# terminal 2
uv run python docs/demos/2026-12-18-search-reliability-integrity/live_repeat.py http://127.0.0.1:4010/mcp
```

Additional one-off MCP query through the same server:

```text
full_web_search(query="python asyncio tutorial", limit=5, include_content=False)
```

Direct `ddgs` probes on the same host used safe public queries, for example
`DDGS(timeout=8).text("python asyncio tutorial", max_results=5, backend="startpage")`.

## Observations

- **Checks:** `ruff check` passed, `ruff format --check` reported 168 files formatted, `mypy` reported
  no issues in 17 source files, `pytest -q` passed 464 tests (2 skipped, 4 deselected), and
  `sync_agents.py --check` reported 0 generated agent files out of date.
- **Live HTTP MCP repeat:** three searches returned `status=success` with 8, 6 and 5 results;
  `fallback={engine: Brave, status: not_needed, reason: results_at_limit}`; `relative_urls=0`.
  Outcomes on all three were DDGS `status=empty` (0 rows) and DuckDuckGo `status=success` (8, 6, 5
  rows), with no error codes. The one-off `python asyncio tutorial` search returned `success`, 5
  results, DDGS `empty`, DuckDuckGo `success` 5, `relative_urls=0`. Single-page checks returned GitHub
  API JSON as text (292 words) and Stack Overflow 403 as `extraction_blocked` with a request ID.
- **Direct ddgs probes:** earlier on the same host, `backend="startpage"` returned 5 direct
  `https://...` rows whose converted rows all passed `validate_rows`; `backend="brave"` returned
  `/go/v1/<token>` rows that `ProviderURLResolver` rejected with
  `UnsafeURLError: provider redirect did not redirect` because Brave returns HTTP 200 url-cloak HTML.
  By the live repeat later in the session all ddgs backends returned `"No results found."`/empty
  (provider throttling), which matches the documented DDGS empty-outcome limitation; no relative or
  wrapper URLs were advertised.
- **Deterministic guarantees:** tests cover unset/blank `DDGS_BACKEND` selecting `startpage` for web
  and `auto` for news/images/videos, explicit override pass-through, and protocol-relative
  normalization across text/news/images/videos; existing resolver tests cover guarded `uddg`
  unwrapping.
