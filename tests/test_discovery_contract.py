"""Discovery-surface contract for Service Kit v0.4.1 (issues #26, #28).

These tests build the kit server app (``create_mcp_app``), not a bare FastMCP, so the discovery
transform the kit installs and its output validation are exercised.
"""

from pathlib import Path

import httpx
import pytest
from fastmcp import Client
from starlette.testclient import TestClient

import server
from config import AppConfig
from features.web_search import schemas
from features.web_search.models import SearchResult
from features.web_search.service import WebSearchService
from features.web_search.url_safety import URLGuard

from .conftest import FakeBrowser, FakeSearxng, make_resolver, mock_client


class FakeService:
    """Canned results in the real service's shape, with the fields tools read."""

    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        return {
            "query": query,
            "total_results": 1,
            "status": "success",
            "engine_outcomes": [
                {
                    "engine": "DDGS",
                    "role": "primary",
                    "status": "success",
                    "result_count": 1,
                    "error_code": None,
                    "retryable": False,
                    "upstream_status": None,
                }
            ],
            "fallback": {
                "engine": None,
                "status": "not_configured",
                "reason": "no_fallback_engine",
            },
            "request_id": "fake-request-id",
            "results": [
                {
                    "title": "T",
                    "url": "https://a.example",
                    "description": "D",
                    "full_content": "body of A",
                    "content_preview": "body of A",
                    "word_count": 3,
                    "fetch_status": "success",
                    "error": None,
                    "engines": ["DDGS"],
                }
            ],
        }

    async def extract_single_page(self, url, max_content_length=None):
        return "one two three"

    async def search_summaries(self, query, filters):
        return {
            "query": query,
            "total_results": 1,
            "status": "success",
            "engine_outcomes": [
                {
                    "engine": "DDGS",
                    "role": "primary",
                    "status": "success",
                    "result_count": 1,
                    "error_code": None,
                    "retryable": False,
                    "upstream_status": None,
                }
            ],
            "fallback": {
                "engine": None,
                "status": "not_configured",
                "reason": "no_fallback_engine",
            },
            "request_id": "fake-request-id",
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


def _make_app(mode: str):
    config = AppConfig()
    config.server.tool_discovery = mode
    service = server.MixSearchService(config)
    service.web_search_service = FakeService()  # type: ignore[assignment]
    return server.MixSearchServer(config.server, service).create_mcp_app()


def _make_app_real(mode: str):
    config = AppConfig()
    config.server.tool_discovery = mode
    service = server.MixSearchService(config)
    guard = URLGuard(resolver=make_resolver({}))
    searxng = FakeSearxng(
        [
            SearchResult(
                title="R",
                url="https://r.example",
                description="D",
                engines=["bing"],
                published_date="3 days ago",
            )
        ]
    )
    service.web_search_service = WebSearchService(
        guard=guard,
        http_client=mock_client(lambda request: httpx.Response(404), guard),
        browser=FakeBrowser(),
        searxng_client=searxng,
    )  # type: ignore[assignment]
    return server.MixSearchServer(config.server, service).create_mcp_app()


async def test_real_service_output_passes_kit_validator_eager():
    # The kit server's output validator enforces the advertised schema; real (fused) service
    # output must be accepted, and the engine date must survive to the wire.
    async with Client(_make_app_real("eager")) as client:
        result = await client.call_tool(
            "full_web_search", {"query": "q", "limit": 1, "include_content": False}
        )
    assert not result.is_error  # an output_validation_failed would set is_error
    schemas.SearchResponse.model_validate(result.structured_content)
    assert result.structured_content["results"][0]["published_date"] == "3 days ago"


async def test_real_service_output_passes_kit_validator_dynamic():
    async with Client(_make_app_real("dynamic")) as client:
        result = await client.call_tool(
            "call_tool",
            {
                "name": "full_web_search",
                "arguments": {"query": "q", "limit": 1, "include_content": False},
            },
        )
    assert not result.is_error
    assert result.structured_content["results"][0]["published_date"] == "3 days ago"
    assert "result" not in result.structured_content  # proxied object not re-wrapped


async def test_real_summaries_pass_kit_validator_eager():
    # The summaries projection must also pass the kit server's schema validation with real output.
    async with Client(_make_app_real("eager")) as client:
        result = await client.call_tool("get_web_search_summaries", {"query": "q", "limit": 1})
    assert not result.is_error
    schemas.SummaryResponse.model_validate(result.structured_content)
    assert result.structured_content["results"][0]["published_date"] == "3 days ago"


async def test_dynamic_mode_hides_catalog_behind_search_and_call():
    async with Client(_make_app("dynamic")) as client:
        names = {t.name for t in await client.list_tools()}
    assert "search_tools" in names and "call_tool" in names
    # No service tool is advertised directly in dynamic mode.
    assert not names & {
        "full_web_search",
        "get_web_search_summaries",
        "get_single_web_page_content",
    }


def test_default_shipped_discovery_is_dynamic(
    monkeypatch: pytest.MonkeyPatch,
):
    # Issue #26 phase 02: with structured output shipped, the default flips to dynamic.
    monkeypatch.delenv("MCP_TOOL_DISCOVERY", raising=False)
    assert AppConfig().server.tool_discovery == "dynamic"


async def test_default_shipped_server_uses_dynamic_catalog(monkeypatch: pytest.MonkeyPatch):
    # The promised scope: a default-initialized server hides the catalog behind search_tools/call_tool.
    monkeypatch.delenv("MCP_TOOL_DISCOVERY", raising=False)
    config = AppConfig()
    mcp = server.MixSearchServer(config.server, server.MixSearchService(config)).create_mcp_app()
    async with Client(mcp) as client:
        names = {t.name for t in await client.list_tools()}
    assert "search_tools" in names and "call_tool" in names
    assert not names & {
        "full_web_search",
        "get_web_search_summaries",
        "get_single_web_page_content",
    }


@pytest.mark.parametrize("value", ["dynamic", "eager"])
def test_discovery_env_optout_wins(monkeypatch: pytest.MonkeyPatch, value: str):
    # MCP_TOOL_DISCOVERY is the public opt-out and the plan's only named rollback: it must win.
    monkeypatch.setenv("MCP_TOOL_DISCOVERY", value)
    assert AppConfig().server.tool_discovery == value


def test_empty_discovery_env_falls_back_to_dynamic(monkeypatch: pytest.MonkeyPatch):
    # A blank MCP_TOOL_DISCOVERY (a cleared compose/.env line) must not crash the server.
    monkeypatch.setenv("MCP_TOOL_DISCOVERY", "")
    assert AppConfig().server.tool_discovery == "dynamic"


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
    import re

    def strip_request_id_text(text: str) -> str:
        return re.sub(r"Request ID: [0-9a-f]+\n?", "", text)

    assert [strip_request_id_text(b.text) for b in proxied.content] == [
        strip_request_id_text(b.text) for b in direct.content
    ]

    def without_clock(value: object) -> object:
        if isinstance(value, dict):
            return {
                k: without_clock(v)
                for k, v in value.items()
                if k not in ("retrieved_at", "request_id")
            }
        if isinstance(value, list):
            return [without_clock(v) for v in value]
        return value

    # Same shape and values across modes; only the build-time retrieved_at may differ.
    assert without_clock(proxied.structured_content) == without_clock(direct.structured_content)
    # Not re-wrapped: the object payload is the model itself, not {"result": {...}}.
    assert "result" not in proxied.structured_content


async def test_direct_call_by_name_in_dynamic_matches_proxied():
    # R6: a dynamic-mode client that already knows a tool name and calls it directly must get the
    # same (unwrapped, schema-valid) result as a proxied call — not a hidden-tool miss or a re-wrap.
    async with Client(_make_app("dynamic")) as client:
        direct = await client.call_tool_mcp("full_web_search", {"query": "q", "limit": 5})
        proxied = await client.call_tool_mcp(
            "call_tool", {"name": "full_web_search", "arguments": {"query": "q", "limit": 5}}
        )
    assert not direct.is_error and not proxied.is_error
    import re

    def strip_request_id_text(text: str) -> str:
        return re.sub(r"Request ID: [0-9a-f]+\n?", "", text)

    assert [strip_request_id_text(b.text) for b in direct.content] == [
        strip_request_id_text(b.text) for b in proxied.content
    ]
    assert "result" not in direct.structured_content
    schemas.SearchResponse.model_validate(direct.structured_content)


async def test_eager_mode_advertises_all_three_service_tools():
    async with Client(_make_app("eager")) as client:
        names = {t.name for t in await client.list_tools()}
    assert {"full_web_search", "get_web_search_summaries", "get_single_web_page_content"} <= names


def test_health_reports_version_over_kit_http_app():
    config = AppConfig()
    service = server.MixSearchService(config)
    mcp = server.MixSearchServer(config.server, service).create_mcp_app()
    with TestClient(mcp.http_app()) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_kit_app_installs_error_normalization_outermost():
    from mcp_service_kit.errors import ErrorNormalizationMiddleware
    from mcp_service_kit.validation import OutputValidationMiddleware

    middleware = _make_app("eager").middleware
    assert isinstance(middleware[0], ErrorNormalizationMiddleware)
    assert isinstance(middleware[-1], OutputValidationMiddleware)


def test_installed_service_kit_version_and_dynamic_middleware_order():
    import importlib.metadata

    from mcp_service_kit.errors import ErrorNormalizationMiddleware
    from mcp_service_kit.validation import OutputValidationMiddleware

    assert importlib.metadata.version("mcp-service-kit") == "0.4.1"
    assert importlib.metadata.version("mcp-mixsearch") == "5.0.0"
    assert (
        "Version **5.0.0**"
        in (Path(__file__).resolve().parents[1] / "docs" / "tool-contract.md").read_text()
    )
    for mode in ("eager", "dynamic"):
        middleware = _make_app(mode).middleware
        assert isinstance(middleware[0], ErrorNormalizationMiddleware)
        assert isinstance(middleware[-1], OutputValidationMiddleware)


def test_tool_instruction_payload_does_not_grow():
    root = Path(__file__).resolve().parents[1] / "features" / "web_search"
    baselines = {
        "instructions.md": 5194,
        "instructions_summaries.md": 4399,
        "instructions_single_page.md": 2990,
    }
    sizes = {name: (root / name).stat().st_size for name in baselines}
    for name, baseline in baselines.items():
        assert sizes[name] <= baseline, (name, sizes[name], baseline)
    assert sum(sizes.values()) <= sum(baselines.values())
    text = (root / "instructions.md").read_text().lower()
    assert "searxng" in text
    assert "brave" not in text and "ddgs" not in text
    summaries = (root / "instructions_summaries.md").read_text().lower()
    assert "searxng" in summaries
    assert "brave" not in summaries and "ddgs" not in summaries
