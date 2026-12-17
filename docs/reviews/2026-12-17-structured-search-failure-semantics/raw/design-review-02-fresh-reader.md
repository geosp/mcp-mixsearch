# Fresh-reader design review

Reviewed revision: `39952dad5a1ec7821865be4094b10e69f4c0bcfa` of `docs/plans/2026-12-17-structured-search-failure-semantics/plan.md`.

## From the Summary

The plan changes the search tools’ contract so clients can distinguish an outage or skipped extraction from a real no-result search. It records primary and attempted fallback engine outcomes, returns a structured `search_failed` error when no applicable engine succeeds, publishes explicit partial and empty statuses, and turns full-search extraction into four validated states while preserving per-result extraction errors. It also gives distinct safe error codes, uses Service Kit v0.4.1 for framework normalization, makes the protocol fixture deterministic with a real service, and releases the breaking change as 3.0.0 with migration guidance. The main risk is that existing automated consumers must adopt a breaking response and error contract, including newly required fields and changed statuses.

## From the whole plan

The plan reworks MixSearch’s search response and error semantics while preserving existing ranking, fusion, URL safety, discovery behavior, and Markdown output. The two search tools will expose ordered primary and fallback engine outcomes with explicit success, empty, error, timeout, and unsupported states; exhausted or non-applicable engines become a structured `search_failed` error, non-error searches expose `success`, `partial`, or `empty`, and full-search results get four extraction states enforced by the advertised schema and boundary model. Execution failures are separated from internal bugs and framework errors, Service Kit v0.4.1 is pinned for framework error normalization, the protocol fixture is replaced by a deterministic real-service harness, and the breaking contract ships as 3.0.0 with migration documentation. The purpose is to stop consumers such as `mx-knowledge` from caching an outage as a negative result or treating skipped extraction as successful extraction.

## How the existing system works, per this plan

Currently an all-engine failure can return `status: "success"` with zero results, so consumers cannot distinguish an outage from a valid no-match search. The tool also maps response-building bugs to `search_failed` while echoing raw exception text, and `status` and `fetch_status` are unrestricted strings rather than controlled vocabularies. When `include_content=False`, the current behavior reports `fetch_status: "success"`, conflating skipped extraction with successful extraction. The protocol fixture starts servers on ephemeral ports and relies on fixed teardown sleeps, causing a port race and flaky teardown. The existing response also has no per-engine outcome record to explain failures, timeouts, or unsupported engines.

## Summary vs plan

- **Major** — The Summary omits the `unsupported` outcome rule: engines that do not support the requested source are recorded `unsupported`, never called, and excluded from success/failure counts, which is essential to understanding “applicable engine” and the outcome list.
- **Nit** — “Every attempted fallback engine” implies multiple fallbacks, whereas the plan describes one conditional fallback for `web` searches below `limit`.
- **Nit** — “Schema-enforced” extraction states blurs that the advertised JSON Schema enforces only the `fetch_status` enum while boundary-model construction enforces cross-field consistency.
- **Nit** — The Summary omits the single-page `url_not_allowed` safe-domain-reason mapping and says nothing about migration being documentation-only with no deployed adapter.
- **Nit** — The Summary presents migration as if existing consumers need it, while the plan says no `mx-knowledge` adapter exists yet and there is no live old consumer to keep.

## Sections I couldn't paraphrase

None. No Blocker findings.

## Project-specific terms/components/decisions used but never explained

- **Major** — `FastMCP` and its middleware chain are named as the origin of framework errors and as the place Service Kit normalization applies, but the plan never explains FastMCP’s role in this provider or how the middleware is wired.
- **Major** — The “URL guard” is central to single-page validation and `url_not_allowed` reasons, but it is never introduced or located, so a reader cannot tell whether it is a module, wrapper, or dependency.
- **Nit** — `WebSearchService` is described only as the “real service”; its responsibilities, interface, and existing engine/extractor seams are not explained.
- **Nit** — `SearchResponse` and `SummaryResponse` are introduced as names only in D2, without explaining their relationship to the tools or the rest of the response contract.
- **Nit** — `total_results` appears in R3 without being defined or linked to the fused result list.
- **Nit** — `include_content` is used as the extraction toggle but never defined as an input parameter.
- **Nit** — `outputSchema` and `structuredContent` appear inside the “Boundary model” definition but are not explained.
- **Nit** — “Markdown output” is required to remain unchanged in R6, but the plan never explains whether it is a content block, a fallback field, or a separate output path.

## Places where the parts don't connect

- **Major** — R5 and R7 rely on Service Kit v0.4.1’s outermost middleware to normalize framework errors, but no step describes installing, configuring, or proving that middleware is in the provider’s request path; pinning the dependency is treated as sufficient.
- **Major** — R8 requires internal-error and boundary/formatting-error scenarios over both transports, but D6 only provides controlled engines and an extractor; engine and extractor exceptions map to engine or extraction errors, and no mechanism is given for triggering unexpected service, formatting, or boundary-model exceptions.
- **Major** — R4 says the advertised JSON Schema rejects any `fetch_status` outside the enum, while D3 says the boundary builder silently defaults a missing or omitted `fetch_status` to `not_requested`; the plan never states whether `fetch_status` is required in the advertised schema or whether missing values must be rejected at the wire boundary.
- **Major** — R5 says “Error content and structured errors omit raw exception text...” broadly, which conflicts with R4 and the Assumptions preserving a result’s actual extraction error text; only the Assumptions scope redaction to tool-level errors and logs.
- **Major** — R5 and the Assumptions require removing resolver/OS text from `url_not_allowed` messages, but the Non-goals exclude changes to URL safety guards and no step says where that message is built or changed.
- **Major** — D5 and Rollout refer to a pinned 2.0.0 provider tag/deployment that keeps running until migration, while the Assumptions say 2.0.0 has no published git tag and the latest release is v1.1.0; the plan never reconciles what tag current deployments actually pin.
- **Nit** — R9 requires documented success and error examples to be validated by tests, but no decision or phase says how those examples are extracted from docs or fed into schema validation.
- **Nit** — The Summary and What changes allow engines/extractor to be “assigned after construction or injected through the test harness”, while D6 specifies only assignment on the service instance with no constructor change and never defines the harness-injection alternative.

## Readability

- **Major** — R5 opens with a roughly 46-word semicolon chain carrying five distinct error-mapping rules; splitting it by error class would make each rule independently checkable.
- **Major** — The Rollout sentence beginning “Because this is a breaking contract...” is roughly 51 words and places “there is no live old consumer to keep” beside migration instructions; it needs splitting and plainer wording.
- **Nit** — The Summary’s second sentence is roughly 42 words and packs four separate changes into one statement.
- **Nit** — R1’s first sentence is roughly 42 words and combines primary ordering, fallback placement, and `result_count` rules.
- **Nit** — D3’s first sentence is roughly 44 words and combines the enum, `include_content=False`, extraction outcomes, builder defaults, and validation rules.
- **Nit** — D4’s first sentence is roughly 44 words and combines service/tool mapping, internal errors, URL errors, and framework errors.
- **Nit** — D6’s first sentence is roughly 41 words and mixes socket setup, threading, service wiring, and test scenarios.
- **Nit** — The “Boundary model” and “Discovery modes” definitions use dense nested parentheticals and inline slash-separated names that require a reread.
- **Nit** — R1, R3, R4, and R8 each combine multiple independently testable rules in one requirement, such as ordering plus fallback plus counts, or real-service scenarios plus fixture startup determinism.
- **Nit** — “No `mx-knowledge` adapter exists” is restated in Terms, D5, Assumptions, and Rollout; similarly, `search_failed` mapping, extraction states, and fixture determinism are repeated across Summary, What changes, requirements, and decisions in different words.
