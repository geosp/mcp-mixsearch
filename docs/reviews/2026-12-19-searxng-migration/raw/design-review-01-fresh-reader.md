# Design review 01 — fresh reader

## From the Summary

The change replaces MixSearch's current multi-engine search layer — Brave API, DDGS and DuckDuckGo scrapers queried in parallel, fused with reciprocal rank fusion, with browser-scraping fallback — with a single async SearXNG client configured by `SEARXNG_BASE_URL`, mapping SearXNG results and unresponsive-provider data into the existing typed response contract. It keeps MCP Service Kit, discovery, authentication, content extraction, URL safety and diagnostics, removes the legacy search stack, and adds a minimal pinned private SearXNG Compose service. The stated reason is that issue #36's trial found SearXNG reliable and fast without API keys while it already performs provider integration, aggregation, ranking, deduplication and health handling. The Summary names two main risks: changed upstream filtering and a breaking deployment/config migration.

## From the whole plan

The plan replaces the native search engine layer with one `httpx`-based SearXNG client that calls `<SEARXNG_BASE_URL>/search?format=json`, maps filters to SearXNG's native parameters, preserves SearXNG ordering/attribution/dates, and fits `unresponsive_engines` into the existing `engine_outcomes`/`status` response contract so degraded upstreams report `partial` while endpoint failures report `search_failed`. It keeps URL safety, provider-wrapper resolution, content extraction and tool names/arguments/schemas intact, removes the legacy DDGS/Brave/DuckDuckGo engine layer, RRF fusion, browser fallback and their configuration/dependencies/tests, and adds a pinned private SearXNG service in Compose with `SEARXNG_SECRET` supplied from the environment. It also requires documentation migration notes and live verification. The reason is to stop maintaining two search architectures that duplicate SearXNG's provider integration, ranking, deduplication and health handling while raising outbound traffic, latency and maintenance burden, as shown by issue #36's feasibility trial.

## How the existing system works, per this plan

MixSearch currently queries the Brave API, DDGS and DuckDuckGo scrapers in parallel, combines their results through reciprocal rank fusion, and falls back to browser scraping when search fails. It maintains parallel queries, browser fallback, wrapper/retry handling, RRF fusion and DDGS dependencies. Its response contract already includes typed models in `schemas.py`, `SearchResult`, `engine_outcomes`, `error_code` values, status values, `fallback`, row validation, diagnostics, and a guarded URL resolver plus `URLGuard` in `url_safety.py` for result URLs and extraction requests. It also keeps MCP Service Kit, dynamic discovery, authentication and content extraction, and has legacy DDGS fixes tracked in issue #35. ADR-0001 documents the current parallel-engine/RRF architecture.

## Summary vs plan

- **Major — Summary vs R3 (fallback guarantee):** The Summary says "fallback is always `not_configured`", but R3 only requires `fallback={engine:null,status:"not_configured",reason:"no_fallback_engine"}` "given any successful search". The plan does not state what `fallback` must be on `search_failed`/error envelopes. A reader could implement an unconditional fallback value or leave failure-path behavior undefined, which is a public-contract ambiguity.
- **Minor — Summary vs Risks:** The Summary names only "changed upstream filtering" and "a breaking deployment/config migration" as "Main risks", presented as the risk set. The Risks section also lists bind-mount ownership/UID 977 permissions, lockfile/dependency removal, and SearXNG availability as a single point of failure. Omitting the availability/SPOF and permission risks from the Summary understates operational risk, though the full plan documents them.
- **Minor — Summary vs R6:** The Summary mentions a "minimal pinned private SearXNG Compose service" but omits that the service requires `SEARXNG_SECRET` from the environment, has the JSON API enabled, and must leave existing running services untouched. The secret requirement is a step operators need to perform as part of the breaking config migration.
- **Nit — Summary vs Why:** The Summary includes "no API keys" in a parenthetical that also reports baseline timing, making it unclear whether "no API keys" describes SearXNG or the previous system; the plan's Why section does not repeat this claim.
- **No contradiction found** on removing the legacy stack, mapping results into the existing contract, preserving URL safety/extraction, or adding the pinned private service; those match the rest of the plan.

## Sections I couldn't paraphrase

No findings. Every section (Summary, Why, What changes, Non-goals, Terms, Requirements R1–R7, Decisions D1–D7, Assumptions, Risks, Rollout & rollback, Open questions, Impact, Links, Phases, Decision log) could be paraphrased.

## Unexplained project-specific terms, components or decisions

- **Major — What changes / Impact (`search-only blockers` and `block_markers`):** "search-only blockers ... are removed" in What changes, while Impact says `block_markers` is edited. Neither "search-only blockers" nor `block_markers` is defined. A reader cannot tell what is removed, what remains in `block_markers`, or whether removing blockers breaks URL/content blocking behavior.
- **Major — R3 / D2 / Assumptions (`error_code` mapping and "classified SearXNG outcome"):** The plan repeatedly says unresponsive reasons map conservatively to "existing `error_code` values" and that the SearXNG outcome is "classified", but it never lists the allowed values, the mapping from SearXNG reasons to codes, or the classification rule. Only the default `execution_failed` is named. A builder must import details from `schemas.py` and other code not stated in the plan, and could map reasons to the wrong public error code.
- **Minor — Summary (`MCP Service Kit`):** Named as something kept, but never described or linked; a fresh reader does not know what it covers or why preserving it matters.
- **Minor — Rollout & rollback (`ADR-0002`):** "Merging to `main` moves floating images per ADR-0002" relies on an unexplained decision that is not linked in Links (only ADR-0001 and ADR-0005 are linked), and it is unclear which images are floating when R6 pins the image.
- **Minor — Non-goals / R6 / Assumptions (`trial engines`, `trial provider set`, "inheritance defaults and the trial list"):** The actual trial engine list and inheritance defaults are only in issue #36/notes.md, not in the plan; only startpage, mojeek, github code and Yahoo `yh` appear later, without stating whether that is the complete set.
- **Minor — R6 / D7 / Assumptions (`inactive:false` fixes, Granian worker settings, `UWSGI_*`, UID 977):** These are named as required but not explained: what "fixes" means, which settings match the image, and why UID 977/permissions matter are only in notes.md#d7.
- **Minor — Non-goals / R6 / D7 (`Valkey`):** Listed as something not to add but never explained (e.g., why SearXNG might need a datastore or what it provides).
- **Minor — R5 (`tool instructions` and "model instruction payload"):** The plan assumes knowledge of what tool instructions are, where they live, and how "instruction payload" is measured (characters? tokens?), yet sets a no-increase requirement on it.
- **Minor — Impact (`row_validation`, `observability`, `block_markers`, `instructions`, `dynamic discovery`):** Module or feature names appear as edit targets without any description of their role; `block_markers` additionally conflicts with the removal statement above.
- **Minor — R7 / Rollout ("disposition in docs/PR", issue #35):** The required disposition format, location, and owner of the #35 decision are not defined beyond "docs/PR".
- **Minor — R3 / D2 (`all_engines_failed`):** The plan requires `details.reason="all_engines_failed"` even though the legacy multi-engine layer is removed, but never explains that this legacy string is intentionally kept for client compatibility instead of being renamed.
- **Nit — R6 / Risks (`files are not world-writable`, "when inspected"):** Which files are meant (bind-mounted SearXNG settings? Compose files?) and what inspection means are not stated.

## Places where the parts don't connect

- **Major — R2 (language/country mapping):** The requirement says "Given `language` and/or `country`, when mapped, then SearXNG receives a valid `language` locale (`en`, `en-US`, `pt-BR`)", while also saying docs must state there is no separate country parameter. It never defines how `country` maps to a locale, especially when `language` is absent or when both are supplied and conflict. A builder must invent the mapping, risking wrong filtered results.
- **Major — R1 vs D1 (deduplication):** R1 says ordering is kept "after safety resolution/dedup", and D1 removes `fusion.py`/RRF while stating SearXNG "already ranks/deduplicates". No surviving dedup rule, key, or mechanism is introduced; if dedup lived in the removed fusion layer, R1's parenthetical refers to behavior with no implementation, and duplicates/order could differ from the contract.
- **Major — R5 vs R7 (instruction payload guarantee):** R5 requires updated tool instructions "without increasing model instruction payload", but no baseline, metric, or acceptance check is defined and R7 lists only project checks plus a live Compose/MCP smoke test. Guarantee at risk: agent-visible tool instructions grow beyond their current size; plausible failure: rewritten provenance text lengthens the instructions; existing tests: the plan cites none for instruction payload and says only generic checks run; smallest check: measure and assert rendered tool-instruction character or token length against the current baseline.
- **Major — Rollout & rollback (legacy config removal vs rollback):** Rollout tells operators to remove legacy settings (`BRAVE_API_KEY`, `DDGS_BACKEND`, legacy timeout config) and set `SEARXNG_*`; rollback says "reverts the PR/image/Compose", but reverting the image does not restore the removed deployment secrets/config. The rollback procedure lacks the step to restore legacy env/secrets, so an operational rollback could leave the older release unable to search.
- **Major — Risks (single point of failure mitigation):** "SearXNG availability is a single point of failure -> diagnostics/health + rollback" states health as a mitigation, but no requirement introduces a health check or health mechanism, and Non-goals excludes "adding provider-health state". A risk mitigation is named with no corresponding mechanism, leaving the SPOF guarantee unverifiable.
- **Minor — R2 (skipped/counted malformed rows):** "malformed rows are skipped/counted while valid rows survive" introduces a count with no output field, diagnostic location, or status effect described. Either the count is unused or its destination is left to the implementation.
- **Minor — R2 (recency buckets):** "`time_range=day|week|month|year` follows existing buckets" does not state the bucket boundaries; the mapping depends on existing code not described in the plan, so a reader cannot check the contract from the plan.
- **Minor — R6 / D7 (trial settings):** R6 acceptance requires "trial settings are kept with `inactive:false` fixes" and D7 requires the trial setup with "verified fixes", but the actual trial settings and engine list live in notes.md/issue #36. The requirement depends on details the plan says are elsewhere, so the plan alone cannot verify what is preserved.
- **Minor — R7 (issue #35 disposition):** "#35 stays open until replacement behavior is verified with disposition in docs/PR" does not define what the disposition must contain or where in docs it is recorded; the only verification mechanism named is the smoke test in `docs/demos/2026-12-19-searxng-migration/`.
- **Nit — R6 (inspection requirement):** "when inspected" for image pin, JSON API, settings, Granian and permissions has no inspection command or automated check, making the acceptance criterion dependent on unspecified manual review.

## Readability

- **Minor — sentences over about 40 words:** Summary sentence 3 (the semicolon chain "Replace the engine layer ... remove the legacy DDGS/Brave/DuckDuckGo search stack"); R1 bullet 2 (order, `engines`, `published_date`, retrieval timestamps and `request_id` in one sentence); R3 bullet 4 (failure conditions, error envelope, reason, classification, `upstream_status`, retry bound and unresponsive-provider rules in one sentence); R6 bullet 2 (digest pin, JSON API, trial settings, Granian/UWSGI, permissions and no Valkey in one sentence). Split these, especially R3 bullet 4 and R6 bullet 2, which pack multiple independent rules.
- **Minor — sentences requiring rereading:**
  - Summary: "at about 1 s (9/10 at 4.7 s before, no API keys)" — ambiguous what "no API keys" modifies and what the baseline timing measured.
  - Why: "Two architectures duplicate work SearXNG already does" — unclear which two architectures are meant (MixSearch's engine layer and SearXNG).
  - R2: "`recency_days` ... follows existing buckets" — buckets are undefined in the plan.
  - R2 language/country sentence — unclear how a country becomes a language locale.
  - R3: "classified SearXNG outcome" and "all-invalid-rows failure" — classification and the all-invalid distinction are not defined.
  - R5: "search-only blockers" — undefined.
  - R6: "`inactive:false` fixes", "Granian worker settings match the image (no `UWSGI_*`)", and "files are not world-writable" — which files and which settings are unclear.
  - Assumptions: "localized fixed buckets, optionally prefixed `Suspended: `" and "active shortcuts have no duplicates including Yahoo `yh`" — cryptic without the trial notes.
  - Rollout: "Merging to `main` moves floating images per ADR-0002" — depends on details not in the file.
- **Minor — same fact stated twice (or more):**
  - Fallback is `not_configured`: Summary, R3 bullet 5, D2.
  - Unresponsive providers get `retryable=false`, `upstream_status=null`, no raw reasons/counts: R3 bullet 4, D2, Assumptions (partly).
  - Endpoint retries are bounded to two non-timeout attempts: R3 bullet 4, D6.
  - Removal of engines/RRF/browser fallback: Summary, Why, What changes, D1, R5.
  - SearXNG is private/no host port/no Valkey: What changes, Non-goals, R6, D7.
  - Issue #35 stays open until replacement verification: R7, Rollout.
  - No world-writable files: R6, Risks.
- **Minor — requirements holding more than one rule:**
  - R1 bullet 2: preserve order after resolution/dedup; derive `engines`; map `published_date` verbatim or null; keep timestamps and `request_id` MixSearch-generated.
  - R2 bullet 3: map language/country; require valid locale; omit invalid values; document no country parameter and varying engine support.
  - R3 bullet 4: define failure conditions; error envelope and `details.reason`; SearXNG outcome classification; observed `upstream_status`; bounded two-attempt retry; no upstream-provider retries or invented status/count.
  - R4 bullet 1: resolver validates/resolves; drops private/loopback/link-local/malformed targets.
  - R6 bullet 1: base URL fixed to `http://searxng:8080`; no published host port; `SEARXNG_SECRET` required from env.
  - R6 bullet 2: digest pin; JSON API enabled; trial settings with `inactive:false`; Granian/UWSGI settings; non-world-writable files; no Valkey.
  - R6 bullet 3: existing services untouched; no secret committed.
  - D7: image/config source, JSON API, trial engines, `inactive:false`, Granian env, private networking, secret from env — one sentence covering many acceptance points.
- **Nit — wording:** "Two architectures duplicate work SearXNG already does" reads awkwardly (duplicate each other's work); "no API keys" is a dangling fragment; "not world-writable" in R6 should name the files.
