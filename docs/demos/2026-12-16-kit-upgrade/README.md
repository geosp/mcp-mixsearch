# Manual check · Service Kit v0.4.0 upgrade (issue #26, phase 01)

- **Result:** pass.
- **Machine:** Linux 7.1.7-200.fc44.x86_64, x86_64, no GPU used.
- **Versions:** commit `ecef611`; Python 3.13.9; `mcp-service-kit` 0.4.0; `fastmcp` 4.1.4; Playwright
  1.65.2.
- **Who ran it:** the implementer agent, delegated by the owner to run the phase-01 check.

## Commands

`uv run pytest -q` for the suite; then the discovery/transport matrix below (real search engines, live
network — the query `model context protocol`, limit 2). The matrix drives the kit server app
(`MixSearchServer.create_mcp_app`) and, for `/health`, the kit HTTP app via Starlette `TestClient`.

```python
# eager/direct call, dynamic/proxied call, stdio-default list, and /health over HTTP
call full_web_search directly in eager mode            # HTTP/eager
call_tool(name="full_web_search", arguments=...)        # HTTP/dynamic (proxied)
list_tools() on a default-initialized server            # stdio/shipped default
GET /health on the kit HTTP app                         # HTTP /health
```

The query and results are public web search output, not project data kept out of Git.

## Observations

- `/health` (HTTP, shipped default): `{"status":"healthy","service":"mixsearch","version":"1.1.0"}`.
- HTTP eager, **direct** `full_web_search`: `is_error=False`, 2 results returned, first line
  `Search completed for 'model context protocol' with 2 results`.
- HTTP dynamic, **proxied** `call_tool` → `full_web_search`: `is_error=False`, 2 results, identical first
  line to the direct call. The proxied result matched the direct call.
- stdio, shipped default (eager): `list_tools` advertises
  `full_web_search, get_single_web_page_content, get_web_search_summaries` directly — confirming the
  phase-01 default is still eager, so `:main` behaves as before.
- Full suite: 205 passed, 4 deselected (live-marked tests excluded). `ruff check`, `ruff format --check`,
  `mypy`, and `sync_agents.py --check` all pass.

Live engines used: DDGS (Brave API not configured — no key set). The two cheap engines behaved as before
the upgrade; no behavior change to search output, only to the discovery surface, which is held at eager.
