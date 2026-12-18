# Implementation review — PR #31 full diff (fresh, independent, read-only)

- **Repository:** `/home/geo/develop/projects/mcp-mixsearch`
- **Branch / head:** `feat/30-search-reliability-integrity` at `43886bb` (HEAD)
- **Pinned diff:** `origin/main...HEAD`
- **Untracked file ignored:** `docker/prod/docker-compose.local-v2.yml`
- **Review type:** fresh independent read-only review of the complete PR, not just recent commits
- **Verdict:** **FAIL** (4 Major runtime/contract defects + 1 Major evidence gap, plus documentation/test/record findings)

## Context read

- `AGENTS.md`
- GitHub issue #30 acceptance criteria (`gh issue view 30`)
- `docs/plans/2026-12-18-search-reliability-integrity/plan.md`, phases 01–03, `notes.md`, `reviews.md`
- `docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md`
- `docs/tool-contract.md`, `docs/compatibility.md`, `docs/examples/tool-contract-examples.json`
- `docs/demos/2026-12-18-search-reliability-integrity/README.md` and `live_repeat.py`
- All changed runtime source, tests and docs in the diff, plus installed `ddgs` 9.16.1 and service-kit behavior where relevant

## Checks run (read-only)

```bash
uv run pytest -q
# 415 passed, 2 skipped, 4 deselected in 41.04s

uv run ruff check . && uv run ruff format --check .
# All checks passed; 157 files already formatted

uv run mypy
# Success: no issues found in 17 source files

uv run .agents/sync_agents.py --check
# ok: 0 generated agent file(s) up to date
```

Additional offline reproductions used `httpx.MockTransport`, fake browser and direct Python calls; no live network was used.

---

## Findings

### 1. Major — `application/xhtml+xml` is routed to raw XML before HTML extraction, so challenge/consent XHTML pages return `fetch_status=success`

- **Location:** `features/web_search/extraction.py:246-260` (raw `+xml` branch is at 246–258; `application/xhtml+xml` HTML branch is at 260). Also contradicts `docs/tool-contract.md:147` and D4/R6.
- **Requirement / decision / task:** R5 (200 challenge/consent HTML must be `blocked`, never success), R6/D4 (media-type routing table explicitly puts `application/xhtml+xml` with `text/html` → trafilatura + block-marker check), issue #30 acceptance criterion "no successful content status for known blocked/unusable extraction", phase 02 task 2.2.
- **Concrete failure scenario:** A 200 response with header `Content-Type: application/xhtml+xml` and body `<html><body>Verify you are human</body></html>` matches `media_type.endswith("+xml")` first and is returned verbatim as `full_content` with `fetch_status="success"`, `error_code=null`. `html_looks_blocked()` is never called. A legitimate XHTML document similarly returns raw markup with tags instead of extracted markdown.
- **Evidence (reproduced offline):**
  - `application/xhtml+xml` + `Verify you are human` → `'<html><body>Verify you are human</body></html>'`, `fetch_status='success'`, `error_code=None`.
  - `application/xhtml+xml` + `<p>Hello</p>` → raw HTML string, `fetch_status='success'`.
- **Exposing test / fix:**
  - Add tests with `content-type: application/xhtml+xml` for (a) a challenge/consent page expecting `ExtractionError("blocked")`, and (b) an article expecting markdown without raw HTML tags (and browser not opened).
  - Fix by excluding `application/xhtml+xml` from the raw `+xml` branch (or checking HTML media types before `+xml`), e.g. `media_type.endswith("+xml") and media_type != "application/xhtml+xml"`, so the existing HTML branch runs.

### 2. Major — `ProviderURLResolver` can advertise an unresolved provider redirect URL after a multi-hop provider chain or a provider Location pointing at a DuckDuckGo `/l/` wrapper

- **Location:** `features/web_search/url_safety.py:230-240` (`_is_provider_redirect_url` treats both `/l/` and `/go/v1/` as provider redirects), `:261-293` (redirect loop), especially `:282-284` and `:289-292`. `_prepare` only unwraps `uddg` before probing (`:217-228`); a DuckDuckGo `/l/?uddg=` reached as a `Location` is not unwrapped.
- **Requirement / decision / task:** R3/D3 and issue #30 finding 3 ("Resolve supported provider redirects safely ... validate absolute URLs ... no unusable relative URL advertised"), plan Terms "Provider redirect / URL guard" ("supported wrappers resolved only via explicit allowlisted origins ... `/l/?uddg=` → duckduckgo.com ... and bounded hops"), summary remediation F3 ("ProviderURLResolver is the single authoritative wrapper/provenance validator").
- **Concrete failure scenario:**
  1. `/go/v1/start` returns `302 Location: /go/v1/next`, and `/go/v1/next` returns `200`. The resolver follows the allowlisted internal hop (`hop >= 1`) and returns `https://search.brave.com/go/v1/next` as the advertised source URL — still an unresolved provider redirect wrapper, not a canonical destination.
  2. `/go/v1/x` returns `302 Location: https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa`. Because `_is_provider_redirect_url` matches DuckDuckGo `/l/`, the resolver issues a network `GET` to the DuckDuckGo wrapper (extra provider request) instead of unwrapping `uddg`. If that wrapper answers `200`, the unresolved wrapper `https://duckduckgo.com/l/?uddg=...` is returned as the result URL.
- **Evidence (reproduced offline):**
  - `resolve('/go/v1/start')` with `/go/v1/start` → 302 `/go/v1/next` → 200 returned `https://search.brave.com/go/v1/next`.
  - `resolve('/go/v1/x')` with Location `https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa` issued a second `GET https://duckduckgo.com/l/?uddg=...` (then resolved via DDG's 302 to `https://example.com/a`). If DDG answers 200 instead of 302, the wrapper is returned.
- **Exposing test / fix:**
  - Test: mock handler returns 302 `/go/v1/start` → `/go/v1/next` then 200; expect `UnsafeURLError` (no unresolved wrapper returned).
  - Test: mock handler returns 302 to `https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa`; expect no request to duckduckgo.com and `https://example.com/a` returned (or reject if not unwrappable).
  - Fix: unwrap any provider wrapper at every hop (run `_unwrap_uddg` on `next_url`, and handle relative `/l/?uddg=` forms), and treat a terminal 2xx whose `current` still `_is_provider_redirect_url(current)` as `UnsafeURLError` instead of returning it.

### 3. Major — Direct absolute engine result URLs bypass `URLGuard`, so private hosts are advertised as valid result links

- **Location:** `features/web_search/url_safety.py:198-228` (`_prepare` returns `(raw, False, False)` for normal absolute URLs), `:249-255` (`resolve` only guards `provider_redirect`, not generic absolute URLs); used from `features/web_search/service.py:437-495`.
- **Requirement / decision / task:** R3 ("Search results advertise only validated absolute http(s) URLs"; "unsafe/malformed/merged rows are rejected"), plan Summary/What changes ("guarded redirect/URL validation", "unsafe/malformed/merged rows are rejected"), tool-contract `:66-68`, issue #30 acceptance criterion "no unusable relative URL advertised as a valid source link" and reviewer focus "no malformed/private URL advertised". Note: prior review IR10 contested this and accepted it because extraction enforces `URLGuard` and no server-side fetch occurs; this review flags the remaining contract/consumer exposure.
- **Concrete failure scenario:** An engine returns `http://intranet.internal/admin` or `http://169.254.169.254/latest/meta-data/` as a result URL. `_validated_parts` accepts it (syntax/port valid), `needs_probe` is false, `provider_redirect` is false, and `resolve` returns it unchanged. The search response advertises the private/link-local URL in `results[].url`. The server itself will not fetch it during extraction (the extractor's guard rejects it with `url_not_allowed`), but the URL is still emitted as a valid source link, and downstream consumers may follow it outside the server.
- **Evidence:** Existing protocol scenario `blocked` returns `_mcp_result("http://intranet.internal/admin")`; the result is returned by search (only extraction later marks `url_not_allowed`). Direct call to `ProviderURLResolver.resolve("http://intranet.internal/admin")` returns the URL unchanged even when `URLGuard` would reject the host.
- **Exposing test / fix:**
  - Test: engine returns a private URL; assert it is never in `results[].url` (rejected row / `invalid_result` if all rejected) unless `allow_private_urls` is configured.
  - Fix: call `self._guard.check(candidate)` for every accepted candidate (or check `_is_public_host`/`URLGuard.check` for all absolute URLs) in `resolve` when not `allow_private`; keep `UnsafeURLError` row isolation in `_resolve_one`.

### 4. Major — `URLGuard.check` does not handle malformed `urlsplit`/invalid ports; single-page malformed URLs return `internal_error` instead of `url_not_allowed`

- **Location:** `features/web_search/url_safety.py:68-87` (`URLGuard.check` calls `urlsplit`/`parts.hostname` without exception handling and never validates `parts.port`); `features/web_search/extraction.py:40-50` and `:120-152`; `features/web_search/tool.py:335-377`. Prior remediation F1 only hardened `ProviderURLResolver._validated_parts` (`url_safety.py:171-183`).
- **Requirement / decision / task:** R5/D4 single-page mapping ("URL guard keeps `url_not_allowed`, unexpected stays `internal_error`"), plan remediation F1 ("malformed URL parsing (`https://[invalid`, invalid/out-of-range ports) is converted to `UnsafeURLError`"), malformed URL/port trust-boundary focus.
- **Concrete failure scenario:**
  - `get_single_web_page_content("https://[invalid")`: `urlsplit` raises `ValueError: Invalid IPv6 URL` out of `URLGuard.check`; not `UnsafeURLError`/`ExtractionError`, so `tool.py` returns `internal_error` with exception class `ValueError`.
  - `get_single_web_page_content("https://example.com:badport/x")`: `URLGuard.check` accepts it (no port validation); `httpx` raises `InvalidURL` (a `ValueError`, not caught by `_extract_with_http`'s `(httpx.HTTPError, OSError)`), so it also returns `internal_error`.
  - `URLGuard.check("https://example.com:99999/x")` returns OK (out-of-range port passes the guard); a later fetch fails with a transport/InvalidURL error instead of a safe `url_not_allowed`.
- **Evidence (reproduced offline):**
  - `URLGuard.check("https://[invalid")` → `ValueError: Invalid IPv6 URL`.
  - `URLGuard.check("https://example.com:99999/x")` → returns without error.
  - Tool call for `https://[invalid` → `{'error': {'code': 'internal_error', 'message': "Tool 'get_single_web_page_content' failed with an internal error", ...}}`; same for `https://example.com:badport/x` (exception `InvalidURL`).
- **Exposing test / fix:**
  - Test `URLGuard.check` rejects malformed IPv6, non-numeric port and out-of-range port with `UnsafeURLError`.
  - Test `get_single_web_page_content` for those inputs returns `url_not_allowed` with safe message and `details.request_id`; multi-result extraction reports `url_not_allowed` rather than `extraction_failed`.
  - Fix: wrap `urlsplit` and `parts.hostname`/`parts.port` in `try/except (ValueError, TypeError, UnicodeError)` in `URLGuard.check`, validate `1 <= port <= 65535`, and raise `UnsafeURLError`; also catch `ValueError`/`httpx.InvalidURL` in extraction classification where appropriate.

### 5. Major — Short legitimate pages with common cookie banners are falsely classified `blocked`

- **Location:** `features/web_search/block_markers.py:21-28` (`CONSENT_PHRASES`), `:47-54` (`CONSENT_SELECTORS`), `:86-104` (`html_looks_blocked`); `clean_html_for_extraction` uses the same selector list.
- **Requirement / decision / task:** R5 ("Given a legitimate short HTML page ... success"; "consent-only vs content+banner"), D4/PR-1 remediation ("consent elements removed before visible-text checks", "normal pages with ... cookie banners remain success"), demo claim `docs/demos/.../README.md:109-110`.
- **Concrete failure scenario:** A short legitimate page (under `SHORT_PAGE_CHARS=2000`) contains a normal cookie banner whose markup is not in the limited `CONSENT_SELECTORS` list, e.g.:
  ```html
  <html><body>
    <div class="cookie-banner">Accept all cookies</div>
    <article><p>Real short article content.</p></article>
  </body></html>
  ```
  `consent_elements` is empty (no selector matches), so `short_text_looks_blocked` scans the full page text including "Accept all cookies" and returns `True` → `ExtractionError("blocked")`, browser is not tried. The same happens with `#cookie-notice`, `.cookie-notice`, `.cc-banner`, etc. This contradicts the stated content+banner success behavior and the demo claim that "cookie banners remain success".
- **Evidence (reproduced offline):**
  - `.cookie-banner` + short article → `html_looks_blocked(...) == True`.
  - `#cookie-notice` + short article → `True`.
  - `.cookie-consent-banner` + short article → `False` (passes only because the class substring matches `[class*='consent-banner']`).
  - A short legitimate article containing the phrase "access denied" also returns `True`; this is a documented short-text heuristic trade-off, but the banner gap is specifically a false regression relative to content+banner success.
- **Exposing test / fix:**
  - Add `test_short_content_with_common_cookie_banner_is_not_blocked` using `.cookie-banner` / `#cookie-notice`; assert `extract` succeeds and browser does not open.
  - Fix: broaden consent selectors (e.g. `[class*='cookie']`, `[id*='cookie']`, `[class*='consent']`, `#cookie-notice`, `.cc-banner`) and/or avoid phrase-based blocking when `<article>`/`<main>` content exists alongside a banner; keep consent-only pages blocked.

### 6. Major — R10 live-repeat record does not record latency and `live_repeat.py` cannot measure it

- **Location:** `docs/demos/2026-12-18-search-reliability-integrity/README.md:61-125` (Observations), `docs/demos/2026-12-18-search-reliability-integrity/live_repeat.py:46-105` (no timing fields; only prints status/results/outcomes/URL checks).
- **Requirement / decision / task:** Plan R10 (`plan.md:191-196`): "records `Result`, `Machine`, `Versions`, `Who ran it`, exact sanitized `Commands`, and `Observations` ... repeat ... before/after outcomes/latency/rate-limit caveats"; phase 03 task 3.5 (`phases/03:48-51`): "record before/after outcomes, latency, blocked/JSON/redirect/date behavior and rate-limit/limitations".
- **Concrete failure scenario:** After the live HTTP MCP repeat, the demo records outcomes for AT-SPI/OSWorld/Who-T/GitHub/Stack Overflow but contains no after latency measurements at all (no per-call elapsed ms/seconds), and `live_repeat.py` output provides no elapsed time, so the claim cannot be verified or reproduced by rerunning the documented command. The "before" section also mentions only the 9.97 s total failure, with no comparable after latency. This is a missing required evidence field, so phase task 3.5 is ticked without its latency deliverable.
- **Exposing verification / fix:**
  - Instrument `live_repeat.py` to time each query and each tool call (`time.perf_counter()` around `invoke`) and print safe `elapsed_ms` (or add a timing summary), then rerun and record before/after latency in the demo README. Add a documentation check/verification note that the demo contains latency for the repeat runs; keep CI offline (no live marker).

### 7. Nit — Documentation/records claim the upstream `ddgs` parser issue is filed/linked, but it is only a draft

- **Location:** `docs/plans/2026-12-18-search-reliability-integrity/plan.md:275` ("filed during implementation with sanitized fixtures; link recorded in notes.md#d3"), `notes.md:332-346` ("Upstream ddgs issue draft", no URL), `notes.md:390-391` ("upstream `ddgs` parser issue draft not filed"), `phases/01-search-reliability-diagnostics.md:64` (task 2.3 ticked including "file/record the linked upstream `ddgs` issue"), `reviews.md:177` (PR-9 marked "fixed").
- **Requirement / decision / task:** Phase 01 task 2.3; AGENTS "Tick a task only after its tests pass"; plan Links accuracy; PR #31 review record accuracy.
- **Concrete failure scenario:** A reader of the plan Links/review record believes the upstream issue exists and is linked; `notes.md` and the demo explicitly say it is not yet filed. The task is ticked despite the linked issue deliverable being absent.
- **Exposing verification / fix:** Either actually file the upstream `ddgs` issue and record the URL in `notes.md#d3`/`plan.md:275` and the demo, or correct the claims and untick/annotate task 2.3/document the accepted deviation. Update `reviews.md` PR-9 resolution to match the actual state ("draft recorded, issue not yet filed").

### 8. Nit — Test assertion for boilerplate dropping is now vacuous (test weakened)

- **Location:** `tests/test_extraction.py:43-46` (`test_html_to_text_keeps_main_content_and_drops_boilerplate`), fixture `tests/test_extraction.py:19-24` (nav changed to `Home | Login | Register`).
- **Requirement / decision / task:** Test quality / "verify no tests weakened"; extraction readable markdown requirement R6.
- **Concrete failure scenario:** The test now asserts `not text.startswith("Home | About")`, but the fixture no longer contains "Home | About" (it contains "Home | Login | Register") and the footer "Copyright" is not asserted either. The assertion passes even if boilerplate is retained, so the regression coverage for dropping nav/footer boilerplate is gone. (Current trafilatura output happens to drop both, but the test no longer detects a regression.)
- **Exposing test / fix:** Restore an assertion that checks the actual fixture boilerplate is absent, e.g. `assert "Home | Login" not in text` and `assert "Copyright" not in text` (or assert `text.startswith("# Robots in fiction")` and no nav/footer).

### 9. Nit — `get_web_search_summaries` instructions were not updated despite the review record claiming all three instructions files changed

- **Location:** `features/web_search/instructions_summaries.md` (whole file; no mention of diagnostics footer, `fallback`, `request_id`, `engine_outcomes` diagnostics, or `blocked`); `docs/plans/2026-12-18-search-reliability-integrity/reviews.md:145` (IR-3-1 "fixed: updated all three instructions files in `features/web_search/`").
- **Requirement / decision / task:** Phase 03 task 3.2 ("instructions for new fields/codes ... diagnostics footers"); IR-3-1.
- **Concrete failure scenario:** The summaries tool's docstring shown to MCP clients still says only "Formatted text containing search result summaries (title, URL, description, engines)" and omits the new required 4.0.0 response fields and diagnostics footer, while `full_web_search` and `get_single_web_page_content` instructions describe them. A client reading the tool instruction is not told summaries have `fallback`/`request_id`/diagnostics footer.
- **Exposing test / fix:** Add the summaries-return description fields (same as `instructions.md` footer/fields) and a doc test or docstring check; correct the review record wording if only two files were intended.

### 10. Question / accepted-risk notes (not classified as confirmed defects)

- **Direct private URL advertisement (Finding 3)** was previously contested and accepted in `reviews.md` IR10 on the basis that extraction enforces `URLGuard` and no server-side fetch occurs. This review treats it as a confirmed deviation from the literal "no private URL advertised" focus/R3 wording, but it is **not** an SSRF or server fetch defect. If the project intentionally accepts advertising private URLs in result metadata, record that explicitly in the contract/decision log instead of implying all advertised URLs are public.
- **Short-text phrase false positives:** `short_text_looks_blocked` still flags legitimate short pages that happen to contain phrase matches ("access denied", "verify you are human", "manage consent"). This is an accepted consequence of the documented short-page heuristic (long-article exemption at `SHORT_PAGE_CHARS=2000`); it is not listed as a separate defect, though Finding 5 shows a concrete banner case where it is avoidable.
- **`application/xhtml+xml` (Finding 1)** also means `html_looks_like_shell`/browser fallback behavior for XHTML is bypassed; fixing the branch ordering restores both.

---

## Verified sound (not findings)

- Engine retry/deadline logic: retries are bounded to 2 attempts, only retryable non-timeout failures retry, `Retry-After` seconds/HTTP-date parsing and deadline-budget skip preserve the last diagnostic, timeouts (built-in, httpx, Playwright, DDGS-wrapped) are classified non-retryable, and shared-provider DDGS/DuckDuckGo failures are isolated per engine.
- Row and engine failure isolation: non-`SearchResult` items, missing URLs, malformed URLs and per-row resolution failures do not abort `asyncio.gather`; mixed valid/invalid rows and multi-engine results are preserved and outcomes report accepted counts/`invalid_result`/`timeout` correctly. Cancellation cleanup in `_resolve_rows` cancels/gathers pending tasks.
- Row validation and resolution budgets: per-engine probe budget is no longer shared; allowlisted origins are restricted; `follow_redirects=False` streamed probes are used; external `Location` targets are guard-checked without destination fetches; hop cap and `resolution_timeout_seconds` are enforced.
- Contract 4.0.0: `pyproject.toml`/`uv.lock`/metadata are 4.0.0, Service Kit is 0.4.1, required fields/enums and `additionalProperties: false` schemas match emitted payloads, examples validate, fallback precedence matches docs, `search_failed`/provider error envelopes carry `details.request_id` (and fallback/outcomes/reason where applicable), single-page error mapping works for normal blocked/fetch/timeout/parse paths, and text diagnostics footers/error text are present.
- JSON/text/XML routing (other than XHTML): JSON media types pretty-print without trafilatura/browser, malformed JSON → `extraction_failed`, raw `text/*`/XML including `+xml` (excluding the XHTML overlap) stay raw without marker scans, binary/unknown fail safely, missing/unparseable Content-Type uses HTML sniffing or fails, 204/empty → `empty`, browser navigation status is checked (401/403/429 blocked, other non-2xx fetch_failed), and browser fallback respects HTTP content/empty content and marker checks.
- Requests IDs/log correlation: contextvar isolation, per-result 1-based `result_index`, stage durations, safe scheme+host URL identifiers, no raw query/URL path in provider logs, and third-party `primp`/`ddgs`/`httpx`/`httpcore` INFO suppression plus URL-redacted WARNING/ERROR messages/tracebacks (offline caplog tests).
- Protocol parity: stdio/HTTP eager/dynamic tests strip `retrieved_at`/`request_id` and validate structured payloads; protocol tests pass; no unresolved relative URL in tested redirect paths; date provenance remains engine-sourced only (snippet dates null, DDGS video `published` mapped).
- Offline CI discipline: default tests make no live network calls; `live_repeat.py` uses safe whitelisted fields only.

## Residual risks

- DNS rebinding between `URLGuard` check and connect remains unprevented (documented accepted gap in `url_safety.py`).
- Merged-row heuristic remains conservative and can miss residual short merged shapes; some rejected rows reduce result counts until upstream `ddgs` parsing is fixed (acknowledged in plan/demo).
- `trafilatura`/lxml robustness and memory use for very large or adversarial HTML bodies are not bounded before parsing (existing behavior).
- Live provider outcomes vary; the demo record's after-run latency/rate-limit measurements cannot be independently reproduced until Finding 6 is addressed.
- Third-party logger suppression relies on the configured fixed prefix list; future libraries or logger names outside `primp`/`ddgs`/`httpx`/`httpcore` can log URL-bearing records.

## Verdict

**FAIL** — The PR satisfies most of the 4.0.0 contract, retry/deadline, observability, protocol parity and extraction-routing work, but the confirmed runtime/contract defects in Findings 1–5 (XHTML false-success/raw routing, unresolved provider redirect advertisement, private URL advertisement, malformed URL/port guard/classification gap, short content+cookie-banner false blocking) and the R10 latency evidence gap (Finding 6) require fixes and regression tests before merge. Findings 7–9 are documentation/record/test-quality corrections.
