# Implementation review — Phase 02 (contract lens)

**Scope:** `git diff 3f878446b39c138eb2aeddc153738d2b3cd60f21..efca0317b8b8f4ab9ea1c1040ba32758a492bc27`
**Contract:** `docs/plans/2026-12-18-search-reliability-integrity/plan.md` (R5, R6, R7; D4, D5)
and `phases/02-extraction-integrity.md` (tasks 2.1–2.8).
**Verdict:** No Blocker. Four Major and six Nit findings.

## Contract enforcement matrix

### R5 · Unusable or blocked extraction is never success

| Promise | Enforcement | Test that fails without it |
| --- | --- | --- |
| 401/403/429 → `blocked`, no browser | `features/web_search/extraction.py:189-190`, `extract()` `:117-124` | `tests/test_extraction.py:86-107` |
| 200 challenge/consent HTML → `blocked` | `features/web_search/extraction.py:229-240`, `block_markers.py:67-73` | `tests/test_extraction.py:110-128` |
| 202/other non-2xx → `fetch_failed` | `features/web_search/extraction.py:191-196` | `tests/test_extraction.py:86-107` |
| malformed JSON → `extraction_failed` | `features/web_search/extraction.py:205-208` | `tests/test_extraction.py:213-224` |
| timeout → `timeout` | `features/web_search/extraction.py:161-169`, `253-254` | `tests/test_extraction.py:329-339` (only `httpx.ReadTimeout`; built-in `TimeoutError` fails — see F1) |
| legitimate short HTML succeeds | `features/web_search/extraction.py:51-54`, `117-124` | `tests/test_extraction.py:131-141` |
| extraction failure leaves search success + per-result pair | `features/web_search/service.py:684-723` | `tests/test_extraction_integrity.py:41-55` |
| single-page codes + fixed message + `request_id` | `features/web_search/tool.py:357-379`, `models.py:56-62` | `tests/test_extraction_integrity.py:194-270`, `tests/test_protocol_compliance.py:309-350` |
| `blocked` enum/message boundary validation | `features/web_search/models.py:51-62`, `schemas.py:133-145` | `tests/test_structured_output.py:918-928`, `test_extraction_integrity.py:41-55` |

### R6 · Content-type routing

| Promise | Enforcement | Test |
| --- | --- | --- |
| JSON media types pretty-print, no trafilatura/browser | `features/web_search/extraction.py:204-218`, `241` | `tests/test_extraction.py:143-164`, `test_extraction_integrity.py:58-87` |
| text/plain, text/markdown, other text/*, XML raw, no marker scan | `features/web_search/extraction.py:220-223` | `tests/test_extraction.py:167-209` (strips outer whitespace — see F6) |
| malformed JSON + binary/unknown → `extraction_failed` | `features/web_search/extraction.py:205-208`, `243` | `tests/test_extraction.py:213-224` |
| 204/200 empty body → empty | `features/web_search/extraction.py:193-194`, `198-200` | `tests/test_extraction.py:256-264` |
| missing/unparseable Content-Type HTML sniff else fail | `features/web_search/extraction.py:77-86`, `225-227` | `tests/test_extraction.py:227-253` — HTML branch test sets a real `text/html` header, so missing/unparseable HTML is not tested (F3) |
| truncation marker + word_count match returned content | `features/web_search/extraction.py:70-74`, `service.py:684-692` | `tests/test_extraction.py:49-52`, `test_extraction_integrity.py:130-147` |

### R7 · Request IDs and stage durations

| Promise | Enforcement | Test |
| --- | --- | --- |
| `request_id` in search/summary/single-page success and provider errors | `features/web_search/schemas.py:169,211,297`, `tool.py:357-379` | `tests/test_extraction_integrity.py:194-270`, `test_protocol_compliance.py:309-350` |
| extraction logs carry `request_id` + 1-based `result_index` + durations | `observability.py:11-39`, `service.py:324-333`, `677-727`, `extraction.py:111-152` | `tests/test_extraction_integrity.py:149-188` |
| no query/URL secrets/exception text in provider logs | `observability.py:41-116`, `extraction.py:125-152`, `service.py:716-723` | `tests/test_extraction_integrity.py:149-188`, `test_service.py:628-642` |
| primp/ddgs INFO suppression/anonymization | `observability.py:81-116`, `server.py:29` | `tests/test_search_reliability.py:391-405` |
| all required extraction stages logged (task 2.6) | partial — see F4 | absent test for text/XML parse, browser-failure stage, truncation stage |

### D4/D5 rules checked across the diff

- Marker scanning is restricted to HTML/browser: raw JSON/text/XML paths return before `html_looks_blocked` / `short_text_looks_blocked` (`extraction.py:204-223`). Pass.
- `short_text_looks_blocked` uses strict `< 2000` (`block_markers.py:61`). Pass.
- Browser navigation status checked before marker scan (`extraction.py:255-274`). Pass, except shell fallback issue F2 and status-None edge.
- Shared markers used by engines and extraction (`block_markers.py`, `engines.py:29-31,65-66`). Pass, with widened engine phrase list noted in F8.

## Findings

### F1 — Major — Built-in `TimeoutError` is classified as `fetch_failed` (or `internal_error` on single page)
- **Location:** `features/web_search/extraction.py:170-178`, `:251-254`
- **Requirement/Decision:** R5 (“timeout → `timeout`”), D4 (“timeout exceptions → `timeout`”).
- **Concrete failure:** `TimeoutError` (and `asyncio.TimeoutError`, an alias on Python 3.11+) subclasses `OSError`, so `except (httpx.HTTPError, OSError)` at `:170-178` catches it and raises `ExtractionError("fetch_failed")` instead of `ExtractionError("timeout")`. In the browser path, `page.goto` only catches `PlaywrightTimeoutError` (`:251-254`), so a built-in `TimeoutError` escapes without `error_code`; single-page mapping then returns `internal_error` instead of `timeout`. `classify_extraction_error` lists `TimeoutError` as timeout at `:43-45`, but the HTTP wrapper makes that branch unreachable.
- **Evidence:** `issubclass(TimeoutError, OSError)` is true; `tests/test_extraction.py:329-339` only raises `httpx.ReadTimeout`.
- **Exposing test:** handler or `FakePage.goto` raising `TimeoutError` must yield per-result/per-request `error_code == "timeout"` and single-page provider code `timeout`, not `fetch_failed`/`internal_error`.

### F2 — Major — Browser fallback is keyed only on raw HTML shell markers, not on extracted content
- **Location:** `features/web_search/extraction.py:117-124`, `:241`, `features/web_search/block_markers.py:76-81`
- **Requirement/Decision:** R5/R6/D4 (“browser fallback only when extracted content is empty/JS-shell and no block markers are detected”; legitimate short/article HTML succeeds).
- **Concrete failure:** `_extract_with_http` returns `allow_browser = html_looks_like_shell(html)` regardless of `content`. Any HTML containing a `<noscript>` element or a `#root`/`#app` node — common on ordinary article pages — triggers the browser even when trafilatura already extracted the full article. If the browser response is denied/blocked or errors, `extract()` raises and discards the good HTTP extraction; the item becomes `blocked`/`fetch_failed` instead of success. Conversely, an empty extracted page whose SPA root uses an unrecognized id (for example `#__next`) never gets the documented empty-content browser fallback.
- **Evidence:** `extraction.py:241` returns shell shape independent of `content`; `extract()` enters browser at `:118-121` before considering `content` at `:122-123`.
- **Exposing test:** HTML article containing `<noscript></noscript>` with a `FakeBrowser` whose navigation returns 403 (or raises) should still return the HTTP article and open zero browser pages; empty extraction from an unrecognized JS shell should attempt the browser. Existing tests (`test_extraction.py:63-80,131-141`) use article HTML without `<noscript>` and a shell containing `#root` + `<noscript>`.

### F3 — Major — Missing/unparseable `Content-Type` HTML-sniff requirement is not actually tested
- **Location:** `tests/test_extraction.py:227-241` (test), `features/web_search/extraction.py:225-227` (enforcing code)
- **Requirement/Decision:** R6 (“Given missing/unparseable Content-Type, when body decodes as HTML-like markup, then HTML extraction runs, else `extraction_failed`”), task 2.2/task 2.8/D9 fixture list (“missing Content-Type HTML/non-HTML”).
- **Concrete failure:** The test named `test_missing_content_type_uses_html_sniff_or_fails` sends `headers={"content-type": "text/html"}` for its positive case, so the `not media_type and _looks_like_html(response.text)` branch (`extraction.py:225-227`) is never exercised. No fixture sends an unparseable `Content-Type` header. A regression that rejects all headerless HTML or treats malformed headers as HTML would pass the suite.
- **Evidence:** `tests/test_extraction.py:230-233` sets a valid header; only the binary negative case (`:243-252`) omits the header; `tests/test_extraction_integrity.py` has no missing/unparseable header HTML case.
- **Exposing test:** `httpx.Response(200, content=b"<html><body><p>Hello</p></body></html>")` with no `content-type`, and a malformed header such as `";;;"` or an invalid token, both expecting HTML extraction; non-HTML body with missing header expecting `extraction_failed`.

### F4 — Major — Required extraction stage logs are incomplete
- **Location:** `features/web_search/extraction.py:220-223`, `:205-208`, `:243`, `:255-283`, `:70-74`; `features/web_search/service.py:700-707`
- **Requirement/Decision:** R7 (“provider-owned logs for … extraction stages (with `result_index`) carry the same id and durations”), D5, task 2.6 (“HTTP fetch, content-type parse, browser fetch when used, truncation/word count and total”).
- **Concrete failure:** The `text/plain`/`text/markdown`/XML raw branch returns at `:220-223` without emitting an `extraction content-type parse` stage log. Malformed JSON (`:205-208`) and binary/unknown media types (`:243`) also skip the parse stage log. `_extract_with_browser` emits its `extraction browser fetch` log only after success at `:275-282`; blocked/failed browser navigations (`:257-274`) leave no browser-fetch duration log. There is no truncation stage log anywhere (`truncate` at `:70-74` is silent; `service.py:700-707` logs only `status`/`words`/total).
- **Evidence:** JSON (`:210-217`) and HTML (`:232-238`) log parse durations; the raw-text branch has no logger call. Existing test `test_extraction_integrity.py:165-188` uses JSON and asserts only `extraction http fetch` and `extraction content-type parse` for that path.
- **Exposing test:** `caplog` for a `text/plain` extraction, a browser 403 extraction, and a truncated extraction must each observe the corresponding parse/browser/truncation stage log with `request_id`, `result_index`, and `duration_ms`.

### F5 — Nit — Single-page `details.upstream_status` is always emitted (null when unknown) and lost for known 200 parse failures
- **Location:** `features/web_search/tool.py:364-367`, `features/web_search/extraction.py:205-208`, `:227`, `:243`
- **Requirement/Decision:** R5 (“safe `details.request_id` (and `details.upstream_status` when known)”), task 2.5, `docs/tool-contract.md:152-156` (“included when an upstream HTTP status was observed”), `docs/compatibility.md` (“optional”).
- **Concrete failure:** Timeout/extraction-failed single-page errors include `"upstream_status": null` even though no HTTP status was observed, contradicting “included when observed/known”. Conversely malformed JSON at HTTP 200 raises `ExtractionError("extraction_failed")` without `upstream_status=200` (`extraction.py:208`), so a known status is not propagated.
- **Evidence:** `tool.py:364-367` unconditionally builds the key; `test_extraction_integrity.py:238-269` does not assert absence for timeout or status equality for malformed JSON.
- **Exposing test:** timeout error details should omit `upstream_status`; malformed-JSON details should carry `upstream_status == 200` if “when known” is the contract.

### F6 — Nit — Raw text/XML branch mutates decoded text via `.strip()`
- **Location:** `features/web_search/extraction.py:220-223`
- **Requirement/Decision:** R6 (“decoded raw text returns without JSON pretty-printing or block-marker scanning”), `docs/tool-contract.md:146` (“decoded raw text”).
- **Concrete failure:** A `text/plain`/`text/markdown`/XML body such as `"  indented code\n\n"` is returned as `"indented code"`, losing leading/trailing whitespace promised as raw decoded text.
- **Evidence:** `:223` returns `response.text.strip()`, while `:199` already handles empty/whitespace-only bodies as empty.
- **Exposing test:** `text/plain` body with leading spaces/newlines should equal the decoded body verbatim.

### F7 — Nit — `is_meaningful_content` is dead production code and duplicates the shared marker helper
- **Location:** `features/web_search/extraction.py:51-54`; equivalent logic `features/web_search/block_markers.py:59-64`
- **Requirement/Decision:** Lens “Reuse and placement” (no duplicate/dead helpers); D4 shared marker module.
- **Concrete failure:** Production extraction no longer calls `is_meaningful_content` (only `tests/test_extraction.py:11,40` imports it). Its body is a thin wrapper around `short_text_looks_blocked`, duplicating the shared marker predicate and letting tests exercise a helper that no production path uses.
- **Evidence:** repo grep finds `is_meaningful_content` only in `extraction.py:51` and `tests/test_extraction.py:11,40`.
- **Exposing test/action:** remove or delegate it to `block_markers.short_text_looks_blocked`, or reuse it in `extract()` instead of leaving dead code.

### F8 — Nit — Shared marker module widens engine block phrase matching with bare `"captcha"`
- **Location:** `features/web_search/block_markers.py:7-19`, `:53-56`; `features/web_search/engines.py:65-66`
- **Requirement/Decision:** Task 2.1 shared marker module; D4 marker scope. The old engine list (`engines.py` deleted `BLOCKED_PAGE_PHRASES`) did not include bare `"captcha"` (only `"complete the captcha"`).
- **Concrete failure:** `_page_has_blocked_text` now calls `page_text_looks_blocked`, which matches `"captcha"` anywhere in an engine results page. A legitimate DuckDuckGo HTML result page for a query about CAPTCHA whose snippets contain the word “captcha” can raise `SearchEngineBlockedError` and mark the engine `error`/`blocked`.
- **Evidence:** diff removes engine-local phrases at `engines.py` old lines 45-53 and routes to shared `block_markers.py:14`; no engine test covers a legitimate page mentioning “captcha”.
- **Exposing test:** DDG HTML results page containing a result whose snippet includes the word “captcha” should parse results, not raise `SearchEngineBlockedError`.

### F9 — Nit — DOM-selector-only blocking and browser empty-final-content paths have no isolating tests
- **Location:** `features/web_search/block_markers.py:67-73`, `features/web_search/extraction.py:255-283`; tests `tests/test_extraction.py:110-128`, `:303-313`; `tests/test_service.py:399-424`
- **Requirement/Decision:** Task 2.3/2.4/D9 (“DOM selectors plus short visible text”, “browser fakes for … empty”, DOM selectors / consent fixtures).
- **Concrete failure:** Every existing challenge/consent fixture simultaneously matches a phrase in `BLOCKED_PAGE_PHRASES`/`CONSENT_PHRASES` (`test_extraction.py:112-113`, `:305`), so removing the DOM selector check at `block_markers.py:70-72` would not fail any test. The browser empty-content path (shell renders to empty) is not tested: `test_service.py:399-424` uses a non-shell empty HTML body where the browser is never opened, so the `FakePage(evaluate_result="")` fixture is unused.
- **Evidence:** `test_browser_challenge_page_is_blocked` uses `<form class='captcha'>Verify you are human</form>`; `test_http_challenge_and_consent_pages_are_blocked` bodies contain “Enable JavaScript and cookies” / “Accept all cookies”.
- **Exposing test:** DOM-only marker (e.g., `<div class="captcha"></div>` with no phrase) must be `blocked`; browser shell returning empty content must yield `fetch_status == "empty"` with browser page opened once.

### F10 — Nit — Task 2.6 “document remaining limits” for third-party logging is not present outside the plan
- **Location:** `docs/plans/2026-12-18-search-reliability-integrity/notes.md:226-230` (instruction), `features/web_search/observability.py:81-116`, `server.py:29`
- **Requirement/Decision:** Task 2.6 (“document remaining limits”), D5 (“document remaining third-party limits in notes/demo”).
- **Concrete failure:** Repository search outside `docs/plans` finds third-party suppression mentioned only in `CHANGELOG.md:38` (behavior summary); no limitation is documented (e.g., third-party records lack `request_id` provider correlation, and `Filter` does not redact formatted `exc_info` tracebacks in warning/error records).
- **Evidence:** grep for `third-party`/`primp` outside `docs/plans`, `uv.lock`, tests returns only CHANGELOG line 38 and design-review history; demo doc is phase 03 work.
- **Exposing check:** add a documented limitation (and/or test for `exc_info` redaction) as part of phase 02.

## Reuse and placement inventory

- **Added functions/classes/modules/fixtures:** `features/web_search/block_markers.py` (`SHORT_PAGE_CHARS`, `BLOCKED_PAGE_PHRASES`, `CONSENT_PHRASES`, `BLOCKED_PAGE_SELECTORS`, `CONSENT_SELECTORS`, `page_text_looks_blocked`, `short_text_looks_blocked`, `html_looks_blocked`, `html_looks_like_shell`); `ExtractionError`, `_media_type`, `_looks_like_html` in `extraction.py`; `current_result_index`, `result_index_scope` in `observability.py`; `FakeResponse` in `tests/conftest.py`; `_response` helper in `tests/test_extraction.py`; `tests/test_extraction_integrity.py` fixtures/classes (`FakeEngine`, `_service`, parametrized handlers).
- **Equivalent/duplicate search:**
  - `is_meaningful_content` (`extraction.py:51-54`) duplicates `short_text_looks_blocked` (`block_markers.py:59-64`) and is unused outside tests (F7).
  - `BLOCKED_PAGE_PHRASES`/`BLOCKED_PAGE_SELECTORS` moved from `engines.py` (deleted there) to `block_markers.py`; no duplicate constants remain.
  - `_media_type` and `_looks_like_html` have no equivalent elsewhere in `features/`.
  - `html_looks_like_shell` exists only in `block_markers.py` and selects duplicate `#root, #app` and `[id='root'], [id='app']` entries (`:79`); harmless redundancy.
  - `FakeResponse` exists only in `tests/conftest.py`; `test_extraction.py:299-301` imports it via a local helper.
  - `result_index_scope` mirrors `request_scope` (`observability.py:17-23`, `:31-39`); no pre-existing equivalent.
