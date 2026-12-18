# Implementation review — PR #31 final fresh full diff (read-only)

- **Repository:** `/home/geo/develop/projects/mcp-mixsearch`
- **Branch / HEAD:** `feat/30-search-reliability-integrity` at `041aa02`
- **Pinned diff:** `git diff origin/main...HEAD`
- **Ignored unrelated untracked file:** `docker/prod/docker-compose.local-v2.yml`
- **Review type:** fresh, independent, read-only review of the complete PR #31 diff
- **Verdict:** **FAIL** (3 Major findings, 5 Nit findings; accepted-risk/questions listed below)

## Context read

- `AGENTS.md`
- `docs/plans/2026-12-18-search-reliability-integrity/{plan.md, notes.md, reviews.md}` and `phases/01–03`
- `docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md`, ADR index
- `docs/tool-contract.md`, `docs/compatibility.md`, `docs/examples/tool-contract-examples.json`
- `docs/decision-log.md`, `CHANGELOG.md`, `README.md`
- `docs/demos/2026-12-18-search-reliability-integrity/{README.md, live_repeat.py}`
- Complete `git diff origin/main...HEAD` for runtime source, tests, docs, and packaging
- Prior PR review reports under `docs/reviews/2026-12-18-search-reliability-integrity/raw/`
- Installed Service Kit `0.4.1`, `ddgs`, `httpx`, `playwright`, and `trafilatura` behavior where relevant

## Checks run (read-only)

```bash
uv run pytest -q
# 434 passed, 2 skipped, 4 deselected in 41.80s

uv run ruff check . && uv run ruff format --check .
# All checks passed; 159 files already formatted

uv run mypy
# Success: no issues found in 17 source files

uv run .agents/sync_agents.py --check
# ok: 0 generated agent file(s) up to date
```

Additional offline reproductions used `httpx.MockTransport`, the project's fake resolver pattern, direct service/tool calls, and small Python probes. No live network calls were made and the tracked working tree was not modified (`git status --short` still shows only the ignored untracked compose file).

---

## Findings

### M1 · Major — URL trust boundary still accepts Unicode format/C1/surrogate characters and IDNA-mapped/invalid-punycode hosts; malformed URLs are advertised or become `internal_error`

- **Locations:**
  - `features/web_search/url_safety.py:40-41` — `_has_unsafe_chars` rejects only whitespace, ASCII C0 controls (`<0x20`) and DEL (`0x7F`).
  - `features/web_search/url_safety.py:44-55` — `_validate_host_value` uses Python's built-in `idna` codec without round-trip validation.
  - `features/web_search/url_safety.py:196-217` — `ProviderURLResolver._validated_parts` repeats the same weak checks.
  - `features/web_search/url_safety.py:236` — `_prepare` strips leading/trailing whitespace before validation, so trailing newline/whitespace rows are normalized instead of rejected.
  - `features/web_search/extraction.py:188-207` — `_extract_with_http` catches `httpx.TimeoutException`/`TimeoutError` and `httpx.HTTPError`/`OSError`, but not `httpx.InvalidURL`, `httpx.InvalidCodepoint`, `UnicodeError`, or `ValueError` from URL encoding.
  - `features/web_search/tool.py:339-377` — any non-`UnsafeURLError`/non-`ExtractionError` exception becomes `internal_error`.
- **Requirement / decision:** R3 ("Search results advertise only validated absolute http(s) URLs ... unsafe/malformed rows are rejected"), R5/D4 ("single-page URL guard rejections stay `url_not_allowed`"), ADR-0005 §3/§4, prior remediation F1/R3-4.
- **Concrete failure scenarios (reproduced offline):**
  1. `URLGuard.check("https://exa\u200bmple.com/")` accepts the URL because `"exa\u200bmple.com".encode("idna")` silently maps to `b"example.com"`. With a resolver returning a public address, `ProviderURLResolver.resolve` returns the malformed host unchanged; `search_summaries` advertises `'https://exa\u200bmple.com/path?token=SECRET'` with `status="success"` and `result_count: 1`. `httpx` then raises `httpx.InvalidURL` (not an `httpx.HTTPError`), so `get_single_web_page_content("https://exa\u200bmple.com/")` returns `internal_error` (`exceptions=InvalidURL`) instead of `url_not_allowed`.
  2. Paths containing a lone surrogate or C1 control pass `_has_unsafe_chars`: `URLGuard.check("https://example.com/\ud800")` and `https://example.com/\x80` are accepted; the resolver advertises them; `get_single_web_page_content("https://example.com/\ud800")` raises an uncaught `UnicodeEncodeError` and returns `internal_error`. A search with that URL serializes the lone surrogate into a `status="success"` response.
  3. Invalid punycode `https://xn--a.com/` passes `_validate_host_value` (`encode("idna")` returns ASCII unchanged); `httpx` raises `httpx.InvalidCodepoint`, producing `internal_error`/wrong classification. Soft hyphen in host (`https://exa\xadmple.com/`) also passes guard validation and produces `httpx.InvalidURL`.
  4. `ProviderURLResolver.resolve("https://example.com/\n")` strips the newline and returns `https://example.com/` rather than rejecting the malformed row; `URLGuard.check` rejects the same single-page input. This inconsistency means malformed result rows can be silently normalized rather than rejected per R3.
- **Exposing tests / fix:**
  - Add parameterized tests for `URLGuard.check`, `ProviderURLResolver.resolve`, and both search tools covering Unicode format chars (`U+200B`, `U+FEFF`, `U+200D`), C1 controls (`U+0080`, `U+009F`), lone surrogates, soft hyphen, invalid punycode (`xn--a.com`), and leading/trailing whitespace/newlines; assert malformed rows are rejected (`UnsafeURLError` / not advertised) and single-page returns `url_not_allowed` with safe `details.request_id` rather than `internal_error`.
  - Fix `_has_unsafe_chars` (and host validation) to reject Unicode categories `Cc`, `Cf`, `Cs`, `Cn`, whitespace, and unencodable surrogates; require IDNA/UTS46 validation with host round-trip (reject mapped/stripped and invalid-punycode hosts) in both `URLGuard` and `_validated_parts`; validate the original string before trimming. Catch `(httpx.InvalidURL, httpx.InvalidCodepoint, UnicodeError, ValueError)` in `_extract_with_http` and map to `UnsafeURLError`/`ExtractionError("url_not_allowed")` as defense in depth.

### M2 · Major — Third-party protocol-relative URL redaction still leaks userinfo, IP/localhost hosts, paths, and query secrets

- **Location:** `features/web_search/observability.py:15` (`_URL_RE`), `:78-106` (`_redact_urls`/`_ThirdPartyRedactionFilter`).
- **Requirement / decision:** R7/D5 ("provider logs redact queries/URL secrets/exceptions; third-party `primp`/`ddgs` URL-bearing INFO logs are suppressed or anonymized"; URL secrets explicitly include userinfo, paths/query tokens), prior F4/F6 remediation.
- **Concrete failure scenario (reproduced offline):**
  - `_redact_urls("//user:pass@secret.example/private?token=SECRET")` returns the string unchanged: the protocol-relative pattern requires `//[a-z0-9.-]+\.[a-z]{2,}` immediately after `//`, so userinfo before the host prevents any match.
  - `//10.0.0.5/private?token=SECRET` and `//localhost/private?token=SECRET` are also unchanged because IP/single-label hosts are not matched.
  - Thus a `primp`/`ddgs`/`httpx`/`httpcore` WARNING/ERROR or exception traceback containing a protocol-relative URL with credentials or internal IP leaks the userinfo, path, and query token into provider logs, despite the case-insensitive URL regex and traceback redaction.
- **Exposing tests / fix:**
  - Extend `test_third_party_logs_suppressed_and_redacted` and `test_third_party_exception_tracebacks_are_redacted` with protocol-relative userinfo, IPv4, and `localhost` secrets; assert no `user:pass`, path, host, or `token=` appears in `caplog.text`.
  - Broaden the protocol-relative branch of `_URL_RE` to include optional userinfo, IPv4/IPv6 bracket hosts, single-label hosts, and ports (or tokenize `//authority...` and run `safe_url_identifier`/redact the authority), while avoiding obvious false positives such as source-code comments.

### M3 · Major — Tool failure logs omit `duration_ms`, so total failure latency remains unlogged despite R7/notes D5

- **Locations:** `features/web_search/tool.py:68-82` (`_log_failure`), `:201-207` and `:279-285` (search-failure warnings), `:339-345` and `:364-369` (single-page warnings); compare success completion logs at `:240-246`, `:312-318`, `:381-386`.
- **Requirement / decision:** R7 ("provider-owned logs for tool/engine/fallback/extraction stages ... carry the same id and durations"), notes.md#d5 ("stages include tool start/end ... monotonic `duration_ms`"), issue #30 finding 8 (failure/timeout latency observability).
- **Concrete failure scenario (reproduced offline):**
  - On an all-engine search failure, the provider logs `Search engine ... failed ... duration_ms=...` and `Search engine outcome ... duration_ms=...`, but the final tool log is only `MCP tool 'full_web_search' failed: code=search_failed exceptions=SearchExecutionError request_id=...` with **no `duration_ms`**. `WebSearchService.search_and_extract` raises `SearchExecutionError` before its completion log, so total failure latency is never recorded.
  - The same gap exists for `get_web_search_summaries` failures, single-page `url_not_allowed`/provider extraction errors, and `_log_failure` internal-error paths. A caplog assertion requiring `duration_ms=` on a failure-path tool log fails.
- **Exposing tests / fix:**
  - Add a caplog test that triggers search failure (`search_failed`) and single-page extraction failure; assert the tool failure log contains both `request_id=...` and `duration_ms=`.
  - Pass monotonic elapsed milliseconds into `_log_failure` and all direct tool warning logs (using each handler's `started` timestamp); optionally add a service-level failure completion log/finally in `search_and_extract`/`search_summaries` so total failure duration is consistent with success.

---

### N1 · Nit — Malformed provider `Location` header raises raw `ValueError` from `ProviderURLResolver.resolve`

- **Location:** `features/web_search/url_safety.py:320-324` (`urljoin(candidate, location)`).
- **Requirement / decision:** D3/R3 resolver contract (`resolve` returns a validated absolute URL or raises `UnsafeURLError`/`URLResolutionTimeout`), malformed redirect hops drop rows safely.
- **Concrete failure scenario:** A mocked provider redirect returning `302 Location: http://[invalid` makes `urljoin` raise `ValueError: Invalid IPv6 URL` before `_validated_parts` runs. `resolve` leaks `ValueError` instead of `UnsafeURLError`; in `_resolve_one` the broad `except Exception` currently isolates it, so the row is dropped, but direct callers/tests and resolver error classification are inconsistent.
- **Exposing test / fix:** Mock handler returning `302` with `Location: http://[invalid` (and `//[invalid`); assert `UnsafeURLError`. Wrap `urljoin` in `try/except (ValueError, UnicodeError)` and raise `UnsafeURLError("redirect target is malformed")`.

### N2 · Nit — Browser context/manager `PlaywrightError` maps to `extraction_failed` instead of `fetch_failed`

- **Location:** `features/web_search/extraction.py:321-327` (`async with self._browser.page()` is outside the inner `try` catching `PlaywrightError`), `:40-50` (`classify_extraction_error` has no `PlaywrightError` branch), `:133-143`.
- **Requirement / decision:** R5/D4 browser fallback/runtime classification (browser navigation/status errors map to `timeout`/`fetch_failed`, not parser/content `extraction_failed`), prior IR2-8.
- **Concrete failure scenario:** A browser launch/context failure raises `playwright.async_api.Error` when entering `self._browser.page()` (or closing the context). It escapes `_extract_with_browser`'s inner `PlaywrightError` handlers; `extract`'s outer handler classifies it via `classify_extraction_error` as `extraction_failed`. Single-page returns provider `extraction_failed` instead of `fetch_failed` (multi-result per-result code likewise).
- **Exposing test / fix:** Fake browser whose `page()` raises `PlaywrightError`; assert `ExtractionError("fetch_failed")`/provider `fetch_failed`. Wrap page context entry/exit or catch non-timeout `PlaywrightError` in `classify_extraction_error` and map it to `fetch_failed` (timeouts remain `timeout`).

### N3 · Nit — Malformed Brave API / DDGS payloads become retryable `execution_failed` instead of `unexpected_response`/row rejection

- **Locations:** `features/web_search/engines.py:111-134` (`BraveApiEngine.search`: `response.json()` and `data.get(...)`/`item.get` are unguarded), `:137-158` (`convert_ddgs_result` assumes dict items), `:201` (list comprehension outside DDGS exception handling), `features/web_search/service.py:110-156` (generic mapping).
- **Requirement / decision:** D1 engine error mapping (`unexpected_response` for malformed/unrecognized results page/layout; non-retryable), R3 row isolation, R2 retry only retryable failures.
- **Concrete failure scenario (reproduced offline):** A mocked Brave API 200 response with an HTML/error body (invalid JSON) raises `JSONDecodeError`; `classify_engine_error` classifies it as `execution_failed` with `retryable=true` and `_run_engine` retries it once, instead of `unexpected_response`/`retryable=false`. A JSON list/body with wrong shape raises `AttributeError` similarly; a DDGS result list containing a non-dict row raises `AttributeError` at conversion time rather than rejecting that row/engine as malformed. No crash escapes the search, but diagnostics/retry behavior contradict the contract.
- **Exposing test / fix:** Mock `BraveApiEngine` returning 200 invalid JSON and wrong-shaped JSON, and `DdgsEngine` returning a non-dict item; assert non-retryable `unexpected_response` (or isolated invalid row). Wrap JSON/shape conversion errors in `SearchEngineUnexpectedResponseError` (or validate rows per item) rather than letting generic exceptions fall through to retryable `execution_failed`.

### N4 · Nit — Demo README limitation contradicts recorded live-repeat observations

- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:82-88` versus `:133-134`.
- **Requirement / decision:** R10 manual repeat records before/after outcomes/limitations accurately and reproducibly.
- **Concrete failure scenario:** The Limitations section says "Who-T eager total provider failure vs dynamic success", but the recorded After eager observation for Who-T at lines 82-88 says `status=partial`, 5 results (`DDGS error invalid_result`, `DuckDuckGo success 5`), not total provider failure; there is no recorded total-failure Who-T run. A reader or reviewer comparing observations and limitations sees contradictory evidence for the same release.
- **Exposing test / fix:** Correct the limitation wording to match the recorded runs (or record the separate failing run with its own result), and keep limitations consistent with the observation bullets.

### N5 · Nit — Contract docs/examples retain stale Markdown wording and omit new single-page provider-code coverage

- **Locations:** `docs/tool-contract.md:4-5` ("Markdown ... unchanged for successful searches") contradicts `docs/tool-contract.md:132-133` (diagnostics footer appended on success/partial/empty); `docs/tool-contract.md:467-476` error table omits provider codes `extraction_blocked`, `fetch_failed`, `timeout`, `extraction_failed` (they appear only in prose/compatibility); `docs/examples/tool-contract-examples.json` has single-page examples only for `url_not_allowed`, `extraction_blocked`, `internal_error`, and success, with no `fetch_failed`/`timeout`/`extraction_failed` examples despite phase 03 task 3.2 asking examples for new codes.
- **Requirement / decision:** R9/D7 contract/docs/examples reflect 4.0.0; phase 03 task 3.2.
- **Concrete failure scenario:** A consumer relying on the opening statement may assume success Markdown is unchanged, missing the new diagnostics footer; a consumer scanning the error table or example fixture will not find documented examples for three new single-page provider error codes.
- **Exposing test / fix:** Update the opening Markdown wording to say per-result lines are unchanged while a diagnostics footer is appended; add the four single-page provider codes to the error table and examples JSON (and extend doc-example coverage accordingly).

---

## Verified sound / not findings

- **Retry/deadline/timeout classification:** retries are bounded to two attempts, only retryable non-timeout failures retry, `Retry-After` seconds/HTTP-date is honored and skipped when remaining budget cannot fit `MIN_RETRY_ATTEMPT_SECONDS`, the last diagnostic is preserved, and Playwright timeout, `httpx.TimeoutException`, builtin `TimeoutError`, and DDGS-wrapped timeout classes are all non-retryable (`service.py:89-156, 497-643`; `engines.py:176-201`). Fallback runs once on a timeout.
- **Row/engine failure isolation and redirect behavior:** non-`SearchResult` rows, missing/invalid URLs, per-row resolver failures, and resolution timeout with accepted rows preserved are isolated without aborting multi-engine searches; accepted counts determine `result_count`; all-malformed → `error/invalid_result`; resolution-timeout none-accepted → `error/timeout`; per-engine probe budgets and cancellation cleanup are correct (`row_validation.py`; `service.py:437-495, 645-703`). Provider redirect probes use streamed `GET` with `follow_redirects=False`, explicit `/l/`→DuckDuckGo and `/go/v1/`→Brave origin allowlists, hop/deadline/concurrency limits, external `Location` targets guarded without destination fetches, and provider 2xx rejected as unresolved.
- **Extraction status/media-type routing:** 401/403/429 → `blocked` with no browser fallback; 202/other non-2xx → `fetch_failed`; 204/empty bodies → `empty`; JSON (`application/json`, `*+json`) pretty-prints without trafilatura/browser and malformed JSON → `extraction_failed`; `text/plain`/`text/markdown`/other non-HTML `text/*`/non-image XML including RSS/Atom `+xml` stay raw; XHTML routes through HTML extraction/block checks; `image/svg+xml` and other binary/unknown types fail with `extraction_failed`; missing/unparseable Content-Type HTML sniff handles fragments/comments; consent-only pages are blocked while content+banner pages remain success; short legitimate `<noscript>` pages are not false-blocked while noscript-only challenges remain blocked; browser navigation 403/500 statuses and parser failures are classified (`extraction.py`, `block_markers.py`).
- **Request-ID plumbing and redaction otherwise:** success payloads and provider error details carry `request_id`; eager/dynamic, stdio/HTTP parity passes with per-call fields stripped; query lengths and safe scheme+host URL identifiers are used in provider logs; `primp`/`ddgs`/`httpx`/`httpcore` INFO suppression and lowercase/uppercase HTTPS and protocol-relative-with-dotted-host traceback redaction pass; concurrent calls have distinct correlated IDs; extraction stage logs include 1-based `result_index` including browser failure (except the failure-duration gap in M3 and protocol-relative residual in M2).
- **Contract/schema/version:** version 4.0.0 in `pyproject.toml`, `uv.lock`, and installed metadata; Service Kit `0.4.1`; required fields/enums, `additionalProperties: false`, boundary validators, fallback precedence, search status/partial semantics, and search Markdown footer/error text include the documented 4.0.0 data; examples and Markdown snippets validate; ADR-0005 supersedes ADR-0004 without editing ADR-0004; decision log/AGENTS status updated.
- **Dates and truncation:** publication dates remain engine-sourced, inline snippet dates stay null, DDGS video `published` maps verbatim, rank/engine-order precedence works; truncation marker and returned-content `word_count` agree.
- **Live repeat mechanics:** `live_repeat.py` times calls and whitelists safe fields; demo records Result/Machine/Versions/Who/Commands/Observations and limitations, CI remains offline, and default pytest made no live network calls. The verified commit 397b991 plus the later docs-only commit 041aa02 is consistent with HEAD's code. N4 is the only demo-record inconsistency found.
- **Tests:** the suite is strong and not weakened; the modified tests replace inverted expectations appropriately and add broad deterministic coverage. No test removal weakens the checked contract; the remaining coverage gaps are the exposing tests listed under M1–M3, N1–N3, and the doc examples in N5.

## Questions / accepted-risk notes (not confirmed defects)

- **Short-text blocking heuristic:** a short legitimate page containing a marker phrase (e.g., "access denied") is still blocked; a consent-only page beyond `SHORT_PAGE_CHARS` without a recognized consent selector, or a challenge page whose marker appears only in `<title>` while body text is generic, can still be missed. This is the previously documented residual heuristic trade-off.
- **Userinfo result URLs:** `https://user:pass@example.com/` is accepted by `URLGuard`/resolver and can be advertised as a result URL (it is redacted to scheme+host in logs). Prior review recorded this as an accepted-risk question, not a blocker.
- **DNS rebinding:** rebinding between `URLGuard` check and connect remains unprevented and documented (`url_safety.py`, demo limitations).
- **Third-party logging residual:** loggers added outside the configured prefixes or a logging reconfiguration that replaces root handlers can bypass suppression/redaction; documented in demo limitations.
- **DDGS upstream sentinel/draft:** the upstream `ddgs` parser issue remains an unfiled draft in `notes.md`; provider variability in live repeat and residual short-merge rows are documented limitations.
- **DDGS thread-wait timeout sentinel:** an upstream `DDGSException("No results found.")` returned from a thread-pool wait expiry is classified as `empty`, not `timeout`; no reliable server-side signal distinguishes it.
- **Live repeat evidence:** after-observations are single-run manual observations (not CI-reproducible), and the after build has no local 4.0.0 image digest (owner builds/tags after merge); latencies and provider outcomes vary.

---

## Verdict

**FAIL** — The 4.0.0 contract, retry/deadline classification, row/engine isolation, guarded redirect resolution/destination behavior, extraction routing, protocol parity, and most observability/docs are sound, but three confirmed Majors remain: malformed Unicode/IDNA URLs still bypass the trust boundary and are advertised or surface as unhandled `invalid_error`s (M1), protocol-relative third-party log redaction still leaks userinfo/IP/path/query secrets (M2), and tool failure logs omit stage durations required by R7 (M3), plus five Nits (malformed `Location` escaping as `ValueError`, browser context error mapping, Brave API/DDGS malformed payload classification, demo limitation contradiction, and stale/incomplete contract docs/examples). The M1 and M2 defects require runtime fixes and regression tests before merge; M3 and the Nits should be corrected with the same pass.
