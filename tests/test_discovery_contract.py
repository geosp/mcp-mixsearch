"""Discovery-surface contract for Service Kit v0.4.0 (issue #26, phase 01).

These tests build the kit server app (``create_mcp_app``), not a bare FastMCP, so the discovery
transform the kit installs is exercised. The tools still return Markdown in this phase; phase 02 adds
typed ``structuredContent``.
"""

from fastmcp import Client
from starlette.testclient import TestClient

import server
from config import AppConfig


class FakeService:
    """Canned results in the real service's shape, with the fields tools read."""

    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        return {
            "query": query,
            "total_results": 1,
            "status": "success",
            "results": [
                {
                    "title": "T",
                    "url": "https://a.example",
                    "description": "D",
                    "full_content": "body of A",
                    "fetch_status": "success",
                    "error": None,
                    "engines": ["DDGS"],
                }
            ],
        }

    async def search_summaries(self, query, filters):
        return {
            "query": query,
            "total_results": 1,
            "status": "success",
            "results": [
                {
                    "title": "S",
                    "url": "https://s.example",
                    "description": "S",
                    "timestamp": "t",
                    "engines": ["DDGS"],
                }
            ],
        }

    async def extract_single_page(self, url, max_content_length=None):
        return "one two three"


def _make_app(mode: str):
    config = AppConfig()
    config.server.tool_discovery = mode
    service = server.MixSearchService(config)
    service.web_search_service = FakeService()  # type: ignore[assignment]
    return server.MixSearchServer(config.server, service).create_mcp_app()


async def test_dynamic_mode_hides_catalog_behind_search_and_call():
    async with Client(_make_app("dynamic")) as client:
        names = {t.name for t in await client.list_tools()}
    assert "search_tools" in names and "call_tool" in names
    # The three service tools are not advertised directly in dynamic mode.
    assert "full_web_search" not in names


def test_default_shipped_discovery_is_eager_for_this_release():
    # Issue #26 keeps eager as the shipped default until phase 02 ships the structured benefit.
    assert AppConfig().server.tool_discovery == "eager"


async def test_search_finds_tool_by_exact_name_with_schema_and_description():
    eager_app = _make_app("eager")
    async with Client(eager_app) as eager:
        eager_tools = {t.name: t for t in await eager.list_tools()}

    async with Client(_make_app("dynamic")) as client:
        found = await client.call_tool_mcp("search_tools", {"query": "full_web_search"})
    assert not found.is_error
    entry = next(e for e in found.structured_content["result"] if e["name"] == "full_web_search")
    # The dynamic search entry carries the same description and outputSchema as the eager catalog.
    assert entry["description"] == eager_tools["full_web_search"].description
    assert entry["outputSchema"] == eager_tools["full_web_search"].output_schema
    # The description is the injected instructions text, not a short stub.
    assert len(entry["description"]) > 100


async def test_proxied_call_equals_direct_call():
    async with Client(_make_app("eager")) as eager:
        direct = await eager.call_tool_mcp("full_web_search", {"query": "q", "limit": 5})
    async with Client(_make_app("dynamic")) as dyn:
        proxied = await dyn.call_tool_mcp(
            "call_tool", {"name": "full_web_search", "arguments": {"query": "q", "limit": 5}}
        )
    assert not proxied.is_error and not direct.is_error
    assert [b.text for b in proxied.content] == [b.text for b in direct.content]
    assert proxied.structured_content == direct.structured_content


def test_health_reports_version_over_kit_http_app():
    config = AppConfig()
    service = server.MixSearchService(config)
    mcp = server.MixSearchServer(config.server, service).create_mcp_app()
    with TestClient(mcp.http_app()) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
