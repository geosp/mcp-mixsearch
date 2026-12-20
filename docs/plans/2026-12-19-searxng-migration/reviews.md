# Reviews · Replace native search engines with SearXNG

## 2026-12-19 · design-review · whole plan · round 1 · changes-requested
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| F1 | Major | fresh reader | R3 did not state `fallback` on `search_failed`/error envelopes | fixed: R3/D2 now require `not_configured` on every search response and `search_failed.details` |
| F2 | Major | codebase fit, zoom out | `normalize_url`/duplicate merge lost with `fusion.py`; merge rules undefined | fixed: D1/D8 move `normalize_url` and canonical merge into `row_validation.py` with explicit field/order rules |
| F3 | Major | fresh reader, codebase fit, zoom out | Instruction payload guarantee had no baseline/metric/check | fixed: R5/task 3.1 record byte baselines and require a focused budget test |
| F4 | Major | fresh reader, codebase fit, zoom out | Language/country locale mapping unresolved (`jp`/`kr`/`gb`) | fixed: R2/D3/notes.md#d3 define explicit mapping and cases |
| F5 | Major | codebase fit, zoom out | All-malformed rows could report legitimate `empty`; skipped count had no destination | fixed: SearxngResponse carries raw/malformed counts; R2/R3/D8 map all-invalid rows to `invalid_result` |
| F6 | Major | codebase fit, zoom out | Malformed payload exception/classification/retry unspecified | fixed: client raises `SearchEngineUnexpectedResponseError(upstream_status=...)`; R3/D4/D6/notes define `unexpected_response`, non-retryable, observed status |
| F7 | Major | codebase fit, zoom out | Task order broke config/filters/tests between tasks | fixed: phase tasks 1.1-1.2 additive; 2.1 adds filters; 2.2 performs service refactor/removal/test adaptation atomically |
| F8 | Major | codebase fit, zoom out | ADR supersedence asserted only in Links; no Decision/task | fixed: D9 and task 5.1 write ADR-0006 superseding ADR-0001/0005 with retained rules |
| F9 | Major | zoom out | Unguarded SearXNG client had no redirect policy/lifecycle | fixed: R4/D4/notes set `follow_redirects=False`, injectable client and `aclose()` |
| F10 | Major | zoom out | Single SearXNG dependency had no readiness/health mechanism | fixed: R6/notes add `/healthz` healthcheck and `depends_on: service_healthy`; Risks/Rollout updated |
| F11 | Major | zoom out | Resolving all 29-45 raw rows per request | fixed: D8/notes bound resolution to `limit + 10` ranked lookahead with tests |
| F12 | Major | fresh reader | Search-only blockers/`block_markers` removal undefined | fixed: Terms/What changes distinguish extraction markers kept vs search-only selectors removed |
| F13 | Major | fresh reader | `error_code` classification values unexplained | fixed: D2 lists keyword mapping and fallback code; notes.md#d2 has detail |
| F14 | Major | fresh reader, zoom out | Rollout/rollback order and legacy env restoration missing | fixed: Rollout & rollback now gives order, env retention/restoration and no-data note |
| F15 | Minor | fresh reader, codebase fit | Summary omitted/changed risks, secret requirement and ambiguities | fixed: Summary rewritten to include `SEARXNG_SECRET`, filter/migration and single-dependency risks |
| F16 | Minor | fresh reader, codebase fit, zoom out | Malformed `unresponsive_engines` shapes undefined | fixed: R3/Assumptions/notes fail payload as `unexpected_response`; tests in task 1.2 |
| F17 | Minor | zoom out | Localized reasons fall through English mapping | fixed: Assumptions/notes document best-effort English mapping with `execution_failed`; task 1.2 tests localized reason |
| F18 | Minor | zoom out | `retryable=false` conflicts with contract table | fixed: R7 requires tool-contract/compatibility updates and task 2.2 tests it |
| F19 | Minor | codebase fit | Notes cited nonexistent `test_configuration_docs.py`; omitted contract/extraction tests | fixed: notes test disposition corrected to actual files including `test_contract_doc_examples.py` and `test_extraction_integrity.py` |
| F20 | Minor | codebase fit | Doc checklist could demand rewriting historical records | fixed: task 3.2 scopes checklist to current user-facing docs; historical ADRs/plans/demos untouched |
| F21 | Minor | codebase fit | Retry-bound/no-provider-retry coverage not explicit | fixed: task 2.2 verify requires two-attempt/no-timeout-retry and unresponsive retry tests |
| F22 | Minor | codebase fit | Outcome ordering between SearXNG/unresponsive unspecified | fixed: R3/D2 specify SearXNG first then unresponsive rows in SearXNG order |
| F23 | Minor | codebase fit | Config validation tests omitted timeout/trailing slash | fixed: task 1.1 verify covers trailing slash, invalid URL, zero timeout |
| F24 | Minor | codebase fit, zoom out | Compose/settings guarantees had no automated check | fixed: task 4.1 adds `test_docker_publish.py` assertions for digest/ports/secret/settings/caps/permissions |
| F25 | Minor | codebase fit, zoom out | Host default `localhost:8080` vs private Compose unexplained | fixed: R6/Rollout/notes/docker docs state host runs need independent SearXNG or explicit endpoint/port |
| F26 | Minor | fresh reader | Fallback/retry/no-raw-reason facts repeated, long sentences and multi-rule requirements | fixed: plan trimmed/split where material; D2/R3 scenarios now single-line and ownership split; duplicate detail moved to notes |
| F27 | Minor | fresh reader, codebase fit | `#35` disposition format/location unclear | fixed: R7 defines decision-log/changelog/PR disposition (`Closes #36`, `Related: #35`) |
| F28 | Minor | fresh reader | `all_engines_failed` legacy literal unexplained | fixed: R3 explains it is retained for client compatibility |
| F29 | Nit | fresh reader | MCP Service Kit/ADR-0002/trial engines/Valkey/Granian/UID terms unexplained | fixed: Terms/Links/notes explain them; trial engine list added |
| F30 | Nit | fresh reader | "files are not world-writable"/inspection unspecified | fixed: R6/task 4.1 name SearXNG config ownership, permissions and automated inspection |
| F31 | Nit | codebase fit, zoom out | Base URL userinfo/path and publishedDate empty/non-string unspecified | fixed: D5/notes/task 1.1 and Assumptions define validation/date behavior |
| F32 | Nit | zoom out | Demo PR-link field not in demo format | fixed: task 5.1 records PR link alongside required demo fields |

## 2026-12-19 · design-review · whole plan · round 2 · passed
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (proportional rigor; editorial/low-value items accepted where noted)

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| G1 | Major | fresh reader, codebase fit, zoom out | R3 status precedence and timeout branch contradicted (all-invalid+unresponsive, valid-row timeout) | fixed: R3 split into explicit success/empty, zero-raw+unresponsive -> partial, all-invalid -> search_failed invalid_result, valid-row timeout -> search_failed timeout, endpoint failure, fallback scenarios; notes updated |
| G2 | Major | zoom out | R6 UID-977 ownership unachievable from Git; bind-mount chown could mutate host checkout | fixed: R6/D7/notes/task 4.1 mount `settings.yml` read-only as a single file (not directory), keep host owner unchanged, mode 644/755, verify container readability/ownership live |
| G3 | Minor | fresh reader, codebase fit, zoom out | D2 `all carry retryable=false` ambiguous about primary SearXNG outcome | fixed: D2/notes restrict `retryable=false`/`upstream_status=null` to unresponsive provider rows; SearXNG endpoint keeps observed classification/retryability |
| G4 | Minor | codebase fit, zoom out | Rollout started SearXNG before required `SEARXNG_SECRET` was set | fixed: Rollout & rollback and phase Rollout export/generate secret before Compose, then start SearXNG and set MixSearch base URL |
| G5 | Minor | codebase fit, zoom out | `result_count` pre- vs post-limit semantics undefined vs existing test/doc | fixed: R3/D8/notes define returned unique post-limit count (`== total_results` on success); task 2.2/3.2 test/doc updates named |
| G6 | Minor | codebase fit, zoom out | Base URL tests omitted path-prefix/userinfo/query/fragment/non-http/missing host | fixed: task 1.1/1.2 verify cover all accepted/rejected cases including request URL preserving `/searxng/search` |
| G7 | Minor | codebase fit, zoom out | `_protocol_support.py` and stdio wrappers omitted from test adaptation | fixed: task 2.2 action and notes test disposition include `_protocol_support.py`/`protocol_stdio_*.py` with controlled fake SearXNG seam |
| G8 | Minor | codebase fit, zoom out | Compose tests omitted healthcheck/depends_on/logging/no-Valkey checks | fixed: task 4.1 automated assertions cover `/healthz` healthcheck, `service_healthy`, bounded logging and no Valkey/Redis service/volume |
| G9 | Minor | codebase fit, zoom out | Redirect (3xx) classification only said not followed; 302+JSON could parse as success | fixed: R3/R4/notes/task 1.2 require one-request 302+JSON -> non-retryable `unexpected_response` with observed 302, no Location fetch |
| G10 | Minor | fresh reader, codebase fit, zoom out | No release/version decision for breaking config/behavior migration | fixed: D10/R7/task 3.2 ship 5.0.0 with version/assertion/tool-contract/compatibility/changelog updates; owner tags v5.0.0 |
| G11 | Minor | fresh reader | Existing response contract/instruction/discovery/error-type terms unexplained | fixed: Terms now name schema fields, three tools, dynamic/eager discovery, instructions, existing error type, shared helpers and inherited defaults |
| G12 | Minor | fresh reader | Locale mapping examples omitted other country defaults | fixed: R2 lists country defaults and `else en` fallback; D3/notes aligned |
| G13 | Minor | fresh reader | Instructions content goal/count destination/limit ceiling unclear | fixed: R5/task 3.1 state SearXNG wording goal and byte budget; R2/D8 log counts; R1/Assumptions pin existing `MAX_LIMIT=10` |
| G14 | Minor | fresh reader | ADR-0006 deliverable not tied to requirement/verification | fixed: task 5.1/R7 explicitly write ADR-0006, update ADR README/decision log/AGENTS and verify consistency |
| G15 | Minor | codebase fit, zoom out | Task 1.1 referenced nonexistent task 1.3; legacy config help omission | fixed: task 1.1 references task 2.2; task 2.2 removes legacy config/help; task 3.2 verifies no legacy env names in config help |
| G16 | Minor | codebase fit | Stale-claim checklist could force edits to historical changelog/compatibility/decision-log sections | fixed: task 3.2 scopes check to current sections and explicitly exempts historical entries/ADRs/plans/demos |
| G17 | Minor | fresh reader | Summary omitted retryability nuance and some risks/config details | fixed partially: Summary now says non-retryable degraded outcomes and names new timeout/legacy config substitution; remaining detail lives in requirements (accepted: proportional summary) |
| G18 | Minor | fresh reader, codebase fit | Other editorial points (summary risk list, duplicated facts, rollout note, ADR review wording) | accepted: detail is in requirements/decisions/notes; proportional rigor avoids inflating editorial changes |
| G19 | Nit | codebase fit, zoom out | `notes.md` port 302, pyproject/`__init__`/module docstrings, `no_applicable_engine` legacy note | fixed: notes corrected to 3002; task 2.2/3.2 clean docstrings and document `no_applicable_engine` as retained/unreachable |
| G20 | Nit | zoom out | R6 "existing services untouched" applied to fixed compose names | fixed: R6 scopes untouched guarantee to separate live-verification project/names/port; notes aligned |

## 2026-12-19 · approved · whole plan
Plan and phase 01 approved after design review round 2 passed with all Blocker/Major findings fixed.

## 2026-12-19 · impl-review · phase 01 · round 1 · changes-requested
Diff base: `d0313794e678716d170bc81f96b506809b151bfe` · commit reviewed: `566707abe1b1ef2636356e4fd96bb87e1b502b44`
Reviewers: contract ✅ · failure ✅ · scope ✅

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| I1 | Major | contract, failure, scope | R7/Task 5.1 live verification demo, PR link and AGENTS/plan status absent | fixed: demo `docs/demos/2026-12-19-searxng-migration/README.md` records live separate-project run, versions/digest/config/ownership/observations and PR #38; AGENTS status updated; plan closes after round 2 |
| I2 | Major | contract, failure, scope | Service→SearxngClient config wiring (base URL/path prefix/timeout/client identity/aclose) never exercised with real client | fixed: `test_default_wiring_uses_config_base_url_timeout_and_separate_client` asserts GET `<base>/search`, format=json, timeout extension, distinct clients, hook separation and close; `test_default_searxng_client_is_separate_unguarded_and_no_redirects` covers default constructor |
| I3 | Major | contract, failure, scope | Default SearxngClient trust wiring (`follow_redirects=False`, no guard hook, separate client) not pinned; injected client could follow redirects | fixed: client passes `follow_redirects=False` explicitly to `get()`; default constructor/trust tests added incl. injected `follow_redirects=True` 302 rejection test |
| I4 | Major | scope | Probe budget `[limit]` dropped provider-wrapper rows inside promised `limit+10` lookahead window | fixed: `service.py` uses `probe_budget=[len(candidates)]`; `test_probe_budget_covers_lookahead_window_for_wrapper_urls` covers unsafe early wrappers returning later ranked wrappers |
| I5 | Minor | failure | Production shutdown never calls `aclose()` (kit cleanup is sync/pre-existing); sequential closes could skip remaining resources | fixed closure ordering with `try/finally` + test; accepted: production kit lifecycle hook is pre-existing/out of scope (owner: accept; no production async hook in this phase) |
| I6 | Minor | contract, failure, scope | Retry backoff/Retry-After cap not observable; Retry-After not capped by max retry delay | fixed: delay capped by `retry_max_delay_seconds`; tests assert 0.5s base, 1.25s Retry-After and 5s cap via monkeypatched sleep |
| I7 | Minor | contract, failure, scope | Country default table only partially tested; direct language/country not stripped | fixed: filters strip/lowercase; tests cover all 14 defaults plus whitespace and unknown country |
| I8 | Minor | contract, failure, scope | Client edge behaviors untested (GET method, non-200 2xx, aclose, malformed unresponsive via client) | fixed: assertions/tests added for GET, 201/202/204 unexpected_response with status, closed client, malformed unresponsive upstream status 200 |
| I9 | Minor | contract, failure | All-unsafe rows path lacked direct test | fixed: `test_all_unsafe_rows_fail_as_invalid_result` covers resolver rejecting every row |
| I10 | Minor | contract, failure | Mixed malformed/valid/rejected counts and safe validation log fields unasserted; rejection count/log partition unclear | fixed: log now reports raw/malformed/valid/candidates/resolved/unique/returned/rejected/skipped_beyond_window; `test_mixed_malformed_valid_and_rejected_rows_log_safe_counts` pins counts/reasons and redaction |
| I11 | Minor | contract, failure, scope | Docker tests omitted full trial engine set and no-UWSGI/Granian assertions | fixed: `test_docker_publish.py` asserts full 15-engine trial set enabled, inactive fixes, ahmia/torch disabled, no `UWSGI_*`/`GRANIAN_*` overrides and healthcheck urlopen |
| I12 | Minor | contract, failure, scope | `AGENTS.md` stale during migration | fixed: description/status updated to SearXNG and active plan; closed-plan line updated on plan close |
| I13 | Minor | contract, failure | Contract docs had contradictory `error_code` sentence and "unlisted" wording | fixed: `docs/tool-contract.md`/`docs/compatibility.md` now say malformed/rejected/unsafe and null error_code only for success/empty |
| I14 | Minor | failure, scope | Advertised schema assertions weakened (required fields/enums/malformed outcome) | fixed: `test_advertised_schema_requires_fields_and_rejects_unknown_enums` asserts exact required sets, status/fetch_status/error_code/role/outcome enums, missing-field and malformed outcome rejection |
| I15 | Minor | failure, scope | `follow_redirects=False` only enforced for default client, injected client could follow redirects | fixed: explicit per-request `follow_redirects=False` plus injected-following-client test |
| I16 | Minor | scope | Second retry attempt and total deadline scope untested | fixed: `test_endpoint_second_attempt_is_cut_by_remaining_deadline` asserts elapsed bound, no third call and timeout outcome |
| I17 | Minor | scope | Live full-search test did not assert extraction success | fixed: `test_live.py` asserts a success row with non-empty content/preview and word_count > 0 |
| I18 | Minor | scope | Resolution order with later row finishing first untested | fixed: `test_resolution_preserves_rank_order_when_later_row_finishes_first` added |
| I19 | Minor | failure | Config accepted control characters/trailing colon; malformed URL could fail at request time | fixed: config validation rejects control/non-printable chars and trailing-colon port; tests extended |
| I20 | Nit | contract, failure, scope | Blank publishedDate fallback, unresponsive null handling, URL-null malformed count, engines dedup, engine-name whitespace, dead classifier branches, legacy fixture labels, local test imports, `service_crash` dead branch, FakeResolver duplicate/timeout duplicate tests | fixed: FakeResolver moved to conftest, duplicate timeout test/brittle log assertion/`service_crash` removed, engine names stripped; accepted: blank-date/unresponsive-null/URL-null/engines-dedup/classifier/labels/local-import nits (owner: accept; behavior documented/pinned and tests green) |

## 2026-12-19 · impl-review · phase 01 · round 2 · passed
Diff base: `566707abe1b1ef2636356e4fd96bb87e1b502b44` · commit reviewed: `62f7df29fe3fd0f14aaecf07cbcdb953d83259cf`
Reviewers: contract ✅ · failure ✅ · scope ✅
Result: no Blocker or Major found; all round-2 Minor/Nit fixes are in `ffc8f62` or accepted below.

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| J1 | Minor | contract, scope | Second-attempt deadline test could not distinguish shared deadline from fresh per-attempt timeout | fixed: attempt 1 now consumes part of the deadline before retry; elapsed bound proves shared deadline |
| J2 | Minor | contract, failure, scope | Retry-After-larger-than-deadline premise neutered by zeroed retry delays; Retry-After cap wording stale | fixed: reliability test uses timeout 1 s + retry_max_delay 5 s with monkeypatched sleep asserting no retry; tool-contract/compatibility document 5 s cap + remaining deadline |
| J3 | Minor | contract, scope | Validation log partition fields (`resolved`, `unique`, `returned`, `rejected`, `skipped_beyond_window`) not pinned | fixed: mixed test asserts all fields; lookahead test asserts candidates=15 and skipped_beyond_window=25 |
| J4 | Minor | contract, failure | Docker test forbade all `GRANIAN_*` though Granian settings are allowed by R6/D7 | fixed: test forbids `UWSGI_*` and extra-worker `GRANIAN_WORKERS`, allowing verified Granian tuning |
| J5 | Minor | failure | Config validation accepted C1/zero-width/leading control host chars, causing retried `execution_failed` | fixed: validator rejects Unicode Cc/Cf/Cs before trim; tests cover `\x80`, `\u009f`, `\u200b`, leading/trailing newlines; `httpx.InvalidURL` classified non-retryable |
| J6 | Minor | failure, scope | Nonzero retry delay vs remaining deadline skip path untested | fixed: J2 test covers nonzero capped delay that does not fit remaining deadline, asserting no sleep/retry and preserved rate-limit diagnostic |
| J7 | Minor | scope | Wrapper lookahead test used 12 rows instead of the `limit+10` edge; probe budget dead after bounded slice | fixed: `probe_budget` parameter removed; test uses 20 wrapper rows (first 10 unsafe, ranks 11-15 returned, 16-20 unresolved) |
| J8 | Minor | scope | Service-level 302 through real client not pinned end-to-end | fixed: `test_service_real_client_redirect_is_search_failed_without_following` asserts one request, `unexpected_response`/302 and no Location fetch |
| J9 | Minor | failure, scope | aclose test overwrote original mock client and did not cover middle-close failure; malformed-unresponsive test leaked client; engine-name strip untested | fixed: aclose covers searxng and http failures with original client closed; malformed-unresponsive test closes client; engine-name strip test added |
| J10 | Minor | contract, failure, scope | notes.md stray `X`; log-contract wording; healthcheck test spelling; tool-contract test placement | fixed: stray line removed; log wording aligned; healthcheck spelling assertion removed (live demo covers); placement accepted |
| J11 | Nit | contract, failure, scope | Default-client trust duplicate tests, global asyncio.sleep monkeypatch, blank-date/unresponsive-null/URL-null/engines-dedup/classifier/labels/local imports | accepted: nits; behavior is documented/pinned, tests green; no material risk |

## 2026-12-19 · done · phase 01
Phase 01 closed: checks pass on `ffc8f62` (`ffc8f62` plus final docs commit for plan state), live manual check recorded in `docs/demos/2026-12-19-searxng-migration/README.md`, implementation review round 2 passed with no Blocker or Major open.

## 2026-12-19 · ADR review
Reviewed ADRs in force after this plan: ADR-0002 (Docker image holds the app), ADR-0003 (structured search failure contract), ADR-0006 (SearXNG is the sole search backend; supersedes ADR-0001 and ADR-0005). Created ADR-0006 during plan execution (D9); no additional ADR was needed at close.

## 2026-12-20 · impl-review · phase 01 · focused status refinement · passed
Diff base: `b67443a` · commit reviewed: `cc77f1e` (focused post-approval re-check after the R3/D2 decision-log refinement; one lens per `docs/reviews/README.md`) · report: `docs/reviews/2026-12-19-searxng-migration/raw/impl-review-status-refinement-contract.md`
Reviewer: contract ✅ (1 Major, 1 Minor, 4 Nits; no Blockers)

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| M1 | Major | contract | Focused live MCP status addendum missing and the existing demo's at-limit `partial` observations contradicted refined R3/D2 | fixed: focused isolated live MCP check recorded in `docs/demos/2026-12-19-searxng-migration/README.md` addendum (3/3 at-limit calls `success` with provider error rows retained); original observations annotated as pre-refinement; teardown verified |
| m1 | Minor | contract | Accepted ADR-0006 edited in place | fixed: ADR-0006 restored; ADR-0007 created with refined status semantics and `supersedes: [ADR-0006]`; ADR README updated |
| N1 | Nit | contract | Duplicate `success` clause in README status rules | fixed: README success rule tightened |
| N2 | Nit | contract | Added assertions repeated shared success path protection | fixed: removed the duplicate reliability assertion and trivial `test_service` precondition |
| N3 | Nit | contract | Plan summary omitted below-limit-without-provider-errors `success` | fixed: summary now states below-limit `partial` only with provider errors and `success` without |
| N4 | Nit | contract | Partial example did not state requested limit; no success example with provider errors | fixed: tool-contract example headings state limits and a success-with-retained-provider-errors example was added; contract example tests pass |

Result: reviewer completed; M1 and m1 fixed; no Blocker or Major left open.
