"""Phase 02 extraction integrity, content-type routing and single-page error tests."""

import json
import logging

import httpx
import pytest
from fastmcp import Client, FastMCP

from config import WebSearchConfig
from features.web_search.filters import SearchFilters
from features.web_search.models import EXTRACTION_ERROR_MESSAGES, SearchResult
from features.web_search.service import WebSearchService
from features.web_search.tool import register_tool
from features.web_search.url_safety import URLGuard

from .conftest import FakeBrowser, make_resolver, mock_client


class FakeEngine:
    name = "Fake"
    supported_sources = frozenset({"web"})

    def __init__(self, results):
        self.results = results

    async def search(self, query, filters):
        return list(self.results)


def _service(handler, engines, browser=None, max_length=100000):
    guard = URLGuard(resolver=make_resolver({"intranet.internal": ["10.0.0.5"]}))
    client = mock_client(handler, guard)
    config = WebSearchConfig(brave_api_key=None, max_content_length=max_length)
    service = WebSearchService(
        config,
        guard=guard,
        http_client=client,
        browser=browser or FakeBrowser(),
        engines=engines,
        fallback_engine=None,
    )
    service.retry_base_delay_seconds = 0.0
    service.retry_max_delay_seconds = 0.0
    return service


async def test_blocked_extraction_preserves_result_and_sets_blocked(guard):
    engine = FakeEngine(
        [SearchResult(title="SO", url="https://blocked.example/q", description="D")]
    )
    service = _service(lambda request: httpx.Response(403), [engine])
    try:
        result = await service.search_and_extract("q", SearchFilters(limit=1), include_content=True)
    finally:
        await service.aclose()
    assert result["status"] == "success"
    item = result["results"][0]
    assert item["title"] == "SO"
    assert item["fetch_status"] == "error"
    assert item["error_code"] == "blocked"
    assert item["error"] == EXTRACTION_ERROR_MESSAGES["blocked"]
    assert item["full_content"] == ""


async def test_json_github_fixture_returns_pretty_json_without_browser():
    payload = {"name": "mcp-mixsearch", "stars": 12, "owner": {"login": "geosp"}}
    engine = FakeEngine(
        [SearchResult(title="repo", url="https://api.github.com/repos/geosp/x", description="D")]
    )
    browser = FakeBrowser()
    service = _service(
        lambda request: httpx.Response(
            200,
            headers={"content-type": "application/json; charset=utf-8"},
            text=json.dumps(payload),
        ),
        [engine],
        browser=browser,
    )
    try:
        result = await service.search_and_extract("q", SearchFilters(limit=1), include_content=True)
    finally:
        await service.aclose()
    item = result["results"][0]
    assert item["fetch_status"] == "success"
    assert item["full_content"] == json.dumps(payload, ensure_ascii=False, indent=2)
    assert item["content_preview"]
    assert item["word_count"] > 0
    assert browser.pages_opened == 0


async def test_text_xml_binary_routing_and_statuses(guard):
    engine = FakeEngine(
        [
            SearchResult(title="text", url="https://example.com/text", description=""),
            SearchResult(title="xml", url="https://example.com/xml", description=""),
            SearchResult(title="pdf", url="https://example.com/file.pdf", description=""),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/text":
            return httpx.Response(
                200,
                headers={"content-type": "text/plain"},
                text='{"captcha": "access denied"}',
            )
        if request.url.path == "/xml":
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text="<root><captcha>access denied</captcha></root>",
            )
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.4")

    service = _service(handler, [engine])
    try:
        result = await service.search_and_extract("q", SearchFilters(limit=3), include_content=True)
    finally:
        await service.aclose()
    by_title = {item["title"]: item for item in result["results"]}
    assert by_title["text"]["full_content"] == '{"captcha": "access denied"}'
    assert by_title["xml"]["full_content"] == "<root><captcha>access denied</captcha></root>"
    assert by_title["pdf"]["fetch_status"] == "error"
    assert by_title["pdf"]["error_code"] == "extraction_failed"
    assert by_title["pdf"]["error"] == EXTRACTION_ERROR_MESSAGES["extraction_failed"]


async def test_truncation_marker_and_word_count():
    engine = FakeEngine(
        [SearchResult(title="long", url="https://example.com/long", description="")]
    )
    html = "<html><body><article><p>" + ("word " * 100) + "</p></article></body></html>"
    service = _service(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=html),
        [engine],
        max_length=40,
    )
    try:
        result = await service.search_and_extract(
            "q", SearchFilters(limit=1), include_content=True, max_content_length=40
        )
    finally:
        await service.aclose()
    item = result["results"][0]
    assert item["full_content"].endswith("[Content truncated at 40 characters]")
    assert item["word_count"] == len(item["full_content"].split())


async def test_extraction_stage_logs_correlate_and_redact(caplog):
    engine = FakeEngine(
        [
            SearchResult(
                title="one", url="https://example.com/one?token=SECRET-URL-1", description=""
            ),
            SearchResult(
                title="two", url="https://example.com/two?token=SECRET-URL-2", description=""
            ),
        ]
    )

    def handler(request):
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            text='{"ok": true}',
        )

    service = _service(handler, [engine])
    caplog.set_level(logging.INFO, logger="features.web_search")
    try:
        result = await service.search_and_extract(
            "SECRET-QUERY", SearchFilters(limit=2), include_content=True
        )
    finally:
        await service.aclose()
    request_id = result["request_id"]
    log_text = caplog.text
    assert f"request_id={request_id}" in log_text
    assert "result_index=1" in log_text and "result_index=2" in log_text
    assert "extraction http fetch" in log_text
    assert "extraction content-type parse" in log_text
    assert "duration_ms=" in log_text
    assert "SECRET" not in log_text


async def test_single_page_blocked_maps_to_extraction_blocked(guard):
    guard = URLGuard(resolver=make_resolver({}))
    client = mock_client(lambda request: httpx.Response(403), guard)
    service = WebSearchService(
        WebSearchConfig(brave_api_key=None),
        guard=guard,
        http_client=client,
        browser=FakeBrowser(),
        engines=[],
        fallback_engine=None,
    )
    mcp = FastMCP("test")
    register_tool(mcp, service)
    try:
        async with Client(mcp) as c:
            result = await c.call_tool(
                "get_single_web_page_content",
                {"url": "https://example.com/blocked"},
                raise_on_error=False,
            )
    finally:
        await service.aclose()
    assert result.is_error
    error = result.structured_content["error"]
    assert error["code"] == "extraction_blocked"
    assert error["message"] == EXTRACTION_ERROR_MESSAGES["blocked"]
    assert error["details"]["upstream_status"] == 403
    assert "request_id" in error["details"]
    assert "Page is blocked or requires verification" in result.content[0].text
    assert "Error code: extraction_blocked" in result.content[0].text


@pytest.mark.parametrize(
    "handler, expected_code, expected_message",
    [
        (
            lambda request: httpx.Response(500),
            "fetch_failed",
            EXTRACTION_ERROR_MESSAGES["fetch_failed"],
        ),
        (
            lambda request: (_ for _ in ()).throw(
                httpx.ReadTimeout("slow", request=httpx.Request("GET", "https://x"))
            ),
            "timeout",
            EXTRACTION_ERROR_MESSAGES["timeout"],
        ),
        (
            lambda request: httpx.Response(
                200, headers={"content-type": "application/json"}, text="{bad"
            ),
            "extraction_failed",
            EXTRACTION_ERROR_MESSAGES["extraction_failed"],
        ),
    ],
)
async def test_single_page_extraction_codes(handler, expected_code, expected_message):
    guard = URLGuard(resolver=make_resolver({}))
    client = mock_client(handler, guard)
    service = WebSearchService(
        WebSearchConfig(brave_api_key=None),
        guard=guard,
        http_client=client,
        browser=FakeBrowser(),
        engines=[],
        fallback_engine=None,
    )
    mcp = FastMCP("test")
    register_tool(mcp, service)
    try:
        async with Client(mcp) as c:
            result = await c.call_tool(
                "get_single_web_page_content",
                {"url": "https://example.com/x"},
                raise_on_error=False,
            )
    finally:
        await service.aclose()
    assert result.is_error
    error = result.structured_content["error"]
    assert error["code"] == expected_code
    assert error["message"] == expected_message
    assert "request_id" in error["details"]


@pytest.mark.parametrize(
    "bad_url, expected_fragment",
    [
        ("https://[invalid", "URL is malformed"),
        ("https://example.com:badport/a", "URL is malformed"),
        ("https://example.com:99999/a", "URL is malformed"),
        ("https://example.com/\x00bad", "URL is malformed"),
        ("https://example.com/\nbad", "URL is malformed"),
        ("https://" + "a" * 70 + ".com/a", "URL has an invalid host"),
        ("https://exa\u200bmple.com/a", "URL is malformed"),
        ("https://example.com/\ud800", "URL is malformed"),
        ("https://example.com/\x80", "URL is malformed"),
        ("https://xn--a.com/a", "URL has an invalid host"),
        ("https://exa\xadmple.com/a", "URL is malformed"),
        ("https://example.com/\n", "URL is malformed"),
        ("https://example.com/ ", "URL is malformed"),
    ],
)
async def test_single_page_malformed_urls_are_url_not_allowed_not_internal_error(
    bad_url, expected_fragment
):
    guard = URLGuard(resolver=make_resolver({}))
    client = mock_client(lambda request: httpx.Response(200), guard)
    service = WebSearchService(
        WebSearchConfig(brave_api_key=None),
        guard=guard,
        http_client=client,
        browser=FakeBrowser(),
        engines=[],
        fallback_engine=None,
    )
    mcp = FastMCP("test")
    register_tool(mcp, service)
    try:
        async with Client(mcp) as c:
            result = await c.call_tool(
                "get_single_web_page_content",
                {"url": bad_url},
                raise_on_error=False,
            )
    finally:
        await service.aclose()
    assert result.is_error
    error = result.structured_content["error"]
    assert error["code"] == "url_not_allowed"
    assert expected_fragment in error["message"]
    assert "request_id" in error["details"]
