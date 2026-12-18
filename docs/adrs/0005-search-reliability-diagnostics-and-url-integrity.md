---
status: accepted
date: 2026-12-18
supersedes: ADR-0004
plan: docs/plans/2026-12-18-search-reliability-integrity
---

# ADR-0005: Search reliability, diagnostics, URL integrity and extraction classification

## Context

ADR-0004 introduced structured outcomes, explicit statuses, `search_failed` and fixed extraction
messages for 3.0.0. Issue #30 exposed gaps in production: failures lacked per-engine error codes,
upstream status, retryability and fallback decisions; text-only hosts could not see structured
diagnostics; relative provider redirects, merged DDGS rows and duplicate URLs were advertised;
Stack Overflow 403 challenge pages were reported as successful extraction; JSON responses were
wrapped as Markdown after trafilatura errors; snippet dates were not guessed; and logs lacked request
correlation and structured stage timings.

## Decision

1. **Engine diagnostics and fallback decision.** `engine_outcomes` items require `error_code`
   (`timeout|rate_limited|blocked|unexpected_response|http_error|network_error|execution_failed|
   invalid_result`), `retryable` and `upstream_status`; `result_count` counts accepted resolved rows.
   Both search responses and `search_failed.details` require `fallback={engine,status,reason}` with
   precedence `not_configured → not_eligible → not_needed → attempted`.
2. **Bounded retries and deadlines.** Retry only retryable non-timeout engine failures (max 2
   attempts, capped backoff, `Retry-After` seconds/HTTP-date clipped by the engine deadline); skip
   retries that cannot fit budget and preserve the last diagnostic; never retry timeouts (DDGS
   `to_thread` work is uncancellable). No cross-request breaker; primaries stay concurrent.
3. **URL integrity.** A `ProviderURLResolver` in `url_safety.py` validates absolute http(s) URLs and
   resolves only explicit allowlisted relative provider origins (`/l/`→DuckDuckGo, `/go/v1/`→Brave)
   with streamed bodyless guarded hops, service-scoped concurrency and a separate 5 s resolution
   budget. `row_validation.py` rejects multiple raw URLs and conservative merged rows; accepted rows
   determine counts, all-malformed → `invalid_result`, resolution timeout with none accepted →
   `timeout`. Canonical duplicates continue to fuse via existing `normalize_url`/`engines` provenance.
4. **Extraction classification and content-type routing.** Extraction `error_code` adds `blocked`
   (`Page is blocked or requires verification`) for 401/403/429 and challenge/consent HTML; 202/other
   non-2xx → `fetch_failed`; timeouts → `timeout`; malformed JSON → `extraction_failed`. Explicit
   denials/challenge skip browser fallback. JSON media types pretty-print to text in `full_content`;
   text/markdown/XML return raw text (no sniffing/marker scan); HTML uses trafilatura; binary/unknown
   media types fail safely; 204/empty bodies are `empty`; missing Content-Type requires HTML-like
   markup. Browser navigation status is checked and shared DOM/short-text markers are used. Single-page
   extraction maps to provider `extraction_blocked`/`fetch_failed`/`timeout`/`extraction_failed` with
   `details.request_id` and optional `details.upstream_status`.
5. **Observability and text visibility.** Each call carries `request_id` in success payloads and
   provider error details plus provider stage logs (tool/engine/fallback/validation/extraction with
   1-based extraction `result_index` and durations). Query/URL secrets are redacted to scheme+host or
   hash; third-party `primp`/`ddgs` URL-bearing INFO/exception logs are suppressed/anonymized. Search
   Markdown appends a diagnostics footer; provider error text includes code/message/request ID and
   search-failure diagnostics. Per-result Markdown lines remain unchanged.
6. **Dates and versioning.** Only explicit engine dates (including DDGS video `published`) populate
   `published_date` by occurrence rank/engine order; snippet dates are never guessed. Because 3.0.0
   strict schemas reject new required fields/enums, the contract ships as **4.0.0** with migration
   docs/examples/changelog, Service Kit remains `0.4.1`, and ADR-0005 supersedes ADR-0004.

## Consequences

- 3.0.0 consumers must regenerate strict models and migrate; server 4.0.0 deploys first or with a
  tolerant consumer schema; rollback pairs consumer and server schema changes.
- Failures are diagnosable in structured and text-only clients without leaking secrets; partial
  results and legitimate no-match semantics remain intact.
- Rejected/unresolvable rows reduce results until upstream `ddgs` parser/redirect fixes land; DNS
  rebinding between URL guard check and connect remains unprevented.
- Extraction behaviour is deterministic by status/media type and no longer treats blocked pages or
  binary content as successful content; provider marker vocabularies and output models must stay in
  sync with the advertised 4.0.0 schema and tests.
