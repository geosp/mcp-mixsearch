"""Typed structured-output contract for the web search tools (issue #26, phase 02).

Validates that each tool advertises an outputSchema, returns schema-valid ``structuredContent`` for
success/empty/partial cases, keeps the human Markdown, and emits structured error envelopes — judged
against the boundary models and a real ``WebSearchService`` projection (not fixtures alone).
"""

from fastmcp import Client, FastMCP

from features.web_search import schemas
from features.web_search.models import SearchResult
from features.web_search.service import WebSearchService
from features.web_search.tool import register_tool
from features.web_search.url_safety import UnsafeURLError


def _app(service):
    mcp = FastMCP("test")
    register_tool(mcp, service)
    return mcp


class FullService:
    """search_and_extract results with a success and a failed-extraction result."""

    def __init__(self, fail=False):
        self.fail = fail

    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        if self.fail:
            raise RuntimeError("engine exploded")
        return {
            "query": query,
            "total_results": 2,
            "status": "success",
            "results": [
                {
                    "title": "Good",
                    "url": "https://a.example",
                    "description": "A",
                    "full_content": "Body of A",
                    "content_preview": "Body…",
                    "word_count": 2,
                    "engines": ["BraveAPI", "DDGS"],
                    "published_date": "2 days ago",
                    "fetch_status": "success",
                    "error": None,
                },
                {
                    # A result that never fetched content and lists no engines/date: R4 shape.
                    "title": "Broken",
                    "url": "https://b.example",
                    "description": "B",
                    "fetch_status": "error",
                    "error": "timeout",
                },
            ],
        }


async def test_full_search_advertises_schema_and_validates():
    async with Client(_app(FullService())) as client:
        tools = {t.name: t for t in await client.list_tools()}
        assert tools["full_web_search"].output_schema is not None
        assert "results" in tools["full_web_search"].output_schema["properties"]
        result = await client.call_tool("full_web_search", {"query": "q", "limit": 5})
    assert not result.is_error
    schemas.SearchResponse.model_validate(result.structured_content)
    assert "Engines: BraveAPI, DDGS" in result.content[0].text
    assert "**Content Extraction Failed:** timeout" in result.content[0].text


async def test_full_search_result_carries_explicit_metadata():
    async with Client(_app(FullService())) as client:
        result = await client.call_tool("full_web_search", {"query": "q"})
    items = result.structured_content["results"]
    ok, broken = items[0], items[1]
    assert ok["published_date"] == "2 days ago" and ok["retrieved_at"]
    assert ok["full_content"] == "Body of A"
    # The failed/absent-metadata result: present nulls/empty, never fabricated or dropped.
    assert broken["engines"] == [] and broken["published_date"] is None
    assert broken["full_content"] is None and broken["fetch_status"] == "error"
    assert broken["error"] == "timeout"


async def test_search_is_not_an_error_when_one_result_failed():
    async with Client(_app(FullService())) as client:
        result = await client.call_tool("full_web_search", {"query": "q"})
    assert not result.is_error  # partial success is still a success (R5)


async def test_search_failure_returns_structured_envelope():
    async with Client(_app(FullService(fail=True))) as client:
        result = await client.call_tool("full_web_search", {"query": "q"}, raise_on_error=False)
    assert result.is_error
    assert result.structured_content["error"]["code"] == "search_failed"
    assert "engine exploded" in result.content[0].text


class SummaryService:
    async def search_summaries(self, query, filters):
        return {
            "query": query,
            "total_results": 2,
            "status": "success",
            "results": [
                {
                    "title": "S",
                    "url": "https://s.example",
                    "description": "S",
                    "timestamp": "t",
                    "published_date": "2026-01-01",
                    "engines": ["DDGS"],
                },
                {
                    "title": "NoEng",
                    "url": "https://n.example",
                    "description": "N",
                    "timestamp": "t",
                },
            ],
        }


async def test_summaries_schema_published_date_and_defaults():
    async with Client(_app(SummaryService())) as client:
        result = await client.call_tool("get_web_search_summaries", {"query": "q"})
    schemas.SummaryResponse.model_validate(result.structured_content)
    items = result.structured_content["results"]
    assert items[0]["published_date"] == "2026-01-01"
    assert items[1]["engines"] == [] and items[1]["published_date"] is None
    assert "engines" in items[1]


class FailingSummaryService:
    async def search_summaries(self, query, filters):
        raise RuntimeError("summary engine exploded")


async def test_summaries_failure_returns_structured_envelope():
    async with Client(_app(FailingSummaryService())) as client:
        result = await client.call_tool(
            "get_web_search_summaries", {"query": "q"}, raise_on_error=False
        )
    assert result.is_error
    assert result.structured_content["error"]["code"] == "search_failed"
    assert "summary engine exploded" in result.content[0].text


class EmptyService:
    async def search_summaries(self, query, filters):
        return {"query": query, "total_results": 0, "status": "success", "results": []}

    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        return {"query": query, "total_results": 0, "status": "success", "results": []}


async def test_empty_results_validate_as_empty_list():
    async with Client(_app(EmptyService())) as client:
        result = await client.call_tool("get_web_search_summaries", {"query": "q"})
    schemas.SummaryResponse.model_validate(result.structured_content)
    assert result.structured_content["results"] == []
    assert result.structured_content["total_results"] == 0


async def test_full_search_empty_validates_as_empty_list():
    async with Client(_app(EmptyService())) as client:
        result = await client.call_tool("full_web_search", {"query": "q", "include_content": False})
    schemas.SearchResponse.model_validate(result.structured_content)
    assert result.structured_content["results"] == []
    assert result.structured_content["total_results"] == 0


async def test_all_three_tools_advertise_output_schema():
    async with Client(_app(EmptyService())) as client:
        tools = {t.name: t for t in await client.list_tools()}
    for name in (
        "full_web_search",
        "get_web_search_summaries",
        "get_single_web_page_content",
    ):
        assert tools[name].output_schema is not None
        assert tools[name].output_schema.get("type") == "object"


class PageService:
    def __init__(self, exc=None):
        self.exc = exc

    async def extract_single_page(self, url, max_content_length=None):
        if self.exc is not None:
            raise self.exc
        return "one two three"


async def test_single_page_success_validates():
    async with Client(_app(PageService())) as client:
        result = await client.call_tool(
            "get_single_web_page_content", {"url": "https://example.com"}
        )
    schemas.PageContent.model_validate(result.structured_content)
    assert result.structured_content["word_count"] == 3
    assert result.content[0].text.startswith("**Page Content from: https://example.com**")


async def test_single_page_unsafe_url_code():
    exc = UnsafeURLError("scheme 'file' is not allowed, only http and https")
    async with Client(_app(PageService(exc))) as client:
        result = await client.call_tool(
            "get_single_web_page_content", {"url": "file:///etc/passwd"}, raise_on_error=False
        )
    assert result.is_error
    assert result.structured_content["error"]["code"] == "url_not_allowed"
    assert "URL not allowed: scheme 'file' is not allowed" in result.content[0].text


async def test_single_page_internal_error_code():
    async with Client(_app(PageService(RuntimeError("network down")))) as client:
        result = await client.call_tool(
            "get_single_web_page_content", {"url": "https://x.example"}, raise_on_error=False
        )
    assert result.is_error
    assert result.structured_content["error"]["code"] == "internal_error"


class _OneEngine:
    name = "Fake"

    async def search(self, query, filters):
        return [
            SearchResult(title="Real", url="https://r.example", description="R", engines=["Fake"])
        ]


class _DatedEngine:
    name = "Fake"

    async def search(self, query, filters):
        return [
            SearchResult(
                title="Real",
                url="https://r.example",
                description="R",
                engines=["Fake"],
                published_date="5 days ago",
            )
        ]


async def test_real_service_output_validates():
    # Drive the real WebSearchService projection (fake engine, no network) through the tool.
    service = WebSearchService(engines=[_OneEngine()], fallback_engine=None)
    async with Client(_app(service)) as client:
        result = await client.call_tool(
            "full_web_search", {"query": "q", "limit": 1, "include_content": False}
        )
    assert not result.is_error
    schemas.SearchResponse.model_validate(result.structured_content)
    item = result.structured_content["results"][0]
    assert item["engines"] == ["Fake"] and item["published_date"] is None and item["retrieved_at"]
    await service.aclose()


async def test_real_engine_date_survives_full_and_summary_projections():
    # BLOCK-1 regression: the engine-supplied date must reach structuredContent on BOTH projections
    # after fusion, not be dropped when fusion rebuilds the merged SearchResult.
    service = WebSearchService(engines=[_DatedEngine()], fallback_engine=None)
    async with Client(_app(service)) as client:
        full = await client.call_tool(
            "full_web_search", {"query": "q", "limit": 1, "include_content": False}
        )
        summaries = await client.call_tool("get_web_search_summaries", {"query": "q", "limit": 1})
    assert full.structured_content["results"][0]["published_date"] == "5 days ago"
    assert summaries.structured_content["results"][0]["published_date"] == "5 days ago"
    await service.aclose()


class NullMetaService:
    """A row whose required metadata is null — must degrade to empty strings, not fail the call."""

    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        return {
            "query": query,
            "total_results": 1,
            "status": "success",
            "results": [{"title": None, "url": None, "description": None}],
        }


async def test_null_metadata_row_stays_a_success():
    async with Client(_app(NullMetaService())) as client:
        result = await client.call_tool("full_web_search", {"query": "q"}, raise_on_error=False)
    assert not result.is_error  # a malformed row must not flip the whole call to isError (R2)
    item = result.structured_content["results"][0]
    assert item["title"] == "" and item["url"] == "" and item["description"] == ""
    assert item["published_date"] is None
