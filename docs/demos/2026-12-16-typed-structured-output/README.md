# Manual check · Typed structured output (issue #26, phase 02)

- **Result:** pass.
- **Machine:** Linux 7.1.7-200.fc44.x86_64, x86_64, no GPU used.
- **Versions:** commit under review; Python 3.13.9; `mcp-service-kit` 0.4.0; `fastmcp` 4.1.4;
  Playwright 1.65.2.
- **Who ran it:** the implementer agent, delegated by the owner.

## Commands

Drove the kit server app (`MixSearchServer.create_mcp_app`) over its in-process ASGI client with a
real search (query `model context protocol`, limit 2) in eager (direct call) and dynamic
(proxied `call_tool`) mode, then validated each `structuredContent` against the boundary model
`SearchResponse` and checked the human Markdown and per-result fields. Live engines, real network.

## Observations

- eager direct: `is_error=False`, 2 results, `structuredContent` validates against `SearchResponse`;
  sample item has `title,url,description,engines,published_date,retrieved_at,full_content,fetch_status`;
  Markdown length 3835 chars. One Wikipedia page's extraction failed (Playwright Firefox binary not
  installed on this host) and that result carried `fetch_status="error"` **while the call stayed a
  success** — the partial-failure path (R2/R5) working under real conditions.
- dynamic proxied (`call_tool` → `full_web_search`): `is_error=False`, 2 results, same schema validation,
  Markdown length 16941 chars, `full_content` present for a page the HTTP extractor handled.
- Object `structuredContent` is the model payload unwrapped (no `{"result": …}` double-wrap) in dynamic
  mode (asserted in `tests/test_discovery_contract.py::test_proxied_call_equals_direct_call`).
- Automated: 219 passed, 4 deselected; `ruff check`, `ruff format --check`, `mypy`,
  `sync_agents.py --check` all pass. `tests/test_structured_output.py` validates success, empty,
  partial-failure, missing-metadata, real-service output and all three error codes against the models.

Note: the missing Playwright Firefox binary is a host setup gap, not a code defect; the extractor falls
back to HTTP for pages it can fetch without a browser, and per-result extraction failures are surfaced
in `structuredContent` exactly as designed.
