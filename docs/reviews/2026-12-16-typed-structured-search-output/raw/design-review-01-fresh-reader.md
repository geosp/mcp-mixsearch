## Review · fresh reader · round 1

## From the Summary

The plan gives each of the three search MCP tools a typed `outputSchema` plus a machine-readable `structuredContent` payload that sits alongside the Markdown they already emit, so a downstream program (named later as `mx-knowledge`) can read results without an LLM parsing prose. It gets there by first upgrading the shared "Service Kit" dependency from a pinned v0.2.1 to a contract release v0.4.0, which adds server-side output validation and switches tool discovery to dynamic-by-default. The main risk is that this dependency jump changes discovery behavior and turns malformed typed output into a hard error, so every existing test and client path has to be re-checked in both eager and dynamic modes before the new typed models are layered on.

## From the whole plan

The plan replaces hand-built Markdown-only returns from the three search tools with a typed pydantic "boundary model" per tool, so FastMCP advertises an `outputSchema` and clients receive a `structuredContent` object, while the original Markdown text is returned byte-for-byte unchanged from the same object. It is motivated by a downstream consumer (`mx-knowledge#9`) that needs to ingest, dedupe and preserve provenance without parsing formatted text. To support this the plan first upgrades the Service Kit (v0.2.1 → v0.4.0), which introduces output validation and a breaking discovery-default change, then splits publication date from retrieval time, and wraps tool-level failures in a structured error envelope. Work is sequenced into three phases: the kit upgrade alone, the typed output, then docs/protocol compliance.

## How the existing system works, per this plan

Today `features/web_search/tool.py` declares each tool as returning `str` and hand-builds Markdown, so any consumer must parse prose (the plan says an LLM). Failures today use a text-only `ToolError`, and there is a single conflated timestamp that the plan later splits into `published_date`/`retrieved_at`. The repo pins Service Kit v0.2.1, which the plan says predates output validation and predates the discovery-default change — implying the current discovery default is eager (full catalog via `tools/list`). `full_content`, `content_preview`, `word_count` and a `fetch_status` string already exist as internal result metadata that the plan only newly surfaces.

## Summary vs plan

- **Major — Summary, opening sentence.** The Summary frames the BREAKING nature as merely "flips the discovery default," but the body (What changes / D5 / R8) states clients that read the full catalog must migrate to `search_tools`→`call_tool` or set `MCP_TOOL_DISCOVERY=eager`. That client migration is the user-visible consequence of the risk and is absent from the Summary.
- **Major — Summary, main-risk sentence.** The Summary says "every existing test and client path must be re-checked," but the plan's actual mechanism (Risks, Rollout) is narrower and sequenced: land the kit upgrade alone in phase 01 and run the suite plus a live check in both modes *before* phase 02's schemas. The Summary reads as if both changes are re-checked together; the plan deliberately isolates them.
- **Nit — Summary.** It names `structuredContent` and Markdown equivalence but never says the structured fields must be schema-valid in the empty and partial-failure cases (R2), which is where validation bites.
- **Nit — Summary.** It presents D3/D4/D5/D6 as plain parentheticals; the body repeatedly stresses D3/D4/D5 are owner-approved scope decisions, a governance fact a fresh reader would miss from the Summary.

## Sections I could not paraphrase (Blockers)

- **Blocker — `## Decision log` (end of file).** The heading is present with no entries beneath it. The plan has six decisions (D1–D6), so I cannot tell whether the log is intentionally empty, a placeholder, or content was dropped — there is nothing to paraphrase.

## Terms / components / decisions used but never explained

- **Major — `Service Kit` / `mcp-service-kit` (Terms; Why; R7; D6).** Used throughout ("the kit", "Service Kit #3", "kit v0.4.0") as the load-bearing dependency, but never defined. A fresh reader only infers from usage (R7 "reuse its discovery, dispatch, validation and error handling") that it wraps FastMCP; there is no one-line definition in Terms.
- **Major — `FastMCP` (Summary; D2; D6).** Named by version (4.1.4) and credited with generating `outputSchema`, but never explained as the MCP server framework that the Service Kit wraps.
- **Major — `get_instructions` (R8; Assumptions).** Listed as a reserved tool seen at init and as the channel by which "detailed instructions keep reaching clients," but what it returns / how per-tool instructions flow through it is never described.
- **Major — `instructions.md` (Assumptions).** Referenced as "the `instructions.md` per-tool descriptions" that "travel in the tool entry," but never introduced or located.
- **Major — "both transports" (R6).** R6 requires parity "over both transports," but the plan never names or introduces which transports exist.
- **Major — `SearchResult` (Summary; D1; Impact).** Used as the internal result type the boundary models are built from, but not defined in Terms; a fresh reader cannot tell its shape or how it differs from the boundary model.
- **Nit — `mx-knowledge` (#9).** Downstream consumer is named but what it is (a separate service? a client library?) is only implied by its verbs.
- **Nit — `ToolResult` / `ToolError` / `TextContent` (D2; D4).** Used as kit/FastMCP return types without a definition; only partially reconstructable from the D2 field list.
- **Nit — `fetch_status`, `full_content`, `content_preview`, `word_count` (Assumptions).** Surfaced as result fields but never introduced in a schema/field inventory.
- **Nit — `MCP`.** Acronym used in title/body without expansion; borderline domain term.

## Places where the parts do not connect

- **Major — R1 / R2 vs the rest (Requirements).** R1 demands an `outputSchema` "naming every field it can return" and R2 demands it validate, but there is no consolidated inventory of result fields anywhere. The fields (`published_date`, `retrieved_at`, `full_content`, `content_preview`, `word_count`, `fetch_status`, per-result `error`) are scattered across Assumptions and individual requirements, so the actual outputSchema contents cannot be reconstructed from the plan. R1/R2 are goals with no stated field mechanism.
- **Major — R3 (Requirements).** "equals the text the tool produced before this change, byte for byte" presupposes a captured pre-change baseline, but the plan never states where/how that golden text comes from, so the byte-for-byte assertion has no stated source of truth.
- **Major — R5 / R2 vs models (Requirements; Decisions).** The per-result "extraction status and its own error where one occurred" and the error envelope's `details` shape are required, but no boundary-model field definition or error-code list exists; `url_not_allowed` is the only code named, leaving the code namespace undefined.
- **Major — Assumptions vs R8 (dynamic instructions).** The assumption asserts "phase 01 verifies no instruction regression" and that `instructions.md` descriptions "travel in the tool entry in dynamic mode," but the mechanism connecting `get_instructions` to per-tool Markdown descriptions is never shown — a stated goal (no instruction regression) without a demonstrated channel.
- **Minor (Nit) — Risks / D6 (FastMCP cap).** "document the cap in rollout notes" — "rollout notes" is never defined as a deliverable or location.
- **Minor (Nit) — Rollout.** "migration notes for `mx-knowledge#9` to pin" — how a consumer "pins" via migration notes is unspecified, though this is largely outside the plan's scope (Non-goals forbid touching `mx-knowledge`).

## Readability

- **Nit — Summary, main-risk sentence (~38 words, dense).** "Main risk: the kit jump (v0.2.1→v0.4.0) flips the discovery default and adds server-side output validation, so every existing test and client path must be re-checked in both modes before the typed models land." I reread it to attribute "flips/adds" to the kit and "re-checked" to the team.
- **Nit — D1, second sentence.** "…rewriting the service to return pydantic (couples the search pipeline to the transport contract)" is an incomplete phrase (return pydantic *what*?); I had to reread to infer "return pydantic models from the service."
- **Nit — Assumptions, first bullet vs frontmatter.** The rationale for `risk: rigorous` ("public-contract / migration / architecture") restates the frontmatter `triggers:` list — the same fact in two places.
- **Nit — Summary risk vs Risks, first bullet.** Both describe the kit jump flipping discovery and adding validation with the phase-01-before-schemas caveat; same fact twice.
- **Nit — R8 holds three rules in one.** It bundles (a) dynamic is default, (b) eager opt-out still works, (c) no tool registered under a reserved name — only (a) and (b) get scenarios.
- **Nit — R1 heading vs scenario.** Heading says "documented" output schema, but the Given/When/Then only checks presence and field listing, not that fields are documented.
- **Nit — D6 vs Summary.** "v0.3.0 has no server-side output validation" and the Summary's "v0.4.0 … validates typed output" restate the same kit capability from two directions.
- **Nit — R6 vs R8.** Both restate the eager/dynamic parity idea ("identical in eager and dynamic modes" and "sees the three tools directly").
