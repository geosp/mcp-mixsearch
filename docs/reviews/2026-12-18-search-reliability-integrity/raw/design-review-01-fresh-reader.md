# Fresh-reader review: search-reliability-integrity plan

Source read: `/home/geo/develop/projects/mcp-mixsearch/docs/plans/2026-12-18-search-reliability-integrity/plan.md` (only file opened).

## From the Summary

The plan fixes a cluster of search and extraction defects seen in issue #30: outages lack actionable diagnostics, URLs are relative or duplicated, snippets get merged, bot walls are reported as success, JSON is wrapped as Markdown, dates are null, and timings are missing. It adds stable per-engine error codes, retryability, upstream status and an always-reported fallback decision, together with bounded retries/deadlines, safe URL validation and redirect resolution, blocked-page classification, content-type-aware extraction, and request IDs with stage-duration logs. It also exposes safe diagnostics in error text for text-only MCP hosts while keeping successful Markdown and partial results intact, and ships the typed contract change as 4.0.0 with migration docs, offline fixtures and a manual live check. The main risk implied by the plan is breaking 3.0.0 consumers that use strict schemas, alongside SSRF risk from redirect resolution; the Summary itself does not name a risk.

## From the whole plan

The plan hardens search reliability, result integrity and diagnostics for issue #30 across ten requirements grouped into three implementation phases. It makes engine failures explicit and machine-readable, bounds retries and fallback decisions, validates and resolves advertised URLs before fusion, preserves honest publication dates, classifies blocked or unusable extraction as errors, routes JSON/text/HTML by content type, correlates every tool call with a request ID and stage durations, renders safe diagnostics in error text for text-only hosts, and releases the result as a breaking 4.0.0 contract with deterministic fixtures, protocol tests and a manual live repeat check. It explicitly avoids bypassing access controls, adding providers or forking `ddgs`, adding cross-request state or a circuit breaker, adding a `content_type` result field, and inferring dates from snippets. The why is the 2026-12-18 incident evidence: 5/11 partial searches, a 9.97 s total failure whose fallback diagnostics were invisible to a text-only agent, 403 bot walls reported as success, six relative links, one merged five-title row, and eight JSON fetches causing trafilatura errors and browser round-trips.

## How the existing system works, per this plan

The deployed 3.0.0 system (with Service Kit 0.4.1, FastMCP 4.1.4, `ddgs` 9.16.1) has `engine_outcomes` without error code, upstream status or retryability, and its fallback object is absent unless a fallback was attempted. Extraction ignores HTTP status and content type, so 403 bot-wall pages can become `fetch_status: "success"`, JSON is wrapped as Markdown and passed to trafilatura and the browser, and HTML extraction uses trafilatura. Search results can contain relative provider redirect links such as `/go/v1/...`, duplicates across engines, and rows where `ddgs` merges several titles/snippets into one URL; dates can be null and publication dates are represented in output, while logs have no request ID or stage timings. An existing `URLGuard` in `features/web_search/url_safety.py` checks scheme and public host on fetch/redirect hops, primaries run concurrently for fusion quality, and error diagnostics from structured output are invisible to MCP hosts that only surface `content[0].text`.

## Summary vs plan

- **Major — Summary vs R4 (and D6):** The Summary lists "null dates" among the defects, implying the plan fixes missing dates, but R4 and D6 explicitly make `published_date` null when the engine provides no date and forbid snippet inference. There is no mechanism to populate dates; the Summary misstates the goal as fixing nulls rather than keeping dates honest.
- **Major — Summary vs What changes/BREAKING and D7:** The Summary calls this a "typed contract change" without stating that it is a breaking change or why 4.0.0 is required (new required fields/enums rejected by strict `additionalProperties: false` clients). The breaking nature and required migration are central to the plan and should appear in the Summary.
- **Nit — Summary diagram vs R1/R3:** The diagram places the fallback decision before URL validate/resolve and RRF, but the fallback decision depends on fused results meeting the limit, which requires post-validation fusion.
- **Nit — Summary scope vs R4/R5/R6:** The Summary says "partial results are preserved" but does not mention that searches/summaries remain under R5, nor the publication-date change at all beyond the word "null dates".

## Sections that could not be paraphrased

None. Every section could be paraphrased well enough to state its intent; unclear references (for example `notes.md#d1`–`#d8`) are listed under unexplained terms and connection gaps rather than blocking comprehension of the sections themselves.

## Unexplained project-specific terms, components or decisions

- **Major — Why, Decisions, Rollout, Links (`notes.md#d1`–`#d8`):** `notes.md` and its anchors are the sole source for rationale, root causes, digest, rejected alternatives and details, but the file is never introduced (no path, title or summary of its contents). The plan repeatedly says "Details: notes.md#dN" without saying where that file lives or what a reader who only has the plan should expect there.
- **Major — D7, Assumptions, R9, Rollout ("Service Kit 0.4.1"):** Service Kit is used as a key dependency with an error normalizer, output validation and dynamic proxy, but its role and relationship to this server are never explained.
- **Major — R1, What changes, RRF diagram ("RRF dedup/fuse", "RRF agreement/provenance"):** The abbreviation RRF and the fusion mechanism are never expanded or explained; `fusion.py` is only listed in Impact. "RRF agreement/provenance retained" presupposes fusion behavior the plan does not describe.
- **Major — R1/R7/R9 ("direct and dynamic `call_tool`", "eager or dynamic discovery", "eager and dynamic protocol clients"):** The eager/direct and dynamic discovery modes are referenced as distinct call paths with different behavior, but neither path is defined.
- **Major — R1/R5/R7 ("provider error details", `search_failed`, `fetch_failed`, `extraction_failed`, `partial`):** The plan defines engine error codes and adds extraction `blocked`, but the extraction error-code vocabulary and the existing failure/partial states are never enumerated. "Provider error details" and `search_failed` details are referenced without describing their envelope.
- **Major — R1, R5, Impact ("both search responses", "three MCP tool success/error contracts", "non-web/unsupported source", "searches/summaries remain"):** The MCP tools are never named. "Both search responses" and "searches/summaries" imply multiple tool types, but the plan does not identify them or explain what "source" and "not_eligible" mean.
- **Nit — Why, Terms, Facts ("FastMCP 4.1.4", "ddgs 9.16.1", "DDGS and DuckDuckGo"):** These are named without saying whether `ddgs` is a library and DuckDuckGo an engine label, which matters in R2's shared-failing-provider scenario.
- **Nit — R3/Assumptions ("supported provider redirects", "supported Brave-provider output"):** "Supported provider" and the provider-to-origin mapping are not listed; only DuckDuckGo `/l/?uddg=` and relative `/go/v1/...` appear.

## Places where the parts do not connect

- **Major — R1 (bullets 3) vs Summary diagram/R3:** The fallback decision is shown before URL validation and RRF in the diagram, yet `not_needed`/`results_at_limit` and the `attempted` outcome require fused, post-dedup results. The diagram gives no path for the decision to observe fusion output.
- **Major — R1/R5/Impact ("both search responses", "three MCP tool contracts"):** The requirements talk about two search responses and three tool contracts without introducing the tools; a reader cannot tell which responses must gain `fallback` and `request_id`.
- **Major — R5 bullet 3 ("HTTP 202 or 429 ... `fetch_failed` or `blocked`"):** The mapping offers two alternatives with no rule for which status gets which code; 202 and 429 are not given deterministic outcomes, so both implementation and test assertions are ambiguous.
- **Major — R5 sentence ("searches/summaries remain"):** This clause relies on tools and behavior never introduced elsewhere; it states a preservation rule with no mechanism or acceptance criterion.
- **Major — R1 bullet 3 ("attempted with the outcome appended"):** Appended to what is not stated; given the surrounding contract it likely means `engine_outcomes`, but the plan never says whether fallback outcomes go in the same list, are labeled differently, or appear on the response.
- **Major — R3/D3 ("canonical duplicates fuse with merged `engines` provenance"):** R3 says duplicates are canonicalized before RRF, while this bullet says duplicates fuse with merged provenance; the mechanism that merges engine labels without double-counting in RRF is not described, and "configured order" for labels is only asserted, not defined.
- **Major — R7 ("success payloads and provider error details") vs D5:** R7 requires `request_id` in success payloads and provider error details, but does not state whether extraction error responses (which may not go through the provider error envelope) also carry it; What changes only adds `request_id` to search responses and `PageContent`, leaving extraction error paths unspecified.
- **Major — R10 ("verified build link", "repeated original queries where safe"):** The manual check requires a "verified build link" and safe query repetition, but no artifact, location, safety criterion or verification method is introduced in the plan.
- **Nit — R9 ("no kit defect is expected") vs D7/R9 bullet:** "No kit defect is expected" is an assumption, while R9 still requires protocol tests confirming Service Kit behavior; no concrete fallback path is described if the assumption fails other than linking a kit issue.
- **Nit — R2/Assumptions ("provider-owned defaults", "deterministic clocks/fakes"):** Retry constants and test clocks are declared as defaults/fakes with no values, configuration location or fake/clock mechanism described.

## Readability

- **Major — R1 bullet 3:** One bullet packs four `Given/When/Then` rules separated by semicolons (`not_needed`, `not_eligible`, `not_configured`, `attempted`) into one sentence, requiring rereading to match status to trigger.
- **Major — R5, R6, R7, R9, R10 requirement sentences:** Each opening requirement sentence states several independent rules in one long sentence (status/content-type/JSON/text/truncation; unique ID/payload/logs/redaction; schema/docs/fixtures/protocols/kit), making individual acceptance conditions hard to isolate.
- **Nit — Summary, Why and What changes long sentences:** The Summary paragraph and the `What changes` bullets contain sentences over about 40 words (for example the Summary sentence listing diagnostics and the R7 sentence listing logs and redaction exclusions).
- **Nit — R5 bullet 3:** The phrase "`fetch_failed` or `blocked`" required rereading because the requirement does not disambiguate the two codes.
- **Nit — Summary diagram:** The indentation and `└─►` branch make extraction appear to reconnect to the tool call rather than to result URLs, so the flow had to be read twice.
- **Nit — Repeated facts:** "Bounded retries/deadlines inside deadline" appears in the Summary, What changes, R2 and D2; "RRF agreement/provenance retained" appears in Non-goals and D2; "never infer dates from snippets" appears in R4 and D6; "JSON/text never sent to trafilatura/browser" appears in R6 and D4. Each repetition is a light nit, not conflicting.
- **Nit — R4 bullet 2:** "first available engine date is preserved" depends on engine ordering, which is not defined in the plan, so the priority rule is ambiguous.
