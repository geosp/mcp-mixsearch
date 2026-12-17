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
