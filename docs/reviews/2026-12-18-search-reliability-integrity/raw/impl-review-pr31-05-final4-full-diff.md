# Implementation review — PR #31 final4 full-diff verification (read-only)

- **Repository:** `/home/geo/develop/projects/mcp-mixsearch`
- **Branch / HEAD:** `feat/30-search-reliability-integrity` at `bb70fba`
- **Base / diff:** `git diff origin/main...HEAD`
- **Ignored untracked file:** `docker/prod/docker-compose.local-v2.yml`
- **Review type:** final read-only verification of the complete PR diff against plan/contracts
- **Verdict:** **FAIL** (3 Major findings, 2 Nit findings; accepted residual risks below)

## Context read

- `AGENTS.md`, `CHANGELOG.md`, `README.md`
- `docs/plans/2026-12-18-search-reliability-integrity/{plan.md,notes.md,reviews.md,phases/01-03}`
- `docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md`, `docs/adrs/README.md`
- `docs/tool-contract.md`, `docs/compatibility.md`, `docs/decision-log.md`
- `docs/examples/tool-contract-examples.json`
- `docs/demos/2026-12-18-search-reliability-integrity/{README.md,live_repeat.py}`
- Complete `git diff origin/main...HEAD` for source, tests, docs and packaging
- Prior review reports under `docs/reviews/2026-12-18-search-reliability-integrity/raw/`

## Checks run (read-only)

```bash
uv run pytest -q
# 446 passed, 2 skipped, 4 deselected

uv run ruff check . && uv run ruff format --check .
# All checks passed; 160 files already formatted

uv run mypy
# Success: no issues found in 17 source files

uv run .agents/sync_agents.py --check
# ok: 0 generated agent file(s) up to date

uv lock --check
# Resolved 103 packages
# installed: mcp-mixsearch 4.0.0, mcp-service-kit 0.4.1
```

Offline reproductions used `httpx.MockTransport`, the project fake resolver/client fixtures, direct resolver/service calls, and FastMCP tool calls. No live network calls were made. `git status --short` still shows only the ignored untracked compose file; no tracked files were modified.

---

## Findings

### M1 · Major — Provider probe `httpx.TimeoutException` escapes resolver timeout handling and is misclassified as `invalid_result`

- **Locations:**
  - `features/web_search/url_safety.py:303-312` — resolver wraps the stream probe in `asyncio.timeout(...)` but catches only built-in `TimeoutError`.
  - `features/web_search/url_safety.py:306-310` — `httpx.AsyncClient.stream(...)` can raise `httpx.TimeoutException` subclasses (`ReadTimeout`, `ConnectTimeout`, `PoolTimeout`), which are **not** subclasses of built-in `TimeoutError` in installed `httpx` (`MRO: TimeoutException -> TransportError -> RequestError -> HTTPError -> Exception`).
  - `features/web_search/service.py:484-495` — `_resolve_one` catches `URLResolutionTimeout` as `"timeout"`, `UnsafeURLError` as `"unsafe"`, and everything else as `"invalid"`.
  - `features/web_search/service.py:677-694` — with zero accepted rows and no `resolution_timeout` flag, the engine outcome becomes `error`/`invalid_result` instead of `error`/`timeout`.
- **Requirement / decision:** R3 ("given all unresolved due to resolution timeout, then `error_code: "timeout"`; resolution timeout with none accepted → `error`/`timeout`"), D3 resolver contract (`resolve` returns a validated URL or raises `UnsafeURLError`/`URLResolutionTimeout`), R2 classification.
- **Concrete failure scenario (reproduced offline):**
  - Engine returns a row `/go/v1/abc`; mocked provider redirect probe raises `httpx.ReadTimeout`. `ProviderURLResolver.resolve` raises the raw `httpx.ReadTimeout` (not `URLResolutionTimeout`). The service maps the row to `"invalid"` and the engine outcome is `status="error"`, `error_code="invalid_result"`, not `status="error"`, `error_code="timeout"`. The tool returns `search_failed` with the wrong engine outcome diagnostic.
  - Other probe transport errors (e.g. `httpx.ConnectError`) likewise escape `resolve` raw instead of the documented `UnsafeURLError`/`URLResolutionTimeout` contract; the service maps them to `invalid_result` as well.
- **Exposing tests / fix:**
  - Add a resolver test where the mocked `/go/v1/` probe raises `httpx.ReadTimeout` (and `ConnectTimeout`); assert `URLResolutionTimeout` from `resolve`.
  - Add a service/tool test with only provider-wrapper rows whose probes time out; assert outcome `error`/`timeout` (and `search_failed` diagnostics show code `timeout`), not `invalid_result`.
  - Catch `(TimeoutError, httpx.TimeoutException)` and raise `URLResolutionTimeout`; wrap other `httpx.HTTPError`/probe encoding errors as `UnsafeURLError` (or classify them explicitly) so resolver callers only see its documented exception types. Also consider placing semaphore acquisition and guard checks inside the resolution deadline.

### M2 · Major — Provider redirect allowlist compares only hostname/path, ignoring scheme and port; non-allowlisted origins are probed

- **Locations:**
  - `features/web_search/url_safety.py:213-224` — `_unwrap_uddg` accepts any `http://` or `https://duckduckgo.com/l/...` host/path regardless of scheme/port.
  - `features/web_search/url_safety.py:245-255` — absolute Brave wrappers are recognized by path `/go/v1/` and hostname only; scheme and port are not checked.
  - `features/web_search/url_safety.py:258-268` — `_is_provider_redirect_url` compares only `parts.hostname` to the configured origin hostname and path prefix, not scheme or effective port.
  - `features/web_search/url_safety.py:181-183` — configured origins are explicit HTTPS defaults (`https://duckduckgo.com`, `https://search.brave.com`).
- **Requirement / decision:** R3/D3 and ADR-0005 §3 — supported wrappers resolve only via explicit allowlisted origins (`https://duckduckgo.com`, `https://search.brave.com`) with bounded guarded hops; provider logs redact URL path/query secrets.
- **Concrete failure scenario (reproduced offline):**
  - `ProviderURLResolver.resolve("http://search.brave.com/go/v1/x")` treats the URL as a provider redirect and issues `GET http://search.brave.com/go/v1/x` over plaintext HTTP (observed request). This bypasses the HTTPS allowlist and can expose opaque `/go/v1/<token>` path parameters to a network observer; a MITM response can also supply the advertised `Location` target.
  - `resolve("https://search.brave.com:8443/go/v1/x")` probes non-default port `8443` on the allowlisted host, although the configured origin is default HTTPS port 443.
  - `resolve("http://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa")` unwraps a wrapper whose scheme is not the allowlisted HTTPS origin.
  - Redirect `Location: http://search.brave.com/go/v1/next` is also treated as an internal provider hop by `_is_provider_redirect_url` and probed over HTTP.
- **Exposing tests / fix:**
  - Add resolver tests for `http://search.brave.com/go/v1/x`, `https://search.brave.com:8443/go/v1/x`, `http://duckduckgo.com/l/?uddg=...`, and a provider `302 Location: http://search.brave.com/go/v1/next`; assert `UnsafeURLError` and zero requests for non-HTTPS/non-allowlisted ports.
  - Compare `(scheme, lowercased host, effective port)` (or normalized exact origin) against the configured `relative_origins` entries in `_prepare`, `_unwrap_uddg`, and `_is_provider_redirect_url`; only construct/probe exact allowlisted origins.

### M3 · Major — Third-party protocol-relative URL redaction still leaks single-label hosts, IPv6-with-embedded-IPv4, and IPv6 zone IDs

- **Location:** `features/web_search/observability.py:15-17` (`_URL_RE`), used by `_redact_urls` and `_ThirdPartyRedactionFilter` at `:81-108`.
- **Requirement / decision:** R7/D5 — provider logs redact URL secrets including path/query tokens; third-party `primp`/`ddgs`/`httpx`/`httpcore` messages, warnings, errors and exception tracebacks must be suppressed/anonymized. `notes.md` post-review hardening claims protocol-relative IPv4, bracketed IPv6, localhost **and single-label hosts** are handled.
- **Concrete failure scenario (reproduced offline):**
  - `_redact_urls("//intranet/private?token=SECRET")` returns the string unchanged: the protocol-relative branch matches `localhost` or dotted hosts only, so any other single-label internal host (`intranet`, `internal-service`, `my_host`) leaks path and query token.
  - `_redact_urls("//internal-service:8080/private?token=SECRET")` and `//my_host/private?token=SECRET` are unchanged.
  - `_redact_urls("//[::ffff:192.0.2.1]/private?token=SECRET")` and IPv6 zone forms containing `%` are unchanged because the bracketed class only allows hex digits/colons.
  - The same values appear unredacted in synthetic third-party exception tracebacks processed by `_ThirdPartyRedactionFilter`.
- **Exposing tests / fix:**
  - Extend `test_third_party_logs_suppressed_and_redacted` and `test_third_party_exception_tracebacks_are_redacted` with `//intranet/private?token=...`, `//internal-service:8080/...`, `//[::ffff:192.0.2.1]/...`, and a zoned IPv6 literal; assert no host/path/token appears in `caplog.text`.
  - Broaden the protocol-relative host branch to cover single-label DNS names, IPv4-embedded IPv6, zone IDs, optional userinfo/port, and IPv6 bracket contents; pass matched authority/URL through `safe_url_identifier` (or replace with `redacted-url` for protocol-relative forms) while avoiding matching ordinary `//` comments without an authority.

### N1 · Nit — Brave API / DDGS malformed field types bypass `unexpected_response` and can surface as retryable errors or `internal_error`

- **Locations:**
  - `features/web_search/engines.py:149-158` — `strip_tags(item.get(...))` and `published_date=item.get("age") or None` assume string field types; malformed types raise `TypeError` or carry non-string `published_date`.
  - `features/web_search/engines.py:161-181` — `convert_ddgs_result` copies raw `date`/`published` values without type validation.
  - `features/web_search/row_validation.py:11-33` — validates title/description/url types but not `published_date`.
- **Requirement / decision:** D1/R3 — malformed/unrecognized engine payloads map to non-retryable `unexpected_response`; malformed rows are isolated/rejected rather than breaking the boundary model.
- **Concrete failure scenario (reproduced offline):**
  - A mocked Brave 200 JSON response `{"web":{"results":[{"title":123,"url":"https://example.com","description":"D"}]}}` raises `TypeError`; `classify_engine_error` returns `execution_failed` with `retryable=True`, so the engine is retried instead of reporting non-retryable `unexpected_response`.
  - `{"web":{"results":[{"title":"T","url":"https://example.com","description":"D","age":3}]}}` produces `SearchResult(published_date=3)`; `row_validation` accepts it and `SearchResponse`/`SummaryResponse` boundary validation then rejects it, turning the whole tool call into `internal_error` instead of `unexpected_response` or a rejected/null date.
- **Exposing tests / fix:**
  - Mock Brave with non-string title/description/url/age and DDGS with non-string `date`/`published`; assert non-retryable `unexpected_response` or row rejection per contract, and no `internal_error` at the tool boundary.
  - Validate field types during conversion (raise `SearchEngineUnexpectedResponseError` for malformed Brave items) and reject or null non-string date fields in row validation/conversion.

### N2 · Nit — Contract docs still claim provider logs contain only names/codes/exception classes, contradicting the new R7 stage logs

- **Locations:**
  - `docs/tool-contract.md:484-485` — "Provider diagnostic logs record tool/engine name, code and exception class names only."
  - `docs/compatibility.md:95` — same sentence in the 3.0.0 section.
- **Requirement / decision:** R7/D5/R9 — 4.0.0 docs must describe request-correlated stage logs with durations, safe scheme+host URL identifiers and validation counts, not claim only names/codes/classes.
- **Concrete failure scenario:** A consumer or operator reading the contract expects provider logs to contain no identifiers other than tool/engine name/code/classes, while actual 4.0.0 provider logs contain `request_id`, `duration_ms`, `query_chars`, safe `scheme://host` identifiers, statuses, accepted/rejected counts and media types. A security review relying on "only" wording would misjudge log contents.
- **Exposing test / fix:** Update both sentences to state that logs include safe identifiers, request IDs, durations and counts, while excluding raw queries, URL paths/queries/userinfo/tokens and exception text. Add the statement to doc-example/review checks if desired.

---

## Verified sound / not findings

- **Trust-boundary URL parsing (excluding M1/M2):** control characters, Unicode categories C (`U+200B`, `U+FEFF`, soft hyphen), C1 controls, lone surrogates, leading/trailing whitespace, invalid/out-of-range ports, overlong/invalid-IDNA and invalid-punycode hosts are rejected by both `URLGuard` and `ProviderURLResolver`; malformed rows are isolated and not advertised; single-page malformed URLs return `url_not_allowed` with safe `details.request_id` and no `internal_error`.
- **Row/engine isolation and redirect no-destination-fetch:** non-`SearchResult` rows, missing/malformed/private rows, per-row resolver failures and resolution timeout with accepted rows are isolated; accepted rows determine `result_count`; all-malformed → `error/invalid_result`; resolution-timeout timeout path (asyncio timeout) → `error/timeout`; allowlisted relative `/go/v1/` and `/l/?uddg=` wrappers resolve without fetching destination URLs; provider 2xx unresolved rejected; hop caps and per-engine probe budgets enforced; nested DDG/Brave wrappers unwrap without destination fetch.
- **Extraction routing/statuses:** 401/403/429 → `blocked` without browser fallback; 202/other non-2xx → `fetch_failed`; 204/empty body → `empty`; JSON/`*+json` pretty-print or `extraction_failed` with no trafilatura/browser; raw `text/plain`, `text/markdown`, other non-HTML `text/*`, XML/non-image `+xml`; XHTML routes through HTML; `image/svg+xml` and binary/unknown fail as `extraction_failed`; missing/unparseable Content-Type HTML sniff or fail; consent-only DOM pages blocked while legitimate content+banner and content+noscript pages succeed; noscript-only challenge blocked; browser navigation 401/403/429 → blocked, other non-2xx → fetch_failed; Playwright timeout → timeout; browser parser/context errors classified `extraction_failed`/`fetch_failed`; truncation marker and `word_count` agree.
- **Retry/deadline/timeout classification:** max 2 attempts; only retryable non-timeout engine errors retry; `Retry-After` seconds/HTTP-date honored and skipped when budget insufficient with last diagnostic preserved; DDGS timeout/ratelimit/wrapped exceptions mapped; Playwright/httpx/builtin timeouts non-retryable; fallback timeout single attempt; primaries concurrent; fallback decision precedence/outcomes correct.
- **Observability otherwise:** request IDs in success payloads and provider error details/logs; tool start/failure/completion logs include `request_id` and failure-path `duration_ms`; engine attempts/validation/fallback/extraction logs include safe identifiers, durations and 1-based `result_index`; raw queries/exceptions are not logged; HTTPS URL redaction (case-insensitive, userinfo stripped) and protocol-relative userinfo/IP/localhost traceback redaction pass; `primp`/`ddgs`/`httpx`/`httpcore` INFO suppressed and WARNING/ERROR/tracebacks redacted for covered URL forms.
- **Contract/release/docs:** version 4.0.0 in `pyproject.toml`, `uv.lock` and installed metadata; Service Kit 0.4.1; required schemas/enums validators; fallback precedence; search Markdown diagnostics footer and provider error text; examples JSON and Markdown snippets validate; single-page provider codes and examples; compatibility migration; ADR-0005 supersedes ADR-0004 without editing ADR-0004; ADR index/decision log/AGENTS status updated.
- **Parity/partial/tests:** eager/dynamic and stdio/HTTP structured parity (per-call fields stripped), proxied results unwrapped, partial-zero/partial/fallback/blocked/JSON/service-crash protocol scenarios, framework errors and safe internal errors pass; tests were updated for new contract rather than weakened, with no deleted contract coverage that is not replaced; default pytest made no live network calls.
- **Live repeat mechanics/record:** `live_repeat.py` records elapsed ms and whitelisted safe fields; demo README contains Result/Machine/Versions/Who/Commands/Observations/limitations with before/after outcomes, latencies and caveats; limitation wording is consistent with recorded observations.

## Residual accepted risks (not confirmed blockers)

- Short-text/consent marker heuristics can still false-positive legitimate short pages containing marker phrases or false-negative long consent/challenge pages without recognized selectors/title-only markers.
- Result URLs with userinfo (`https://user:pass@example.com/`) remain accepted and may be advertised; provider logs redact userinfo to scheme+host.
- DNS rebinding between `URLGuard` check and connect remains unprevented and documented.
- Third-party loggers outside `primp`/`ddgs`/`httpx`/`httpcore` prefixes, or logging handler reconfiguration, can bypass suppression/redaction; pre-set `record.exc_text` is not redacted.
- Upstream `ddgs` parser issue (merged rows/relative redirects) remains an unfiled draft; residual merged-row shapes still reduce results; DDGS `DDGSException("No results found.")` from a thread-wait expiry is indistinguishable from a legitimate empty result.
- Live repeat after-observations are single-run manual evidence; the after build has no local 4.0.0 image digest (owner tags/builds after merge), and outcomes/latencies vary with providers.
- Malformed single-page URLs can still cause `safe_url_identifier` to emit their scheme+host (including unusual Unicode/control host characters) in provider logs before URLGuard rejects them; query/path secrets are stripped.

## Verdict

**FAIL** — The PR is otherwise strong on contract 4.0.0, retry/deadline handling, row isolation, extraction routing, protocol parity, tests, and docs, and the previously reported findings are fixed. Three confirmed Majors remain before merge: provider-probe `httpx.TimeoutException` escapes resolver timeout handling and is reported as `invalid_result` instead of `timeout` (M1); provider redirect allowlisting ignores scheme/port and probes non-allowlisted origins including plaintext HTTP (M2); and third-party protocol-relative redaction still leaks single-label hosts/IPv6-with-embedded-IPv4/zone URLs in messages and tracebacks (M3). N1 and N2 are non-blocking corrections.
