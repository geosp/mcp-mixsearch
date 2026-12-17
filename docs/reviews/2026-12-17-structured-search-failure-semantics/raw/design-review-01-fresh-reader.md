## From the Summary

The plan makes search failures and extraction outcomes machine-readable: every engine attempt is recorded, total failure becomes a structured `search_failed` error, partial and empty searches get explicit statuses, and extraction states are schema-enforced. It also separates safe error codes for service failures versus response-building bugs and reuses Service Kit v0.4.1 for framework error normalization. The change is needed because automated consumers currently cannot distinguish an outage from a valid no-match or skipped extraction from successful extraction. The main risk is the breaking contract change, so it is versioned as 3.0.0 with migration guidance for consumers.

## From the whole plan

The plan adds per-engine outcomes, explicit response statuses (`success`, `partial`, `empty`), structured search failures, and four schema-enforced extraction states (`not_requested`, `success`, `empty`, `error`) so consumers can distinguish outages, no-match results, partial results, and skipped or failed extraction. It also distinguishes domain search execution failures from internal bugs, reuses Service Kit v0.4.1 for framework error envelopes, hardens the protocol test fixture, and publishes the breaking change as 3.0.0 with migration documentation. This addresses gaps reported in issue #28, including misleading success on all-engine failure, unsafe error leakage, unrestricted status strings, wrong extraction status when content is skipped, and flaky protocol tests. The motivation is that `mx-knowledge` must not cache an outage as a negative result or treat skipped extraction as fetched content.

## How the existing system works, per this plan

According to the plan, the current system returns `status: "success"` with zero results when every engine fails, so callers cannot distinguish an outage from a genuine no-match. Response-building bugs are currently mapped to `search_failed` and raw exception text is echoed, while `status` and `fetch_status` are unrestricted strings. When `include_content=False`, the current system reports `fetch_status: "success"`, and full-search items do not have schema-enforced extraction-state/content combinations. Existing search ranking, fusion, provenance, engine dates, URL safety, discovery defaults, and successful Markdown output are expected to remain unchanged. The protocol fixture currently has a port race and fixed teardown sleeps, and its tests do not drive a real `WebSearchService` across the full contract matrix.

## Summary vs plan

- **Major — Summary; R1; What changes:** The Summary says the plan records each primary and fallback engine *attempt*, but R1 requires every configured primary to appear even when it is unsupported, while also saying unsupported engines are not called. An uncalled engine is not an attempt, so the Summary's wording implies a different outcome set than the plan defines.
- **Major — Summary; R4; D3; Assumptions:** The Summary presents the new error codes as safe and does not mention that per-result extraction error strings are intentionally preserved. The plan explicitly preserves actual extraction error text in result items and limits redaction to tool-level exception messages, tracebacks, and diagnostics. A security-oriented reader could be misled by the Summary.
- **Major — Summary; R8; D6:** The Summary omits the protocol-fixture rework entirely, even though R8 and D6 make deterministic startup/teardown and real-service protocol coverage a required part of the change. The Summary therefore understates the scope of the work.
- **Nit — Summary; What changes:** The Summary says the contract change is breaking but does not identify that the Service Kit framework-error envelopes themselves change the consumer-facing contract, not just the provider's own status and extraction vocabularies.

## Sections I couldn't paraphrase

None. Every section and requirement was understandable from this file alone; no Blocker.

## Unexplained project-specific terms, components or decisions

- **Major — What changes / Non-goals / D1 / Risks:** `RRF scoring` is used as a load-bearing part of the fusion-order risk but is never expanded or explained.
- **Major — Why / What changes / Assumptions / Links:** `mx-knowledge` is treated as the key downstream consumer, but the plan never explains what it is or how it relates to MixSearch beyond being an external repository with no adapter yet.
- **Major — R6; R8:** Dynamic discovery, eager discovery, and `MCP_TOOL_DISCOVERY` are used as contract-preservation requirements but the discovery modes are never explained.
- **Major — Impact; R2; R5:** The plan refers to “both search tools” and “three MCP tools” without naming them or explaining which tools receive the new response/error contract.
- **Nit — D1:** `notes.md#d1` is cited as the detail for Decision D1, but no `notes.md` is identified or linked in this plan.

## Places where the parts don't connect

- **Major — R2; R3; R5; Impact:** Requirements cover “both search tools,” R5 introduces single-page URL behavior and `url_not_allowed`, and Impact says “the three MCP tools,” but the plan never names the tools or states which requirements apply to the third tool. The scope of the error and extraction contract is therefore incomplete.
- **Major — R1; R2; D2:** The outcome record requires a `role`, and R1 specifies `role: "fallback"` for fallback attempts, but the role value for configured primary engines is never stated. The contract vocabulary is therefore incomplete for required outcome records.
- **Major — R1; R3:** Fallback engines are central to outcomes and partial results, but the plan never introduces how fallback selection or triggering works, when a fallback counts as “attempted,” or how fallback ordering relates to configured-order primary outcomes.
- **Major — Rollout & rollback; R9; D5:** The rollout says to deploy the provider before consumers adopt new codes, yet the release is explicitly breaking and migration is documentation-only. The plan does not explain how old or pinned consumers tolerate the new statuses, required fields, all-failure `search_failed` error, and Service Kit error envelopes when the provider is deployed first.
- **Major — R2; R5; D4:** Provider error results are required to carry a code, safe message, and details, but the plan never states whether error results also satisfy the advertised success boundary model or which fields a provider-originated error envelope must contain. R7 says the normalizer passes provider error results through unchanged, leaving that envelope shape dependent on unspecified external behavior.
- **Nit — R1; D1:** `result_count` is described as the raw result count, but the plan does not state whether failed, timed-out, and unsupported engines report `0` or whether only successful engines report counts.
