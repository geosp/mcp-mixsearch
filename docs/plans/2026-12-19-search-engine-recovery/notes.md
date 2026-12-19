# Notes · Recover web search from DDGS wrapper links and DuckDuckGo throttling

## Evidence

### Local v4.0.0 logs (2026-12-19 20:29-20:30 UTC)

Container `mcp-mixsearch` running `ghcr.io/geosp/mcp-mixsearch:local-4.0.0` served three summary/full
searches. Request IDs and engine rows from `docker logs`:

- `d7fab6e13594efd3` (limit 8): DuckDuckGo accepted 8; DDGS accepted 0 rejected 8 with
  `validation_reasons=merged_title` (row shape rejected before resolution). Status partial, 8 results.
- `4a7719e4a23ec097` (limit 5): DuckDuckGo attempt 1 `SearchEngineRateLimitError` HTTP 202, retry in
  0.50 s, attempt 2 accepted 5. DDGS accepted 0 rejected 5 with `validation_reasons=none` (row shape
  passed, all rows dropped by resolution). Status partial, 5 results.
- `536c2ba18b40b078` (limit 3): DuckDuckGo attempt 1 HTTP 202, attempt 2 accepted 3. DDGS accepted 0
  rejected 3 with `validation_reasons=none`. Status partial, 3 results.

The validation log line computes `rejected_count = len(rejected_reasons) + (len(valid_rows) -
len(accepted))` at `features/web_search/service.py:651`, so `validation_reasons=none` means rows
passed row validation but `_resolve_rows` dropped them.

### Live probes (same host, 2026-12-19)

- `curl` against `https://html.duckduckgo.com/html/?q=python+asyncio` returned HTTP 202 for both GET
  and POST (`https://lite.duckduckgo.com/lite/` also 202; `https://duckduckgo.com/html/` 302).
  The 202 response carried no `Retry-After` header.
- `ddgs` 9.16.1 installed engine registry:
  - text: `brave`, `duckduckgo`, `grokipedia`, `mojeek`, `startpage`, `wikipedia`, `yahoo`
  - news: `bing`, `duckduckgo`, `yahoo`
  - images: `bing`, `duckduckgo`
  - videos: `duckduckgo`
  - `google` and `bing` are not registered text backend keys (passing them logs a warning and falls
    back to `auto`).
- `DDGS().text(..., backend="brave")` returned `href` values such as
  `/go/v1/<token>`; `backend="duckduckgo"` can emit `//duckduckgo.com/l/?uddg=...` because
  `ddgs` `_normalize_url` only unquotes.
- `ProviderURLResolver.resolve("/go/v1/<token>")` raised
  `UnsafeURLError: provider redirect did not redirect`; `curl` of
  `https://search.brave.com/go/v1/<token>` returned HTTP 200 HTML containing a `url-cloak-nonce`
  script that requires browser JavaScript and WebAssembly (not a 3xx redirect).
- `DDGS().text(..., backend="yahoo")` returned direct `https://...` URLs; `startpage` returned direct
  `https://...` URLs when not throttled. `DDGS().text(..., backend="startpage,yahoo")` returned five
  direct rows on a successful probe.
- `convert_ddgs_result` leaves `//...` URLs unchanged; `parse_ddg_html` already uses
  `_preserve_ddg_redirect` to prefix `https:`.

## D1 · Safe defaults and installed ddgs backend names

Unset `DDGS_BACKEND` currently flows through `WebSearchConfig.ddgs_backend` default `"auto"` into
`DdgsEngine(config.ddgs_backend)` (`features/web_search/service.py:231`). `auto` selects engines
shuffled by priority and includes Brave/DuckDuckGo wrapper backends. The safe web default uses
`startpage,yahoo`, both valid text keys in the installed registry, while non-web methods keep `auto`
because those categories have different engine keys and no wrapper fix is in scope.

The engine should resolve an unset/blank backend per search method:

- source `web` → `startpage,yahoo`
- source `news`, `images`, `videos` → `auto`
- any explicit `DDGS_BACKEND` string → verbatim

Changing `config.WebSearchConfig.ddgs_backend` to `Optional[str] = None` preserves `DdgsEngine("auto")`
test construction and explicit overrides.

## D2 · Protocol-relative normalization

`_preserve_ddg_redirect` at `features/web_search/engines.py:339` already maps a leading `//` to
`https:`. Reusing that rule in `convert_ddgs_result` handles DDGS rows without widening
`ProviderURLResolver`, which continues to require an absolute http(s) URL and unwraps allowed
`https://duckduckgo.com/l/?uddg=...` targets with `URLGuard` checks.

## D3 · Retry behavior

Constants at `features/web_search/service.py:61-64` are `RETRY_MAX_ATTEMPTS = 2`,
`RETRY_BASE_DELAY_SECONDS = 0.5`, `RETRY_MAX_DELAY_SECONDS = 5.0`,
`MIN_RETRY_ATTEMPT_SECONDS = 0.05`. The loop computes exponential backoff `base * 2 ** (attempt - 1)`
and honors `Retry-After`; it skips a retry when the delay plus the minimum attempt no longer fits the
deadline. Raising `RETRY_MAX_ATTEMPTS` to 3 yields delays of 0.5 s and 1.0 s for a 10 s deadline.

Tests that assert the old two-attempt cap:

- `tests/test_search_reliability.py::test_retries_stop_at_max_attempts_for_shared_provider_failures`
  asserts `ddgs.calls == 2 and duck.calls == 2`.
- `tests/test_search_reliability.py::test_retryable_rate_limit_retries_and_correlates_logs` expects
  `calls == 2` for a one-failure engine (unchanged) and checks `attempt 2 started`.
- `tests/test_search_reliability.py::test_tiny_deadline_skips_retry_and_preserves_rate_limit_diagnostic`
  and `test_retry_after_larger_than_deadline_skips_retry_and_keeps_diagnostic` remain valid.
