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

- `curl` against `https://html.duckduckgo.com/html/?q=python+asyncio` returned HTTP 202 for both GET and POST (`https://lite.duckduckgo.com/lite/` also 202;
  `https://duckduckgo.com/html/` 302). The 202 response carried no `Retry-After` header.
- `ddgs` 9.16.1 installed engine registry:
  - text: `brave`, `duckduckgo`, `grokipedia`, `mojeek`, `startpage`, `wikipedia`, `yahoo`
  - news: `bing`, `duckduckgo`, `yahoo`
  - images: `bing`, `duckduckgo`
  - videos: `duckduckgo`
  - Passing `google` or `bing` as a text backend is not a registered key; ddgs logs a warning and
    falls back to `auto`.
- `DDGS().text(..., backend="brave")` returned `href` values such as `/go/v1/<token>`;
  `backend="duckduckgo"` can emit `//duckduckgo.com/l/?uddg=...` because `ddgs` `_normalize_url`
  only unquotes.
- `ProviderURLResolver.resolve("/go/v1/<token>")` raised
  `UnsafeURLError: provider redirect did not redirect`; `curl` of
  `https://search.brave.com/go/v1/<token>` returned HTTP 200 HTML containing `url-cloak-nonce`
  JavaScript that requires browser JavaScript and WebAssembly, not a 3xx redirect.
- `DDGS().text(..., backend="startpage")` returned direct `https://...` URLs whose converted rows
  all passed `validate_rows`; `backend="yahoo"` also returned direct URLs but Yahoo's broad XPath is
  the known merged-title source from the previous plan's upstream draft. `mojeek`, `grokipedia` and
  `wikipedia` returned `"No results found."` in the probe.
- `convert_ddgs_result` leaves `//...` URLs unchanged; `parse_ddg_html` already uses
  `_preserve_ddg_redirect` to prefix `https:`.

### ddgs internal failure handling

In installed `ddgs` 9.16.1, `BaseSearchEngine.request()` returns `None` for non-200 statuses,
`BaseSearchEngine.search()` returns `None`, and `DDGS._search_sync` raises
`DDGSException(err or "No results found.")` when no rows are collected. `DdgsEngine` maps the exact
`"No results found."` sentinel to `[]`, so `_run_engine` records `status: "empty"`. Therefore an
HTTP 202/429 from `startpage` (or another ddgs backend) is neither retried by the service's retry
loop nor reported as `rate_limited`; other primaries and the below-limit Brave fallback cover it.

## D1 · Safe defaults and installed ddgs backend names

Unset `DDGS_BACKEND` currently flows through `WebSearchConfig.ddgs_backend` default `"auto"` into
`DdgsEngine(config.ddgs_backend)` (`features/web_search/service.py:231`). `auto` selects engines in
priority order and includes Brave/DuckDuckGo wrapper backends. The default web value becomes
`startpage`; `auto` remains for `news`, `images` and `videos` because their engine key sets differ.
`startpage` was chosen over `startpage,yahoo` because Yahoo's parser can concatenate several result
blocks into one row (the first logged request had 8 `merged_title` rejections); Yahoo remains
available through explicit `DDGS_BACKEND`.

`WebSearchConfig.ddgs_backend` becomes `Optional[str] = None`. `DdgsEngine._resolve_backend(source)`
uses `backend.strip()` when non-empty, else `startpage` for `web` and `auto` otherwise. New tests
cover unset, empty/whitespace and explicit values for all sources.

## D2 · Protocol-relative normalization

`_preserve_ddg_redirect` at `features/web_search/engines.py:339` already converts a leading `//` to
`https:`. Reusing it in `convert_ddgs_result` covers DDGS rows in every result method without
widening `ProviderURLResolver`. Existing resolver tests already cover absolute
`https://duckduckgo.com/l/?uddg=...` guarded unwrapping, so new tests target conversion (`//...` and
direct URLs across text `href`, news `url`, images `url`, videos `content`).

## D3 · Retry policy and throttling limits

ADR-0005 Decision item 2 fixes retryable non-timeout engine failures at max 2 attempts; the plan
leaves `RETRY_MAX_ATTEMPTS = 2` unchanged. Observed DuckDuckGo HTTP 202s succeeded on attempt 2 after
the existing 0.5 s retry; sustained 202s have no `Retry-After` and persisted in live probes, so a
third attempt has no observed benefit and would add up to 50% more outbound requests and require a
superseding ADR. README/changelog document that sustained DuckDuckGo 202 is upstream throttling and
DDGS internal throttling appears as `empty`.

## Tests

- `tests/test_engines.py::test_ddgs_engine_passes_real_ddgs_parameters` uses an explicit `"auto"`
  backend and stays unchanged; add cases for unset/blank defaults and explicit pass-through across
  sources.
- `tests/test_engines.py::test_convert_ddgs_result` covers direct URLs across methods; add
  protocol-relative `//...` cases over text/news/images/videos and keep direct URL expectations.
- `tests/test_service.py::test_engine_order_depends_on_brave_api_key` constructs
  `WebSearchConfig(brave_api_key=None)` without a DDGS override; `DdgsEngine._backend` becomes
  `None`, and the explicit `ddgs_backend="bing"` case remains `_backend == "bing"`.
- Existing resolver tests
  (`tests/test_search_reliability.py::test_resolver_guards_uddg_redirect_targets_and_only_unwraps_duckduckgo`)
  cover the normalized absolute wrapper path; no duplicate resolver test is added.
- No retry tests change because `RETRY_MAX_ATTEMPTS` stays 2.
