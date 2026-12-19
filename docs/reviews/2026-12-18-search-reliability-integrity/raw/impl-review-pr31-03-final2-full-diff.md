# Implementation review — PR #31 final full diff (fresh, independent, read-only)

- **Repository:** `/home/geo/develop/projects/mcp-mixsearch`
- **Branch / HEAD:** `feat/30-search-reliability-integrity` at `aa9d0b7`
- **Pinned diff:** `git diff origin/main...HEAD`
- **Ignored unrelated untracked file:** `docker/prod/docker-compose.local-v2.yml`
- **Review type:** fresh independent read-only final review of the complete PR, not just recent commits
- **Verdict:** **FAIL** (5 Major defects, 4 Nit defects; plus accepted-risk/questions)

## Context read

- `AGENTS.md`
- `docs/plans/2026-12-18-search-reliability-integrity/plan.md`, `phases/01–03`, `notes.md`, `reviews.md`
- `docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md`, ADR index
- `docs/tool-contract.md`, `docs/compatibility.md`, `docs/examples/...`, `CHANGELOG.md`, `README.md`
- `docs/demos/2026-12-18-search-reliability-integrity/README.md`, `live_repeat.py`
- All changed runtime source, tests, and documentation in the diff
- Installed `ddgs` 9.16.1 and `mcp-service-kit` 0.4.1 behavior where relevant

## Checks run (read-only)

```bash
uv run pytest -q
# 423 passed, 2 skipped, 4 deselected in 41.29s

uv run ruff check . && uv run ruff format --check .
# All checks passed; 158 files already formatted

uv run mypy
# Success: no issues found in 17 source files

uv run .agents/sync_agents.py --check
# ok: 0 generated agent file(s) up to date
```

Additional offline reproductions used direct Python calls, `httpx.MockTransport`, fake browser, monkeypatched parser, and real `URLGuard` / DNS resolution for IDNA-invalid hosts. No live network calls were made beyond DNS lookups needed to reproduce the malformed-host guard failure.

---

## Confirmed findings

### F1 · Major — Malformed/control-character/IDNA URLs still bypass the URL trust boundary (and escape as `internal_error` / are advertised)

- **Locations:**
  - `features/web_search/url_safety.py:68-117` — `URLGuard.check` / `_is_public_host`
  - `features/web_search/url_safety.py:177-189` — `ProviderURLResolver._validated_parts`
  - `features/web_search/url_safety.py:204-210` — `_prepare` only rejects `ch.isspace()`
  - `features/web_search/extraction.py:178-197` — catches `httpx.HTTPError`/`OSError`, not `httpx.InvalidURL`
  - `features/web_search/tool.py:339-377` — single-page maps only `UnsafeURLError`/`ExtractionError`
- **Requirement / decision / task:** R3 (only validated URLs advertised, malformed rejected), R5/D4 (single-page URL guard rejections stay `url_not_allowed`, content failures classified), prior remediation F1/F4, phase 01 task 1.3/2.3, phase 02 task 2.5.
- **Concrete failure scenarios (reproduced offline):**
  1. `get_single_web_page_content("https://" + "a"*70 + ".com/")`, `("https://.")`, and `("https://exa\u2028ample.com/")` reach `resolve_host` → `loop.getaddrinfo` raises `UnicodeEncodeError` (IDNA label too long / invalid character). `URLGuard._is_public_host` catches only `OSError`, so the error escapes; the tool returns `internal_error` instead of `url_not_allowed`.
  2. `get_single_web_page_content("http://example.com\n")` and `("https://example.com/a\n")`: Python 3.13 `urlsplit` strips `\n`/`\t`; `URLGuard.check` accepts the URL. `httpx` then raises `InvalidURL`, which is **not** a subclass of `httpx.HTTPError`; `_extract_with_http` does not catch it, so single-page returns `internal_error` (and multi-result extraction classifies it `extraction_failed`, not `url_not_allowed`).
  3. `ProviderURLResolver.resolve("https://example.com/\x00x")` returns `"https://example.com/\x00x"` unchanged, and `URLGuard.check` accepts `https://example.com/\x00x`, `https://exa\x00mple.com/`, and `https://example.com/\x01`. `_prepare` rejects whitespace only, so result rows containing C0 control characters can be advertised despite R3's validated-URL rule.
- **Exposing tests / fix:**
  - Add table tests for `URLGuard.check` and `ProviderURLResolver.resolve` rejecting C0/DEL/control/whitespace and IDNA-invalid hosts as `UnsafeURLError`.
  - Add single-page tool tests for long-label/invalid-IDNA hosts, `http://example.com\n`, and `https://example.com:...` control URLs asserting `url_not_allowed` with safe `details.request_id`; add multi-result extraction mapping to `url_not_allowed`.
  - Fix: reject any control/whitespace character before `urlsplit` in `URLGuard.check`, `_validated_parts`, and `_prepare`; catch `(OSError, UnicodeError)` around DNS resolution in `_is_public_host` and raise `UnsafeURLError`; catch `httpx.InvalidURL` / `ValueError` in `_extract_with_http` and map to a safe extraction code (`url_not_allowed` for malformed URLs).

### F2 · Major — `ProviderURLResolver` still advertises nested unresolved provider wrappers

- **Location:** `features/web_search/url_safety.py:191-234` (`_unwrap_uddg` / `_prepare`), `:255-260` (`resolve` non-probe early return).
- **Requirement / decision / task:** R3/D3/ADR-0005 ("supported wrappers resolved only via explicit allowlisted origins ... bounded hops"; unresolved provider redirects never advertised), prior remediation R3-2/F3.
- **Concrete failure scenario (reproduced offline):**
  - `resolve("/l/?uddg=https%3A%2F%2Fsearch.brave.com%2Fgo%2Fv1%2Fabc")` returns `"https://search.brave.com/go/v1/abc"` with **zero** network probes.
  - `resolve("https://duckduckgo.com/l/?uddg=https%3A%2F%2Fsearch.brave.com%2Fgo%2Fv1%2Fabc")` returns the same unresolved Brave wrapper.
  - A nested DuckDuckGo wrapper target (`/l/?uddg=https://duckduckgo.com/l/?uddg=...`) returns the inner DuckDuckGo `/l/` wrapper unresolved.
  - `_prepare` unwraps `uddg` once and marks `needs_probe=False`; `resolve` only runs `URLGuard.check` and returns the target, never treating the target as a provider redirect or counting it toward `max_hops`.
- **Exposing test / fix:**
  - Mock `/l/?uddg=...` to point at `https://search.brave.com/go/v1/...` where the mock Brave wrapper redirects to `https://example.com/target`; expect the final target (bounded by hops) or `UnsafeURLError`, never the wrapper URL. Same for nested DDG wrappers.
  - Fix: pass any unwrapped target back through `_prepare`/the bounded resolver loop, treating allowlisted provider targets as hops and rejecting unresolved provider wrappers when the hop budget is exhausted.

### F3 · Major — Short legitimate HTML with a standard `<noscript>` challenge placeholder is falsely classified `blocked`

- **Locations:** `features/web_search/block_markers.py:98-116` (`html_looks_blocked` removes `script`/`style` but not `noscript`); contrast `clean_html_for_extraction` at `:89-95` which strips `noscript`; used by HTTP at `features/web_search/extraction.py:270` and browser at `:326`.
- **Requirement / decision / task:** R5 ("legitimate short HTML page ... success"; blocked covers bot-wall/challenge/consent-only, not normal pages), D4/PR-1, compatibility migration text ("after stripping scripts/styles/noscript placeholders and consent banners").
- **Concrete failure scenario (reproduced offline):**
  ```html
  <html><body>
    <noscript>Please enable JavaScript and cookies to continue</noscript>
    <article><p>Real short article content.</p></article>
  </body></html>
  ```
  `html_looks_blocked` returns `True` because `"enable javascript and cookies"` is in `BLOCKED_PAGE_PHRASES` and the visible text length is under 2000; extraction returns `error/blocked` and does not open the browser, although the article is legitimate. Existing `test_article_with_noscript_is_not_replaced_by_browser` uses a >2000-character article, which masks this false positive.
- **Exposing test / fix:**
  - Add a short-article + `<noscript>` fixture expecting `fetch_status="success"` and no browser fallback.
  - Fix: remove/ignore `noscript` visible text during marker detection (as `clean_html_for_extraction` already does), while retaining challenge selectors and title/other markers so genuine challenge pages remain blocked; add a corresponding blocked-challenge fixture.

### F4 · Major — `image/svg+xml` (image `*+xml`) is routed to raw text and returned as extraction success, contradicting the `image/*` binary rule

- **Location:** `features/web_search/extraction.py:246-258` (`media_type.endswith("+xml")` branch before the HTML/binary routing at `:260-300`).
- **Requirement / decision / task:** R6/D4 ("binary/unknown media type (`application/pdf`, `image/*`, `application/octet-stream`) → `error/extraction_failed`"), `docs/tool-contract.md:149`, phase 02 task 2.2.
- **Concrete failure scenario (reproduced offline):** A 200 response with `Content-Type: image/svg+xml` and body `<svg><text>hello</text></svg>` matches `media_type.endswith("+xml")` and is returned verbatim as `fetch_status="success"` (`full_content="<svg>..."`), not `extraction_failed`. `image/*` is explicitly listed as binary/unknown; the `+xml` condition catches `image/svg+xml` before any image check.
- **Documentation contradiction:** `docs/compatibility.md:133` says "Plain `text/*`/XML (including `+xml`) stays raw", while `docs/tool-contract.md:149` says `image/*` is `extraction_failed`; tool-contract content row also omits `+xml` from the raw branch.
- **Exposing test / fix:**
  - Add `("image/svg+xml", "<svg>...</svg>", "extraction_failed")` to the media-type failure table; add raw `application/xml`/`text/xml` tests unchanged.
  - Fix: restrict the raw `+xml` branch to non-image XML (e.g. `application/*+xml` excluding `image/`/`text/html`/XHTML) or check binary/image media types before `+xml`; align compatibility/tool-contract wording.

### F5 · Major — Browser parser failures are not wrapped as `ExtractionError`, so single-page extraction returns `internal_error` instead of `extraction_failed`

- **Location:** `features/web_search/extraction.py:302-350` (browser path; `clean_html_for_extraction`/`html_to_text` at `:328-337` run inside a `try` that catches only `PlaywrightTimeoutError`/`PlaywrightError`); compare HTTP path wrapping at `:272-283`. Also HTTP marker/clean calls at `:270`/`:274` are outside the parser `try`.
- **Requirement / decision / task:** R5 ("malformed JSON → extraction_failed"; blocked/failed single-page extraction uses `extraction_failed`), D4, phase 02 task 2.5, prior IR2-8 ("wrapper parser failures as extraction_failed").
- **Concrete failure scenario (reproduced offline):** An HTTP HTML shell triggers browser fallback; the rendered HTML causes `html_to_text` (or `clean_html_for_extraction`/BeautifulSoup) to raise. In the browser path the exception is not wrapped; `ContentExtractor.extract` re-raises it. Multi-result service classifies it via `classify_extraction_error` as `extraction_failed`, but `get_single_web_page_content` (`tool.py:353-377`) sees a non-`ExtractionError` and returns `internal_error` with exception class `ValueError`, not the documented `extraction_failed` provider error.
- **Exposing test / fix:**
  - Monkeypatch `html_to_text` to succeed for the HTTP shell and raise for the rendered browser HTML; assert single-page returns `extraction_failed` with fixed message and `request_id`, and multi-result keeps the search success with per-result `extraction_failed`.
  - Fix: wrap browser `clean_html_for_extraction`/`html_to_text` and HTTP marker/clean parser failures in `ExtractionError("extraction_failed")` (keeping `PlaywrightTimeoutError` → `timeout`, other `PlaywrightError` → `fetch_failed`).

### F6 · Major — Third-party log/traceback URL redaction is case-sensitive and leaks uppercase-scheme / protocol-relative URL secrets

- **Location:** `features/web_search/observability.py:15` (`_URL_RE = re.compile(r"https?://[^\s'\"<>]+|//[a-z0-9.-]+\.[a-z]{2,}[^\s'\"<>]*")`), `:78-106` (`_redact_urls` / `_ThirdPartyRedactionFilter`).
- **Requirement / decision / task:** R7/D5 ("provider logs redact queries/URL secrets/exceptions; third-party `primp`/`ddgs` URL-bearing INFO logs suppressed/anonymized"; traceback redaction remediation F4), phase 01 task 3.1, phase 02 task 2.6.
- **Concrete failure scenario (reproduced offline):**
  - With `configure_third_party_logging()` and root handler at INFO, `logging.getLogger("httpx").warning("failed for HTTPS://user:pass@secret.example/private?token=SECRET-UPPER")` logs the full URL including `user:pass`, `/private`, and `token=SECRET-UPPER` unchanged.
  - `//secret.example/private?token=SECRET-PROTO` (uppercase host protocol-relative) is also not matched; lowercase `https://...` is redacted correctly.
  - HTTP(S) schemes are case-insensitive, so uppercase-scheme URLs are valid inputs and can appear in third-party WARNING/ERROR messages or traceback text; the filter's promise is bypassed.
- **Exposing test / fix:**
  - Add uppercase-scheme and uppercase-host protocol-relative secrets to `test_third_party_logs_suppressed_and_redacted` / `test_third_party_exception_tracebacks_are_redacted`, asserting no userinfo/path/query appears.
  - Fix: make `_URL_RE` case-insensitive (`re.IGNORECASE` / `(?i)` for scheme/host) and include uppercase protocol-relative hosts; keep `safe_url_identifier` output (scheme://host[:port]) redacted.

### F7 · Nit — Browser-fallback failure log omits `result_index`

- **Location:** `features/web_search/extraction.py:127-132` (`"extraction browser fetch failed: request_id=%s code=%s duration_ms=%.1f"`), while browser success log at `:343-348` and other stage logs include `result_index`.
- **Requirement / decision / task:** R7 ("extraction logs add 1-based `result_index` within the response result list"), phase 02 task 2.6.
- **Concrete failure scenario:** A browser fallback error logs `request_id`, code and duration but no `result_index`, so per-result correlation required by R7/phase 2.6 is missing for the failing result; a caplog assertion for `result_index` on browser failure fails.
- **Exposing test / fix:** Add a caplog test forcing browser failure and assert `result_index=1` (and `=2` for mixed results); include `current_result_index()` (or captured `result_index`) in the warning format.

### F8 · Nit — Missing/unparseable `Content-Type` HTML sniff misses common HTML-like fragments

- **Location:** `features/web_search/extraction.py:85-91` (`_looks_like_html` only starts with `<!doctype`, `<html`, `<head`, `<body`, `<article`, `<main`, `<div`, `<p`; comment/XML prefix requires `<html`/doctype), used at `:260-268`.
- **Requirement / decision / task:** R6/D4 ("missing/unparseable Content-Type ... body decodes as HTML-like markup, then HTML extraction runs, else extraction_failed").
- **Concrete failure scenario:** 200 response with no/`garbage/` Content-Type and body `<h1>Title</h1><p>Paragraph</p>` or `<!-- comment --><div>content</div>`: `_looks_like_html` returns `False`, so extraction returns `extraction_failed` instead of running HTML extraction. `<section>`, `<table>`, `<ul>`, `<h1>` etc. are ordinary HTML-like markup.
- **Exposing test / fix:** Parametrize missing/unparseable Content-Type with an `<h1>`/`<section>` fragment expecting HTML extraction; fix sniffing to recognize common HTML tags or use an HTML parser/structure check (while still rejecting binary/non-HTML XML such as `<root>`).

### F9 · Nit — Contract documentation retains stale/contradictory statements

- **Locations / requirements:** `docs/tool-contract.md:109` (`url` says "Empty string if an engine omitted it; never null") contradicts R3/4.0.0 row rejection (`docs/tool-contract.md:66-71`, where missing/invalid URLs are rejected before fusion; emitted result URLs are validated absolute URLs). `docs/tool-contract.md:149` vs `docs/compatibility.md:133` contradictory `image/*` vs `+xml` raw rules (see F4). `docs/tool-contract.md:18-19` says proxied result "equals the direct call" without noting per-call `request_id`/clock differences (protocol tests strip them). Tool-contract content table omits `+xml` from the raw XML row while compatibility documents it. R9/D7, phase 03 task 3.2.
- **Concrete failure scenario:** A consumer reading the result-item table may treat empty `url` as an admissible emitted value even though the server now rejects such rows; a consumer implementing `image/* -> extraction_failed` from tool-contract collides with the compatibility doc's `+xml` raw promise and actual `image/svg+xml` behavior.
- **Exposing test / fix:** Add contract doc assertions/tests for non-empty validated URLs and aligned media-type table text; update the result-item `url` note and reconciliation of `+xml` vs `image/*`.

### F10 · Nit — Remaining test coverage gaps / one orphaned protocol scenario

- **Locations:** `tests/test_protocol_compliance.py:466-470` removed the `service_crash` scenarios from `test_internal_errors_are_safe` while `tests/_protocol_support.py:65-66` still defines `service_crash` returning `[None]`; no protocol-level test now exercises non-`SearchResult` row isolation over stdio/HTTP eager/dynamic. `tests/test_extraction.py:43-46` asserts nav `"Home | Login | Register"` is absent but does not assert the fixture footer `"Copyright"` is dropped, so boilerplate footer regression coverage remains absent. There is no explicit test of two concurrent tool calls verifying per-call request-ID log correlation (R7 scenario); only `test_request_id_context_isolation_and_safe_identifier` tests raw `request_scope` contextvars. New regression tests for F1–F6 are also missing.
- **Requirement / decision / task:** R7 ("two concurrent calls ... matching ids with no cross-talk"), R9, phase 03 task 3.4, prior PR-9 / R3-7 remediation, test-quality focus.
- **Concrete failure scenario:** A regression in non-`SearchResult` row isolation over the wire or in footer stripping would not be caught; a cross-task contextvar regression in real tool calls could pass the unit context test.
- **Exposing test / fix:** Move/re-add the `service_crash` query to an appropriate protocol test asserting `invalid_result` row isolation and search preservation; assert `"Copyright" not in text`; add a concurrent `asyncio.gather` test invoking two tools and asserting each log line carries only its own request ID; add regression tests for F1–F6.

---

## Verified sound (not findings)

- **Engine retry/deadline classification:** retries are bounded to two attempts, only retryable non-timeout failures retry, `Retry-After` seconds/HTTP-date maps correctly and is skipped when the remaining deadline cannot fit `MIN_RETRY_ATTEMPT_SECONDS`, last diagnostic is preserved, and Playwright/httpx/DDGS-wrapped timeouts are non-retryable (`service.py:89-156`, `497-703`; `engines.py:176-201`). Timeout deadline outcome status is `timeout`; engine-raised timeouts are `error/timeout` per the documented contract table.
- **Row/engine isolation and probe bounds:** non-`SearchResult` rows, missing URLs, malformed rows, and per-row resolver failures are isolated without aborting multi-engine searches; accepted rows determine `result_count`; all-malformed → `error/invalid_result`; resolution timeout with none accepted → `error/timeout`; per-engine probe budgets and task cancellation cleanup are correct (`row_validation.py:14-52`; `service.py:437-495`, `645-703`).
- **Redirect destination behavior:** external `Location` targets are returned after `URLGuard.check` without probing/fetching the destination; provider probes use streamed no-body `follow_redirects=False` GETs within hop/deadline/concurrency bounds and explicit `/l/`→DuckDuckGo and `/go/v1/`→Brave origin allowlists (`url_safety.py:155-308`). The nested-wrapper gap is F2; the unsafe/control-URL gap is F1.
- **Extraction routing (except F4/F8):** JSON `application/json`/`*+json` pretty-prints without trafilatura/browser and malformed JSON → `extraction_failed`; `text/plain`, `text/markdown`, other non-HTML `text/*`, `application/xml`, `text/xml` return raw text without marker scans; XHTML is excluded from raw `+xml` and routed through HTML extraction/block checks; binary/unknown fail safely; 204/200-empty → `empty`; 401/403/429 → `blocked`; 202/other non-2xx → `fetch_failed`; timeouts → `timeout`; 403/500 browser navigation status mapped; consent-only vs content+banner fixed for expanded selectors (except F3 noscript and F5 parser wrapping).
- **Truncation/word count:** truncation marker and returned-content word count match; per-result extraction outcomes preserve the search response and summaries (`service.py:705-762`, `schemas.py:105-146`).
- **Observability (except F6/F7):** request IDs use contextvars and are restored on exit; success payloads and provider error details carry the id; stage logs include durations and 1-based result indexes; provider-owned logs do not contain raw queries/URL paths and use safe scheme+host identifiers; `primp`/`ddgs`/`httpx`/`httpcore` INFO loggers are suppressed and tracebacks are redacted for lowercase URLs.
- **Contract/version/docs/examples:** version is 4.0.0 (`pyproject.toml`, `uv.lock`, package metadata), Service Kit is 0.4.1, required fields/enums/validators and `additionalProperties: false` schemas match emitted payloads, examples and markdown snippets validate, `search_failed` details include outcomes/fallback/request_id, fallback precedence matches docs, and stdio/HTTP eager/dynamic parity tests pass with per-call fields stripped.
- **Dates:** publication dates remain engine-sourced only; inline snippet dates stay null; DDGS video `published` is mapped verbatim; rank/engine-order precedence is implemented.
- **Live repeat (R10):** `live_repeat.py` now times each call and prints safe whitelisted fields including `elapsed_ms`, request-ID presence, outcomes, fallback, relative-URL counts, content JSON/word count, and error/upstream status; demo README records per-query after latency and limitation caveats. No confirmed reproducibility defect found; values remain single-run observations by design and CI stays offline.

## Questions / accepted-risk notes (not confirmed defects)

- **Short-text marker false positives:** the documented short-page heuristic still blocks a legitimate short article that itself contains marker phrases (e.g. "access denied"); this is an accepted trade-off unless the heuristic is refined. The noscript case (F3) is avoidable and should be fixed.
- **Long consent-only / title-only challenge false negatives:** a consent-only page longer than `SHORT_PAGE_CHARS=2000` with no recognized `CONSENT_SELECTORS` wrapper, or a challenge page whose marker appears only in `<title>` (e.g. `<title>Just a moment...</title><body><p>Checking</p></body>`) with no selectors, can return success/empty rather than `blocked`. Consider scanning title/head text and/or additional consent patterns; decide explicitly whether this is acceptable residual risk.
- **`form[action*='challenge']`** is a broad general block selector and can hypothetically false-block a long legitimate page containing such a form; a narrower challenge selector may be safer.
- **Userinfo URLs:** `https://user:pass@example.com/` is accepted by `URLGuard` and can be advertised as a result URL (it is redacted from logs). Consider rejecting userinfo or documenting acceptance.
- **DDGS upstream `wait` timeout sentinel:** ddgs 9.16.1 can return `DDGSException("No results found.")` when its thread-pool wait expires without an engine exception; the server classifies the exact sentinel as `empty`, not `timeout`. This is upstream behavior documented as a residual risk; no server-side signal reliably distinguishes it.
- **Third-party log redaction residual:** loggers added after `configure_third_party_logging()` rely on inherited levels/root-handler filters; libraries outside the `primp`/`ddgs`/`httpx`/`httpcore` prefixes, or reconfiguration that replaces root handlers, remain a documented residual risk. Uppercase URL matching (F6) should be fixed regardless.
- **DNS rebinding** between `URLGuard` check and connect remains unprevented (documented in `url_safety.py` and demo limitations).
- **Live record commit identity:** the demo's verified after-commit `c307aba` is not HEAD `aa9d0b7`; the later commit is docs-only. The record/latency claims are consistent with `live_repeat.py`, though they are single-run manual observations rather than reproducible CI evidence.

## Verdict

**FAIL** — The 4.0.0 contract, retry/deadline, row isolation, redirect destination behavior, observability plumbing, protocol parity, and most extraction routing are sound. However, confirmed runtime/contract defects remain in the trust-boundary URL validation (F1), nested provider-wrapper resolution (F2), short-content `<noscript>` false blocking (F3), `image/*+xml` false-success routing (F4), browser parser error classification (F5), and case-sensitive third-party URL redaction leaking secrets (F6), plus the documentation/test gaps (F7–F10). These require fixes and regression tests before merge.
