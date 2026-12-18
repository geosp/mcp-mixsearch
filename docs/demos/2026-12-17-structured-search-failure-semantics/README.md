# Manual check · Structured search failure semantics and extraction states (issue #28)

- **Result:** pass.
- **Machine:** Linux, x86_64, no GPU used.
- **Versions:** commit under review; Python 3.13; `mcp-service-kit` 0.4.1; `fastmcp` 4.1.4.
- **Who ran it:** the implementer agent, delegated by the owner.

## Commands

Driving the real `MixSearchService`/`WebSearchService` through the Service Kit app in-process
(`tests._protocol_support.build_app`) in eager (direct call) and dynamic (proxied `call_tool`) modes,
with controlled engines, mock HTTP client/browser and a controlled extractor, over the scenario
queries (`q`, `empty`, `partial`, `fail`, `extract_empty`, `blocked`, `malformed`, `file://`,
`https://boom.example`). No live network was used.

## Observations (identical in eager and dynamic modes)

- full/summaries success: `isError=False`, `status=success`, 1 result,
  `engine_outcomes=[Primary:success, Flaky:success]`; skipped extraction item is
  `fetch_status=not_requested`.
- legitimate empty: `isError=False`, `status=empty`, 0 results,
  `outcomes=[Primary:empty, Flaky:empty, Fallback:empty]`.
- partial success: `isError=False`, `status=partial`, 1 result,
  `outcomes=[Primary:success, Flaky:error]`.
- all engines fail: `isError=True`, `code=search_failed`, `reason=all_engines_failed`,
  message `Search failed: all applicable search engines failed or timed out` (no raw exception text).
- no applicable source: `isError=True`, `code=search_failed`, `reason=no_applicable_engine`,
  message `Search failed: no search engine supports the requested source`.
- extraction skipped/success/empty/error: `isError=False`, `status=success`, item `fetch_status`
  `not_requested`, `success`, `empty`, `error` respectively; failed extraction keeps the result,
  exposes a stable `error_code` with a fixed sanitized `error` message (e.g.
  `url_not_allowed`/`URL is not allowed by the safety policy`), and no raw exception text appears at
  the tool level or in provider logs.
- malformed row (invalid `published_date` type): `isError=True`,
  `code=internal_error`, message `Tool 'full_web_search' failed with an internal error` — distinct
  from `search_failed` and with no validation detail echoed.
- unsafe single-page URL: `isError=True`, `code=url_not_allowed`, message
  `URL not allowed: scheme 'file' is not allowed, only http and https`.
- single-page extractor internal error: `isError=True`, `code=internal_error`, fixed safe message.
- All provider log lines contained only names/codes/exception class names (e.g.
  `Search engine Flaky failed: RuntimeError`) — no exception messages or secrets.

Automated verification at the same commit: `uv run pytest -q` → **323 passed, 2 skipped, 4 deselected**
(including protocol compliance over stdio and Streamable HTTP in eager/dynamic modes, the startup
failure cleanup test, and real-service tests for all engine/fallback/extraction states);
`ruff check`, `ruff format --check`, `mypy`, and `sync_agents.py --check` pass.
