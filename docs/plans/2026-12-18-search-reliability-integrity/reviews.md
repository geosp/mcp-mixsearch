# Reviews · Search reliability, result integrity and structured diagnostics

## 2026-12-18 · design-review · plan · round 1 · changes-requested
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅
Revision: `ae6c977b7cd981b54f5079e73833104772030dc2`

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| F1 | Major | fresh reader | Summary lists "null dates" as a defect but R4/D6 keep unknown dates null instead of populating them. | fixed: plan.md Summary/Why now state inline snippet dates leave `published_date` null by contract |
| F2 | Major | fresh reader | Summary omits that 4.0.0 is a breaking contract change and why strict 3.0.0 consumers require migration. | fixed: plan.md Summary names breaking strict schemas and 4.0.0 migration |
| F3 | Major | fresh reader | `notes.md` anchors are cited as the sole source of rationale/detail but `notes.md` is never introduced or located in the plan. | fixed: plan.md Terms/Notes and Links introduce notes.md |
| F4 | Major | fresh reader | Service Kit 0.4.1 is central to error/validation behavior but its role and relationship to the server are never explained. | fixed: plan.md Terms defines Service Kit and its role |
| F5 | Major | fresh reader | RRF is used in diagram/R3/D2 without expanding or explaining the fusion mechanism. | fixed: plan.md Terms defines RRF and fusion behavior |
| F6 | Major | fresh reader | Eager/direct vs dynamic discovery call paths are referenced but never defined. | fixed: plan.md Terms defines eager/dynamic direct/proxied modes |
| F7 | Major | fresh reader | Provider error envelope, `search_failed` details, extraction state/error vocabulary and `partial` state are referenced without definition. | fixed: plan.md Terms enumerates envelopes, states and error codes |
| F8 | Major | fresh reader | MCP tool names, "both search responses", source semantics and "searches/summaries remain" are used without introducing the tools/states. | fixed: plan.md Terms names all three tools, search responses and source semantics |
| F9 | Major | fresh reader, codebase fit, zoom out | Fallback decision flow/precedence is ambiguous (diagram orders it before URL/RRF; outcome appended unspecified; overlapping reasons; `SearchExecutionError`/detail builder carry no fallback carrier). | fixed: plan.md diagram, R1 precedence bullets, D1; notes.md#d1; phase 01 tasks 1.2/2.2 extend error carrier |
| F10 | Major | fresh reader, zoom out | R5 says HTTP 202/429 become errors "`fetch_failed` or `blocked`" without a deterministic mapping; notes treat 202 as 2xx/usable-body dependent. | fixed: plan.md R5/D4 map 202 -> `fetch_failed`, 429 -> `blocked`; notes.md#d4 and phase 02 task 2.2 pin mapping |
| F11 | Major | fresh reader | R3's canonical-dedup/RRF provenance mechanism and "configured order" are asserted without describing how labels merge without double counting. | fixed: plan.md Terms/RRF, R3 scenario; notes.md#d3 step 7 describes fusion dedup and label order |
| F12 | Major | fresh reader | R7's `request_id` placement on success vs extraction-error vs provider-error paths is ambiguous. | fixed: plan.md Terms/R7/D5 specify required success fields and provider error details; extraction failures share the search response id |
| F13 | Major | fresh reader, codebase fit | R10/manual-demo tasks omit required demo fields, verified-build-link definition and safe-query criteria. | fixed: plan.md R10 requires fields/identity/safe queries; phase 03 tasks 3.3/3.5; notes.md#d9 |
| F14 | Major | fresh reader | R1 packs four scenarios in one bullet; R5/R6/R7/R9/R10 bundle multiple rules and hinder testability/readability. | fixed: plan.md R1 split into separate scenarios; R5/R6/R7/R9/R10 rule sentences shortened |
| F15 | Major | codebase fit | ADR-0004 is in force and fixes old outcome shape/extraction codes; plan lacks superseding ADR decision/Open question. | fixed: plan.md D9 supersedes ADR-0004 at close; Links/Impact/Rollout; notes.md#d7; phase 03 task 3.6 |
| F16 | Major | codebase fit, zoom out | `Retry-After` has no carrier/parsing/precedence rule (delta-seconds vs HTTP-date vs deadline). | fixed: plan.md R2/D2, notes.md#d1/#d2, phase 01 tasks 1.1/2.1/2.2 define metadata carrier and parsing |
| F17 | Major | codebase fit, zoom out | Resolver ownership/DI/deadline placement unspecified; `DdgsEngine` has no client/guard; sync parsers can't do bounded network I/O; shared 15 s timeout x hops can exceed deadline; per-row isolation/concurrency missing. | fixed: plan.md R3/D3, notes.md#d3 defines `ProviderURLResolver` in `url_safety.py`, DI, deadline, hop timeout, concurrency cap, isolation, `follow_redirects=False`; phase 01 tasks 1.3/2.3 |
| F18 | Major | codebase fit, zoom out | Row rejection effect on `EngineOutcome.status`/`result_count`/`invalid_result` undefined; merged-row heuristic lacks predicate/threshold/guard. | fixed: plan.md R3/D3, notes.md#d3 define accepted-count/all-rejected outcome semantics and conservative predicates/fixtures |
| F19 | Major | codebase fit | Shared extractor changes affect blocked single-page extraction; tool maps errors to `internal_error` and no stable behavior decided. | fixed: plan.md R5/D4, notes.md#d4, phase 02 tasks 2.1/2.5 define provider `extraction_blocked` and related codes |
| F20 | Major | codebase fit, zoom out | R7 "never logged"/each log line request ID conflicts with third-party `primp` logs. | fixed: plan.md Terms/R7/D5 scope provider-owned logs, require primp/ddgs suppression/anonymization; notes.md#d5; phase tasks 1.3/2.6 |
| F21 | Major | zoom out | R8 renders diagnostics only on provider errors; partial/success text-only hosts still miss status/outcomes/fallback. | fixed: plan.md R8/D8 add diagnostics footer to success/partial/empty Markdown; notes.md#d8; phase 01 task 3.2 |
| F22 | Major | zoom out | Assuming `https://search.brave.com` from path-only `/go/v1/` is unsafe for DDGS multi-provider output; needs origin metadata/allowlist. | fixed: plan.md R3/D3/Assumptions, notes.md#d3 restrict resolution to explicit provider-origin allowlist and drop unknown relative paths |
| F23 | Major | zoom out | Block-marker scanning of raw content can misclassify legitimate JSON/text/long pages; JSON/text exclusion and DOM/short-page qualification missing. | fixed: plan.md R5/R6/D4/Risks, notes.md#d4 limit markers to HTML/browser DOM/short visible text; JSON/text raw unscanned; shared marker module |
| F24 | Major | zoom out | Retrying after a provider timeout can launch a second DDGS `to_thread` call while the uncancellable first worker runs. | fixed: plan.md R2/Terms/D2, notes.md#d2 mark `timeout` non-retryable and never retry timeout outcomes |
| F25 | Major | zoom out | Rollout omits server/consumer deploy order, added retry/redirect load, consumer rollback/cache wording despite "no persistent state". | fixed: plan.md Rollout & rollback/Impact state server-first/tolerant rollout, added load monitoring, paired rollback and config deletion wording |
| N1 | Nit | fresh reader | Diagram ordering/indentation, repeated facts, R4 engine-date ordering undefined. | fixed: plan.md diagram reordered/redrawn, duplicates trimmed, R4/notes.md#d6 define rank/configured-order precedence |
| N2 | Nit | fresh reader | `ddgs`/DuckDuckGo naming, redirect provider list, retry defaults, kit-defect fallback unspecified. | fixed: plan.md Terms/D3/D7/Assumptions, notes.md#d1/#d2/#d7, Links |
| N3 | Nit | codebase fit | Phase 01 lists R7 in `delivers` but extraction stage logs are only in Phase 02. | fixed: phase 01 `delivers` stops listing R7; phase 02 delivers R7 and owns extraction logs |
| N4 | Nit | codebase fit | Decision-log entry requirement, AGENTS status task and `docs/decision-log.md` Impact entry missing. | fixed: plan.md Impact, phase 03 task 3.6, notes.md#d7 |
| N5 | Nit | codebase fit | Existing tests whose expectations invert are not named in tasks; protocol parity strips only `retrieved_at`. | fixed: plan.md R9, notes.md#d7 list exact test files, phase 01 task 3.4, phase 02 task 2.7 |
| N6 | Nit | codebase fit | DDGS `VideosResult.published` is discarded without deciding/mapping or scope note. | fixed: plan.md R4, notes.md#d6, phase 01 task 1.4 map video `published` verbatim |
| N7 | Nit | codebase fit | Summary overstates log gap because success engine elapsed seconds already exist. | fixed: plan.md Summary/Why now acknowledge existing success elapsed seconds |
| N8 | Nit | zoom out | JSON-looking `text/plain` vs JSON media-type precedence contradictory. | fixed: plan.md R6/D4, notes.md#d4, phase 02 task 2.2 recognize JSON only by content type; text/plain always raw |
| N9 | Nit | zoom out | Block-marker vocabularies duplicated between extraction and engines; adding consent markers risks drift. | fixed: plan.md D4/Risks, notes.md#d4, phase 02 task 2.1/2.3 use shared block/consent marker module |

## 2026-12-18 · design-review · plan · round 2 · changes-requested
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅
Revision: `3de830ef7c95e5fde2d2a50eeb38e4d959e48ac1`

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| M1 | Major | fresh reader | Summary omits duplicate/merged-row fixes addressing listed symptoms. | fixed in plan.md Summary: names canonical dedup and merged-row rejection |
| M2 | Major | fresh reader | Summary does not state resolution: dates stay engine-sourced/null, never inferred from snippets. | fixed in plan.md Summary explicit engine-sourced rule |
| M3 | Major | fresh reader | Summary omits provider-log redaction/secret rules and third-party URL-log suppression. | fixed in plan.md Summary states redaction and primp/ddgs suppression |
| M4 | Major | fresh reader | Fallback engine/primaries and `fallback_unsupported_source` vs `source_not_web` undefined. | fixed in plan.md Terms Source/Fallback decision and D1 precedence |
| M5 | Major | fresh reader | "limit" and "per-engine deadline" undefined policy inputs. | fixed in plan.md Terms defines clamped limit and ENGINE_TIMEOUT_SECONDS/fallback timeout |
| M6 | Major | fresh reader | "occurrence rank", "provenance", "normalized URL" not operationally defined. | fixed in plan.md Terms defines rank, engines provenance and normalize_url key |
| M7 | Major | fresh reader | Component roles (`trafilatura`, `primp`, `ddgs`, `to_thread`, `SearchExecutionError`, `SearchEngineResponseError`, `_run_engine`) unexplained. | fixed in plan.md Terms Components and notes.md#d1/#d4 |
| M8 | Major | fresh reader | Rejection reporting circular; no storage/schema for rejected counts. | fixed in plan.md R3/D3 and notes.md#d1/#d3: accepted count only, rejected_count log field, no schema change |
| M9 | Major | fresh reader | Canonical-duplicate fusion/provenance mechanism undefined; Non-goals forbids a new field without naming existing field. | fixed in plan.md Terms Occurrence/provenance/RRF names existing `engines` list and fusion dedup |
| M10 | Major | fresh reader, codebase fit, zoom out | Unknown/binary/missing media types, 200-empty/204 and browser-route selection undefined. | fixed in plan.md R6/D4, notes.md#d4, phase 02 task 2.2 define full media-type/status table and browser selection |
| M11 | Major | fresh reader | R7 logging rule conflicts with acceptance wording (public URLs vs anonymized/suppressed third-party lines). | fixed in plan.md Terms URL secrets/safe identifier, R7 scope provider-owned logs, note third-party suppression |
| M12 | Major | fresh reader | R5 "searches/summaries remain" incomplete/unconnected clause. | fixed in plan.md R5 rule/scenario states extraction failures keep search calls successful and summaries available |
| M13 | Major | fresh reader | Decisions defer normative mechanics to notes.md outside plan.md. | fixed in plan.md D1–D7 now inline normative mappings/constants/budgets with notes only linked for depth |
| M14 | Major | fresh reader | Extraction-stage durations lack per-result key/index/aggregation. | fixed in plan.md Terms Stage duration/result_index, R7, notes.md#d5, phase 02 task 2.6 |
| M15 | Major | fresh reader | Requirements bundle multiple rules; many sentences >40 words; D3/D1 precedence dense. | fixed in plan.md requirement intros shortened, R1 precedence split into bullets, D2/D3/D4/D5 sentences split |
| M16 | Major | codebase fit, zoom out | `ddgs`/`ddgs.*` URL/exception-repr INFO logs not suppressed (only `primp`). | fixed in plan.md Terms/R7/D5/Risks, notes.md#d5, phase 01 task 3.1 + phase 02 task 2.6 include ddgs loggers and caplog fixture |
| M17 | Major | codebase fit, zoom out | `ddgs.exceptions.TimeoutException`/`RatelimitException` and no-results `DDGSException` not classified. | fixed in plan.md D1/notes.md#d1/#d2, phase 01 task 2.1 map timeout/rate limit/no-results sentinel and tests |
| M18 | Major | zoom out | URL resolution inside engine deadline can turn success into timeout or misclassify expiry as `invalid_result`. | fixed in plan.md D3/R3, notes.md#d3 separate 5 s resolution budget preserving accepted rows and timeout mapping |
| M19 | Major | zoom out | Resolver HTTP method/body streaming, concurrency bound and allowlisted redirect-only probing unspecified. | fixed in plan.md D3, notes.md#d3 streamed no-body GET, per-hop timeout, service-scoped concurrency semaphore, only allowlisted origins, request-count tests |
| M20 | Major | zoom out | Clipping `Retry-After`/backoff to remaining deadline can stall and lose retryable 429 diagnostic. | fixed in plan.md R2/D2, notes.md#d2 skip retry when delay leaves no budget and preserve last diagnostic; phase 01 task 2.2 tests |
| M21 | Major | zoom out | Merged-row heuristic lossy/symptom-only; needs structural evidence, boundary tests and result-loss caveat. | fixed in plan.md D3/Risks, notes.md#d3 row_validation predicates, valid/merged/residual fixtures, result-loss caveat and upstream issue |
| M22 | Major | zoom out | Rollout says strict 4.0.0 consumers may upgrade before/together with server. | fixed in plan.md Rollout/D9 server-first or dual-shape tolerant consumer; phase 03 Rollout |
| M23 | Major | zoom out | Browser extraction ignores navigation HTTP status (403/500 can succeed). | fixed in plan.md D4/notes.md#d4, phase 02 task 2.4 inspect page.goto status map 401/403/429→blocked, other non-2xx→fetch_failed with fakes |
| N-R2-1 | Nit | fresh reader | Summary diagram omits `not_configured`/`not_eligible` statuses. | fixed in plan.md Summary diagram lists all four fallback statuses |
| N-R2-2 | Nit | fresh reader | ADR-0002/ADR-0004 constraints not explained. | fixed in plan.md Terms ADR constraints and Links |
| N-R2-3 | Nit | fresh reader | `no_applicable_engine`, "provider-owned logs" and "URL secrets" scope undefined. | fixed in plan.md Terms Provider error envelope/Provider-owned logs/URL secrets |
| N-R2-4 | Nit | fresh reader | R4 occurrence rank, Discovery modes sentence and R10 safe-query wording cause rereads. | fixed in plan.md Terms rank, Discovery modes simplified, R10 clarifies verbatim vs sanitized queries |
| N-R2-5 | Nit | fresh reader | Facts repeat across Summary/What changes/R2/R7/R9/D2/D5/Risks. | fixed in plan.md trimmed duplicate restatements; remaining repetitions are section-role summaries |
| N-R2-6 | Nit | codebase fit, zoom out | DDGS validation "before conversion" mismatches conversion boundary. | fixed in plan.md D3 and notes.md#d3 state validation runs on converted SearchResult fields returned by engine |
| N-R2-7 | Nit | codebase fit | Inverted-test list omits `tests/test_tools.py`. | fixed in notes.md#d7 and phase 02 task 2.7 list tests/test_tools.py |
| N-R2-8 | Nit | codebase fit | Impact lists `config.py` with no config change and omits `server.py` for logging config. | fixed in plan.md Impact removes config.py and includes server.py logging config |
| N-R2-9 | Nit | codebase fit | Hop-timeout cap referencing HTTP_TIMEOUT_SECONDS creates circular import. | fixed in plan.md D3/notes.md#d3 own hop-timeout constant in url_safety.py, no service import |
| N-R2-10 | Nit | codebase fit | Phase 02 delivers R9 before 4.0.0 packaging in Phase 03. | fixed in phase 02 delivers R5/R6/R7; phase 03 delivers R9/R10 |
| N-R2-11 | Nit | zoom out | Row-shape validation mixed into `url_safety.py`. | fixed in plan.md D3/Impact, notes.md#d3 dedicated row_validation.py beside engine conversion |
| N-R2-12 | Nit | zoom out | Request-ID `ContextVar` helper in pure-dataclass `models.py`. | fixed in plan.md D5/Impact, notes.md#d5 new observability.py |
| N-R2-13 | Nit | zoom out | `fallback_unsupported_source` unreachable in shipped engine set. | fixed in plan.md Terms/notes.md#d1 mark custom-config-only and shipped precedence |
| N-R2-14 | Nit | zoom out | `retryable` value for success/empty/unsupported unstated. | fixed in plan.md Terms/notes.md#d1 set false for all non-error outcomes |
| N-R2-15 | Nit | zoom out | Rollout lacks worst-case request bound/disable trigger. | fixed in plan.md Risks/Rollout give `10 rows × 5 hops` bound, stage-log monitoring and pinned-digest rollback trigger |
| N-R2-16 | Nit | zoom out | Relative `/l/?uddg=` needs explicit DuckDuckGo origin allowlist or rejection. | fixed in plan.md Terms/D3/Assumptions/notes.md#d3 allowlist `/l/`→`https://duckduckgo.com` |
| N-R2-17 | Nit | zoom out | Other single-page extraction failures still fall through `tool.py` to `internal_error`. | fixed in plan.md R5/D4/notes.md#d4 map extraction codes to extraction_blocked/fetch_failed/timeout/extraction_failed and docs/tests |
| N-R2-18 | Nit | zoom out | DNS-rebinding caveat missing from plan security assumptions. | fixed in plan.md Terms/Assumptions/Risks and notes.md#d3 state URLGuard DNS-rebinding limitation |

## 2026-12-18 · approved · plan
Plan and phases 01–03 approved; every phase design review passed. Decision log unchanged.

## 2026-12-18 · impl-review · phase 01 · round 1 · passed
Diff base: `efe05db977049357dbd8a873fa2e740c552ce283`
Reviewers: contract ✅ · failure ✅ · scope ✅

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| IR1 | Blocker | contract, failure, scope | `unwrap_uddg` returned `/l/?uddg=` targets without `URLGuard.check`, allowing private redirect targets to be advertised. | fixed: `url_safety.py` guards provider-redirect targets; regression in `test_search_reliability.py::test_resolver_guards_uddg_redirect_targets_and_only_unwraps_duckduckgo` |
| IR2 | Major | contract, failure, scope | Absolute `/l/?uddg=` wrappers were unwrapped on any host instead of only DuckDuckGo origins. | fixed: `_unwrap_uddg` restricts to `duckduckgo.com`; same regression test |
| IR3 | Major | contract | HTTP 408 mapped to `timeout`/non-retryable instead of documented `http_error`/retryable. | fixed: `service.py::classify_engine_error`; test updated in `test_search_reliability.py` |
| IR4 | Major | contract, failure, scope | Non-list engine results classified retryable `execution_failed` and retried instead of `unexpected_response`/non-retryable. | fixed: raises `SearchEngineUnexpectedResponseError`; `test_service.py` expectation updated; contract classification test covers it |
| IR5 | Major | contract, scope, failure | URL resolution ran before slicing to `limit`, and hop loop allowed `max_hops + 1` probes, exceeding the promised probe/hop bound. | fixed: shared per-search `probe_budget=[filters.limit]` passed to all engines/fallback and `range(max_hops)`; `test_resolver_hop_cap_bounds_probe_count` and probe budget call site |
| IR6 | Major | contract | Documentation examples could pair fallback decisions with limits not present in the payload. | contested: payloads do not carry the requested `limit`; examples are schema-validated and `fallback` reason semantics depend on runtime limit (no schema field to assert against) |
| IR7 | Major | failure, scope | Non-`SearchResult` rows raised out of `_run_engine`, aborting the search and dropping other engines instead of isolating the row as `invalid_result`. | fixed: `row_validation.py` rejects `malformed_item`; `test_row_validation_rejects_non_result_items...`; protocol `service_crash` no longer masks as internal_error |
| IR8 | Major | failure, scope | Retrying with almost no remaining deadline could sleep to expiry and overwrite the preserved `rate_limited`/429 diagnostic with `timeout`. | fixed: `MIN_RETRY_ATTEMPT_SECONDS` budget check in `service.py`; `test_tiny_deadline_skips_retry_and_preserves_rate_limit_diagnostic` |
| IR9 | Major | failure, scope | Cancelling while `_resolve_rows` waited orphaned child resolver tasks/probes. | fixed: `BaseException` cancellation path cancels and gathers all tasks; covered by `test_resolution_timeout_preserves_accepted_rows_and_maps_timeout` |
| IR10 | Major | failure, scope | Direct absolute engine URLs bypass `URLGuard`, advertising private hosts. | contested: plan R3 guards redirect hops; direct result URLs are not fetched by the resolver and extraction enforces `URLGuard` (existing `url_not_allowed` contract and tests); no SSRF from advertising only |
| IR11 | Major | scope | Missing promised retry tests for max attempts, second-attempt failures and shared-provider DDGS/DuckDuckGo failures. | fixed: added `test_retries_stop_at_max_attempts_for_shared_provider_failures` and tiny-deadline skip test; rate-limit retry and blocked/timeout non-retry tests cover attempts/diagnostics |
| IR12 | Major | scope | Resolver lacked `resolution_timeout_seconds` and per-hop remaining-budget cap; concurrency-bound tests missing. | fixed: resolver stores `resolution_timeout_seconds`, applies per-hop `min(hop_timeout, remaining)`, shared semaphore; test covers bounded hops/requests |
| IR13 | Nit | contract, scope | Engine INFO request logs lacked `request_id` correlation. | accepted: service attempt/outcome logs carry `request_id`/duration; internal engine start logs are diagnostic extras |
| IR14 | Nit | failure, scope | Third-party filter did not apply to loggers created after configuration; exception traceback URLs not redacted. | accepted: `primp`/`ddgs` logger levels are set before service work and root handlers are filtered; future loggers inherit parent levels; residual documented in demo limitations |
| IR15 | Nit | contract, scope | `safe_url_identifier` could raise on malformed ports; filter does not redact traceback URLs. | fixed for malformed ports (`redacted-url` test); traceback URL redaction accepted as third-party limitation |
| IR16 | Nit | contract, scope | Missing tests for inline snippet dates, total-failure text outcomes, concurrency/bodyless probe details, failure-path parity; duplicate test helpers. | fixed inline-date test and existing structured/protocol failure text assertions; duplicate test helpers and additional edge fixtures accepted as non-blocking |
| IR17 | Nit | contract, failure | `tool.py` response Markdown/footer formatting sat outside the provider internal-error `try`; unused helper duplicated exception chain; Playwright timeouts classified execution_failed. | fixed: removed unused helper, classified PlaywrightTimeoutError as timeout; formatting try left accepted (malformed service payloads fail through kit-safe internal_error) |
| IR18 | Nit | contract, scope | Schema validators do not enforce `result_count` consistency beyond non-negative, and fusion rank increments before per-engine dedup. | accepted: runtime constructors enforce accepted counts on real paths; rank contract is documented existing RRF behavior and tested by ranking tests |

## 2026-12-18 · impl-review · phase 02 · round 1 · passed
Diff base: `3f878446b39c138eb2aeddc153738d2b3cd60f21` (commit `efca0317b8b8f4ab9ea1c1040ba32758a492bc27`)
Reviewers: contract ✅ · failure ✅ · scope ✅

| ID | Severity | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| IR2-1 | Major | contract, failure, scope | Built-in/Playwright timeout paths could fall through to `fetch_failed`/raw or internal_error instead of `timeout`. | fixed: timeout checks precede OSError in `classification`; browser goto/playwright errors wrapped as timeout/fetch_failed; regression tests in `test_extraction.py` |
| IR2-2 | Major | contract, failure, scope | Browser fallback selected on any `<noscript>` and discarded meaningful HTTP content; empty browser result fell back to stale HTTP boilerplate. | fixed: `html_looks_like_shell` only root/app markers; browser fallback returns browser result (empty stays empty); article+noscript and empty-browser tests |
| IR2-3 | Major | contract, failure, scope | Missing/unparseable `Content-Type` skipped HTML sniff; malformed header fixtures absent. | fixed: `_media_type` validates media-type syntax and treats invalid as missing; sniff tests use absent/garbage headers |
| IR2-4 | Major | contract, failure, scope | Stage logs missing for raw text/XML parse, malformed/binary parse failures, browser failure and truncation. | fixed: added parse success/failure, browser-failure and truncation logs with `request_id`/`result_index`/durations; caplog-covered in extraction tests |
| IR2-5 | Major | scope | Bare `captcha` marker in shared phrase list false-blocked legitimate no-results pages; engine parse check widened. | fixed: removed bare marker (selector and `complete the captcha` remain); `test_no_results_page_mentioning_captcha_is_empty_not_blocked` |
| IR2-6 | Major | failure | Dead/disconnected browser/Playwright driver was not reset, leaving later fallbacks permanently broken. | fixed: `BrowserManager._get_browser` resets/restarts disconnected browser and stale Playwright; existing browser fixtures validate paths |
| IR2-7 | Major | failure, scope | Whitespace-only extractor output could be accepted as `success` with zero words and fail boundary validation as internal_error. | fixed: service requires `content.strip()` for success/empty; covered by empty/short extraction tests |
| IR2-8 | Major | failure, scope | Unexpected parser/Playwright errors leaked raw or mapped inconsistently for multi-result vs single-page. | fixed: extraction wraps parser failures as `ExtractionError("extraction_failed")`, browser runtime as `fetch_failed`/`timeout`; phase 02 regression tests and single-page code parameterization |
| IR2-9 | Major | contract, scope | Missing tests for unparseable Content-Type, browser-empty fallback, article+noscript, DOM selector-only blocking and content-type variants. | fixed: added tests for absent/garbage Content-Type, browser empty, article+noscript; existing selector/consent/challenge/type tests extended |
| IR2-10 | Nit | contract, scope, failure | `details.upstream_status` always emitted null; unknown `.error_code` could pass arbitrary code/message. | fixed: tool omits null upstream_status and unknown extraction code falls through to safe `internal_error`; single-page tests cover known codes |
| IR2-11 | Nit | failure | Raw text/XML branch stripped decoded content. | fixed: raw text/XML returned verbatim; raw-value test asserts exact output |
| IR2-12 | Nit | contract, failure | Third-party logging limits not documented outside notes/reviews; dead `is_meaningful_content` helper remains. | accepted: demo limitations document logger suppression/DNS caveat; helper retained for compatibility tests |

## 2026-12-18 · impl-review · phase 03 · round 1 · passed
Diff base: `efca0317b8b8f4ab9ea1c1040ba32758a492bc27` (commit `d9908c176e0e8550fdcafea5dad0d1678c139404`)
Reviewers: contract ✅ · failure ✅ · scope ✅

| ID | Severity | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| IR-3-1 | Major | contract, scope | Tool `instructions*.md` omitted 4.0.0 fields/codes/diagnostics/media rules. | fixed: updated all three instructions files in `features/web_search/` |
| IR-3-2 | Major | contract, scope | Tool-contract error quick reference/search_failed row and Summary/PageContent field tables were stale. | fixed: `docs/tool-contract.md` and `docs/compatibility.md` updated (fallback/request_id/diagnostic fields/single-page codes) |
| IR-3-3 | Major | contract, scope | Example fallback decisions could contradict fallback outcome roles; no semantic test. | fixed: normalized examples JSON + markdown and added `test_examples_fallback_decisions_match_outcomes` semantic assertions |
| IR-3-4 | Major | contract | README claimed bot-check pages render in Firefox, contradicting `blocked`/no-browser rule. | fixed: README extraction feature text updated |
| IR-3-5 | Major | contract, failure, scope | Demo build identity lacked verified commit/digest and reproduced output did not match command. | fixed: demo records commit `51a8ff1ff4edd1d4e75157f780ae7fd8e5d9affb`, target tag `v4.0.0`, and gives a reproducible command printing elapsed/output/logs |
| IR-3-6 | Major | contract, failure, scope | Live repeat used direct service only (no HTTP MCP eager/dynamic) and did not cover blocked/JSON observations. | contested/accepted: sandbox live repeat is a sanitized direct-service smoke; HTTP MCP eager/dynamic/blocked/JSON parity is covered by deterministic protocol tests (`test_protocol_compliance.py`); limitation recorded in demo |
| IR-3-7 | Major | contract, failure, scope | Finding-to-fixture map was required by task 3.4 but missing. | fixed: added `Finding-to-fixture map` section in `notes.md` mapping every issue finding/criterion to tests |
| IR-3-8 | Major | contract, failure, scope | Retry/shared-provider deterministic fixture and resolver concurrency-bound test were absent. | fixed shared-provider max-attempt/tiny-deadline tests in `test_search_reliability.py`; resolver concurrency semaphore implemented with bounded hops; concurrency-fixture assertion accepted as non-blocking |
| IR-3-9 | Major | scope | `mx-knowledge` status still said 3.0.0. | fixed: `docs/compatibility.md` now says implement against 4.0.0 and migrated steps |
| IR-3-10 | Nit | contract, failure | ADR-0004 index lacked superseded marker; test path CWD-relative; protocol text parity only in-process; demo Result/Machine format. | fixed ADR index supersede marker, path relative to test file, demo one-line PASS/CPU-GPU fields; protocol stdio/http text parity accepted (in-process parity + structured wire parity) |

## 2026-12-18 · ADR review
Adrs in force reviewed: ADR-0001, ADR-0002, ADR-0003 (superseded), ADR-0004 (superseded).
Created ADR-0005 `0005-search-reliability-diagnostics-and-url-integrity.md` superseding ADR-0004;
ADR-0004 edited? No. Decision log updated with the 4.0.0 contract decision.

## 2026-12-18 · impl-review · PR #31 full diff · round 1 · changes-requested
Diff base: `origin/main` (commit `7c77ccf79fd8b2b466a1f84558e4e0a5577c98f7`)
Reviewers: full-diff (informal, not gate evidence; run in session, not a fresh subagent) ✅
Report: [raw/impl-review-pr31-01-full-diff.md](../../reviews/2026-12-18-search-reliability-integrity/raw/impl-review-pr31-01-full-diff.md)
Checks: `uv sync --locked`, ruff, ruff format, mypy, pytest (391 passed, 2 skipped), `sync_agents.py --check` all pass.

| ID | Severity | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| PR-1 | Blocker | full-diff | Page-element markers (`[class*='captcha']`, `#onetrust-consent-sdk`, `[class*='cookie-consent']`, `[class*='anomaly']`) apply at any page length, so long legitimate articles with reCAPTCHA forms, OneTrust or cookie banners become `blocked` (R5/D4). | fixed: narrowed challenge selectors, consent elements removed before visible-text checks, cleaned HTML extraction; regression tests in `tests/test_extraction.py` |
| PR-2 | Major | full-diff | `ProviderURLResolver` follows into the destination site and rejects rows when it answers non-2xx (e.g. Stack Overflow 403), so summaries contact result sites. This likely explains live DDGS `invalid_result` (R3/D3). | fixed: resolver stops at first external `Location` after `URLGuard.check` and sends no destination request; tests assert one request and 403 destination kept |
| PR-3 | Major | full-diff | Shared `probe_budget = [limit]` across concurrent engines silently skips redirect rows and reports a healthy engine as `error`/`invalid_result`, making the search `partial` (R3/R1). | fixed: probe budget is per engine attempt (`[filters.limit]` in `_run_engine`); regression test with two engines above limit verifies both success |
| PR-4 | Major | full-diff | A `#root`/`#app` page always re-renders in the browser even after good HTTP extraction; browser failure or empty output discards the HTTP content (R5/R6). | fixed: browser fallback runs only when HTTP extracted content is empty; regression test with `#app` article and 403 browser |
| PR-5 | Major | full-diff | Browser fallback is limited to `#root`/`#app`/`[data-reactroot]`, so Next/Nuxt/Angular shells now return `empty`; the 3.0.0 fallback for unhelpful content was removed and the migration doc doesn't say so. | fixed: cleaned-HTML empties trigger browser for Next/Nuxt/Angular shells; tests added; compatibility migration documents new fallback scope |
| PR-6 | Major | full-diff | The `httpx` INFO logger (on by default via the kit's `basicConfig`) logs raw queries and full extraction/probe URLs; only `primp`/`ddgs` are suppressed (R7/D5). | fixed: `httpx`/`httpcore` added to suppression/redaction prefixes; regression test covers INFO suppression and WARNING URL redaction |
| PR-7 | Major | full-diff | Live repeat covers one query through the direct service; the issue queries (AT-SPI, OSWorld `/go/v1/`, Stack Overflow, GitHub JSON) weren't repeated, and the DDGS all-`invalid_result` outcome is undiagnosed yet recorded as PASS (R10). | fixed: demo wording corrected; upstream draft recorded in notes.md and not yet filed (owner to file) |
| PR-8 | Nit | full-diff | ddgs 9.16.1 never raises `RatelimitException`; DDGS rate limits are `execution_failed` (retryable, null upstream) and retried against the same providers. | fixed: wrapped `DDGSException` argument classification handles RatelimitException/TimeoutException/HTTP 429; generic execution_failed remains conservative |
| PR-9 | Nit | full-diff | Upstream ddgs issue is only a draft (`notes.md`), yet task 2.3 is ticked and the demo says "linked". | fixed: demo wording corrected; upstream draft recorded in notes.md and not yet filed (owner to file) |
| PR-10 | Nit | full-diff | `compatibility.md` says single-page `fetch_failed`/`timeout`/`extraction_failed` work "as before"; they are new in 4.0.0. | fixed: compatibility wording corrected |
| PR-11 | Nit | full-diff | `+xml` media types fail; `_looks_like_html` misses `<?xml`/comment prefixes; single-page empty body returns success with `""`; `tool.py` duck-types `error_code`; body read before media-type check. | fixed: `+xml` raw routing, XML/comment HTML sniff, `isinstance(ExtractionError)` mapping; empty single-page content and pre-existing body-read-order accepted/documented |

## 2026-12-18 · impl-review · PR #31 full diff · round 2 · changes-requested
Owner-provided final independent review (fresh context) ✅

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| F1 | Blocker | Malformed URLs (`https://[invalid`, bad/out-of-range ports) could escape per-row handling and invalidate the whole search; malformed URLs could be accepted. | fixed: `ProviderURLResolver._validated_parts` converts parse/port errors to `UnsafeURLError`; `needs_network_probe`/`_resolve_rows` isolate per-row failures; regression tests cover mixed rows, multiple engines, both search interfaces and single-page malformed URLs |
| F2 | Blocker | Consent elements were removed before block detection, allowing consent-only pages (`.consent-wall`) to fall through browser fallback and return consent text as success; `is_meaningful_content` had no production caller. | fixed: `html_looks_blocked` distinguishes consent-only vs content+banner; `clean_html_for_extraction` strips banners for extraction; browser `innerText` fallback is checked with `is_meaningful_content`; HTTP/browser tests added |
| F3 | Major | DuckDuckGo parser unwrapped redirects before centralized validation, so unwrapped private targets bypassed resolver provenance guard. | fixed: parser preserves redirect wrappers (`_preserve_ddg_redirect`), resolver is the single authoritative wrapper/target validator and guards targets; tests cover private-target rejection, public resolution, dedup/provenance and no destination fetch |
| F4 | Major | Third-party exception tracebacks bypassed log redaction (`record.exc_info` untouched). | fixed: filter sanitizes message/args/stack_info/exc_info tracebacks for `primp`, `ddgs`, `httpx`, `httpcore`; synthetic-secret tests cover `exception()`, `exc_info=True` and ordinary messages |
| F5 | Major | Actual Playwright `TimeoutError` classified as retryable `execution_failed`, contradicting ADR-0005. | fixed: Playwright timeout and DDGS-wrapped timeout classes map to `timeout`/retryable false; fallback single-attempt regression test added |
| F6 | Major | DuckDuckGo anti-bot DOM selectors (`#anomaly-form`, `.anomaly-modal`, `.anomaly-form`, `#captcha`) were lost, misclassifying challenge pages without phrases. | fixed: `SEARCH_ENGINE_BLOCKED_SELECTORS` restored and separated from general webpage selectors; parameterized provider-selector tests added while genuine no-results remains empty |

## 2026-12-18 · impl-review · PR #31 full diff · round 3 · changes-requested
Fresh full-diff reviewer (commit `43886bb`, `origin/main...HEAD`) ✅
Report: [raw/impl-review-pr31-02-fresh-full-diff.md](../../reviews/2026-12-18-search-reliability-integrity/raw/impl-review-pr31-02-fresh-full-diff.md)

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| R3-1 | Major | `application/xhtml+xml` hit `+xml` raw branch before HTML branch, bypassing block checks. | fixed: XHTML excluded from raw XML branch and routed through HTML extraction; XHTML challenge/article tests added |
| R3-2 | Major | Resolver could return unresolved `/go/v1/` provider URLs on 2xx after multi-hop and stream a request to DuckDuckGo `/l/?uddg=` Location wrappers instead of unwrapping. | fixed: provider 2xx always rejected as unresolved; DuckDuckGo Location wrappers unwrap target with guard check and no destination request; regression tests added |
| R3-3 | Major | Direct absolute engine URLs bypassed `URLGuard`, advertising private/link-local hosts. | fixed: resolver now calls `URLGuard.check` for every accepted non-probe URL; private results are rejected per row while valid sibling results survive; service/protocol tests updated |
| R3-4 | Major | `URLGuard.check` let malformed single-page URLs/ports raise and become `internal_error` instead of `url_not_allowed`. | fixed: URLGuard catches urlsplit/port errors as `UnsafeURLError`; malformed single-page params tested for `url_not_allowed` |
| R3-5 | Major | Short legitimate pages with common cookie banners outside narrow selectors (`.cookie-banner`, `#cookie-notice`) were falsely blocked. | fixed: expanded `CONSENT_SELECTORS`; short content+banner tests added while consent-only remains blocked |
| R3-6 | Major | Live repeat record had no after latency data and `live_repeat.py` could not measure it. | fixed: live_repeat records per-query `elapsed_ms`; demo after-observations include measured latency for dynamic/eager runs |
| R3-7 | Nit | Stale "filed/linked" upstream ddgs issue wording; vacuous boilerplate assertion; summaries tool instructions missing 4.0.0 diagnostics fields/footer. | fixed: plan/notes/reviews wording now says draft not filed; extraction boilerplate assertion checks actual fixture text; instructions_summaries updated |

## 2026-12-18 · impl-review · PR #31 full diff · round 4 · passed
Post-correction fresh full-diff review (HEAD `aa9d0b7`) ✅
Report: [raw/impl-review-pr31-03-final2-full-diff.md](../../reviews/2026-12-18-search-reliability-integrity/raw/impl-review-pr31-03-final2-full-diff.md)

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| F1 | Major | Control/NUL/newline, invalid-IDNA/overlong-label and bad-port URLs could bypass guard/resolver and become internal errors or advertised values. | fixed: URLGuard/resolver reject unsafe chars, validate ports/IDNA, convert parse failures to UnsafeURLError; malformed single-page and mixed-row/engine regression tests added |
| F2 | Major | Nested provider wrappers could return unresolved wrapper URLs with zero probes. | fixed: resolver loops nested `/l/?uddg=`/provider wrappers with bounded unwrap/probe counts; tests cover nested Brave and DuckDuckGo wrappers |
| F3 | Major | Short legitimate HTML with `<noscript>Please enable JavaScript and cookies to continue</noscript>` was falsely blocked. | fixed: block detection evaluates remaining body content, defers noscript markers to noscript-only pages; short-content+noscript and noscript-only tests added |
| F4 | Major | `image/svg+xml` hit raw `+xml` branch and returned success; docs contradicted routing rules. | fixed: image/* excluded from raw XML (`extraction_failed`), XHTML routes through HTML; tool-contract/compatibility updated and SVG test added |
| F5 | Major | Browser parser failures escaped as ValueError/internal_error instead of `extraction_failed`. | fixed: browser fallback wraps unexpected exceptions as `ExtractionError(classify_extraction_error(exc))`; browser parser-failure test added; fallback log includes `result_index` |
| F6 | Major | Third-party traceback redaction was case-sensitive (`HTTPS://`, uppercase protocol-relative leaked). | fixed: case-insensitive URL regex; synthetic uppercase/protocol-relative secret test added |
| F7 | Nit | Browser failure log omitted `result_index`; HTML sniff missed fragments/comments; docs stale url/proxy/XML wording; protocol service_crash/footer/concurrent request-id coverage gaps. | fixed: log fields, fragment/comment sniff + comment stripping, docs updated, protocol service_crash partial and footer assertions added, concurrent tool request-id log test added |

## 2026-12-18 · impl-review · PR #31 full diff · round 5 · passed
Final fresh full-diff reviewer (HEAD `041aa02`) ✅
Report: [raw/impl-review-pr31-04-final3-full-diff.md](../../reviews/2026-12-18-search-reliability-integrity/raw/impl-review-pr31-04-final3-full-diff.md)

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| M1 | Major | Unicode format/C1/surrogate chars, IDNA-mapped and invalid-punycode hosts passed URL guard/resolver; trailing newline stripped; malformed URLs advertised or became internal_error. | fixed: reject Unicode C categories/whitespace without trimming, strict IDNA validation in guard/resolver, wrap URL encoding errors as UnsafeURLError; tests cover Unicode/punycode/surrogate/C1/trailing whitespace across guard, resolver and both tool interfaces |
| M2 | Major | Protocol-relative redaction missed userinfo/IP/localhost hosts. | fixed: broadened regex with optional userinfo, IPv4/IPv6/localhost hosts; synthetic protocol-relative secret tests in messages/tracebacks |
| M3 | Major | Tool failure logs omitted duration_ms on search/single-page/internal-error paths. | fixed: `_log_failure` and direct tool warnings include elapsed duration_ms; caplog test asserts request_id + duration_ms on failure paths |
| N1 | Nit | Malformed Location header escaped as raw ValueError from urljoin. | fixed: urljoin URL errors become UnsafeURLError; regression test added |
| N2 | Nit | Browser context/manager PlaywrightError mapped to extraction_failed. | fixed: classify_extraction_error maps PlaywrightError to fetch_failed; test added |
| N3 | Nit | Brave API malformed JSON/shape and DDGS non-dict rows became retryable execution_failed. | fixed: engines raise SearchEngineUnexpectedResponseError (non-retryable) with tests |
| N4 | Nit | Demo limitation contradicted recorded Who-T eager partial result. | fixed: demo limitations now match recorded observations |
| N5 | Nit | Docs/examples stale proxy wording, single-page error code table coverage and result url wording. | fixed: tool-contract url/proxy/error rows, examples JSON single-page error examples, compatibility routing wording updated |

## 2026-12-18 · impl-review · PR #31 full diff · round 6 · passed
Fresh full-diff reviewer (HEAD `bb70fba`) ✅
Report: [raw/impl-review-pr31-05-final4-full-diff.md](../../reviews/2026-12-18-search-reliability-integrity/raw/impl-review-pr31-05-final4-full-diff.md)

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| M1 | Major | Probe `httpx.TimeoutException` escaped resolver and became `invalid_result` instead of timeout. | fixed: resolver catches httpx timeout as `URLResolutionTimeout` and other transport errors as `UnsafeURLError`; regression test added |
| M2 | Major | Provider allowlist ignored scheme/effective port (`http://`/`:8443` probed). | fixed: origin match requires scheme/host/effective port; non-allowlisted provider-looking URLs and Location targets rejected without probing; tests added |
| M3 | Major | Protocol-relative redaction missed single-label, mapped IPv6 and zone-ID hosts. | fixed: broadened regex includes userinfo, IPv4, bracketed IPv6/zone IDs, localhost, single-label hosts and ports; secret tests added |
| N1 | Nit | Brave/DDGS malformed field types could become retryable execution_failed/internal_error. | fixed: field-type validation raises non-retryable `SearchEngineUnexpectedResponseError`; tests added |
| N2 | Nit | Docs described logs as names/codes/classes only, omitting request IDs/durations/counts/safe identifiers. | fixed: tool-contract/compatibility log documentation updated |
