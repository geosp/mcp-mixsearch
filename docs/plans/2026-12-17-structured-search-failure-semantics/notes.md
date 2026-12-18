# Notes · Structured search failure semantics and extraction states

## D1 · Engine outcomes and capability

`SearchEngine` currently has only `name` and `search(query, filters)`. Engines that do not support a
source return `[]`, which is indistinguishable from a successful no-match search. Add
`supported_sources: frozenset[str]` to the real engines:

| Engine | Sources |
| --- | --- |
| `BraveApiEngine` | `web`, `news` |
| `DdgsEngine` | `web`, `news`, `images`, `videos` |
| `DuckDuckGoHtmlEngine` | `web` |
| `BraveBrowserEngine` | `web` |

A test engine without the attribute supports every source. The real engines' own `search` guards derive from `supported_sources` so the capability is declared once. `_run_engine` returns an internal
`EngineOutcome(engine, role, status, result_count)` plus the raw result list. Statuses are:
`success` (non-empty results), `empty` (completed with no results), `error` (raised), `timeout`
(`TimeoutError`), `unsupported` (capability check before calling).

To keep fusion behavior identical, `_multi_engine_search` still passes one `(name, results)` pair per
configured primary in configured order, with `[]` for unsupported engines, and appends the fallback
pair only when it was attempted. The fallback is attempted only for `source == "web"`, when fused
results are below `limit`, and when the fallback supports the source.

Status classification after fusion and optional fallback:

| Outcome set | Result |
| --- | --- |
| No applicable outcome, or every applicable outcome is `error`/`timeout` | raise `SearchExecutionError` (`no_applicable_engine` or `all_engines_failed`) |
| Some applicable outcome is `error`/`timeout`, at least one succeeded/empty | `status = "partial"` |
| All applicable outcomes succeeded and fused results are empty | `status = "empty"` |
| All applicable outcomes succeeded and fused results are non-empty | `status = "success"` |

`unsupported` outcomes are preserved in the wire list but never count as applicable success or
failure. A partial response with zero fused results is still `partial` because an applicable engine
failed; consumers distinguish it from the legitimate `empty` state through `status` and outcomes.
An engine that returns only rows with missing/blank URLs reports `success` with `result_count > 0`
(raw rows), while fusion drops those rows and the response can be `empty`; `result_count` stays the
raw engine count, and this case is documented rather than fabricated into a failure. Timeout is
observational: `asyncio.wait_for` cancels awaiting the DDGS worker thread (`asyncio.to_thread`) but
cannot stop the underlying thread; overlapping/retried searches can accumulate blocked worker work.
This pre-existing limitation is recorded, not changed here.

## D2 · Wire shape

`engine_outcomes` item shape:

```json
{"engine": "DDGS", "role": "primary", "status": "success", "result_count": 3}
```

`role` is `primary` or `fallback`. No exception text is carried in `engine_outcomes`; the per-result
extraction `error` field is the one place exception-derived text is exposed, intentionally per R4.
`SearchResponse` and `SummaryResponse` are required-schema models: `fetch_status` is required on each
full-search item, `engine_outcomes` is required, and `status` is constrained to
`success | partial | empty`. `search_failed` error details carry:

```json
{
  "reason": "all_engines_failed",
  "engine_outcomes": [
    {"engine": "DDGS", "role": "primary", "status": "error", "result_count": 0},
    {"engine": "Brave", "role": "fallback", "status": "timeout", "result_count": 0}
  ]
}
```

## D3 · Extraction state consistency

Boundary validation for `SearchResultItem.fetch_status`:

| `fetch_status` | `full_content` / `content_preview` | `word_count` | `error` |
| --- | --- | --- | --- |
| `not_requested` | both null | 0 | null |
| `success` | both non-null, non-empty | > 0 | null |
| `empty` | both null | 0 | null |
| `error` | both null | 0 | non-null |

The internal dataclass default becomes `not_requested`, and the boundary builder normalizes a missing internal `fetch_status` to `not_requested` before emitting the required schema field. `_extract_content_concurrent` sets `success` for non-blank extracted text, `empty` for blank text, and `error` with the actual exception
message (falling back to the exception class name if empty) for a raised exception. Empty strings
from legacy/partial payloads map to null in the boundary builder. The pydantic validator is the
single construction guard; a malformed row fails model construction and is reported as
`internal_error` rather than silently drifting.

## D4 · Failure paths and logging

Provider-owned domain failure: `SearchExecutionError` raised by `WebSearchService` only when no
applicable engine succeeds. The tool catches `SearchExecutionError` and returns the provider
`search_failed` envelope with `details`. Any other exception while calling the service, formatting
Markdown or constructing the boundary model returns a fixed safe `internal_error` envelope. The
single-page tool keeps `url_not_allowed` for `UnsafeURLError` and uses the same safe
`internal_error` for everything else. `UnsafeURLError` messages become safe domain reasons: the
scheme, host, or generic no-host message, with underlying resolver `OSError` text dropped.

Framework-level failures are left to Service Kit v0.4.1's outermost `ErrorNormalizationMiddleware`
(argument validation, unknown tool, authorization, raised `ToolError`, uncaught exceptions). Provider
error results pass through unchanged. The current raw log sites (`_run_engine` logging `{e!r}`,
`extraction.py` logging `{e}`, tool `logger.exception`) are changed to record tool/engine name, code
and exception class chain only, so secrets in exception messages do not enter provider logs; existing
tests asserting raw message text are updated. `url_safety.py` also stops echoing the full URL in the
no-host error and drops underlying resolver `OSError` text from the DNS-resolution message. (FastMCP's
own server-side traceback logging remains a separate kit-documented limit.)

## D6 · Protocol fixture mechanics

The protocol harness currently binds an ephemeral port, closes it, then lets uvicorn rebind it, and
shuts down with `time.sleep(0.2)`. Replace with:

1. Create and bind one `AF_INET`/`SOCK_STREAM` socket per server on `127.0.0.1:0`, keep it open and
   pass it via `uvicorn.Server.run(sockets=[sock])` (verified available in installed uvicorn 0.54.0).
2. Run each server in a named daemon thread; catch `BaseException`/`SystemExit` (uvicorn exits with
   `SystemExit` on lifespan/bind startup failures), record it in a shared list, and wait for
   `server.started` or thread death with an async deadline (no fixed startup sleep).
3. On any startup failure, set `should_exit` on all started servers, join threads with a bounded
   timeout, close all sockets and raise a descriptive error.
4. Tear down in `finally`: set `should_exit`, join threads, close sockets; daemon threads cannot keep
   the pytest interpreter alive if a join times out. Add a test that injects a startup failure and
   confirms cleanup/exception propagation.

Controlled protocol service: `tests/_protocol_support.py` builds a real `WebSearchService` with two
controlled primary engines, a controlled fallback engine, mock HTTP client and fake browser. The
controlled extractor wrapper is assigned to `service.extractor` after construction (no constructor
change) and delegates normal extraction to the real `ContentExtractor`, with specific URLs forcing
internal/empty/error cases. Query strings select scenarios (`q`, `empty`, `partial`, `fail`,
`fallback`, `blocked`, `malformed`); `malformed` makes a controlled engine return a row with an
invalid `published_date` (`123`) so boundary-model construction raises and the tool returns safe
`internal_error`; fusion reconstructs results and resets engine-supplied `fetch_status`, so the
invalid-type path exercises the same boundary guard. URLs select single-page error/scenario paths (`https://boom.example/` makes the
controlled extractor raise, yielding `internal_error`; `file://` yields `url_not_allowed`). Real
`WebSearchService` projects the response, the real extraction path handles extraction states, and
tool/kit layers supply the wire contract.

## Baseline reproduction evidence (2026-12-17, before changes)

- `uv sync --locked`, `ruff check`, `ruff format --check`, `mypy`, `pytest`: clean, 243 passed,
  4 deselected.
- Probe through real `WebSearchService` with a failing engine returned
  `{"status": "success", "results": [], "total_results": 0}` for full search and summaries.
- Probe with an empty-result engine and `include_content=False` returned `fetch_status: "success"`.
- `SearchResponse.model_validate` accepted `status: "garbage"` and `fetch_status: "totally-made-up"`.
- A malformed service row made the tool return `search_failed: "'NoneType' object is not iterable"`
  with the raw exception text in content; a service raising `ValueError` returned
  `search_failed` with `"internal parser stack detail secret=abc"`.
