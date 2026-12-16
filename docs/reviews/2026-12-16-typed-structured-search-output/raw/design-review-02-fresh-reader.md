## Review · fresh reader · round 2

### From the Summary

The plan gives each of the three MCP web-search tools a typed `outputSchema` and schema-valid `structuredContent` while keeping the exact Markdown they return today, both rendered from one model, so a program can read results as data instead of running an LLM over prose. It does this by first upgrading the internal Service Kit v0.2.1→v0.4.0 (which adds server-side output validation and switches tool discovery to dynamic-by-default), then splitting publication date from retrieval time and adding machine-readable error envelopes on failures. The main risk is that the same kit jump both flips discovery and begins rejecting malformed typed output, so the upgrade lands on its own first and every path is re-checked in eager and dynamic modes before the schemas are introduced.

### From the whole plan

The three MCP tools (named only as `full_web_search` and `get_single_web_page_content`; the third is referenced as "the summary tool" without an identifier) currently return hand-built Markdown, which forces programmatic callers to parse prose. The plan adds pydantic boundary models that declare each tool's `outputSchema` and return native `structuredContent` alongside unchanged Markdown via `ToolResult(content=[markdown], structured_content=model)`, with both renderings produced from the single boundary model. It also splits an engine-provided `published_date` (string or null) from an always-set `retrieved_at`, and returns a structured `{code, message, details}` envelope on any tool-level failure. All of this is layered on a Service Kit v0.2.1→v0.4.0 upgrade that provides server-side output validation and makes dynamic tool discovery the default, which is the BREAKING piece requiring clients to move to `search_tools`→`call_tool` or opt into eager.

### How the existing system works, per this plan

Each tool is declared `-> str` in `features/web_search/tool.py` and hand-builds a Markdown string, so consuming the results programmatically requires an LLM to parse formatted text. The internal search returns a `SearchResult` stdlib `@dataclass` with a single `timestamp` (publication dates currently folded into it) and no retrieval/publication split. The repo pins Service Kit v0.2.1, which predates server-side output validation and predates the dynamic-discovery default, so today the full tool catalog is advertised eagerly via `tools/list`. Extraction outcomes are tracked with `fetch_status` values `"success"`/`"error"`.

### Summary vs plan

- **Major** (Summary vs "Rollout & rollback"): Summary says the upgrade "lands alone in phase 01," which reads as deploying phase 01 before the schemas, but Rollout mandates shipping "a single versioned release that carries both phase 01 and 02 together." "Lands alone" should be qualified as *its own PR, shipped together with 02*.
- **Nit** (Summary vs "What changes"): Summary conveys the discovery flip but never labels it BREAKING, so a Summary-only reader can miss that it is a client-visible breaking change.
- **Nit** (Summary vs "Decisions"): Summary attributes "adds server-side output validation" to D6, but D6 is only "Pin kit v0.4.0 exactly"; validation is a property of the kit release, so the D-tag mapping is loose.

### Sections I could not paraphrase (Blockers)

No findings. Every section is paraphrasable from the plan text. (R1's concrete field list is deferred to `notes.md#fields`, but its intent is clear; recorded under item 6 rather than as a Blocker.)

### Terms used but never explained

- **Major** (Summary diagram, D2): `ToolResult` and `TextContent` are the MCP result envelope the whole mechanism returns, but Terms defines only `outputSchema`/`structuredContent`/`Structured error envelope`, never the `ToolResult` object (`is_error`/`content`/`structured_content`) itself. This is a reader-facing definition gap, distinct from the already-accepted N1 (implementer naming import paths).
- **Major** (Terms, R6): `call_tool` is named as a reserved kit tool and as the proxy that R6's "proxied call" flows through, but unlike `search_tools`/`get_instructions` its dispatch/proxy role is never described; R6's equality claim depends on it.
- **Nit** (D3): the engines `Brave` and `DDGS` are named in D3, but the set of engines and which tool backs which engine is never introduced.
- **Nit** (Assumptions): `fetch_status` is referenced as "today's fetch_status values" but is never introduced or tied to a model/field.

### Places where parts don't connect

- **Major** (R1, D1/D2/D3): the boundary-model field inventory that the entire change hinges on ("`outputSchema` ... lists every result field") is deferred to `notes.md#fields`, and the decision details to `notes.md#dN`; a reader/reviewer cannot see or verify the actual field set from plan.md.
- **Major** (R6, Risks): R6 asserts proxied `call_tool` results equal direct results "unwrapped," and the Risks note itself admits "no re-wrap requirement is stated in D2/phase 01," so this guarantee has no placing decision or mechanism. Distinct from accepted F6 (which covers re-verifying kit behaviors): here the plan states the requirement is written down nowhere.
- **Major** (Risks): the payload-cost mitigation "max_content_length bounds it" relies on `max_content_length`, which is never introduced or placed; it is unclear whether it is an engine cap, server config, or kit setting that actually bounds a per-call payload.
- **Nit** (D3, Open questions): the engines change D3 depends on is "recorded in docs/decision-log.md at implementation," so D3's mechanism is only fully specified after approval, not in the plan.

### Readability

- **Nit** (Summary): "It first upgrades the Service Kit from v0.2.1 to the contract release v0.4.0 (D6), which adds server-side output validation and makes dynamic discovery the default (D5); clients that read the full catalog move to `search_tools`→`call_tool` or set `MCP_TOOL_DISCOVERY=eager`." — over ~40 words, had to reread.
- **Nit** (D1): "We choose pydantic because the boundary needs fields the internal `SearchResult` does not carry (split date fields, per-tool field subsets, explicit nullability, the error envelope) and pydantic gives field docs and validation; FastMCP can schema a plain dataclass too (verified), so 'dataclass can't' is not the reason." — over ~40 words.
- **Nit** (What changes): the "both renderings come from one boundary model (D2)" fact is stated twice within the section (bullet 1 and bullet 2), plus in Summary, R3 and the D2 title.
- **Nit** (R5): holds two rules — the failure-envelope shape and "partial success is not an error."
- **Nit** (R6): holds several rules — schema equality across modes, equality across transports, and the no-re-wrap guarantee.
- **Nit** (Terms / D2): camelCase wire names (`outputSchema`, `structuredContent`) and snake_case Python arguments (`output_schema=`, `structured_content=`) are used interchangeably with no note stating the mapping.
