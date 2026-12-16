## Review · zoom out · round 2

Fresh-context "zoom out" review of `docs/plans/2026-12-16-typed-structured-search-output`
(plan.md, phases/01–03, notes.md) plus the two ADRs and the relevant `features/`/`tests/`
code. Read-only except this report. Kit-v0.4.0 behaviors are treated as in-scope for accepted
F6 (re-verified in phase 01) and are not re-raised here.

### 1 · Root cause
The plan attacks the cause in `Why`: the tools are `-> str` Markdown only
(`features/web_search/tool.py:55,100,130`), so a program must parse prose. It adds a real typed
`outputSchema` + native `structuredContent` and the kit release that validates it — it does not
paper over the symptom. No finding.

### 2 · Simplicity
The dual full Markdown + full structured payload is issue-mandated (N7, accepted) and both
renderings derive from one boundary model by construction, which is the simplest way to satisfy
the issue's backward-compat mandate while still type-checking under strict mypy. No smaller
design reaches the same contract. No speculative machinery beyond the fields the issue needs,
with the two exceptions below (a documented code that no task produces, and one advertised field
nothing populates). Keeping both payloads is justified.

### 3 · Placement
Two placement nits (see N4/N5). The boundary models and the error-envelope builder are new
"wire/presentation" logic and the plan never names the module they live in; similar presentation
logic today lives in `features/web_search/tool.py` (the Markdown builder, `engines_line`), and the
transport-agnostic domain model lives in `models.py` that D1 explicitly wants kept free of the wire
shape.

### 4 · Failure modes
Zero results, one engine failing (ADR-0001 skips a failed engine and keeps per-result `engines`),
and per-result extraction failure staying a success are all handled by R2/R5 and the existing
service shape. Eager/dynamic and stdio/HTTP parity is exercised (phase 01 task 1.3, phase 03 task
1.1). The "result breaks its own schema" and "no re-wrap on proxied calls" cases are F6-scoped kit
behaviors and not re-raised. The remaining failure gaps are M1 and M2 below.

### 5 · Rollout
The phase order upgrade → typed → docs is sound and isolating the discovery-default jump in its own
PR/phase is correct. The versioned-release granularity is fixed (M5/F10). But that fix does not
cover the image distribution channel this repo actually ships through (M3 below), which is new
evidence.

---

### Findings

**M1 · Major — `get_web_search_summaries` can never populate `published_date`.**
Where: phases/02 tasks 1.1, 1.2, 2.2; `notes.md#fields` (`SummaryItem`); `features/web_search/service.py:126-140`.
What is wrong: D3/task 1.1 add `published_date` to `SearchResult` and have the engines set it, and
task 2.2 advertises `published_date` on the summary schema, but no task forwards that field through
the summaries path. `search_summaries` hand-builds each result dict from only
`{title, url, description, timestamp, engines}` — it does not carry `published_date` — and the tool
receives that already-reduced dict, not the `SearchResult`. So `SummaryResponse.published_date` is
null on every real summary call, even a news search whose engine supplied a date. That contradicts
R1 ("outputSchema ... names every field it can return") and R4's engine-date example for this tool
and defeats D3's intent there; a client that trusts the field will silently always see null.
Evidence: `service.py:128-137` (summaries projection has no `published_date`); `full_web_search` does
carry it because it returns `[r.to_dict() ...]` (`service.py:115`, `asdict`), so the omission is
specific to the summaries projection that no phase edits. Fix: forward `published_date` in the
summaries dict (or build `SummaryItem` from the `SearchResult` objects) in task 2.2/1.1.

**M2 · Major — the single-page tool's non-`UnsafeURLError` failure path returns prose-only error, and the `internal_error` code is documented but never wired.**
Where: phases/02 task 2.3; D4 code list; `notes.md#fields` (Error envelope codes).
What is wrong: task 2.3 wraps only `UnsafeURLError` into the structured `{code:"url_not_allowed", …}`
envelope. Any other failure on `extract_single_page` (network/timeout/trafilatura) propagates as a
raw exception, which FastMCP turns into a text-only error result with no `structuredContent.error` —
so R5's "a tool-level failure on any tool is an error result with a structured error envelope" and
D4's "codes … `internal_error`" are not met for that tool's primary non-guard failure path. The
`internal_error` code is named in D4, `notes.md#fields` and the phase-03 docs, yet no task or test
ever emits it; the other two tools map their unexpected failures to `search_failed` (tasks 2.1/2.2)
leaving `internal_error` unreachable.
Evidence: `features/web_search/tool.py:134-140` (only `UnsafeURLError` is caught; other exceptions
propagate); no phase 02 task catches a non-`UnsafeURLError` on the page tool.

**M3 · Major — the breaking discovery-default reaches the published `main`/`latest` image at the phase-01 merge, before phase 02's structured benefit, contradicting the stated rollout goal.** (New evidence on the F10 item, which fixed only the versioned-release granularity.)
Where: plan.md "Rollout & rollback" (`plan.md:214-219`); phases/01 Rollout (`01-kit-upgrade.md:53-57`); `.github/workflows/docker-publish.yml`; `docs/adrs/0002-docker-image-holds-the-app.md`.
What is wrong: the plan ships 01 and 02 as "a single versioned release … so clients do not get the
breaking discovery change without the structured benefit." But this repo publishes images on every
push to `main` and moves `latest` from the tip of `main`, and the production compose pins
`:main`. So merging the phase-01 PR publishes a `main`/`latest` image that flips discovery to the
breaking dynamic default with still-Markdown-only tools — exactly the intermediate state the rollout
says it wants to avoid — and a `:main` consumer hits it before phase 02 merges. The version tag does
not gate this; the owner-controlled tag and the autonomous `main` image are different distribution
paths. Evidence: `docker-publish.yml` `on: push: branches: [main]` with "`latest` follows main only";
`docker/prod/docker-compose.yml:7` `image: ghcr.io/geosp/mcp-mixsearch:main`; ADR-0002 "moves `main`
and `latest` only from the tip of `main`." Fix: either gate the publish workflow on the version tag
for a breaking-default release, or state in the rollout that the `:main` image intentionally carries
the discovery break first and that `:main` users must set `MCP_TOOL_DISCOVERY=eager` until 02 lands.

**N4 · Nit — placement of the boundary models and the builder is unspecified; `models.py` is the wrong home for them.**
`notes.md#fields`/task 1.2 add 6 pydantic wire models + a builder but name no module; `models.py` holds
the transport-agnostic `SearchResult` dataclass that D1 argues should stay coupled-free of the wire shape.
Specify a separate module (e.g. `features/web_search/schemas.py`) rather than mixing boundary models into
the domain `models.py`.

**N5 · Nit — the error-envelope `ToolResult(...)` is hand-repeated in tasks 2.1/2.2/2.3 with no shared helper.**
Same `{code, message, details}` construction appears per tool; the repo already factors such output
formatting into helpers (`engines_line`, `tool.py:28`), so a small `error_envelope(code, message,
details=None) -> ToolResult` would avoid three copies of the shape that R5/D4 must keep identical.

**N6 · Nit — R1's "every field it can return" is literally false for the error envelope; only the success schema is advertised.**
The advertised `outputSchema` is the success model, which has no `error` field; clients must branch on
`isError` before `jsonschema.validate` (the protocol recipe in `notes.md` does). Phrase R1/phase-03 docs
as "every success field," with the error shape documented separately, so the contract claim is precise.

### Decided items (not re-raised)
F6 (kit-v0.4.0 behaviors from notes/CONTRACT.md, re-verified phase 01), M5/F10 (eager toggle + 01+02
as one versioned release), N7 (dual full-content payload mandated), N8 (overlapping-call concurrency
pre-existing) are all treated as settled; M3 above is raised only for the new Docker/`:main` evidence,
not to reopen the versioned-release decision itself.
