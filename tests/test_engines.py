import httpx
import pytest
from ddgs.exceptions import DDGSException, RatelimitException
from ddgs.exceptions import TimeoutException as DdgsTimeoutException

from features.web_search.engines import (
    BraveApiEngine,
    BraveBrowserEngine,
    DdgsEngine,
    DuckDuckGoHtmlEngine,
    convert_ddgs_result,
    parse_ddg_html,
    strip_tags,
)
from features.web_search.filters import SearchFilters
from features.web_search.models import (
    SearchEngineBlockedError,
    SearchEngineExecutionError,
    SearchEngineRateLimitError,
    SearchEngineTimeoutError,
    SearchEngineUnexpectedResponseError,
)

from .conftest import FakeBrowser, FakePage, mock_client

BRAVE_WEB_RESPONSE = {
    "web": {
        "results": [
            {
                "title": "Model Context Protocol",
                "url": "https://modelcontextprotocol.io/",
                "description": "The <strong>Model Context Protocol</strong> &amp; its spec",
            },
            {
                "title": "MCP on GitHub",
                "url": "https://github.com/modelcontextprotocol",
                "description": "Org",
                "age": "2 days ago",
            },
        ]
    }
}


async def test_brave_api_web_search(guard):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = request.url
        seen["token"] = request.headers.get("X-Subscription-Token")
        return httpx.Response(200, json=BRAVE_WEB_RESPONSE)

    async with mock_client(handler, guard) as client:
        engine = BraveApiEngine("secret-key", client)
        filters = SearchFilters.from_tool_args(limit=2, recency_days=7, language="en", country="us")
        results = await engine.search("model context protocol", filters)

    assert seen["url"].path == "/res/v1/web/search"
    assert dict(seen["url"].params) == {
        "q": "model context protocol",
        "count": "2",
        "country": "US",
        "search_lang": "en",
        "freshness": "pw",
    }
    assert seen["token"] == "secret-key"
    assert [r.url for r in results] == [
        "https://modelcontextprotocol.io/",
        "https://github.com/modelcontextprotocol",
    ]
    assert results[0].description == "The Model Context Protocol & its spec"
    assert results[0].published_date is None  # no age in the raw item -> null, not invented
    assert (
        results[1].published_date == "2 days ago"
    )  # engine date verbatim, not folded into timestamp


async def test_brave_api_news_uses_news_endpoint(guard):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/res/v1/news/search"
        return httpx.Response(
            200,
            json={
                "results": [
                    {"title": "Headline", "url": "https://news.example/a", "description": "Story"}
                ]
            },
        )

    async with mock_client(handler, guard) as client:
        results = await BraveApiEngine("k", client).search("q", SearchFilters(source="news"))
    assert [r.title for r in results] == ["Headline"]


async def test_brave_api_skips_images(guard):
    def handler(request):
        raise AssertionError("should not be called")

    async with mock_client(handler, guard) as client:
        assert await BraveApiEngine("k", client).search("q", SearchFilters(source="images")) == []


@pytest.mark.parametrize("status", [401, 429])
async def test_brave_api_errors_raise(guard, status):
    async with mock_client(lambda request: httpx.Response(status), guard) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await BraveApiEngine("k", client).search("q", SearchFilters())


@pytest.mark.parametrize(
    "method, item, url, description",
    [
        (
            "text",
            {"title": "T", "href": "https://a.example", "body": "B"},
            "https://a.example",
            "B",
        ),
        (
            "news",
            {"title": "T", "url": "https://n.example", "body": "B", "date": "2026-10-01"},
            "https://n.example",
            "B",
        ),
        (
            "images",
            {
                "title": "T",
                "url": "https://page.example",
                "image": "https://img.example/1.png",
                "source": "Bing",
            },
            "https://page.example",
            "Bing | https://img.example/1.png",
        ),
        (
            "videos",
            {"title": "T", "content": "https://video.example/v", "description": "D"},
            "https://video.example/v",
            "D",
        ),
    ],
)
def test_convert_ddgs_result(method, item, url, description):
    result = convert_ddgs_result(item, method)
    assert (result.title, result.url, result.description) == ("T", url, description)


@pytest.mark.parametrize(
    "method, item, expected_url",
    [
        (
            "text",
            {
                "title": "T",
                "href": "//duckduckgo.com/l/?uddg=https%3A%2F%2Fa.example&rut=abc",
                "body": "B",
            },
            "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fa.example&rut=abc",
        ),
        (
            "news",
            {
                "title": "T",
                "url": "//duckduckgo.com/l/?uddg=https%3A%2F%2Fn.example",
                "body": "B",
            },
            "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fn.example",
        ),
        (
            "images",
            {"title": "T", "url": "//example.com/path?x=1"},
            "https://example.com/path?x=1",
        ),
        (
            "videos",
            {"title": "T", "content": "//duckduckgo.com/l/?uddg=https%3A%2F%2Fv.example"},
            "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fv.example",
        ),
    ],
)
def test_convert_ddgs_result_normalizes_protocol_relative_urls(method, item, expected_url):
    result = convert_ddgs_result(item, method)
    assert result.url == expected_url


def test_convert_ddgs_news_keeps_date():
    result = convert_ddgs_result({"date": "2026-10-01"}, "news")
    assert result.published_date == "2026-10-01"
    assert result.timestamp != "2026-10-01"  # timestamp is a retrieval stamp, not the engine date


def test_convert_ddgs_news_without_date_has_no_published_date():
    # A DDGS news item that gave no date must yield null, never a fabricated/stamped date.
    assert convert_ddgs_result({"title": "T"}, "news").published_date is None


class FakeDDGS:
    calls = []

    def text(self, query, **kwargs):
        FakeDDGS.calls.append(("text", query, kwargs))
        return [{"title": "Result", "href": "https://a.example", "body": "Body"}]

    def news(self, query, **kwargs):
        FakeDDGS.calls.append(("news", query, kwargs))
        return [{"title": "News", "url": "https://n.example", "body": "Body", "date": "today"}]

    def images(self, query, **kwargs):
        FakeDDGS.calls.append(("images", query, kwargs))
        return []

    def videos(self, query, **kwargs):
        FakeDDGS.calls.append(("videos", query, kwargs))
        return []


async def test_ddgs_engine_passes_real_ddgs_parameters():
    FakeDDGS.calls = []
    engine = DdgsEngine("auto", ddgs_factory=FakeDDGS)

    await engine.search(
        "climate", SearchFilters.from_tool_args(limit=3, recency_days=30, country="fr")
    )
    news = await engine.search("headlines", SearchFilters(source="news"))

    assert FakeDDGS.calls[0] == (
        "text",
        "climate",
        {"max_results": 3, "backend": "auto", "timelimit": "m", "region": "fr-fr"},
    )
    assert FakeDDGS.calls[1][0] == "news"
    assert news[0].url == "https://n.example"


@pytest.mark.parametrize("backend", [None, "", "   "])
async def test_ddgs_engine_unset_or_blank_backend_uses_safe_defaults(backend):
    FakeDDGS.calls = []
    engine = DdgsEngine(backend, ddgs_factory=FakeDDGS)

    await engine.search("climate", SearchFilters())
    await engine.search("headlines", SearchFilters(source="news"))
    await engine.search("pics", SearchFilters(source="images"))
    await engine.search("clips", SearchFilters(source="videos"))

    assert [call[2]["backend"] for call in FakeDDGS.calls] == [
        "startpage",
        "auto",
        "auto",
        "auto",
    ]


@pytest.mark.parametrize(
    "source, method",
    [("web", "text"), ("news", "news"), ("images", "images"), ("videos", "videos")],
)
async def test_ddgs_engine_explicit_backend_passes_through_verbatim(source, method):
    FakeDDGS.calls = []
    engine = DdgsEngine("startpage,yahoo", ddgs_factory=FakeDDGS)

    await engine.search("q", SearchFilters(source=source))

    assert FakeDDGS.calls == [(method, "q", {"max_results": 5, "backend": "startpage,yahoo"})]


async def test_ddgs_engine_preserves_padded_explicit_backend_verbatim():
    FakeDDGS.calls = []
    engine = DdgsEngine(" auto ", ddgs_factory=FakeDDGS)

    await engine.search("q", SearchFilters())

    assert FakeDDGS.calls == [("text", "q", {"max_results": 5, "backend": " auto "})]


DDG_HTML = """
<div class="result">
  <h2 class="result__title"><a href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fx%3D1&rut=abc">Example A</a></h2>
  <a class="result__snippet">Snippet A</a>
</div>
<div class="result">
  <h2 class="result__title"><a href="https://example.org/b">Example B</a></h2>
  <a class="result__snippet">Snippet B</a>
</div>
<div class="result"><h2 class="result__title"><a href="https://example.net/c">No snippet</a></h2></div>
"""


def test_parse_ddg_html_preserves_redirect_wrapper_and_skips_incomplete():
    results = parse_ddg_html(DDG_HTML, limit=10)
    assert [(r.title, r.url, r.description) for r in results] == [
        (
            "Example A",
            "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fx%3D1&rut=abc",
            "Snippet A",
        ),
        ("Example B", "https://example.org/b", "Snippet B"),
    ]
    assert len(parse_ddg_html(DDG_HTML, limit=1)) == 1


async def test_duckduckgo_html_engine(guard):
    def handler(request: httpx.Request) -> httpx.Response:
        assert dict(request.url.params) == {"q": "test", "kl": "us-en", "df": "w"}
        return httpx.Response(200, text=DDG_HTML)

    async with mock_client(handler, guard) as client:
        engine = DuckDuckGoHtmlEngine(client, lambda: "test-agent")
        results = await engine.search(
            "test", SearchFilters.from_tool_args(recency_days=7, country="us")
        )
    assert len(results) == 2


async def test_brave_browser_engine_drops_brave_links():
    page = FakePage(
        evaluate_result={
            "results": [
                {
                    "title": "Elaborate",
                    "url": "https://search.brave.com/ask?q=elaborate",
                    "description": "AI",
                },
                {"title": "Real", "url": "https://example.com/real", "description": "Real result"},
                {"title": "Brave home", "url": "https://brave.com/", "description": "Brave"},
            ],
            "bodyText": "Search results page",
            "blocked": False,
        }
    )
    engine = BraveBrowserEngine(FakeBrowser(page))

    results = await engine.search(
        "query", SearchFilters.from_tool_args(country="fr", recency_days=1)
    )

    assert [r.url for r in results] == ["https://example.com/real"]
    assert "country=FR" in page.visited[0] and "tf=d" in page.visited[0]


def test_strip_tags():
    assert strip_tags("<b>A</b> &amp; <i>B</i>") == "A & B"


@pytest.mark.parametrize("source", ["news", "images", "videos"])
async def test_scraping_engines_answer_web_only(guard, source):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text="")

    browser = FakeBrowser()
    async with mock_client(handler, guard) as client:
        filters = SearchFilters(source=source)
        assert await DuckDuckGoHtmlEngine(client, lambda: "ua").search("q", filters) == []
        assert await BraveBrowserEngine(browser).search("q", filters) == []

    assert requests == []
    assert browser.pages_opened == 0


def test_engines_declare_their_supported_sources():
    assert BraveApiEngine.supported_sources == frozenset({"web", "news"})
    assert DdgsEngine.supported_sources == frozenset({"web", "news", "images", "videos"})
    assert DuckDuckGoHtmlEngine.supported_sources == frozenset({"web"})
    assert BraveBrowserEngine.supported_sources == frozenset({"web"})


async def test_duckduckgo_html_genuine_no_results_returns_empty(guard):
    def handler(request):
        return httpx.Response(
            200, text='<html><body><div class="no-results">No results.</div></body></html>'
        )

    async with mock_client(handler, guard) as client:
        results = await DuckDuckGoHtmlEngine(client, lambda: "ua").search("q", SearchFilters())
    assert results == []


@pytest.mark.parametrize(
    "page,exc_type",
    [
        (
            '<html><body><form id="anomaly-form">Verify you are human</form></body></html>',
            SearchEngineBlockedError,
        ),
        (
            "<html><body><p>Verify you are human to continue</p></body></html>",
            SearchEngineBlockedError,
        ),
        (
            "<html><body><p>A completely different layout</p></body></html>",
            SearchEngineUnexpectedResponseError,
        ),
        (
            '<html><body><div class="result">missing title and snippet</div></body></html>',
            SearchEngineUnexpectedResponseError,
        ),
        ("", SearchEngineUnexpectedResponseError),
    ],
)
async def test_duckduckgo_html_blocked_or_unexpected_page_raises(guard, page, exc_type):
    def handler(request):
        return httpx.Response(200, text=page)

    async with mock_client(handler, guard) as client:
        with pytest.raises(exc_type):
            await DuckDuckGoHtmlEngine(client, lambda: "ua").search("q", SearchFilters())


async def test_duckduckgo_html_non_200_success_status_raises(guard):
    def handler(request):
        return httpx.Response(202, text=DDG_HTML)

    async with mock_client(handler, guard) as client:
        with pytest.raises(SearchEngineRateLimitError) as exc_info:
            await DuckDuckGoHtmlEngine(client, lambda: "ua").search("q", SearchFilters())
    assert exc_info.value.upstream_status == 202


async def test_brave_browser_genuine_no_results_returns_empty():
    page = FakePage(
        evaluate_result={"results": [], "bodyText": "No results found for query", "blocked": False}
    )
    engine = BraveBrowserEngine(FakeBrowser(page))
    assert await engine.search("query", SearchFilters()) == []


@pytest.mark.parametrize(
    "payload,exc_type",
    [
        (
            {"results": [], "bodyText": "Verify you are human", "blocked": True},
            SearchEngineBlockedError,
        ),
        (
            {"results": [], "bodyText": "Verify you are human", "blocked": False},
            SearchEngineBlockedError,
        ),
        (
            {"results": [], "bodyText": "A completely different layout", "blocked": False},
            SearchEngineUnexpectedResponseError,
        ),
        (["not", "a", "dict"], SearchEngineUnexpectedResponseError),
        (
            {"results": "not-a-list", "bodyText": "", "blocked": False},
            SearchEngineUnexpectedResponseError,
        ),
    ],
)
async def test_brave_browser_blocked_or_unexpected_page_raises(payload, exc_type):
    page = FakePage(evaluate_result=payload)
    engine = BraveBrowserEngine(FakeBrowser(page))
    with pytest.raises(exc_type):
        await engine.search("query", SearchFilters())


async def test_duckduckgo_html_blocked_page_through_service_is_error_not_empty(guard):
    from features.web_search.models import SearchExecutionError
    from features.web_search.service import WebSearchService

    def handler(request):
        return httpx.Response(200, text="<html><body><p>Verify you are human</p></body></html>")

    async with mock_client(handler, guard) as client:
        engine = DuckDuckGoHtmlEngine(client, lambda: "ua")
        service = WebSearchService(guard=guard, engines=[engine], fallback_engine=None)
        try:
            with pytest.raises(SearchExecutionError) as exc_info:
                await service.search_summaries("q", SearchFilters())
        finally:
            await service.aclose()
    assert exc_info.value.reason == "all_engines_failed"
    assert exc_info.value.outcomes[0].status == "error"


def test_convert_ddgs_video_keeps_published_date():
    result = convert_ddgs_result(
        {"title": "T", "content": "https://v.example", "published": "2026-12-01"}, "videos"
    )
    assert result.published_date == "2026-12-01"
    assert convert_ddgs_result({"content": "https://v.example"}, "videos").published_date is None


@pytest.mark.parametrize(
    "error, expected_type, message",
    [
        (DdgsTimeoutException("timed out"), SearchEngineTimeoutError, "timed out"),
        (RatelimitException("rate limited"), SearchEngineRateLimitError, "rate limited"),
        (DDGSException("provider failed"), SearchEngineExecutionError, "execution failed"),
    ],
)
async def test_ddgs_exception_classes_map_to_domain_errors(error, expected_type, message):
    class BrokenDDGS:
        def text(self, query, **kwargs):
            raise error

    engine = DdgsEngine(ddgs_factory=lambda: BrokenDDGS())
    with pytest.raises(expected_type):
        await engine.search("q", SearchFilters())


async def test_ddgs_no_results_exception_returns_empty():
    class NoResultsDDGS:
        def text(self, query, **kwargs):
            raise DDGSException("No results found.")

    engine = DdgsEngine(ddgs_factory=lambda: NoResultsDDGS())
    assert await engine.search("q", SearchFilters()) == []


def test_no_results_page_mentioning_captcha_is_empty_not_blocked():
    page = "<html><body>No results found for captcha</body></html>"
    assert parse_ddg_html(page, 5) == []


@pytest.mark.parametrize(
    "selector",
    ["id='anomaly-form'", "class='anomaly-modal'", "class='anomaly-form'", "id='captcha'"],
)
def test_provider_specific_anti_bot_selector_detected_without_phrase(selector):
    page = f"<html><body><div {selector}></div></body></html>"
    with pytest.raises(SearchEngineBlockedError):
        parse_ddg_html(page, 5)


async def test_ddgs_wrapped_ratelimit_exception_maps_to_rate_limited():
    class BrokenDDGS:
        def text(self, query, **kwargs):
            raise DDGSException(RatelimitException("backend throttled"))

    engine = DdgsEngine(ddgs_factory=lambda: BrokenDDGS())
    with pytest.raises(SearchEngineRateLimitError):
        await engine.search("q", SearchFilters())


async def test_brave_api_malformed_json_or_shape_is_unexpected_response(guard):
    from features.web_search.engines import BraveApiEngine

    class Handler:
        pass

    for response in (
        httpx.Response(200, content=b"{bad", headers={"content-type": "application/json"}),
        httpx.Response(200, json={"web": []}),
        httpx.Response(200, json={"web": {"results": "bad"}}),
    ):
        async with mock_client(lambda request, response=response: response, guard) as client:
            with pytest.raises(SearchEngineUnexpectedResponseError):
                await BraveApiEngine("key", client).search("q", SearchFilters())


async def test_ddgs_non_dict_rows_are_unexpected_response():
    class BadDDGS:
        def text(self, query, **kwargs):
            return ["not-a-dict"]

    engine = DdgsEngine(ddgs_factory=lambda: BadDDGS())
    with pytest.raises(SearchEngineUnexpectedResponseError):
        await engine.search("q", SearchFilters())


@pytest.mark.parametrize(
    "payload",
    [
        httpx.Response(
            200, json={"web": {"results": [{"title": 123, "url": "https://e.example"}]}}
        ),
        httpx.Response(200, json={"web": {"results": [{"title": "T", "url": 123}]}}),
    ],
)
async def test_brave_api_invalid_field_types_are_unexpected_response(guard, payload):
    from features.web_search.engines import BraveApiEngine

    async with mock_client(lambda request: payload, guard) as client:
        with pytest.raises(SearchEngineUnexpectedResponseError):
            await BraveApiEngine("key", client).search("q", SearchFilters())


def test_ddgs_invalid_field_types_are_unexpected_response():
    with pytest.raises(SearchEngineUnexpectedResponseError):
        convert_ddgs_result({"title": 123, "href": "https://e.example"}, "text")
    with pytest.raises(SearchEngineUnexpectedResponseError):
        convert_ddgs_result({"title": "T", "href": "https://e.example", "body": 123}, "text")
