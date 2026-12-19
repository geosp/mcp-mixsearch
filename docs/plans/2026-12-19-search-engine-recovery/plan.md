---
title: Recover web search from DDGS wrapper links and DuckDuckGo throttling
status: in-progress
created: 2026-12-19
updated: 2026-12-19
risk: standard
triggers: []
design_review: { status: passed, rounds: 1, last: 2026-12-19 }
approved: 2026-12-19
adr_review: null
---

# Recover web search from DDGS wrapper links and DuckDuckGo throttling

## Summary

Live v4.0.0 logs on 2026-12-19 show the DDGS engine dropping every row on three searches. With
unset `DDGS_BACKEND`, the default `auto` backend selected Brave rows with relative `/go/v1/<token>`
wrapper links, which the resolver rejects because Brave answers HTTP 200 with a JavaScript
url-cloak page instead of a redirect; DDGS can also emit protocol-relative DuckDuckGo
`//duckduckgo.com/l/?uddg=...` wrappers that its conversion leaves unnormalized. This plan changes
the unset DDGS web default to `startpage` (direct URLs; `auto` stays for news/images/videos),
normalizes protocol-relative DDGS result URLs, and documents the remaining limits: Brave wrappers
cannot be resolved over HTTP, and DDGS reports internal backend throttling as `empty`, not a
retryable error. The tool contract and two-attempt retry policy stay unchanged.

## Why

Three HTTP MCP searches in the local v4.0.0 container (2026-12-19 20:29-20:30 UTC) show DDGS
`accepted=0` with rejected counts 8, 5 and 3 while the resolver accepted 8, 5 and 3 DuckDuckGo HTML
rows. The first request rejected all 8 DDGS rows before resolution with `validation_reasons=merged_title`;
the next two passed row validation (`validation_reasons=none`) and were rejected during resolution.
Two DuckDuckGo HTML calls failed attempt 1 with `rate_limited` HTTP 202 and succeeded on attempt 2.
Live probes show Brave `/go/v1/` returning HTTP 200 HTML (url-cloak JavaScript/WASM, not 3xx), DDGS
`brave` rows using that shape, DDGS `duckduckgo` rows able to keep `//...` wrappers, and
`startpage` returning direct URLs whose rows pass `validate_rows`. Evidence: notes.md#evidence.

## What changes

- Unset or blank `DDGS_BACKEND` uses `startpage` for web searches and `auto` for news/images/videos;
  explicit nonblank values pass through verbatim for all sources. This changes only default config
  behavior, not the wire contract.
- DDGS result conversion normalizes protocol-relative `//...` URLs to `https://...` using the
  existing `_preserve_ddg_redirect` rule, for every result method.
- README, `.env.example`, `config.py` help text, `CHANGELOG.md` and `docs/decision-log.md` document
  the default and the remaining limits. The retry policy stays at two attempts.

### Non-goals

- Raising the retry cap or adding a DuckDuckGo retry/backoff or proxy; that would change ADR-0005
  without evidence a third attempt recovers sustained 202 throttling.
- Browser-resolving Brave `/go/v1/` url-cloak pages, or accepting arbitrary protocol-relative URLs
  in `ProviderURLResolver`.
- Fixing the upstream `ddgs` Yahoo merged-title parser; its draft issue stays in the previous plan's
  notes, so Yahoo is not in the unset web default.
- Changing non-web DDGS backend selection (`auto` remains), tool output schemas, package version or
  ADR-0005.

## Terms

- **DDGS engine**: the `DdgsEngine` wrapper around the `ddgs` metasearch library.
- **DuckDuckGo HTML engine**: the `DuckDuckGoHtmlEngine` scraper for `html.duckduckgo.com`.
- **Result method**: one `ddgs` search method: text (web), news, images or videos.
- **Provider wrapper URL**: a provider redirect URL such as `/go/v1/<opaque>` or
  `//duckduckgo.com/l/?uddg=...` that must resolve to a destination.
- **Url-cloak page**: Brave's HTTP 200 HTML page for `/go/v1/...` links that requires browser
  JavaScript and WebAssembly, so an HTTP redirect probe cannot resolve it.
- **Safe web default**: `startpage`, the installed ddgs 9.16.1 text backend observed returning
  direct destination URLs with rows passing `validate_rows`.
- **ProviderURLResolver**: existing validator/resolver for result URLs; it accepts absolute public
  http(s) URLs and allowlisted relative provider origins (`/l/` to DuckDuckGo, `/go/v1/` to Brave),
  guards every hop with `URLGuard`, and enforces hop/timeout caps.
- **Guarded `uddg` unwrapping**: the resolver extracts the `uddg` target from an allowed
  `https://duckduckgo.com/l/` URL, checks the target is a public http(s) URL with `URLGuard`, and
  returns it without fetching the destination.
- **Fusion**: the existing reciprocal-rank-fusion stage that deduplicates and merges accepted engine
  rows by normalized URL; it runs after validation/resolution and is unchanged.
- **Fallback**: the existing Brave browser engine (`Brave`) queried for web searches when merged
  results are below `limit`.
- **Partial**: the existing search status when at least one applicable engine fails but another
  succeeds.
- **Empty result sentinel**: the exact `ddgs` exception `"No results found."`; `DdgsEngine` maps it
  to `[]`, so DDGS internal backend throttling appears as an `empty` outcome, not a retryable error.

## Requirements

### R1 · Safe default DDGS backends

Unset or blank `DDGS_BACKEND` must select `startpage` for web searches and `auto` for
news/images/videos; explicit nonblank values must pass through verbatim for every source.
- **Given** unset `DDGS_BACKEND` (or `""`/whitespace), **when** a web search runs, **then** `ddgs` receives `backend="startpage"`.
- **Given** unset or blank `DDGS_BACKEND`, **when** a news, images or videos search runs, **then** `ddgs` receives `backend="auto"`.
- **Given** an explicit nonblank value such as `auto` or `startpage,yahoo`, **when** any web/news/images/videos search runs, **then** `ddgs` receives that value verbatim.

### R2 · Protocol-relative DDGS URLs are normalized

DDGS result conversion must turn a leading `//` into `https:` for every result method; other URLs
must stay unchanged.
- **Given** a ddgs row with a protocol-relative URL in its URL field, **when** converted for text (`href`), news (`url`), images (`url`) or videos (`content`), **then** `result.url` starts with `https://`.
- **Given** a ddgs row with a direct `https://...` URL, **when** converted, **then** `result.url` is unchanged.
- **Given** a normalized `https://duckduckgo.com/l/?uddg=...` URL, **when** processed by `ProviderURLResolver`, **then** existing guarded `uddg` unwrapping returns the public target.

### R3 · Documentation and decision log match behavior

README, `.env.example`, `config.py` help, `CHANGELOG.md` and `docs/decision-log.md` must state the
optional `DDGS_BACKEND`, the unset web default `startpage`, explicit pass-through, and the remaining
limits without a version bump.
- **Given** the docs and config help, **when** a reader configures the server, **then** they see `DDGS_BACKEND` is optional, unset/blank web searches use `startpage`, non-web searches use `auto`, and explicit values pass through.
- **Given** `.env.example`, **when** copied unchanged, **then** `DDGS_BACKEND` is not pinned to `auto` (commented out or blank) so the safe default applies.
- **Given** the changelog and decision log, **when** this change lands, **then** they note Brave `/go/v1/` wrappers cannot be resolved over HTTP and DDGS backend throttling appears as `empty` (not retried), while sustained DuckDuckGo HTTP 202 is upstream with the two-attempt retry unchanged.

## Decisions

### D1 · `startpage` as the unset DDGS web default

Use `startpage` for web when `DDGS_BACKEND` is unset/blank, `auto` for other sources, and pass
explicit values verbatim. Rejected: `startpage,yahoo` (Yahoo's parser merges rows and caused the
first logged `merged_title` rejections), keeping `auto` (Brave wrappers), removing DDGS (loses
news/images/videos and primary coverage), resolving Brave wrappers in a browser (couples the
resolver to the browser). Details: notes.md#d1

### D2 · Normalize protocol-relative URLs at DDGS conversion

Reuse `_preserve_ddg_redirect` in `convert_ddgs_result` so both DuckDuckGo and DDGS paths share one
`https:` normalization rule. Rejected: accepting arbitrary `//` URLs in `ProviderURLResolver`
(widens accepted input), normalizing during fusion (too late for validation/resolution).

### D3 · Keep the two-attempt retry policy

Leave `RETRY_MAX_ATTEMPTS` at 2 per ADR-0005; document sustained DuckDuckGo 202 as upstream
throttling and DDGS internal throttling as an `empty` outcome. Rejected: a third attempt (live 202s
already recovered on attempt 2; sustained 202 persisted, a third attempt adds up to 50% more
outbound requests and would require a superseding ADR without evidence of benefit). Details:
notes.md#d3

## Assumptions

- `startpage` is a valid ddgs 9.16.1 text backend returning direct URLs; live probes passed row
  validation. It can still throttle; ddgs then reports `"No results found."`, which `DdgsEngine`
  maps to `empty`. Only the other primaries and the below-limit Brave fallback cover that case.
- `startpage` is registered for text only; non-web sources keep the existing `auto` selection.
- Blank/whitespace `DDGS_BACKEND` is treated like unset; pydantic-settings gives `""` for an empty
  environment value rather than `None`.
- Protocol-relative wrappers are expected to be HTTPS provider links.
- Existing resolver tests already verify guarded unwrapping of absolute `https://duckduckgo.com/l/`
  URLs, so only conversion needs new coverage.

## Risks

- `startpage` throttles or blocks → DDGS appears `empty` (not retried) and other primaries/fallback
  carry the search; documented, and users can set explicit `DDGS_BACKEND` or `BRAVE_API_KEY`.
- Explicit `DDGS_BACKEND=auto` or `startpage,yahoo` users can still hit Brave wrappers or Yahoo
  merged titles → limitation documented; default avoids both.
- Users relying on automatic engine selection lose it unless they set `DDGS_BACKEND` → explicit
  override preserved and documented.
- Existing tests may expect the old default; named tests in notes.md#tests must be updated, and no
  retry tests change because the attempt cap is unchanged.

## Rollout & rollback

No schema, migration or version bump. Ship on the feature branch and PR; after merge rebuild
local/pinned images to pick up the defaults (merging moves `:main`/`:latest` per ADR-0002). Monitor
engine outcome logs for `DDGS empty` after deploy. Full rollback: revert the PR and redeploy the
previous image. Setting `DDGS_BACKEND=auto` is only a partial rollback of backend selection; it does
not revert URL normalization or docs.

## Open questions

- None

## Impact

- Packages / directories: `config.py`, `features/web_search/engines.py`, `tests/test_engines.py`,
  `tests/test_service.py` as needed, `README.md`, `.env.example`, `CHANGELOG.md`,
  `docs/decision-log.md`, `docs/demos/2026-12-19-search-engine-recovery/`.
- Data: none.
- Jobs / APIs: default DDGS backend selection only; no job or wire schema changes.

## Links

- [Issue #35](https://github.com/geosp/mcp-mixsearch/issues/35) — reported DDGS wrapper drops and DuckDuckGo 202 throttling.
- [Notes](notes.md) — log and live-probe evidence plus decision details.
- Previous plan `docs/plans/2026-12-18-search-reliability-integrity` — added guarded resolution, retries and diagnostics; its notes hold the upstream `ddgs` issue draft.
- [ADR-0005](docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md) — current search reliability contract, unchanged.

## Phases

| Phase | Title | Status | Tasks |
| --- | --- | --- | --- |
| 01 | Safe DDGS defaults and wrapper normalization | impl-reviewed | 4/4 |

## Decision log

<!-- Empty until a post-approval change. -->
