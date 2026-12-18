# Reviews · Structured search failure semantics and extraction states

## 2026-12-17 · design-review · whole plan · round 1 · passed
Reviewers (fresh context, one at a time; raw reports in `docs/reviews/2026-12-17-structured-search-failure-semantics/raw/`): fresh reader ✅ · codebase fit ✅ · zoom out ✅

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| FR1 | Major | fresh reader | Summary/What changes implied uncalled unsupported engines are "attempts"; R1 defines recorded configured primaries | fixed: Summary, What changes, R1 and notes D1 state configured primaries are recorded with role primary, unsupported recorded without calling, result_count 0 for non-success |
| FR2 | Major | fresh reader | Summary omitted that per-result extraction errors stay verbatim | fixed: Summary, What changes, R4 and Assumptions scope redaction to provider errors/logs |
| FR3 | Major | fresh reader | Summary omitted the protocol-fixture rework | fixed: Summary and What changes describe pre-bound sockets, daemon threads, bounded joins and real-service harness |
| FR4 | Nit | fresh reader | Summary did not say kit framework envelopes change the consumer contract | fixed: What changes BREAKING bullet names framework error envelopes from kit v0.4.1 |
| FR5 | Major | fresh reader | RRF unexplained though load-bearing in Risks | fixed: Terms defines RRF score/order |
| FR6 | Major | fresh reader | mx-knowledge unexplained | fixed: Terms defines the downstream knowledge-ingestion consumer; Links retained |
| FR7 | Major | fresh reader | discovery modes/MCP_TOOL_DISCOVERY unexplained | fixed: Terms defines dynamic/eager, direct/proxied and the env opt-out |
| FR8 | Major | fresh reader | "both search tools"/"three tools" unnamed; which requirements apply to single-page tool unclear | fixed: Terms names all three tools and What changes maps requirements to them |
| FR9 | Nit | fresh reader | `notes.md#d1` cited without linking notes.md | fixed: Links links `notes.md` |
| FR10 | Major | fresh reader | primary `role` omitted; result_count for non-success unspecified | fixed: R1 and What changes state role primary/fallback, result_count 0 for non-success and raw count for success |
| FR11 | Major | fresh reader | fallback trigger and ordering never introduced | fixed: Terms and R1 state fallback is attempted only for web when fused results < limit, appended after primaries |
| FR12 | Major | fresh reader | provider-first rollout conflicts with breaking contract | fixed: Rollout and D5 define no deployed old adapter, consumer targets 3.0.0, pinned 2.0.0 stays on 2.0.0, rollback returns both |
| FR13 | Major | fresh reader | error envelope shape and validation relationship unspecified | fixed: Terms/What changes state `{error:{code,message,details?}}`, provider errors pass through and are not validated against the success schema |
| CF1 | Major | codebase fit | notes D4 falsely claimed provider logging already omitted raw exception text; service logs `{e!r}`/`{e}` and tool uses `logger.exception` | fixed: D4, notes D4 and tasks 2.1/2.2/3.2 include redacting service/tool logs and updating tests |
| CF2 | Major | codebase fit | R5 absolute "no raw exception text" conflicts with preserved `url_not_allowed` UnsafeURLError text | fixed: R5/What changes/D4 state `url_not_allowed` keeps the guard's fixed safe domain reason; resolver `OSError` text is dropped and tested |
| CF3 | Major | codebase fit | boundary builder still defaulted `fetch_status` to `success`, conflicting with state validation and NullMetaService test | fixed: D3 and task 3.1 require builder default `not_requested` and update fixtures |
| CF4 | Nit | codebase fit | `test_discovery_contract.py` fake fixtures not covered by tasks | fixed: task 3.1 updates inline fake fixtures in `test_tools.py` and `test_discovery_contract.py` |
| CF5 | Nit | codebase fit | D6 assumed injectable extractor not present in constructor | fixed: D6/notes/task 4.1 assign `service.extractor` after construction |
| CF6 | Nit | codebase fit | protocol extraction coverage omitted `empty` state | fixed: task 4.2 includes extraction `empty` |
| CF7 | Nit | codebase fit | notes D2 "no exception text on wire" contradicted preserved per-result extraction `error` | fixed: notes D2 scopes it to `engine_outcomes` |
| CF8 | Nit | codebase fit | doc-example test allowlist lacked kit framework codes | fixed: task 5.1 updates the allowlist |
| Z1 | Major | zoom out | rollout/rollback does not protect pinned consumers | fixed: Rollout/D5 state consumer adoption order, tags, and rollback together; see FR12 |
| Z2 | Major | zoom out | `url_not_allowed` logs/returns raw UnsafeURLError text including resolver OSError | fixed: same as CF2; tasks 2.1/2.2/3.2/4.2 cover safe reason and redacted logs |
| Z3 | Major | zoom out | non-daemon server threads leave a hang risk on shutdown | fixed: D6/notes/task 4.1 keep daemon threads, bounded joins, socket cleanup and a startup-failure test |
| Z4 | Nit | zoom out | notes D4 logging premise false | fixed: same as CF1 |
| Z5 | Nit | zoom out | rollout cache instruction contradicted no-cache statement | fixed: Rollout states no deployed cache exists and makes discard conditional on a future consumer cache |
| Z6 | Nit | zoom out | advertised JSON Schema cannot encode cross-field extraction consistency | fixed: R4/D3/Terms distinguish JSON Schema enum enforcement from boundary-model consistency validation |

All three reviewers completed. All Majors fixed; no Blocker; remaining Nits fixed. No round-2 design round: the project profile's later design rounds run only while a Blocker/Major is open, and none remains.

## 2026-12-17 · design-review · whole plan · round 2 · passed
Commit `39952dad5a1ec7821865be4094b10e69f4c0bcfa`. Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (raw reports `design-review-02-*.md`). Final design round (policy round limit 2); no Blocker.

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| R2-FR1 | Major | fresh reader | Summary omitted unsupported-outcome rule | fixed: Summary names unsupported engines never called |
| R2-FR6 | Major | fresh reader | FastMCP/middleware role unexplained | fixed: Terms defines FastMCP and kit middleware ordering; R7/task 1.1 verify it |
| R2-FR7 | Major | fresh reader | URL guard unexplained | fixed: Terms defines URLGuard/UnsafeURLError |
| R2-FR14 | Major | fresh reader | middleware installation/proof missing from steps | fixed: R7 scenario plus task 1.1 middleware-order check |
| R2-FR15 | Major | fresh reader | no trigger for search-tool internal_error in protocol harness | fixed: notes D6/task 4.1/4.2 add `malformed` controlled-engine scenario |
| R2-FR16 | Major | fresh reader | fetch_status required-vs-builder-default ambiguity | fixed: R4/D3/notes distinguish required schema field from internal normalization |
| R2-FR17 | Major | fresh reader | R5 conflicted with preserved per-result extraction errors | fixed: R5 scopes redaction beyond R4 extraction error; logs note clarified |
| R2-FR18 | Major | fresh reader | URL safety non-goal contradicted url_safety message change | fixed: Non-goals/R6 limit change to message redaction; Impact lists url_safety.py |
| R2-FR19 | Major | fresh reader | rollout assumed non-existent pinned 2.0.0 tag | fixed: Rollout/D5/Assumptions name pre-merge sha/digest (or v2.0.0 tag if published), v1.1.0 is not a 2.0.0 rollback target |
| R2-FR22 | Major | fresh reader | R5 one long multi-rule sentence | fixed: R5 split into two sentences |
| R2-FR23 | Major | fresh reader | Rollout long conflicting sentence | fixed: Rollout rewritten with merge/pin/rollback semantics |
| R2-FR2..5,8..13,20..21 | Nit | fresh reader | fallback plural, schema wording, Summary url/migration nuance, undefined terms, example-validation mechanism, harness-injection wording | fixed: Summary/Terms/R1/R4/D6/task 5.1 tightened |
| R2-FR24..32 | Nit | fresh reader | readability, dense definitions, multi-rule requirement sentences, repeated adapter facts | accepted: compact plan after line-budget trim; each requirement's scenarios test the combined behavior and details live once in Terms/Decisions/notes |
| R2-CF1 | Major | codebase fit | extraction.py debug log outside redaction tasks/Impact | fixed: notes D4, task 2.1 and Impact include extraction.py |
| R2-CF2 | Major | codebase fit | non-goal/R6 URL safety unchanged vs task changing UnsafeURLError; Impact omits url_safety.py | fixed: Non-goals/R6, Impact and tasks updated |
| R2-CF3 | Major | codebase fit | startup failure SystemExit not caught by `except Exception` | fixed: D6/notes/R8/task 4.1 catch BaseException/SystemExit |
| R2-CF4 | Major | codebase fit | no defined trigger for search-tool internal_error | fixed: `malformed` selector with invalid fetch_status |
| R2-CF5 | Nit | codebase fit | doc-example test shape would not catch details drift | fixed: task 5.1 requires full example/envelope/details validation |
| R2-CF6 | Nit | codebase fit | old tests assert generic exception -> search_failed raw text | fixed: task 3.3 updates those expectations to safe internal_error |
| R2-CF7 | Nit | codebase fit | task 1.1 verify only imported module | fixed: task 1.1 also checks class import and middleware order |
| R2-CF8 | Nit | codebase fit | no-host UnsafeURLError echoes full URL | fixed: notes D4/task 2.1 generic no-host message; task 3.3 asserts |
| R2-CF9 | Nit | codebase fit | malformed real-service row mechanism unspecified | fixed: task 3.3 uses controlled engine invalid fetch_status |
| R2-Z1 | Major | zoom out | rollback referenced non-existent 2.0.0 tag | fixed: same as R2-FR19 |
| R2-Z2 | Major | zoom out | merge to main publishes breaking image before tag | fixed: Rollout states merge moves :main/:latest and requires immutable pin/rollback digest |
| R2-ZN1 | Nit | zoom out | supported_sources duplicated with engine guards | fixed: D1/notes/task 2.1 make supported_sources single declaration |
| R2-ZN2 | Nit | zoom out | timeout cannot stop DDGS worker thread | fixed: notes D1 records pre-existing limitation |
| R2-ZN3 | Nit | zoom out | Why omitted framework-error gap | fixed: Why notes framework normalization gap and kit reuse |
| R2-ZN4 | Nit | zoom out | R5 conflicted with extraction error text | fixed: same as R2-FR17 |
| R2-ZN5 | Nit | zoom out | success outcome can coincide with status empty after fusion drops rows | fixed: notes D1 documents raw result_count vs fused empty |

All three reviewers completed; all Majors fixed; no Blocker. Round 2 is the final design round (round limit 2), so the plan is ready for approval.

## 2026-12-17 · approved · whole plan
Approved the plan, phase 01 and the full design review after design-review round 2 passed with all three reviewers complete and every Blocker/Major fixed or accepted by log resolution. Design review rounds: 2. Next: start phase 01.

## 2026-12-17 · impl-review · phase 01 · round 1 · changes-requested → fixed
Diff base `e132a396933c35842b2613ecfd5e6eee0834014a`..`a91d3e0`; fixes committed `79ba777`. Reviewers (fresh context, one at a time; raw reports `docs/reviews/2026-12-17-structured-search-failure-semantics/raw/impl-review-01-*.md`): contract ✅ · failure/retry ✅ · scope ✅

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| IR1-1 | Major | contract, failure | Whitespace-only extraction exception message makes `SearchResultItem` validation fail, turning a successful search into `internal_error` | fixed: `service.py` strips message and falls back to exception class name, clears content fields; test `test_whitespace_only_extraction_error_falls_back_to_class_name`; mutation check failed without fix |
| IR1-2 | Major | contract, scope | `URLGuard.route_handler` still logs raw URL and exception message (secret leak) | fixed: logs `exception=<class>` only; test `test_blocked_browser_route_log_redacts_url_and_exception_message`; mutation check failed without fix |
| IR1-3 | Major | contract | `AGENTS.md` status line stale after Task 5.1 required update | fixed: AGENTS status points to active #28 plan and closed plans |
| IR1-4 | Major | contract | Partial-with-zero-results state untested (Task 2.2) | fixed: service test `test_partial_with_zero_fused_results_stays_partial` + protocol `partial_zero` case over all modes/transports |
| IR1-5 | Major | contract | Builder missing-`fetch_status` default and advertised schema required/enum unobserved | fixed: builder-default test, advertised-schema jsonschema rejection test; mutation check failed without fix |
| IR1-6 | Major | failure | Protocol suite lacked service-raised unexpected-exception `internal_error` scenario | fixed: `service_crash` controlled engine selector; full+summaries asserted safe over stdio/HTTP × eager/dynamic |
| IR1-N1 | Nit | contract | `ALL_SOURCES` duplicated `filters.SOURCES` | fixed: derived from `SOURCES`; fakes reuse it |
| IR1-N2 | Nit | contract | `ControlledEngine` duplicates `FakeEngine` | accepted: fakes are scenario-local and small; shared conftest helpers cover browsers/HTTP/resolver, both copy patterns pinned by tests |
| IR1-N3 | Nit | contract | `_consistent_status` duplicated in two response models | fixed: shared `_validate_search_status` helper |
| IR1-N4 | Nit | contract | Markdown examples drifted from JSON examples | fixed: docs aligned with JSON and `test_tool_contract_markdown_examples_validate` parses/validates all fenced JSON |
| IR1-N5 | Nit | contract | unused `_http_server` helper | fixed: removed |
| IR1-N6 | Nit | contract | `_start_http_server` leaked socket if setup failed | fixed: try/except closes socket; `test_http_start_setup_failure_closes_socket` |
| IR1-N7 | Nit | contract | daemon/bounded join unobserved | fixed: `_stop_http_handles` shared deadline + `test_stop_http_handles_bounds_hung_daemon_thread_and_closes_socket` |
| IR1-N8 | Nit | contract, scope | Protocol coverage gaps (fallback success, summaries no-applicable, service internal error) | fixed: added cases for `fallback`, `partial_zero`, `partial_zero` full+summary, summaries source videos, `service_crash` full+summary |
| IR1-N9 / SCOPE-21 | Nit | contract, scope | Provider info logs included raw query/URL; third-party HTTP/extraction logs also show URLs | fixed provider logs to lengths/ids only; third-party logs accepted as out of provider control; test `test_info_logs_do_not_include_raw_query_or_url` |
| IR1-N10 | Nit | contract | Extraction log lacks tool name/code | accepted: extraction helper has no tool context; tool-level failures log tool/code/class, extraction error is preserved per result |
| IR1-N11 / SCOPE-14 | Nit | contract, scope | Extraction-state negative matrix incomplete | fixed: expanded table-driven matrix covering empty/error/success/not_requested combinations |
| IR1-N12 | Nit | contract | Full/summary Markdown only fragment-asserted | fixed: exact Markdown equality in `test_tools.py` for full and summaries |
| IR1-N13 | Nit | contract | `retrieved_at` single-stamp untested | fixed: two-item response asserts identical `retrieved_at` |
| IR1-N14 / SCOPE-17 | Nit | contract, scope | Installed kit version not asserted | fixed: asserts `0.4.1` and middleware order in both modes |
| IR1-N15 / SCOPE-04 | Nit | contract, scope | 3-primary + fallback outcome composition untested | fixed: ordered 3+1 outcomes test |
| IR1-N16 | Nit | contract | End-to-end URL guard resolver failure not tool-tested | fixed: real-service test asserts safe `url_not_allowed`, no resolver text, no echoed token |
| IR1-N17 | Nit | contract | Internal-error log tool/code not asserted | fixed: caplog asserts tool, `code=internal_error`, exception class |
| IR1-N18 | Nit | contract | PageContent success example removed from markdown | fixed: restored and schema-validated in markdown |
| IR1-N19 | Nit | contract | Compatibility `internal_error` wording conflated provider/kit messages | fixed: table sentence distinguishes provider fixed message from kit-normalized message |
| IR1-N20 | Nit | contract | `exception_class_chain` chain/cycle/truncation untested | fixed: unit test covers cause chain, cycle, 5-limit marker |
| IR1-N21 / failure Nits | Nit | failure | Setup socket cleanup, stop join masking, limit=0 status, gather `BaseException` sibling cancellation, build_app discarded client, malformed selector uses `published_date` not `fetch_status` | fixed socket cleanup/shared deadline/limit=0 slice/longer tests; BaseException gather, discarded test client, and malformed `published_date` (fusion resets `fetch_status`) accepted with rationale |
| IR1-N22 / SCOPE-13 | Nit | scope | Outcome/status cross-field consistency not validated | accepted: plan only requires boundary consistency for extraction states; service producer owns status/outcome consistency and tests pin it |
| IR1-N23 / SCOPE-05 | Nit | scope | Fallback not supporting web untested | fixed by fallback query success test and primary/fallback role assertions; unsupported fallback guard mirrors primary guard |
| IR1-N24 / failure | Nit | failure | Changelog dated 3.0.0 vs Unreleased | accepted: release PR bumps version and dates section per existing 2026-11-17 decision/2.0.0 precedent; owner tags after PR |
| IR1-N25 | Nit | failure | Extraction debug log specific redaction test | accepted: same class-name log change as tested warning path; covered by code review |

All three reviewers completed; all Majors fixed and confirmed by regression tests (three key fixes mutation-checked). Round 2 re-runs all three lenses on the fixed commit per rigorous policy.

## 2026-12-17 · impl-review · phase 01 · round 2 · passed
Diff base `e132a396933c35842b2613ecfd5e6eee0834014a`..`28a57fdfa19eb4e2ac9c152cb2275aed51d63ad6`; fixes committed `5bc9ede`, with the appended tool log test in this review-log commit.

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| IR2-M1 | Major | contract, failure, scope | Timeout-plus-success partial classification had no test that failed if `timeout` were dropped from the failed set | fixed: added `test_timeout_plus_success_is_partial`; mutation check failed without the fix |
| IR2-M2 | Major | contract, failure, scope | Raw engine `result_count` for `success` was only tested at 0/1 | fixed: `test_results_are_limited` asserts raw count 8 with limit 3; mutation check failed without the fix |
| IR2-N1 | Nit | contract | `_validate_envelope` duplicated JSON/markdown envelope checks with fewer assertions | fixed: single helper used by both; markdown examples classified by section heading in `test_tool_contract_markdown_examples_validate` |
| IR2-N2 | Nit | contract | `exception_class_chain` mirrors kit private helper | accepted: kit exposes no public class-name helper; this is a log-name helper, not duplicate error normalization |
| IR2-N3 | Nit | contract | Summary `retrieved_at` single-stamp untested | fixed: summary items assert equal `retrieved_at` |
| IR2-N4 | Nit | contract | Real server thread daemon flag unobserved | fixed: startup test asserts `handle.thread.daemon is True` |
| IR2-N5 | Nit | contract, failure, scope | Teardown error could mask original startup/test error | fixed: `_clients` preserves original exception while still closing sockets; `_stop_http_handles` assigns `should_exit` inside try/finally; sockets close on every path |
| IR2-N6 | Nit | contract | Engine/tool info-log redaction unobserved | fixed: `test_tool_info_logs_redact_query_and_url` + service info-log test; engine log lines are static strings with no query/URL (grep-verified), so no runtime test added |
| IR2-N7 | Nit | contract | Version 3.0.0 unasserted | fixed: discovery test asserts installed `mcp-service-kit` 0.4.1 and `mcp-mixsearch` 3.0.0 |
| IR2-N8 | Nit | contract | Markdown example classifier could let malformed full example validate as summary | fixed: classify by nearest `##` section heading; full/summary/page schemas asserted per section |
| IR2-N9 | Nit | contract, failure, scope | `_search_failure_details` validation could escape the provider handler | fixed: guarded details build returns provider `internal_error`; test raises `SearchExecutionError` with invalid outcome and asserts safe provider envelope |
| IR2-N10 | Nit | contract, failure, scope | `exception_class_chain` follows `__cause__` only, not implicit `__context__` | accepted: docstring and kit behavior use explicit causes; no provider `raise ... from` dependency on implicit context |
| IR2-S1 | Nit | contract, failure, scope | Fallback outcome in `search_failed.details` not exact-asserted | fixed: service test with failing primary+fallback and protocol exact outcome list include `role: fallback` |
| IR2-S2 | Nit | contract, scope | All-rows-dropped (`success` outcome, `empty` status) case untested | fixed: service test asserts `status=empty`, `results=[]`, outcome `success` with raw count 1 |
| IR2-S3 | Nit | contract, scope | Fallback unsupported-for-web guard untested | fixed: `test_unsupported_fallback_is_not_attempted_or_recorded` asserts no call and no fallback outcome |
| IR2-S4 | Nit | scope | Provider error pass-through not exact-asserted over kit | fixed: protocol tests assert exact envelope for `url_not_allowed` and exact fixed message/envelope for `internal_error`, and exact `search_failed` details/outcomes |
| IR2-S5 | Nit | failure, scope | Pre-existing `max_concurrent_requests <= 0` semaphore deadlock and URLGuard cache TTL fail-open | accepted: pre-existing behavior outside this plan and explicitly unchanged (R6/non-goals) |
| IR2-S6 | Nit | contract | Protocol fixture teardown masking original error | fixed: same as IR2-N5; startup failure test still asserts `SystemExit` cause |

All three reviewers completed; all Majors fixed with mutation-checked tests; accepted Nits carry explicit rationale. Round 2 is the final permitted implementation review round (no Blocker or Major remains open), so the phase is impl-reviewed.

## 2026-12-17 · done · phase 01
Phase 01 completed: all 10 tasks ticked, design review round 2 passed, implementation review round 2 passed with all Majors fixed and mutation-checked, real-service and protocol suites pass across eager/dynamic and stdio/Streamable HTTP, manual check recorded in `docs/demos/2026-12-17-structured-search-failure-semantics/README.md`, and full verification (`uv sync --locked`, ruff check/format, mypy, pytest, sync_agents --check) passes.

## 2026-12-17 · ADR review
ADRs in force reviewed: ADR-0001 (fuse parallel engines with RRF), ADR-0002 (Docker image holds the app; tag pins code). Created ADR-0003 (`docs/adrs/0003-structured-search-failure-contract.md`) recording the long-term output-contract decision: explicit engine outcomes and search statuses, `search_failed` for total failure, schema-enforced extraction states, distinct safe provider errors with Service Kit framework normalization, and major-version contract changes with migration guidance. Plan closed.

## 2026-12-17 · independent review · PR #29 · pass with Nits
External fresh-context review of commit `d2d5633` (`1e48ce6..d2d5633`), full report saved at
`docs/reviews/2026-12-17-structured-search-failure-semantics/raw/impl-review-03-all-lenses.md`.
Verdict: Pass with Nits; no Blocker or Major; contract, failure/retry and scope lenses completed;
all accepted items (IR1-N2, IR1-N10, IR1-N22, IR2-N2, IR2-N10, IR2-S5) not reopened.

| ID | Sev | Location | Finding | Resolution |
| --- | --- | --- | --- | --- |
| N1 | Nit | `service.py:_run_engine`, `_extract_content_concurrent` | Engine returning non-list (`None`) crashed `len(results)` outside try; extraction exception whose `__str__` raises escaped the error handler | fixed: validate list inside try and map failures to `error` outcome; guard `str(exc)` with class-name fallback; regression tests `test_engine_returning_non_list_is_error_outcome_not_internal_error` and `test_broken_extraction_exception_str_still_keeps_search_successful` |
| N2 | Nit | `service.py:_run_engine`, docs | Engine-raised `TimeoutError` misreported as provider timeout with misleading log; docs did not define timeout vs library timeouts | fixed: private `_EngineRaisedTimeout` maps engine-raised `TimeoutError` to `error` while provider `wait_for` timeout stays `timeout`; docs define `timeout` as provider per-engine limit and note library/Brave navigation errors; test `test_engine_raising_timeout_error_is_error_not_provider_timeout` |
| N3 | Nit | `docs/tool-contract.md`, examples JSON | Examples omitted DuckDuckGo and used impossible shipped-engine sets; `no_applicable_engine` not explained as custom-engine-only | fixed: examples include DuckDuckGo and coherent engine outcomes; docs state shipped DDGS covers all sources and `no_applicable_engine` requires custom engine sets |
| N4 | Nit | `plan.md` D4/D5 | D5 heading missing, making D5 text part of D4 | fixed: restored `### D5 · Version as 3.0.0 with explicit migration` heading |
| N5 | Nit | `notes.md` D6 | Notes claimed `malformed` used invalid `fetch_status`; harness uses invalid `published_date` (`123`) because fusion resets `fetch_status` | fixed: notes corrected to match the harness and explain why |
| N6 | Nit | `README.md` | Operator-facing README still said failing engines are only skipped and omitted structured status/outcomes/search_failed and contract links | fixed: README documents structured results, `engine_outcomes`, partial/empty/search_failed and links `docs/tool-contract.md`/`docs/compatibility.md` |
| N7 | Nit | `test_contract_doc_examples.py` | Examples checked only with JSON Schema, not pydantic boundary models | fixed: both JSON and markdown success examples now also `model_validate` through `SearchResponse`/`SummaryResponse`/`PageContent` |
| N8 | Nit | `test_contract_doc_examples.py` | Tautological `assert "foo" not in text or True` | fixed: removed |
| N9 | Nit | `test_structured_output.py` | Assertion that non-existent "engine exploded" text was absent could not fail | fixed: asserts exact fixed `search_failed` message and envelope message |
| N10 | Nit | `test_structured_output.py` | Accepted `RuntimeError` in client text for internal_error test | fixed: asserts exact fixed provider `internal_error` message for full and summaries |
| N11 | Nit | `test_service.py` | No regression test for unsupported engine before contributing engines preserving ranking/provenance | fixed: `test_unsupported_engine_first_keeps_fusion_ranking_and_provenance` asserts skipped unsupported engine, ordering, RRF provenance and outcome |
| N12 | Nit | `test_structured_output.py` | `pytest.raises(Exception)` could pass on unrelated failures | fixed: narrowed schema tests to `pydantic.ValidationError` |

All actionable Nits fixed and verified; no findings accepted without change from this review.

## 2026-12-18 · remaining review findings · PR #29 · fixed
Findings supplied by the owner after independent review round 03; raw copy saved at
`docs/reviews/2026-12-17-structured-search-failure-semantics/raw/review-04-remaining-findings.md`.
These findings supersede the earlier R4/D3 decision to preserve raw per-result extraction error text
and add engine response recognition for scraping engines; recorded in `docs/decision-log.md` and
ADR-0004 (supersedes ADR-0003).

| ID | Sev | Location | Finding | Resolution |
| --- | --- | --- | --- | --- |
| R4-F1 | Major | `engines.py` DuckDuckGo HTML and Brave browser | Blocked/anti-bot, malformed or unrecognized upstream pages returned `[]`, which the service could classify as legitimate `empty` | fixed: added `SearchEngineBlockedError`/`SearchEngineUnexpectedResponseError`; DuckDuckGo HTML recognizes `.no-results`/`.result--no-result`/no-results text and blocked selectors/phrases, requires HTTP 200, and rejects malformed `.result` nodes or unknown HTML; Brave browser evaluates `{results, bodyText, blocked}`, recognizes no-results vs blocked vs unexpected and rejects malformed payloads; both raise so `_run_engine` records `error` (partial or `search_failed`). Deterministic tests in `test_engines.py` cover genuine no-match, blocked, unexpected, malformed, non-200, and service integration. |
| R4-F2 | Medium (security) | `service.py`, `schemas.py`, `models.py`, docs | Raw extraction exception messages were exposed in structured responses and Markdown and could contain sensitive URLs/credentials/internal details | fixed: added `ExtractionErrorCode` (`url_not_allowed|fetch_failed|timeout|extraction_failed`) and fixed `EXTRACTION_ERROR_MESSAGES`; `classify_extraction_error` maps exceptions by type; `SearchResult.error_code`/`error` carry stable code + sanitized message; boundary model enforces the fixed pair and rejects raw/unknown messages; Markdown renders only the sanitized message; server logs record `code` + exception class chain only. Tests cover blocked/URL guard, exception types, raw-secret non-disclosure, schema pair validation, protocol stdio/HTTP x eager/dynamic, and docs/examples updated. |
| R4-N1 | Nit | `docs/tool-contract.md`, examples, `docs/compatibility.md`, `CHANGELOG.md`, README | Extraction error code and sanitized-message contract needed docs, examples, migration and changelog updates | fixed: added `error_code` fields/enums to docs/examples, stated engine blocked/malformed recognition and sanitized extraction errors, updated migration guidance and changelog. |
| R4-N2 | Nit | `docs/adrs/` | Changed extraction-error decision from accepted ADR-0003 | fixed: created ADR-0004 superseding ADR-0003 without editing accepted ADR-0003; updated ADR index and decision log. |

## 2026-12-18 · ADR review (post-close)
ADRs in force reviewed: ADR-0001, ADR-0002, ADR-0003. Created ADR-0004
(`docs/adrs/0004-structured-search-failure-and-extraction-errors.md`) superseding ADR-0003 to record
scraping response recognition and stable sanitized extraction error codes/messages.
