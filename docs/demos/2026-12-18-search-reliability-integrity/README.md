# Demo · Issue #30 search reliability, integrity and diagnostics

## Result

Result: PASS - implementation and deterministic verification completed for issue #30; live HTTP MCP
repeat (dynamic and eager discovery) completed with safe structured diagnostics, 0 relative URLs,
pretty JSON text from the GitHub API, Stack Overflow 403 reported as `extraction_blocked`, and safe
`search_failed` diagnostics on a provider outage. Provider outcomes varied across live calls; the
recorded outputs below are from the repeat runs on the verified build.

## Machine

- Host: `Linux 7.1.7-200.fc44.x86_64` (local development checkout)
- CPU/GPU: not inspected (local host; no accelerator required for tests)
- Python: 3.13.9

## Versions

- **Before (deployed 2026-12-18):** `ghcr.io/geosp/mcp-mixsearch:local-3.0.0`, digest
  `sha256:963929656108f048414823e81cba65b37d0910c6f956db8521722816f1c045de`; package
  `mcp-mixsearch 3.0.0`; Service Kit `0.4.1`; FastMCP `4.1.4`; `ddgs 9.16.1`; trafilatura `2.3.1`;
  engine config DDGS `auto` + DuckDuckGo HTML primaries, Brave browser fallback, engine timeout 10 s,
  fallback timeout 30 s, HTTP timeout 15 s.
- **After (verified source tree):** package `mcp-mixsearch 4.0.0` at commit
  `bf688116cebe00d3b1c07aa5e5caaeb95c944051` (branch `feat/30-search-reliability-integrity`, PR #31;
  later commits are docs/tests only); Service Kit `0.4.1`; FastMCP `4.1.4`; `ddgs 9.16.1`;
  trafilatura `2.3.1`; no Brave API key. Target image tag `v4.0.0` is built by the owner after merge
  (ADR-0002); no local 4.0.0 image digest was built in this sandbox - the before digest remains the
  rollback artifact.

## Who ran it

Kilo agent session with owner preapproval on 2026-12-18 in the local checkout.

## Commands

Checks:

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -q
uv run .agents/sync_agents.py --check
```

Live repeat (HTTP MCP, dynamic and eager; prints only whitelisted safe fields, no URLs/queries/tokens):

```bash
# terminal 1 (dynamic)
uv run mcp-mixsearch --mode http --host 127.0.0.1 --port 4010 --no-auth --tool-discovery dynamic
# terminal 2
uv run python docs/demos/2026-12-18-search-reliability-integrity/live_repeat.py http://127.0.0.1:4010/mcp

# terminal 1 (eager)
uv run mcp-mixsearch --mode http --host 127.0.0.1 --port 4011 --no-auth --tool-discovery eager
# terminal 2
uv run python docs/demos/2026-12-18-search-reliability-integrity/live_repeat.py http://127.0.0.1:4011/mcp
```

## Observations

**Before (issue #30 deployed 3.0.0 logs):** 5/11 searches `partial`; one total failure 9.97 s whose
Markdown text lacked engine outcomes/fallback/request ID; two Stack Overflow 403 HTML pages reported
`fetch_status=success`; six relative `/go/v1/...` links and duplicate canonical URLs; one DDGS row
merged five titles/snippets; GitHub JSON fetches triggered trafilatura errors plus ~1.06 s browser
fallbacks and Markdown-wrapped JSON; `published_date` was null for snippet-only dates; logs had no
request IDs/structured extraction timings; DDGS internal Brave 429 and DuckDuckGo 202 carried no safe
retryability diagnostics.

**After (deterministic suite + HTTP MCP live repeat):**

- **Dynamic discovery live repeat (`live_repeat.py`):** AT-SPI query returned `status=partial`,
  6 results (`DDGS success 6`, `DuckDuckGo error/rate_limited upstream_status=202`, fallback
  `Brave attempted/execution_failed`), 0 relative URLs, 4851 ms; OSWorld query `status=success`, 6
  results (`DDGS empty`, `DuckDuckGo success 6`), 0 relative URLs, 2669 ms; Who-T query
  `status=partial`, 5 results (`DDGS error/invalid_result`, `DuckDuckGo success 5`), 0 relative URLs,
  2109 ms; GitHub API `repos/xlang-ai/OSWorld` single page succeeded with 292 words and JSON content,
  432 ms; Stack Overflow `67318357` returned `extraction_blocked`, `upstream_status=403`, safe
  message and request ID, 232 ms.

- **Eager discovery live repeat (`live_repeat.py`):** AT-SPI query `status=partial`, 8 results
  (`DDGS` error `invalid_result`; `DuckDuckGo` success 8), 0 relative URLs, 1618 ms; OSWorld query
  `status=partial`, 6 results (`DDGS` error `invalid_result`; `DuckDuckGo` success 6), 0 relative
  URLs, 1389 ms; Who-T query `status=partial`, 5 results (`DDGS` error `invalid_result`; `DuckDuckGo`
  success 5), 0 relative URLs, 1985 ms; GitHub API `repos/xlang-ai/OSWorld` single page succeeded
  with 292 words and JSON content, 394 ms; Stack Overflow returned `extraction_blocked`,
  `upstream_status=403`, safe message and request ID, 175 ms.

- **DDGS invalid-row diagnosis:** the conservative row/URL validation rejects unusable/merged DDGS
  rows as `error/invalid_result`; service validation logs now include safe `validation_reasons` codes.
  A subsequent dynamic AT-SPI run returned DDGS `empty` instead of `invalid_result`, confirming
  provider variability; the upstream `ddgs` parser issue draft is recorded in the plan notes (not yet
  filed).
- **Final independent review remediation:** malformed URLs are rejected per row without escaping
  `asyncio.gather` (mixed valid/invalid and multi-engine fixtures pass through both search tool
  interfaces); consent-only pages are blocked on HTTP and browser paths while legitimate
  content+banner pages stay successful; DuckDuckGo redirect wrappers stay intact until the single
  authoritative resolver validates/guards the target without destination requests; Playwright and
  DDGS-wrapped timeouts are `timeout`/non-retryable; third-party exception tracebacks are URL-redacted;
  search-engine-specific anti-bot selectors are separate from general webpage extraction selectors.
- **Behavior verified offline and live:** engine outcomes carry required
  `error_code`/`retryable`/`upstream_status`; both search tools and `search_failed` details include
  explicit `fallback` and `request_id`; accepted rows determine `result_count` (all-rejected ->
  `invalid_result`, resolution-timeout none-accepted -> `timeout`); retries respect capped
  backoff/`Retry-After` inside the engine deadline and never retry timeouts; DDGS timeout/rate-limit
  classes are classified safely.
- **URL integrity:** relative `/go/v1/` redirects stop at the first external `Location` (only the
  allowlisted provider endpoint is probed; destination URLs are not fetched at search time) and are
  guarded against private/unlisted targets; canonical duplicates fuse with existing `engines`
  provenance; merged/overlong rows are rejected and counted safely via per-engine probe budgets.
- **Extraction:** 401/403/429 and challenge/consent-only HTML -> `error/blocked` without browser
  fallback; normal pages with reCAPTCHA widgets, OneTrust/cookie banners or anomaly-named classes
  remain success; 202/other non-2xx -> `fetch_failed`; browser navigation status is checked and the
  browser runs only when HTTP extraction yields no usable content (Next/Nuxt/Angular shells recover);
  JSON media types pretty-print to text without trafilatura/browser; text/XML (including `+xml`) is
  raw; binary/unknown media types fail safely; 204/empty -> `empty`; truncation marker and word count
  match.
- **Errors/text:** search Markdown has a diagnostics footer (`Status`, `Engine outcomes`, `Fallback`,
  `Request ID`); provider error text includes `Error code`, safe message, request ID and search
  failure reason/outcomes/fallback; single-page blocked extraction returns `extraction_blocked`
  (`fetch_failed`/`timeout`/`extraction_failed` likewise) with `details.request_id` and optional
  `details.upstream_status`.
- **Observability:** `request_id` correlates tool/service/engine/fallback/validation/extraction stage
  logs including 1-based `result_index` and durations; query/URL secrets are redacted to scheme+host
  or short hash; `primp`, `ddgs`, `httpx` and `httpcore` URL-bearing INFO/exception logs are suppressed
  or anonymized.
- **Dates:** unknown/snippet-only dates stay null; explicit engine dates (including DDGS video
  `published`) survive ordered by rank/configured engine order.

## Limitations

- Live results depend on external providers; outcomes differ across runs (e.g. AT-SPI DDGS
  success/empty/invalid_result and rate-limited DuckDuckGo/fallback attempts were observed across
  runs; latest recorded runs are above).
- No local 4.0.0 Docker image digest exists until the owner builds after merge.
- DDGS can still return rows that evade the conservative merged-row predicate; rejected merged rows
  reduce results until the upstream parser issue is fixed (draft in plan notes, not yet filed).
- Third-party `primp`/`ddgs`/`httpx`/`httpcore` logs are suppressed at INFO/anonymized by logger
  configuration; any future library logging outside those logger prefixes may need review.
- URL guard checks DNS before connect; DNS rebinding is a documented accepted gap.
- No server persistent data/caches exist; consumer-side caches keyed to 3.0.0 schemas must be
  discarded on upgrade.
