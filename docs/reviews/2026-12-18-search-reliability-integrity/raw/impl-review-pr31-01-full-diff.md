# Implementation review — PR #31 · full diff · round 1

- **Pinned diff:** `origin/main...7c77ccf79fd8b2b466a1f84558e4e0a5577c98f7` (PR #31 head, branch `feat/30-search-reliability-integrity`)
- **Inputs:** `AGENTS.md`, issue #30, `plan.md`, `phases/01–03`, `notes.md`, `reviews.md`, ADR-0005, `docs/tool-contract.md`, `docs/compatibility.md`, `docs/demos/2026-12-18-search-reliability-integrity/README.md`, the full diff
- **Review type:** informal, not gate evidence. It was a whole-PR stress test run in the session, not a fresh-context subagent.
- **Verdict:** **FAIL**. 1 Blocker and 6 Majors are open.
- **Checks run (locked environment):** `uv sync --locked`, `ruff check`, `ruff format --check`, `mypy`, `pytest` (391 passed, 2 skipped, 4 deselected) and `sync_agents.py --check` all pass. The findings below fall in cases the suite does not exercise.
- **Reproduction:** each confirmed finding was reproduced with an offline script (`httpx.MockTransport`, fake browser). No live network was used.

## Findings

### F1 · Blocker — Normal pages are classified `blocked` by page-element markers at any length
- **Location:** `features/web_search/block_markers.py:27-72`, used at `features/web_search/extraction.py:266` (HTTP) and `:322` (browser).
- **Requirement/decision:** R5 (a legitimate page succeeds; blocked covers bot-wall, challenge, consent-only or explicit denial), D4 (long-article exemption).
- **Failure scenario:** `html_looks_blocked` applies `BLOCKED_PAGE_SELECTORS + CONSENT_SELECTORS` to the whole page, whatever its length. Only the phrase check is limited to pages under `SHORT_PAGE_CHARS`. Ordinary page parts match: `[class*='captcha']` (reCAPTCHA comment/contact forms), `#onetrust-consent-sdk` (added by OneTrust after scripts run, so the browser path's `page.content()` matches), `[class*='cookie-consent']` and `[class*='anomaly']` (e.g. an article class `anomaly-detection-post`). A short page with real content plus an "Accept all cookies" banner is also `blocked`, though it is not consent-only. 3.0.0 returned the article in these cases.
- **Evidence:** a 200 `text/html` response with a long article plus any of the following returned `ExtractionError blocked`:
  - `<div class="g-recaptcha">`
  - `<div id="onetrust-consent-sdk">`
  - `<div class="cookie-consent-banner">`
  - `<article class="anomaly-detection-post">`
- **Exposing test:** long-article HTML fixtures with each element, through `_extract_with_http` and the browser fake, expect `fetch_status="success"`. A short-content-plus-consent-banner fixture expects `success`.

### F2 · Major — Redirect resolver GETs the destination site and drops the row on any non-2xx
- **Location:** `features/web_search/url_safety.py:238-268`. The current test asserts this behaviour: `tests/test_search_reliability.py::test_resolver_relative_redirect_streamed_and_guarded`.
- **Requirement/decision:** R3, D3, issue finding 3, and finding 4 (Stack Overflow).
- **Failure scenario:** once Brave's `/go/v1/` answers 3xx, the resolver keeps following into the result site and needs a 2xx there. A destination that answers 403/404/405/429/5xx to a bare `python-httpx` GET makes the row `UnsafeURLError` and drops it. The Stack Overflow results from issue #30 vanish. `get_web_search_summaries` now sends requests to result sites at search time, which neither CHANGELOG nor docs mention. A destination redirect to a login or consent page can be advertised as the result URL. This likely explains the live repeat, where all DDGS rows were `invalid_result` (`rejected_count=3`), which the demo does not diagnose.
- **Evidence:** `/go/v1/abc` → 302 `https://stackoverflow.com/questions/1` → 403 gave `UnsafeURLError: provider redirect returned an unusable status`. Both GETs were sent.
- **Exposing test:** a provider 302 to a destination answering 403/404/405 keeps the row with the destination URL and sends exactly one request. Fix direction: stop at the first `Location` outside the allowlisted provider origins.

### F3 · Major — Shared probe budget mislabels a healthy engine as `invalid_result` and turns the search `partial`
- **Location:** `features/web_search/service.py:352` (`probe_budget = [filters.limit]` shared by all primaries and the fallback), `:446-449` (rows over budget silently skipped), `:684-692` (all skipped → `invalid_result`).
- **Requirement/decision:** R3 outcome rules (`invalid_result` only when every row was rejected as malformed/unsafe), R1 diagnostic accuracy. D3 specifies a concurrency cap, not a shared row budget.
- **Failure scenario:** the engines run concurrently. Whichever validates first spends the budget, and the other engine's redirect rows are skipped and counted as rejected. That engine reports `error`/`invalid_result` and the response becomes `partial`, though nothing was wrong with it. Which engine is affected depends on completion order.
- **Evidence:** limit 5. Engine A returned 5 `/go/v1/` rows and engine B returned 3. Output: `partial [('DDGS','success',None,5), ('Other','error','invalid_result',0)]`.
- **Exposing test:** two engines whose redirect rows together exceed `limit`. Neither engine may be `invalid_result`, and the status must not become `partial` from the budget alone.

### F4 · Major — A `#root`/`#app` page always re-renders in the browser and loses good HTTP content
- **Location:** `features/web_search/extraction.py:287` (`return content, html_looks_like_shell(html)` regardless of `content`), `:121-131` (browser result replaces HTTP content; browser errors re-raised).
- **Requirement/decision:** R5, R6, D4 ("empty JS shell may try browser" in `docs/tool-contract.md:147`).
- **Failure scenario:** a server-rendered page whose article sits inside `<div id="app">` or `<div id="root">` extracts fine over HTTP. The browser still runs. If headless Firefox gets a 403/500, times out, or renders nothing, the good HTTP content is discarded and the item becomes `blocked`/`fetch_failed`/`timeout`/`empty`.
- **Evidence:** 200 with a full article inside `<div id='app'>`, then a fake browser navigation returning 403, gave `ExtractionError blocked` with the browser opened once.
- **Exposing test:** `#app` page with good HTTP content and a failing or empty browser expects `success` with the HTTP content. The browser should run only when HTTP content is empty.

### F5 · Major — Pages the browser used to recover now come back `empty`
- **Location:** `features/web_search/extraction.py:285-287`, `features/web_search/block_markers.py:75-78`.
- **Requirement/decision:** 3.0.0 extraction behaviour; the `docs/compatibility.md` 4.0.0 migration does not list this change.
- **Failure scenario:** 3.0.0 fell back to the browser whenever HTTP content was not meaningful (under 100 chars, or on HTTP error), including `document.body.innerText` recovery. 4.0.0 uses the browser only for `#root`, `#app` and `[data-reactroot]`. Next.js (`#__next`), Nuxt (`#__nuxt`) and Angular (`<app-root>`) shells now return `empty` with no render.
- **Evidence:** `<div id='__next'></div><script …>` gave a success with 0 characters, reported `empty`, with no browser. `html_to_text` on an `<app-root>` shell gave `''`.
- **Exposing test:** Next.js, Nuxt and Angular shell fixtures expect the browser to open (page counter 1).

### F6 · Major — `httpx` INFO logs leak raw queries and full URLs at the default log level
- **Location:** `features/web_search/observability.py:101-116` (only `primp`/`ddgs` handled); `mcp_service_kit/server.py` `basicConfig(level=args.log_level)` defaults to INFO.
- **Requirement/decision:** R7 (logs contain no raw query or URL beyond scheme+host), D5.
- **Failure scenario:** the `httpx` logger writes `HTTP Request: GET <full URL>` at INFO for every request. That covers every DuckDuckGo HTML and Brave API query string, every extraction URL with its path and query, and, new in this PR, every resolver hop URL. The redaction promise is defeated in the default deployment.
- **Evidence:** with root at INFO after `configure_third_party_logging()`, a DuckDuckGo HTML search logged `httpx INFO HTTP Request: GET https://html.duckduckgo.com/html/?q=my+secret+query+token%3Dabc "HTTP/1.1 200 OK"`.
- **Exposing test:** root INFO plus `configure_third_party_logging()`, run a search with extraction and a redirect probe, then assert no log record contains the raw query or a URL path/query.

### F7 · Major — Live-repeat record (R10) doesn't support `Result: PASS`
- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:3-10`, `:39-79`. Phase 03 task 3.5.
- **Requirement/decision:** R10; issue #30 acceptance criterion "Repeat the original research queries where practical"; task 3.5 (HTTP MCP, direct and dynamic discovery).
- **Failure scenario:** one query was run through the direct service at `51a8ff1`. The later commits are docs/tests only. These were never repeated live:
  - the AT-SPI total-failure query
  - the OSWorld `/go/v1/` query
  - the Stack Overflow 403 extraction
  - the GitHub JSON fetch

  The only live run shows the headline redirect-resolution path failing (DDGS fully `invalid_result`), yet the record calls it success without a root cause. IR-3-6 accepted the direct-service limitation. The undiagnosed DDGS rejection and the missing issue queries remain open.
- **Evidence:** demo `Commands` and `Observations` sections.
- **Exposing verification:** repeat the issue's queries over HTTP MCP, eager and dynamic. Record per-row rejection reasons (safe codes) for the DDGS rows, plus the redirect, blocked and JSON outcomes.

### Nits / questions
- N1 · `features/web_search/engines.py:188-189`: ddgs 9.16.1 never raises `RatelimitException` to callers. `ddgs.py:224` wraps backend errors in a plain `DDGSException`. DDGS rate limits are therefore `execution_failed`, retryable, with null `upstream_status`, and get retried after 0.5 s against the same rate-limited providers. `tests/test_engines.py:405` covers a path that never runs in practice.
- N2 · `notes.md:332`: the upstream ddgs issue is only a draft. Task 2.3 is ticked and demo `README.md:131` says "linked".
- N3 · `docs/compatibility.md:128`: "as before" is wrong. In 3.0.0, single-page returned only `url_not_allowed`/`internal_error`, or succeeded via the browser. `fetch_failed`/`timeout`/`extraction_failed` are new.
- N4 · `features/web_search/extraction.py:244-256`: `application/rss+xml` and `application/atom+xml` route to `extraction_failed`.
- N5 · `features/web_search/extraction.py:85-89`: `_looks_like_html` rejects HTML that starts with `<?xml` or a comment.
- N6 · `features/web_search/tool.py:378`: single-page 204 or empty body returns success with `content: ""`. Is that intended? There is no empty state for this tool.
- N7 · `features/web_search/tool.py:353`: duck-types any exception's `error_code`. `isinstance(exc, ExtractionError)` is safer.
- N8 · `features/web_search/extraction.py:215`: the full body is read before the media-type check, so binaries and PDFs are fully downloaded. This predates the PR.

## Verified sound
- Contract: schemas, validators, examples and the 4.0.0 version bump are consistent. Strict 3.0.0 clients break as documented.
- `URLGuard` runs on each resolver hop, and the allowlist matches only `duckduckgo.com` `/l/` and `search.brave.com` `/go/v1/`. `follow_redirects=False` with streamed probes.
- Retries are bounded and deadline-aware. Timeouts are never retried. Cancellation cleanup in `_resolve_rows` is correct.
- Fallback precedence follows `not_configured → not_eligible → not_needed → attempted`.
- `request_id` isolation via contextvars is sound.
- Stdio/HTTP, direct and dynamic parity tests exist.
- Date provenance is engine-sourced only.

## Residual risks not verified
- Whether live Brave `/go/v1/` answers with a 302 or a 200 interstitial.
- The `primp` logger names used at runtime.
- Real Stack Overflow and GitHub responses.
- The 4.0.0 image digest.
- Merged-row shapes that slip past the predicates (acknowledged in the plan).
- DNS rebinding (a documented, accepted gap).
