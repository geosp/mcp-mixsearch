"""Typed structured-output contract for the web search tools (issues #26, #28).

Validates that each tool advertises an outputSchema, returns schema-valid ``structuredContent`` for
success/empty/partial cases, keeps the human Markdown, emits structured error envelopes, and uses
a real ``WebSearchService`` projection with controlled engines/extractors.
"""

import logging
from typing import Optional

import httpx
import jsonschema
import pytest
from fastmcp import Client, FastMCP
from pydantic import ValidationError

from features.web_search import schemas
from features.web_search.filters import SearchFilters
from features.web_search.models import (
    EngineOutcome,
    SearchExecutionError,
    SearchResult,
)
from features.web_search.service import WebSearchService
from features.web_search.tool import register_tool
from features.web_search.url_safety import UnsafeURLError, URLGuard

from .conftest import FakeBrowser, FakeSearxng, make_resolver, mock_client


def _app(service):
    mcp = FastMCP("test")
    register_tool(mcp, service)
    return mcp


OUTCOMES_OK = [
    {
        "engine": "BraveAPI",
        "role": "primary",
        "status": "success",
        "result_count": 2,
        "error_code": None,
        "retryable": False,
        "upstream_status": None,
    }
]
OUTCOMES_SUMMARY = [
    {
        "engine": "DDGS",
        "role": "primary",
        "status": "success",
        "result_count": 2,
        "error_code": None,
        "retryable": False,
        "upstream_status": None,
    }
]
OUTCOMES_EMPTY = [
    {
        "engine": "DDGS",
        "role": "primary",
        "status": "empty",
        "result_count": 0,
        "error_code": None,
        "retryable": False,
        "upstream_status": None,
    }
]
FALLBACK_OK = {"engine": None, "status": "not_configured", "reason": "no_fallback_engine"}
FALLBACK_DECISION = FALLBACK_OK


class FullService:
    """search_and_extract results with a success and a failed-extraction result."""

    def __init__(self, fail=False):
        self.fail = fail

    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        if self.fail:
            raise SearchExecutionError(
                "all_engines_failed",
                [EngineOutcome("BraveAPI", "primary", "error", 0, "execution_failed", True, None)],
            )
        return {
            "query": query,
            "total_results": 2,
            "status": "success",
            "engine_outcomes": OUTCOMES_OK,
            "fallback": FALLBACK_OK,
            "request_id": "req-test",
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
                    "error_code": None,
                    "error": None,
                },
                {
                    # A result that never fetched content and lists no engines/date: R4 shape.
                    "title": "Broken",
                    "url": "https://b.example",
                    "description": "B",
                    "fetch_status": "error",
                    "error_code": "timeout",
                    "error": "Content extraction timed out",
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
    assert "**Content Extraction Failed:** Content extraction timed out" in result.content[0].text


async def test_full_search_requires_engine_outcomes_and_status():
    payload = {
        "query": "q",
        "results": [],
        "total_results": 0,
        "status": "empty",
    }
    with pytest.raises(ValidationError):
        schemas.SearchResponse.model_validate(payload)


async def test_schema_rejects_undocumented_statuses():
    base = {
        "query": "q",
        "results": [
            {
                "title": "t",
                "url": "https://a.example",
                "description": "d",
                "engines": [],
                "published_date": None,
                "retrieved_at": "2026-12-17T00:00:00+00:00",
                "full_content": None,
                "content_preview": None,
                "word_count": 0,
                "fetch_status": "not_requested",
                "error_code": None,
                "error": None,
            }
        ],
        "total_results": 1,
        "status": "success",
        "engine_outcomes": OUTCOMES_OK,
        "fallback": FALLBACK_OK,
        "request_id": "req-test",
    }
    with pytest.raises(ValidationError):
        schemas.SearchResponse.model_validate({**base, "status": "garbage"})
    with pytest.raises(ValidationError):
        schemas.SearchResponse.model_validate(
            {
                **base,
                "results": [{**base["results"][0], "fetch_status": "totally-made-up"}],
            }
        )
    with pytest.raises(ValidationError):
        schemas.SearchResponse.model_validate(
            {
                **base,
                "results": [{**base["results"][0], "fetch_status": "success"}],
            }
        )


async def test_extraction_state_consistency_is_enforced():
    row = {
        "title": "t",
        "url": "https://a.example",
        "description": "d",
        "engines": [],
        "published_date": None,
        "retrieved_at": "2026-12-17T00:00:00+00:00",
        "full_content": None,
        "content_preview": None,
        "word_count": 0,
        "fetch_status": "not_requested",
        "error_code": None,
        "error": None,
    }
    base = {
        "query": "q",
        "results": [row],
        "total_results": 1,
        "status": "success",
        "engine_outcomes": OUTCOMES_OK,
        "fallback": FALLBACK_OK,
        "request_id": "req-test",
    }
    schemas.SearchResponse.model_validate(base)
    error_row = {
        **row,
        "fetch_status": "error",
        "error_code": "timeout",
        "error": "Content extraction timed out",
    }
    schemas.SearchResponse.model_validate({**base, "results": [error_row]})
    invalid_rows = [
        {**row, "fetch_status": "success"},
        {**row, "fetch_status": "error"},
        {
            **row,
            "fetch_status": "error",
            "full_content": "x",
            "error_code": "timeout",
            "error": "Content extraction timed out",
        },
        {
            **row,
            "fetch_status": "error",
            "word_count": 1,
            "error_code": "timeout",
            "error": "Content extraction timed out",
        },
        {**row, "fetch_status": "error", "error_code": "timeout", "error": "raw secret detail"},
        {**row, "fetch_status": "error", "error_code": "timeout", "error": "   "},
        {**row, "fetch_status": "error", "error": "Content extraction timed out"},
        {
            **row,
            "fetch_status": "error",
            "error_code": "bogus",
            "error": "Content extraction timed out",
        },
        {
            **row,
            "fetch_status": "success",
            "full_content": "x",
            "word_count": 1,
        },
        {
            **row,
            "fetch_status": "success",
            "full_content": "x",
            "content_preview": "x",
            "word_count": 1,
            "error_code": "timeout",
        },
        {
            **row,
            "fetch_status": "success",
            "full_content": "   ",
            "content_preview": "x",
            "word_count": 1,
        },
        {
            **row,
            "fetch_status": "success",
            "full_content": "x",
            "content_preview": "x",
            "word_count": 1,
            "error": "boom",
        },
        {**row, "fetch_status": "empty", "full_content": "x"},
        {**row, "fetch_status": "empty", "word_count": 1},
        {**row, "fetch_status": "empty", "error": "boom"},
        {**row, "fetch_status": "empty", "error_code": "timeout"},
        {**row, "full_content": "x"},
        {**row, "word_count": 1},
        {**row, "error": "boom"},
        {**row, "error_code": "timeout"},
    ]
    for broken in invalid_rows:
        with pytest.raises(ValidationError):
            schemas.SearchResponse.model_validate({**base, "results": [broken]})


async def test_full_search_result_carries_explicit_metadata():
    async with Client(_app(FullService())) as client:
        result = await client.call_tool("full_web_search", {"query": "q"})
    items = result.structured_content["results"]
    ok, broken = items[0], items[1]
    assert ok["published_date"] == "2 days ago"
    assert ok["full_content"] == "Body of A"
    # The failed/absent-metadata result: present nulls/empty, never fabricated or dropped.
    assert broken["engines"] == [] and broken["published_date"] is None
    assert broken["full_content"] is None and broken["fetch_status"] == "error"
    assert ok["retrieved_at"] == broken["retrieved_at"]
    assert broken["error_code"] == "timeout"
    assert broken["error"] == "Content extraction timed out"


async def test_search_is_not_an_error_when_one_result_failed():
    async with Client(_app(FullService())) as client:
        result = await client.call_tool("full_web_search", {"query": "q"})
    assert not result.is_error


async def test_search_failure_returns_structured_envelope():
    async with Client(_app(FullService(fail=True))) as client:
        result = await client.call_tool("full_web_search", {"query": "q"}, raise_on_error=False)
    assert result.is_error
    assert result.structured_content["error"]["code"] == "search_failed"
    details = result.structured_content["error"]["details"]
    assert details["reason"] == "all_engines_failed"
    assert details["engine_outcomes"][0]["engine"] == "BraveAPI"
    assert result.structured_content["error"]["message"] == (
        "Search failed: all applicable search engines failed or timed out"
    )
    text = result.content[0].text
    assert "Error code: search_failed" in text
    assert "Search failed: all applicable search engines failed or timed out" in text
    assert f"Request ID: {details['request_id']}" in text
    assert "Reason: all_engines_failed" in text
    assert "Fallback: none (not_configured: no_fallback_engine)" in text


class UnexpectedService:
    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        raise RuntimeError("internal parser stack detail secret=abc")

    async def search_summaries(self, query, filters):
        raise RuntimeError("summary stack detail secret=xyz")


async def test_unexpected_service_exception_is_safe_internal_error(caplog):
    caplog.set_level(logging.ERROR)
    async with Client(_app(UnexpectedService())) as client:
        full = await client.call_tool("full_web_search", {"query": "q"}, raise_on_error=False)
        summaries = await client.call_tool(
            "get_web_search_summaries", {"query": "q"}, raise_on_error=False
        )
    for result, expected in (
        (full, "Tool 'full_web_search' failed with an internal error"),
        (summaries, "Tool 'get_web_search_summaries' failed with an internal error"),
    ):
        assert result.is_error
        error = result.structured_content["error"]
        assert error["code"] == "internal_error"
        assert error["message"] == expected
        assert "request_id" in error["details"]
        assert "Error code: internal_error" in result.content[0].text
        assert expected in result.content[0].text
        assert f"Request ID: {error['details']['request_id']}" in result.content[0].text
        assert "secret" not in result.content[0].text
        assert "secret" not in str(result.structured_content)
    assert (
        "MCP tool 'full_web_search' failed: code=internal_error exceptions=RuntimeError"
        in caplog.text
    )
    assert (
        "MCP tool 'get_web_search_summaries' failed: code=internal_error exceptions=RuntimeError"
        in caplog.text
    )
    assert "secret=abc" not in caplog.text and "secret=xyz" not in caplog.text


class BrokenShapeService:
    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        return {
            "query": query,
            "results": None,
            "total_results": 1,
            "status": "success",
            "engine_outcomes": OUTCOMES_OK,
            "fallback": FALLBACK_OK,
            "request_id": "req-test",
        }


async def test_response_building_bug_is_internal_error_not_search_failed():
    async with Client(_app(BrokenShapeService())) as client:
        result = await client.call_tool("full_web_search", {"query": "q"}, raise_on_error=False)
    assert result.is_error
    assert result.structured_content["error"]["code"] == "internal_error"
    assert "NoneType" not in result.content[0].text


class SummaryService:
    async def search_summaries(self, query, filters):
        return {
            "query": query,
            "total_results": 2,
            "status": "success",
            "engine_outcomes": OUTCOMES_SUMMARY,
            "fallback": FALLBACK_OK,
            "request_id": "req-test",
            "results": [
                {
                    "title": "S",
                    "url": "https://s.example",
                    "description": "D",
                    "timestamp": "t",
                    "published_date": "2026-01-01",
                    "engines": ["DDGS"],
                },
                {
                    "title": "NoEng",
                    "url": "https://n.example",
                    "description": "D",
                    "timestamp": "t",
                },
            ],
        }


async def test_summaries_schema_published_date_and_defaults():
    async with Client(_app(SummaryService())) as client:
        result = await client.call_tool("get_web_search_summaries", {"query": "q"})
    assert not result.is_error
    schemas.SummaryResponse.model_validate(result.structured_content)
    items = result.structured_content["results"]
    assert items[0]["published_date"] == "2026-01-01"
    assert items[0]["retrieved_at"] == items[1]["retrieved_at"]
    assert items[1]["engines"] == [] and items[1]["published_date"] is None
    assert "engines" in items[1]


class FailingSummaryService:
    async def search_summaries(self, query, filters):
        raise SearchExecutionError(
            "all_engines_failed",
            [EngineOutcome("DDGS", "primary", "error", 0, "execution_failed", True, None)],
        )


async def test_summaries_failure_returns_structured_envelope():
    async with Client(_app(FailingSummaryService())) as client:
        result = await client.call_tool(
            "get_web_search_summaries", {"query": "q"}, raise_on_error=False
        )
    assert result.is_error
    assert result.structured_content["error"]["code"] == "search_failed"
    details = result.structured_content["error"]["details"]
    assert details["reason"] == "all_engines_failed"


class EmptyService:
    async def search_summaries(self, query, filters):
        return {
            "query": query,
            "total_results": 0,
            "status": "empty",
            "engine_outcomes": OUTCOMES_EMPTY,
            "fallback": FALLBACK_OK,
            "request_id": "req-test",
            "results": [],
        }

    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        return {
            "query": query,
            "total_results": 0,
            "status": "empty",
            "engine_outcomes": OUTCOMES_EMPTY,
            "fallback": FALLBACK_OK,
            "request_id": "req-test",
            "results": [],
        }


async def test_empty_results_validate_as_empty_list():
    async with Client(_app(EmptyService())) as client:
        result = await client.call_tool("get_web_search_summaries", {"query": "q"})
    schemas.SummaryResponse.model_validate(result.structured_content)
    assert result.structured_content["status"] == "empty"
    assert result.structured_content["results"] == []
    assert result.structured_content["total_results"] == 0


async def test_full_search_empty_validates_as_empty_list():
    async with Client(_app(EmptyService())) as client:
        result = await client.call_tool("full_web_search", {"query": "q", "include_content": False})
    schemas.SearchResponse.model_validate(result.structured_content)
    assert result.structured_content["status"] == "empty"
    assert result.structured_content["results"] == []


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
    assert "one two three" in result.content[0].text


async def test_single_page_unsafe_url_code():
    exc = UnsafeURLError("scheme 'file' is not allowed")
    async with Client(_app(PageService(exc))) as client:
        result = await client.call_tool(
            "get_single_web_page_content", {"url": "file:///etc/passwd"}, raise_on_error=False
        )
    assert result.is_error
    assert result.structured_content["error"]["code"] == "url_not_allowed"
    assert "URL not allowed: scheme 'file' is not allowed" in result.content[0].text


class ControlledExtractor:
    async def extract(self, url: str, max_length: Optional[int] = None) -> str:
        if "fail" in url:
            raise RuntimeError("extractor secret detail")
        if "empty" in url:
            return ""
        return "usable extracted content " * 20


async def _real_service(searxng_client):
    from features.web_search.url_safety import URLGuard

    from .conftest import FakeBrowser

    guard = URLGuard(resolver=make_resolver({}))

    return WebSearchService(
        guard=guard,
        http_client=mock_client(lambda request: httpx.Response(404), guard),
        browser=FakeBrowser(),
        searxng_client=searxng_client,
    )


async def test_real_service_all_engines_fail_is_search_failed_for_full_and_summaries():
    searxng = FakeSearxng(error=RuntimeError("engine secret detail"))
    service = await _real_service(searxng)
    try:
        async with Client(_app(service)) as client:
            full = await client.call_tool("full_web_search", {"query": "q"}, raise_on_error=False)
            summaries = await client.call_tool(
                "get_web_search_summaries", {"query": "q"}, raise_on_error=False
            )
    finally:
        await service.aclose()
    for result in (full, summaries):
        assert result.is_error
        error = result.structured_content["error"]
        assert error["code"] == "search_failed"
        details = error["details"]
        assert details["reason"] == "all_engines_failed"
        assert details["engine_outcomes"][0]["engine"] == "SearXNG"
        assert details["engine_outcomes"][0]["error_code"] == "execution_failed"
        assert details["fallback"] == {
            "engine": None,
            "status": "not_configured",
            "reason": "no_fallback_engine",
        }
        assert "engine secret detail" not in result.content[0].text


async def test_real_service_all_engines_fail_produces_safe_diagnostic():
    from .conftest import FakeSearxng

    searxng = FakeSearxng(error=RuntimeError("engine secret detail"))
    service = await _real_service(searxng)
    try:
        with pytest.raises(SearchExecutionError) as exc:
            await service.search_summaries("q", SearchFilters())
        assert exc.value.outcomes[0].engine == "SearXNG"
        assert exc.value.outcomes[0].status == "error"
        assert exc.value.outcomes[0].error_code == "execution_failed"
        assert exc.value.outcomes[0].retryable is True
        assert "engine secret detail" not in str(exc.value)
    finally:
        await service.aclose()


async def test_real_service_legitimate_empty_for_full_and_summaries():
    from .conftest import FakeSearxng

    service = await _real_service(FakeSearxng([]))
    try:
        async with Client(_app(service)) as client:
            full = await client.call_tool(
                "full_web_search", {"query": "q", "include_content": False}
            )
            summaries = await client.call_tool("get_web_search_summaries", {"query": "q"})
    finally:
        await service.aclose()
    for result in (full, summaries):
        assert not result.is_error
        assert result.structured_content["status"] == "empty"
        assert result.structured_content["results"] == []
        assert result.structured_content["engine_outcomes"][0]["status"] == "empty"


async def test_real_service_partial_success_for_full_and_summaries():
    from .conftest import FakeSearxng

    searxng = FakeSearxng(
        [SearchResult(title="Kept", url="https://a.example", description="A")],
        unresponsive=[("qwant", "CAPTCHA")],
    )
    service = await _real_service(searxng)
    try:
        async with Client(_app(service)) as client:
            full = await client.call_tool(
                "full_web_search", {"query": "q", "limit": 1, "include_content": False}
            )
            summaries = await client.call_tool(
                "get_web_search_summaries", {"query": "q", "limit": 1}
            )
    finally:
        await service.aclose()
    for result in (full, summaries):
        assert not result.is_error
        assert result.structured_content["status"] == "partial"
        assert result.structured_content["results"][0]["title"] == "Kept"
        outcomes = result.structured_content["engine_outcomes"]
        assert [(o["engine"], o["status"]) for o in outcomes] == [
            ("SearXNG", "success"),
            ("qwant", "error"),
        ]
        assert outcomes[1]["error_code"] == "blocked"
        assert outcomes[1]["retryable"] is False and outcomes[1]["upstream_status"] is None
        assert result.structured_content["fallback"] == {
            "engine": None,
            "status": "not_configured",
            "reason": "no_fallback_engine",
        }


async def test_real_service_extraction_states_and_preserved_error(caplog):
    from .conftest import FakeSearxng

    searxng = FakeSearxng(
        [
            SearchResult(title="ok", url="https://example.com/success", description=""),
            SearchResult(title="blank", url="https://example.com/empty", description=""),
            SearchResult(title="bad", url="https://example.com/fail", description=""),
        ]
    )
    service = await _real_service(searxng)
    service.extractor = ControlledExtractor()
    caplog.set_level(logging.WARNING)
    try:
        async with Client(_app(service)) as client:
            result = await client.call_tool(
                "full_web_search", {"query": "q", "limit": 3, "include_content": True}
            )
    finally:
        await service.aclose()
    assert not result.is_error
    schemas.SearchResponse.model_validate(result.structured_content)
    by_url = {item["url"]: item for item in result.structured_content["results"]}
    assert by_url["https://example.com/success"]["fetch_status"] == "success"
    assert by_url["https://example.com/empty"]["fetch_status"] == "empty"
    assert by_url["https://example.com/fail"]["fetch_status"] == "error"
    assert by_url["https://example.com/fail"]["error_code"] == "extraction_failed"
    assert "extractor secret detail" not in str(result.structured_content)
    assert "extractor secret detail" not in caplog.text
    assert "RuntimeError" in caplog.text


async def test_real_service_include_content_false_is_not_requested():
    from .conftest import FakeSearxng

    service = await _real_service(
        FakeSearxng([SearchResult(title="ok", url="https://example.com/a", description="")])
    )
    try:
        async with Client(_app(service)) as client:
            result = await client.call_tool(
                "full_web_search", {"query": "q", "limit": 1, "include_content": False}
            )
    finally:
        await service.aclose()
    item = result.structured_content["results"][0]
    assert item["fetch_status"] == "not_requested"


async def test_malformed_boundary_row_is_internal_error():
    from .conftest import FakeSearxng

    service = await _real_service(
        FakeSearxng(
            [
                SearchResult(
                    title="bad",
                    url="https://example.com/a",
                    description="",
                    published_date=123,  # type: ignore[arg-type]
                )
            ]
        )
    )
    try:
        async with Client(_app(service)) as client:
            result = await client.call_tool(
                "full_web_search", {"query": "q", "include_content": False}, raise_on_error=False
            )
    finally:
        await service.aclose()
    assert result.is_error
    assert result.structured_content["error"]["code"] == "internal_error"
    assert "123" not in str(result.structured_content)


async def test_null_metadata_row_stays_a_success():
    from features.web_search import schemas as schemas_module

    model = schemas_module.build_search_response(
        {
            "query": "q",
            "total_results": 1,
            "status": "success",
            "engine_outcomes": OUTCOMES_OK,
            "fallback": FALLBACK_DECISION,
            "request_id": "req-test",
            "results": [
                {
                    "title": None,
                    "url": None,
                    "description": None,
                    "published_date": None,
                    "full_content": None,
                    "content_preview": None,
                    "word_count": 0,
                    "fetch_status": "not_requested",
                    "error": None,
                }
            ],
        }
    )
    assert model.results[0].title == ""
    assert model.results[0].url == ""
    assert model.results[0].published_date is None


async def test_broken_extraction_exception_str_is_sanitized():
    from .conftest import FakeSearxng

    class WhitespaceExtractor:
        async def extract(self, url, max_length=None):
            raise RuntimeError("   ")

    service = await _real_service(
        FakeSearxng([SearchResult(title="bad", url="https://example.com/x", description="")])
    )
    service.extractor = WhitespaceExtractor()
    try:
        async with Client(_app(service)) as client:
            result = await client.call_tool("full_web_search", {"query": "q", "limit": 1})
    finally:
        await service.aclose()
    assert not result.is_error
    item = result.structured_content["results"][0]
    assert item["fetch_status"] == "error"
    assert item["error_code"] == "extraction_failed"
    assert item["error"] == "Could not extract page content"


async def test_builder_defaults_missing_fetch_status_to_not_requested():
    model = schemas.build_search_response(
        {
            "query": "q",
            "total_results": 1,
            "status": "success",
            "engine_outcomes": OUTCOMES_OK,
            "fallback": FALLBACK_DECISION,
            "request_id": "req-test",
            "results": [
                {
                    "title": "T",
                    "url": "https://a.example",
                    "description": "D",
                    "engines": ["SearXNG"],
                    "published_date": None,
                }
            ],
        }
    )
    item = model.results[0]
    assert item.fetch_status == "not_requested"
    assert item.full_content is None
    assert item.content_preview is None
    assert item.word_count == 0
    assert item.error is None


async def test_advertised_schema_requires_fields_and_rejects_unknown_enums():
    schema = schemas.SearchResponse.model_json_schema()
    assert set(schema["required"]) == {
        "query",
        "results",
        "total_results",
        "status",
        "engine_outcomes",
        "fallback",
        "request_id",
    }
    assert schema["properties"]["status"]["enum"] == ["success", "partial", "empty"]
    item = schema["$defs"]["SearchResultItem"]
    assert set(item["required"]) == {
        "title",
        "url",
        "description",
        "engines",
        "published_date",
        "retrieved_at",
        "full_content",
        "content_preview",
        "word_count",
        "fetch_status",
        "error_code",
        "error",
    }
    assert item["properties"]["fetch_status"]["enum"] == [
        "not_requested",
        "success",
        "empty",
        "error",
    ]
    assert item["properties"]["error_code"]["anyOf"][0]["enum"] == [
        "url_not_allowed",
        "fetch_failed",
        "timeout",
        "extraction_failed",
        "blocked",
    ]
    outcome_schema = schema["$defs"]["EngineOutcomeItem"]
    assert set(outcome_schema["required"]) == {
        "engine",
        "role",
        "status",
        "result_count",
        "error_code",
        "retryable",
        "upstream_status",
    }
    assert outcome_schema["properties"]["role"]["enum"] == ["primary", "fallback"]
    assert outcome_schema["properties"]["status"]["enum"] == [
        "success",
        "empty",
        "error",
        "timeout",
        "unsupported",
    ]
    assert outcome_schema["properties"]["error_code"]["anyOf"][0]["enum"] == [
        "timeout",
        "rate_limited",
        "blocked",
        "unexpected_response",
        "http_error",
        "network_error",
        "execution_failed",
        "invalid_result",
    ]
    assert set(schemas.SummaryResponse.model_json_schema()["required"]) == set(schema["required"])
    assert set(schemas.SummaryItem.model_json_schema()["required"]) == {
        "title",
        "url",
        "description",
        "engines",
        "published_date",
        "retrieved_at",
    }
    assert set(schemas.PageContent.model_json_schema()["required"]) == {
        "url",
        "content",
        "word_count",
        "request_id",
        "retrieved_at",
    }
    base = {
        "query": "q",
        "results": [],
        "total_results": 0,
        "status": "empty",
        "engine_outcomes": [
            {
                "engine": "SearXNG",
                "role": "primary",
                "status": "empty",
                "result_count": 0,
                "error_code": None,
                "retryable": False,
                "upstream_status": None,
            }
        ],
        "fallback": FALLBACK_DECISION,
        "request_id": "req-test",
    }
    jsonschema.validate(base, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**base, "status": "garbage"}, schema)
    missing = dict(base)
    missing.pop("total_results")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(missing, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(
            {**base, "engine_outcomes": [{"engine": "SearXNG", "role": "primary"}]},
            schema,
        )


async def test_real_service_resolver_failure_is_safe_url_not_allowed():
    from .conftest import FakeSearxng

    async def failing_resolver(host):
        raise OSError("Name or service not known secret resolver detail")

    guard = URLGuard(resolver=failing_resolver)
    service = WebSearchService(
        guard=guard,
        http_client=mock_client(lambda request: httpx.Response(404), guard),
        browser=FakeBrowser(),
        searxng_client=FakeSearxng(),
    )
    try:
        async with Client(_app(service)) as client:
            result = await client.call_tool(
                "get_single_web_page_content",
                {"url": "https://nope.invalid/private?token=SECRET-VALUE"},
                raise_on_error=False,
            )
    finally:
        await service.aclose()
    assert result.is_error
    assert result.structured_content["error"]["code"] == "url_not_allowed"
    text = result.content[0].text + str(result.structured_content)
    assert "URL not allowed: could not resolve host 'nope.invalid'" in text
    assert "Name or service not known" not in text
    assert "SECRET-VALUE" not in text


class InvalidOutcomeService:
    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        raise SearchExecutionError(
            "all_engines_failed",
            [EngineOutcome("X", "primary", "bogus", 0, None, False, None)],  # type: ignore[arg-type]
        )


async def test_invalid_search_execution_outcome_is_provider_internal_error():
    async with Client(_app(InvalidOutcomeService())) as client:
        result = await client.call_tool("full_web_search", {"query": "q"}, raise_on_error=False)
    assert result.is_error
    assert result.structured_content["error"]["code"] == "internal_error"
    assert "bogus" not in str(result.structured_content)
