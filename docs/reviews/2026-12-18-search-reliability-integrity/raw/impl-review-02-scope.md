# Phase 02 implementation review — scope lens

Scope: `/home/geo/develop/projects/mcp-mixsearch/docs/plans/2026-12-18-search-reliability-integrity` (plan.md, phases/02-extraction-integrity.md, delivers R5/R6/R7); diff `3f878446b39c138eb2aeddc153738d2b3cd60f21..efca0317b8b8f4ab9ea1c1040ba32758a492bc27`; notes.md and AGENTS.md.

Lens: mechanism create/reset/check scope vs promise; mechanism pairs that break together; promised properties tested at promised scope.

## Findings

### 1. Major — Unparseable Content-Type skips HTML sniffing
- **Location:** `features/web_search/extraction.py:225-227`
- **Requirement / decision:** R6 (`missing/unparseable Content-Type` → HTML extraction when body is HTML-like markup, else `extraction_failed`); D4; task 2.2/2.7.
- **Failure scenario:** A 200 response with an unparseable non-empty Content-Type such as `application`, `garbage`, or `text` and an HTML body is treated as an unknown media type and fails with `extraction_failed`, instead of running HTML extraction.
- **Evidence:** `_extract_with_http` only sniffs when `not media_type`; `_media_type` returns the raw token for non-empty headers. Probe: `Content-Type: application` with `<html><body><p>Hello world</p></body></html>` raises `ExtractionError("extraction_failed")`; missing header with the same body succeeds.
- **Exposing test:** parametrize `Content-Type` values `"application"`, `"garbage"`, `"text"` with HTML body and expect success; also test an actually absent Content-Type header (the existing test named `test_missing_content_type_uses_html_sniff_or_fails` sets `text/html` for its HTML case).

### 2. Major — Browser fallback never triggers for empty extraction unless a shell marker is present
- **Location:** `features/web_search/extraction.py:117-124, 241`
- **Requirement / decision:** R5/D4: HTML uses trafilatura; browser fallback when extracted content is empty/JS-shell and no block markers; task 2.2/2.4.
- **Failure scenario:** A JS-rendered page whose server HTML yields empty trafilatura output and lacks the recognized selectors (`#root`, `#app`, `[data-reactroot]`, `noscript`) returns `""` (`fetch_status: "empty"`) without ever opening the browser. `allow_browser` is set only from `html_looks_like_shell(html)`, ignoring `not content`.
- **Evidence:** Probe with `<html><body><div id='content'><script>render()</script></div></body></html>` returns `''` with `browser.pages_opened == 0`.
- **Exposing test:** extract an HTML page where trafilatura yields empty content and no shell marker, with a browser fake returning rendered article content; assert browser is opened and content returned.

### 3. Major — Any `<noscript>` marks a page a shell, overriding valid HTTP content and allowing browser 403 to fail extraction
- **Location:** `features/web_search/block_markers.py:76-81`; `features/web_search/extraction.py:117-124, 239-241`
- **Requirement / decision:** R5/D4: browser fallback only when extracted content is empty/JS-shell; long legitimate pages stay valid; legitimate short HTML succeeds.
- **Failure scenario:** A legitimate article page containing a `<noscript>` element (common for tracking pixels or progressive enhancement) has meaningful trafilatura content, but `html_looks_like_shell` returns True. The extractor opens the browser even though HTTP extraction succeeded; if the browser navigation returns 403/challenge, the whole extraction fails `blocked` and discards valid HTTP content.
- **Evidence:** Probe: article HTML plus `<noscript><img ...></noscript>` with a browser fake returning status 403 raises `ExtractionError("blocked")` with `browser.pages_opened == 1`.
- **Exposing test:** legitimate long article with a `<noscript>` tag and browser response 403; expect the HTTP article success and `pages_opened == 0`.

### 4. Major — Empty browser result falls back to stale HTTP boilerplate and reports success
- **Location:** `features/web_search/extraction.py:117-124`
- **Requirement / decision:** R5/D4 and task 2.4: empty final content remains `empty`; browser fallback replaces the unusable shell result.
- **Failure scenario:** A shell page whose HTTP extraction yields boilerplate (`Loading application`) is sent to the browser; when the browser renders empty content (`content == ""`), `extract` falls through to `if content:` and returns the HTTP boilerplate. The service then marks the item `fetch_status: "success"` with the loading text instead of `empty`.
- **Evidence:** Probe with `<div id='root'></div><noscript>Loading application</noscript>` and a browser page returning empty evaluate result: `extract` returns `'Loading application'` with `pages_opened == 1`.
- **Exposing test:** service extraction for that shell/browser-empty fixture; expect `fetch_status == "empty"`, not success with loading text.

### 5. Major — Shared marker phrase list broadens engine block detection to generic `"captcha"`, misclassifying legitimate pages
- **Location:** `features/web_search/block_markers.py:8-31`; `features/web_search/engines.py:65-80, 321-331`
- **Requirement / decision:** R1/R3/D1/D4: engine empty result → `empty`; blocked only for anti-bot/challenge pages; shared module used by engines and extraction.
- **Failure scenario:** `page_text_looks_blocked` scans the full page text with the shared phrase list, which now adds bare `"captcha"` (and `"just a moment..."` etc.). A legitimate no-results SERP containing the query/word "captcha" is classified as `SearchEngineBlockedError` instead of empty; the outcome becomes `error`/`blocked` (non-retryable) instead of `empty`. Extraction needs short-text marker scope, but engines use an unscoped full-page scan.
- **Evidence:** `parse_ddg_html("<html><body>No results found for captcha</body></html>", 5)` raises `SearchEngineBlockedError`. Before sharing, engines only matched `"complete the captcha"`.
- **Exposing test:** `parse_ddg_html` with a legitimate no-results page mentioning "captcha" (e.g. query echo) should return `[]`, not raise `SearchEngineBlockedError`.

### 6. Major — Promised extraction stage logs are missing for raw-text/XML, malformed/binary failures, failed browser navigation, and truncation
- **Location:** `features/web_search/extraction.py:154-243, 245-283`; `features/web_search/service.py:710-756`
- **Requirement / decision:** R7 and task 2.6: extraction stage-duration logs for HTTP fetch, content-type parse, browser fetch when used, truncation/word count and total, tagged with `request_id` and 1-based `result_index`.
- **Failure scenario:** The content-type parse log is emitted only for successful JSON and HTML paths: `text/plain`/`text/markdown`/XML return/raise without any parse stage, malformed JSON and binary media types raise without a parse log, and browser navigation 401/403/429/non-2xx/timeout raises before the browser fetch stage log. Truncation itself has no stage/duration log (only the service's post-result total log). Failed extractions therefore cannot be reconstructed from the promised stage timeline.
- **Evidence:** `test_extraction_stage_logs_correlate_and_redact` only exercises JSON success and asserts `extraction http fetch` + `extraction content-type parse`; probes of text/XML/browser-403 produce only fetch/warning/completed lines.
- **Exposing test:** caplog assertions for a text/plain success, a malformed-JSON failure, and a browser-403 fallback requiring a content-type parse and browser-fetch stage record with `request_id`/`result_index`/duration.

### 7. Nit — Single-page error details always emit `upstream_status` even when unknown
- **Location:** `features/web_search/tool.py:359-362`
- **Requirement / decision:** task 2.5 / tool-contract: `details.upstream_status` included only when an upstream HTTP status was observed (optional).
- **Failure scenario:** Timeout, malformed JSON, or blocked-marker-without-status errors return `"upstream_status": null` in `details`; clients/tests expecting the key only when observed see an extra key.
- **Evidence:** `details = {"request_id": ..., "upstream_status": getattr(exc, "upstream_status", None)}` is unconditional; only blocked 403 is asserted in tests.
- **Exposing test:** timeout/malformed-JSON single-page call asserts `"upstream_status" not in details` (or is omitted when None).

### 8. Nit — Single-page error mapping can expose arbitrary provider code and exception text
- **Location:** `features/web_search/tool.py:352-358`
- **Requirement / decision:** R5/D4: fixed safe messages; unexpected exceptions stay `internal_error`; URL guard keeps `url_not_allowed`.
- **Failure scenario:** Any exception carrying an unknown string `.error_code` is emitted as that provider code and its message falls back to `str(exc)`, potentially leaking internal text or an undocumented provider code instead of `internal_error`.
- **Evidence:** `provider_code = ... extraction_code` and `EXTRACTION_ERROR_MESSAGES.get(extraction_code, str(exc))`; no whitelist check against known extraction codes.
- **Exposing test:** fake extractor raising an exception with `error_code="unexpected_custom"` and `str(exc)="secret detail"`; expect `internal_error` with fixed message and no secret.

### 9. Nit — Raw text/XML branch strips decoded content despite "raw decoded text" promise
- **Location:** `features/web_search/extraction.py:220-223`
- **Requirement / decision:** R6: `text/plain`, `text/markdown`, other `text/*`, XML return decoded raw text.
- **Failure scenario:** Leading/trailing whitespace or trailing newline from a text/XML body is removed (`response.text.strip()`), so content is not verbatim raw decoded text and word counts/truncation boundaries differ.
- **Evidence:** branch returns `response.text.strip(), False`; tests use bodies without leading/trailing whitespace.
- **Exposing test:** text/plain `"  line\n\n"` expects exact decoded text unchanged.

### 10. Nit — Promised-scope tests have gaps for several phase-02 properties
- **Location:** `tests/test_extraction.py`, `tests/test_extraction_integrity.py`, `tests/test_service.py`
- **Requirement / decision:** lens 3 (each promised property tested at promised scope); D9 extraction fixtures.
- **Failure scenario / evidence:** The "missing Content-Type" HTML test passes `text/html` rather than omitting the header, and no unparseable Content-Type test exists; no `*+json`, `application/xhtml+xml`, or other non-HTML `text/*` case; no browser-fallback-empty or valid-article-with-noscript case; no test that a second/sequential single-page extraction resets `result_index=1` or that concurrent result indexes map to specific results (both JSON results in `test_extraction_stage_logs_correlate_and_redact` have identical responses and only presence of `result_index=1`/`2` is asserted).
- **Exposing test:** add the missing parametrized/media-type, browser-empty, noscript-article, and two-sequential/two-concurrent-call result_index mapping tests.

## No blockers found.
