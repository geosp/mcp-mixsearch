# Demo · Issue #30 search reliability, integrity and diagnostics

## Result

Result: PASS — phase 01–03 implementation and deterministic verification completed for issue #30. A safe live
repeat of one original issue query against the 4.0.0 source build completed with `status=partial`,
3 results, all absolute `https` URLs, 0 relative URLs and `fallback={engine: Brave, status:
not_needed, reason: results_at_limit}`. DDGS rows were rejected as `error/invalid_result` instead of
emitting unusable relative/merged links, while DuckDuckGo returned 3 valid results (3448 ms); null
`published_date` values remained null rather than being guessed from snippets. Deterministic offline
tests and protocol checks passed (see Commands and Observations).

## Machine

- Host: `Linux 7.1.7-200.fc44.x86_64` (local development checkout)
- CPU/GPU: not inspected (local host; no accelerator required for tests)
- Python: 3.13.9, `uv` locked environment
- No secrets or provider credentials configured (`BRAVE_API_KEY` unset)

## Versions

- **Before (deployed 2026-12-18):** `ghcr.io/geosp/mcp-mixsearch:local-3.0.0`, digest
  `sha256:963929656108f048414823e81cba65b37d0910c6f956db8521722816f1c045de`; package
  `mcp-mixsearch 3.0.0`; Service Kit `0.4.1`; FastMCP `4.1.4`; `ddgs 9.16.1`; trafilatura `2.3.1`;
  engine config DDGS `auto` + DuckDuckGo HTML primaries, Brave browser fallback, engine timeout 10 s,
  fallback timeout 30 s, HTTP timeout 15 s.
- **After (verified source build):** package `mcp-mixsearch 4.0.0` at commit
  `51a8ff1ff4edd1d4e75157f780ae7fd8e5d9affb` (branch `feat/30-search-reliability-integrity`); Service
  Kit `0.4.1`; FastMCP `4.1.4`; `ddgs 9.16.1`; trafilatura `2.3.1`; no Brave key. Target image tag
  `v4.0.0` (owner builds after merge, ADR-0002); no local image digest was built in this sandbox — the
  recorded before digest remains the rollback artifact.

## Who ran it

Kilo agent session with owner preapproval on 2026-12-18 in the local checkout.

## Commands

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -q
uv run .agents/sync_agents.py --check
```

Safe live repeat (prints only whitelisted fields, no provider URLs/tokens or query echo):

```bash
uv run python - <<'PY'
import asyncio
import logging
import time
from config import WebSearchConfig
from features.web_search.filters import SearchFilters
from features.web_search.service import WebSearchService

logging.basicConfig(level=logging.INFO, format="%(message)s")

async def main():
    started = time.monotonic()
    service = WebSearchService(WebSearchConfig(brave_api_key=None))
    try:
        result = await service.search_and_extract(
            "Who-T libei XDG RemoteDesktop InputCapture portals blog",
            SearchFilters(limit=3, source="web"),
            include_content=False,
        )
    finally:
        await service.aclose()
    print("elapsed_ms", int((time.monotonic() - started) * 1000))
    print("status", result["status"], "results", len(result["results"]))
    print("url_kinds", [r["url"].split("://")[0] for r in result["results"]])
    print("relative_urls", sum(1 for r in result["results"] if r["url"].startswith("/")))
    print("dates", [r["published_date"] for r in result["results"]])
    print("fallback", result["fallback"])
    for outcome in result["engine_outcomes"]:
        print("outcome", outcome)

asyncio.run(main())
PY
```

(Observed live repeat: `status partial`, `results 3`, `url_kinds ['https','https','https']`, `relative_urls 0`,
DDGS `error/invalid_result` with safe log `rejected_count=3`, DuckDuckGo `success` 3, fallback
`Brave not_needed/results_at_limit`, `elapsed_ms` 3448. External latency varies; the command prints the
observed values and safe provider log lines.)

## Observations

**Before (issue #30 deployed 3.0.0 logs):** 5/11 searches `partial`; one total failure 9.97 s whose
Markdown text lacked engine outcomes/fallback/request ID; two Stack Overflow 403 HTML pages reported
`fetch_status=success`; six relative `/go/v1/...` links; one DDGS row merged five titles/snippets;
GitHub JSON fetches triggered trafilatura errors plus ~1.06 s browser fallbacks and wrapped Markdown;
`published_date` was null for snippet-only dates; logs had no request IDs/structured extraction
timings; DDGS internal Brave 429 and DuckDuckGo 202 were visible with no safe retryability diagnostics.

**After (deterministic suite and one live repeat):**

- Engine outcomes now carry required `error_code`, `retryable`, `upstream_status`; both search
  responses and `search_failed` details include explicit `fallback` and `request_id`; accepted rows
  determine `result_count` (all-rejected -> `invalid_result`, resolution-timeout none-accepted ->
  `timeout`). Retries respect capped backoff/`Retry-After` inside the engine deadline; timeout
  outcomes never retry; DDGS timeout/rate-limit/no-results classes are classified safely.
- URL integrity: relative `/go/v1/` redirects resolve only through guarded allowlisted origins and
  fail closed when unresolved/unlisted/private; canonical duplicates fuse with existing `engines`
  provenance; merged/overlong rows are rejected and counted safely. Live repeat emitted 0 relative
  URLs and rejected DDGS unusable rows.
- Extraction: 401/403/429 and challenge/consent HTML -> `error/blocked` without browser fallback;
  202/other non-2xx -> `fetch_failed`; HTML/browser markers are shared and limited to DOM/short
  visible HTML text; JSON media types pretty-print to text without trafilatura/browser; text/XML are
  raw and unscanned; binary/unknown media types fail safely; 204/empty -> `empty`; browser navigation
  status is checked; legitimate short HTML succeeds; truncation marker and word count match.
- Errors/text: search Markdown has a diagnostics footer (`Status`, `Engine outcomes`, `Fallback`,
  `Request ID`); provider error text includes `Error code`, safe message, request ID and search
  failure reason/outcomes/fallback; single-page blocked extraction returns provider
  `extraction_blocked` (plus `fetch_failed`/`timeout`/`extraction_failed`) with `details.request_id`.
- Observability: `request_id` correlates tool/service/engine/fallback/validation/extraction stage
  logs including 1-based extraction `result_index` and durations; query/URL secrets are redacted to
  scheme+host or short hash; `primp` and `ddgs` URL-bearing INFO logs are suppressed/anonymized.
- Dates: unknown/snippet-only dates stay null; explicit engine dates (including DDGS video
  `published`) survive ordered by rank/configured engine order.

## Limitations

- Live repeat was run once against the source build over the direct service call (no deployed 4.0.0
  image digest exists until the owner builds after merge); HTTP MCP eager/dynamic parity is covered by
  the deterministic protocol suite and the exact direct-service command above reproduces the recorded
  fields; external provider rate limits may change live outcomes.
- DDGS can still return rows that evade the conservative merged-row predicate; rejected merged rows
  reduce results until the linked upstream `ddgs` parser issue is fixed (draft recorded in the plan
  notes).
- Third-party `primp`/`ddgs` logs are suppressed at INFO/anonymized by logger configuration; any
  future library logging outside those logger prefixes may need review.
- URL guard checks DNS before connect; DNS rebinding between check and connect remains unprevented
  as documented in `url_safety.py`.
- No server persistent data/caches exist; consumer-side caches keyed to 3.0.0 schemas must be
  discarded on upgrade.
