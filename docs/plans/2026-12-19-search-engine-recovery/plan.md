---
title: Recover web search from DDGS wrapper links and DuckDuckGo throttling
status: draft
created: 2026-12-19
updated: 2026-12-19
risk: standard
triggers: []
design_review: { status: none, rounds: 0, last: null }
approved: null
adr_review: null
---

# Recover web search from DDGS wrapper links and DuckDuckGo throttling

## Summary

Live v4.0.0 logs on 2026-12-19 show the DDGS engine dropping every row on three searches. Its
default `auto` text backend returned relative `/go/v1/<token>` Brave wrapper links, which the
resolver cannot follow because Brave replies HTTP 200 with a JavaScript url-cloak page, and
protocol-relative DuckDuckGo `uddg` links, which DDGS does not normalize. DuckDuckGo HTML scraping
also receives HTTP 202 throttling; the current two-attempt retry recovers only brief cases. This
plan makes unset `DDGS_BACKEND` use direct-URL web backends (`startpage,yahoo`), normalizes
protocol-relative DDGS result URLs, and allows three bounded retry attempts. Tool schemas and the
4.0.0 contract stay unchanged; provider throttling can still produce partial results, covered by
the existing fallback and diagnostics.

## Why

Logs from three HTTP MCP searches in the local v4.0.0 container (2026-12-19 20:29-20:30 UTC) show
DDGS `accepted=0` with rejected counts 8, 5 and 3 while the resolver accepted 8, 5 and 3 DuckDuckGo
HTML rows. Two of those DuckDuckGo calls failed attempt 1 with `rate_limited` HTTP 202 and succeeded
on attempt 2. Later live probes show Brave `/go/v1/` returning a 200 HTML url-cloak page (not a 3xx
redirect), `ddgs` 9.16.1 `brave` rows using that shape, `duckduckgo` rows leaving wrappers
protocol-relative, and `startpage`/`yahoo` returning direct destination URLs. The resolver rejects
`/go/v1/` with `provider redirect did not redirect` and rejects `//...` as non-absolute. Evidence:
notes.md#evidence.

## What changes

- Unset `DDGS_BACKEND` uses `startpage,yahoo` for web searches and `auto` for news/images/videos;
  explicit `DDGS_BACKEND` values pass through verbatim. This changes the default config behavior,
  not the wire contract.
- DDGS result conversion normalizes protocol-relative `//...` URLs to `https://...`.
- Retry budget rises from 2 to 3 total attempts, keeping the existing capped exponential backoff,
  `Retry-After` handling and deadline check.
- README, `.env.example`, `config.py` help text, `CHANGELOG.md` and `docs/decision-log.md` document
  the new default and the Brave wrapper limitation.

### Non-goals

- Browser-resolving Brave `/go/v1/` url-cloak pages, adding a proxy, or a circuit breaker; users can
  set `DDGS_BACKEND` or `BRAVE_API_KEY` and the Brave browser fallback stays in place.
- Accepting arbitrary protocol-relative URLs in `ProviderURLResolver`.
- Fixing the upstream `ddgs` Yahoo merged-title parser; its draft issue remains in the previous
  plan's notes.
- Changing tool output schemas, bumping the package version, or editing ADR-0005.

## Terms

- **DDGS engine**: the `DdgsEngine` wrapper around the `ddgs` metasearch library.
- **DuckDuckGo HTML engine**: the `DuckDuckGoHtmlEngine` scraping `html.duckduckgo.com`.
- **Provider wrapper URL**: a provider redirect URL such as `/go/v1/<opaque>` or
  `//duckduckgo.com/l/?uddg=...` that must resolve to a destination.
- **Url-cloak page**: Brave's HTTP 200 HTML page for `/go/v1/...` that requires browser JavaScript
  and WebAssembly, so an HTTP redirect probe cannot resolve it.
- **Safe web default**: `startpage,yahoo`, the installed ddgs 9.16.1 text backends observed
  returning direct destination URLs.
- **Attempt**: one call to `engine.search(...)` inside the per-engine retry loop (default engine
  deadline `ENGINE_TIMEOUT_SECONDS`, 10 s).

## Requirements

### R1 · Safe default DDGS web backends

When `DDGS_BACKEND` is unset, DDGS web searches must pass `startpage,yahoo` to `ddgs`; explicit
values must be used verbatim and non-web searches must keep `auto`.
- **Given** unset `DDGS_BACKEND`, **when** a web search runs, **then** `ddgs` receives `backend="startpage,yahoo"`.
- **Given** `DDGS_BACKEND=auto` or another explicit value, **when** a web or news search runs, **then** `ddgs` receives that value verbatim.
- **Given** unset `DDGS_BACKEND`, **when** a news, images or videos search runs, **then** `ddgs` receives `backend="auto"`.

### R2 · Protocol-relative DDGS URLs are normalized

DDGS result conversion must turn a protocol-relative `//` URL into an `https:` URL for every result
method; other URLs must stay unchanged.
- **Given** a ddgs row with `//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com`, **when** converted, **then** `result.url` starts with `https://duckduckgo.com/l/?uddg=`.
- **Given** a ddgs row with `https://example.com/path`, **when** converted, **then** `result.url` is unchanged.
- **Given** the normalized wrapper URL, **when** the resolver processes it, **then** existing guarded `uddg` unwrapping returns the public target.

### R3 · Bounded third attempt for a throttled engine

Rate-limited engine failures must be retried up to three total attempts with the existing capped
backoff and deadline rules.
- **Given** an engine fails attempts 1 and 2 with `rate_limited` HTTP 202, **when** attempt 3 succeeds within the deadline, **then** the outcome is `success` and three attempts are logged.
- **Given** an engine always returns `rate_limited`, **when** the deadline allows all attempts, **then** it is called three times and the last safe diagnostic is preserved.
- **Given** a `Retry-After` or backoff delay that leaves no deadline budget, **when** a retry is considered, **then** no extra attempt is made.

### R4 · Docs, changelog and decision log match behavior

User-facing configuration docs, changelog and decision log must state the unset DDGS web default and
the Brave wrapper limitation without a version bump.
- **Given** the README, `.env.example` and `config.py` help, **when** a reader configures the server, **then** they see `DDGS_BACKEND` is optional, its web default is `startpage,yahoo`, explicit values pass through, and `auto`/`brave` can return unresolvable `/go/v1/` wrappers.
- **Given** `CHANGELOG.md`, **when** this change lands, **then** the `Unreleased` section has a concise behavior note.

## Decisions

### D1 · Direct-URL defaults for unset DDGS web searches

Keep DDGS for all sources; when `DDGS_BACKEND` is unset use `startpage,yahoo` for web only and
`auto` for news/images/videos; explicit values pass through. Rejected: removing DDGS (loses
news/images/videos and primary coverage), resolving Brave wrappers in the browser (couples resolver
to the browser and slows each row), forking `ddgs` (out of scope). Details: notes.md#d1

### D2 · Normalize protocol-relative URLs at DDGS conversion

Prefix `https:` to `//` URLs in `convert_ddgs_result`, matching the existing DuckDuckGo HTML parser
rule. Rejected: accepting arbitrary protocol-relative URLs in `ProviderURLResolver` (widens accepted
input), normalizing during fusion (too late for validation/resolution).

### D3 · One more retry attempt with the existing backoff

Raise `RETRY_MAX_ATTEMPTS` from 2 to 3 while keeping base 0.5 s exponential backoff capped at 5 s,
`Retry-After` override and deadline check. Rejected: a longer base delay (risks the 10 s engine
deadline), a process-wide DuckDuckGo cooldown or circuit breaker (new shared state outside this
issue), switching GET to POST (both still returned 202 in live probes).

## Assumptions

- `startpage` and `yahoo` are valid `ddgs` 9.16.1 text backends returning direct URLs, verified from
  the installed engine registry and live probes; they can still throttle, and fallback/partial
  diagnostics apply.
- `DDGS_BACKEND` values remain `ddgs` comma-delimited backend strings; an unset or blank value means
  the safe default.
- Protocol-relative wrapper URLs are expected to be HTTPS provider links.
- The default 10 s engine deadline leaves room for three attempts with 0.5 s and 1.0 s backoff.

## Risks

- Scraped backends throttle or Yahoo rows merge titles → results can be partial/reduced; the Brave
  browser fallback remains and the limitation is documented.
- One extra attempt adds one engine call and up to ~1.5 s latency → only retryable failures, bounded
  by the existing deadline; timeout is never retried.
- Users who relied on `auto` lose automatic engine selection unless they override → explicit
  override is preserved and documented.
- Tests expecting two attempts invert → update named retry tests and add third-attempt coverage.

## Rollout & rollback

No schema, migration or version bump. Ship on the feature branch and PR; rebuild local/pinned images
after merge. Rollback: revert the PR or set `DDGS_BACKEND=auto` to restore previous backend
selection; the tool contract is unchanged.

## Open questions

- None

## Impact

- Packages / directories: `config.py`, `features/web_search/engines.py`,
  `features/web_search/service.py`, `tests/test_engines.py`, `tests/test_search_reliability.py`,
  `tests/test_service.py` as needed, `README.md`, `.env.example`, `CHANGELOG.md`,
  `docs/decision-log.md`, `docs/demos/2026-12-19-search-engine-recovery/`.
- Data: none.
- Jobs / APIs: default DDGS backend selection only; no job or wire schema changes.

## Links

- [Issue #35](https://github.com/geosp/mcp-mixsearch/issues/35) — reported DDGS wrapper drops and
  DuckDuckGo 202 throttling.
- [Notes](notes.md) — log and live-probe evidence plus decision details.
- Previous plan `docs/plans/2026-12-18-search-reliability-integrity` — added guarded resolution,
  retries and diagnostics; its notes hold the upstream `ddgs` issue draft.
- [ADR-0005](docs/adrs/0005-search-reliability-diagnostics-and-url-integrity.md) — current search
  reliability contract, unchanged.

## Phases

| Phase | Title | Status | Tasks |
| --- | --- | --- | --- |
| 01 | Safe DDGS defaults, wrapper normalization and 202 retries | draft | 0/5 |

## Decision log

<!-- Empty until a post-approval change. -->
