import httpx
import pytest

from features.web_search.filters import SearchFilters
from features.web_search.models import SearchEngineUnexpectedResponseError
from features.web_search.searxng import (
    SearxngClient,
    SearxngResponse,
    classify_unresponsive_reason,
    parse_searxng_response,
    unresponsive_outcomes,
)


def test_parse_preserves_order_attribution_and_dates():
    payload = {
        "results": [
            {
                "url": "https://a.example/1",
                "title": "A",
                "content": "desc a",
                "engines": ["startpage", "bing"],
                "publishedDate": "2026-01-02T03:04:05+00:00",
                "engine": "startpage",
            },
            {
                "url": "https://b.example/2",
                "title": "B",
                "content": "desc b",
                "engine": "duckduckgo",
                "pubdate": "2026-01-01 00:00:00+0000",
            },
            {"url": "https://c.example/3"},
        ],
        "unresponsive_engines": [["qwant", "Suspended: CAPTCHA"]],
    }
    parsed = parse_searxng_response(payload, upstream_status=200)
    assert isinstance(parsed, SearxngResponse)
    assert [r.url for r in parsed.results] == [
        "https://a.example/1",
        "https://b.example/2",
        "https://c.example/3",
    ]
    assert parsed.results[0].engines == ["startpage", "bing"]
    assert parsed.results[0].published_date == "2026-01-02T03:04:05+00:00"
    assert parsed.results[1].engines == ["duckduckgo"]
    assert parsed.results[1].published_date == "2026-01-01 00:00:00+0000"
    assert parsed.results[2].title == "" and parsed.results[2].description == ""
    assert parsed.results[2].engines == []
    assert parsed.results[2].published_date is None
    assert parsed.raw_result_count == 3 and parsed.malformed_count == 0
    assert parsed.unresponsive_engines == [("qwant", "Suspended: CAPTCHA")]


def test_empty_or_null_dates_stay_null_and_empty_published_falls_back():
    parsed = parse_searxng_response(
        {
            "results": [
                {"url": "https://a.example", "publishedDate": "", "pubdate": "2025-05-05"},
                {"url": "https://b.example", "publishedDate": None, "pubdate": None},
                {"url": "https://c.example", "publishedDate": "  ", "pubdate": "fallback"},
            ]
        }
    )
    dates = [r.published_date for r in parsed.results]
    assert dates == ["2025-05-05", None, "fallback"]


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "not-a-dict",
        {},
        {"results": "bad"},
        {"results": None},
        {"results": []},
    ],
)
def test_malformed_payload_shapes_raise_unexpected(bad):
    if bad == {"results": []}:
        parsed = parse_searxng_response(bad, upstream_status=200)
        assert parsed.raw_result_count == 0 and parsed.results == []
        return
    with pytest.raises(SearchEngineUnexpectedResponseError) as exc:
        parse_searxng_response(bad, upstream_status=200)
    assert exc.value.upstream_status == 200


@pytest.mark.parametrize(
    "bad_unresponsive",
    ["oops", {"a": "b"}, [["only-engine"]], [["engine", 1]], [["", "timeout"]]],
)
def test_malformed_unresponsive_engines_fail_payload(bad_unresponsive):
    with pytest.raises(SearchEngineUnexpectedResponseError):
        parse_searxng_response(
            {"results": [], "unresponsive_engines": bad_unresponsive}, upstream_status=200
        )


def test_malformed_rows_are_skipped_and_counted():
    parsed = parse_searxng_response(
        {
            "results": [
                "not-a-dict",
                {"url": 123, "title": "bad"},
                {"url": "https://a.example", "title": 5},
                {"url": "https://b.example", "content": ["bad"]},
                {"url": "https://c.example", "engine": 7},
                {"url": "https://d.example", "engines": "bing"},
                {"url": "https://e.example", "publishedDate": 123},
                {
                    "url": "https://good.example",
                    "title": "Good",
                    "content": "ok",
                    "engines": ["bing"],
                },
            ],
            "unresponsive_engines": None,
        }
    )
    assert parsed.raw_result_count == 8
    assert parsed.malformed_count == 7
    assert [r.url for r in parsed.results] == ["https://good.example"]
    assert parsed.unresponsive_engines == []


def test_all_malformed_rows_keep_raw_count():
    parsed = parse_searxng_response({"results": [{"url": 1}, "bad"]}, upstream_status=200)
    assert parsed.raw_result_count == 2
    assert parsed.malformed_count == 2
    assert parsed.results == []


@pytest.mark.parametrize(
    "reason, code",
    [
        ("CAPTCHA", "blocked"),
        ("access denied", "blocked"),
        ("Suspended: too many requests", "rate_limited"),
        ("timeout", "timeout"),
        ("Suspended: timeout", "timeout"),
        ("network error", "network_error"),
        ("HTTP connection error", "network_error"),
        ("SSL error: cert", "network_error"),
        ("HTTP error", "http_error"),
        ("parsing error", "unexpected_response"),
        ("HTTP protocol error", "unexpected_response"),
        ("unexpected crash", "unexpected_response"),
        ("server API error", "execution_failed"),
        ("délai dépassé", "execution_failed"),
    ],
)
def test_unresponsive_reason_classification(reason, code):
    assert classify_unresponsive_reason(reason) == code


def test_unresponsive_outcomes_are_non_retryable_and_ordered():
    outcomes = unresponsive_outcomes([("qwant", "access denied"), ("ddg", "too many requests")])
    assert [o.engine for o in outcomes] == ["qwant", "ddg"]
    assert [o.error_code for o in outcomes] == ["blocked", "rate_limited"]
    for outcome in outcomes:
        assert outcome.role == "primary" and outcome.status == "error"
        assert outcome.result_count == 0
        assert outcome.retryable is False and outcome.upstream_status is None


@pytest.mark.asyncio
async def test_client_request_params_and_path_prefix():
    seen = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"results": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    backend = SearxngClient("http://searxng:8080/searxng", timeout=2.0, http_client=client)
    filters = SearchFilters.from_tool_args(
        limit=3, recency_days=7, source="news", language="FR", country="ca"
    )
    response = await backend.search("hello world", filters)
    assert response.results == []
    assert len(seen) == 1
    request = seen[0]
    assert request.method == "GET"
    assert request.url.path == "/searxng/search"
    assert request.url.params["q"] == "hello world"
    assert request.url.params["format"] == "json"
    assert request.url.params["categories"] == "news"
    assert request.url.params["time_range"] == "week"
    assert request.url.params["language"] == "fr-CA"
    await backend.aclose()
    assert client.is_closed is True


@pytest.mark.asyncio
async def test_client_rejects_redirect_even_with_json_body():
    seen = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        if len(seen) == 1:
            return httpx.Response(
                302,
                headers={"Location": "http://169.254.169.254/latest/meta-data/"},
                json={"results": [{"url": "https://ok.example"}]},
            )
        raise AssertionError("redirect target must not be requested")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    backend = SearxngClient("http://searxng:8080", timeout=2.0, http_client=client)
    with pytest.raises(SearchEngineUnexpectedResponseError) as exc:
        await backend.search("q", SearchFilters())
    assert exc.value.upstream_status == 302
    assert len(seen) == 1
    await backend.aclose()


@pytest.mark.asyncio
async def test_client_http_errors_propagate_status():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="busy")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    backend = SearxngClient("http://searxng:8080", timeout=2.0, http_client=client)
    with pytest.raises(httpx.HTTPStatusError) as exc:
        await backend.search("q", SearchFilters())
    assert exc.value.response.status_code == 503
    await backend.aclose()


@pytest.mark.asyncio
async def test_client_invalid_json_is_unexpected_response():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    backend = SearxngClient("http://searxng:8080", timeout=2.0, http_client=client)
    with pytest.raises(SearchEngineUnexpectedResponseError) as exc:
        await backend.search("q", SearchFilters())
    assert exc.value.upstream_status == 200
    await backend.aclose()


@pytest.mark.asyncio
async def test_client_applies_configured_timeout_to_request():
    seen = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"results": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    backend = SearxngClient("http://searxng:8080", timeout=2.0, http_client=client)
    await backend.search("q", SearchFilters())
    assert seen[0].extensions["timeout"] == {
        "connect": 2.0,
        "read": 2.0,
        "write": 2.0,
        "pool": 2.0,
    }
    await backend.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [201, 202, 204])
async def test_client_rejects_non_200_success_status(status):
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"results": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    backend = SearxngClient("http://searxng:8080", timeout=2.0, http_client=client)
    with pytest.raises(SearchEngineUnexpectedResponseError) as exc:
        await backend.search("q", SearchFilters())
    assert exc.value.upstream_status == status
    await backend.aclose()


@pytest.mark.asyncio
async def test_client_malformed_unresponsive_field_through_search():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": [], "unresponsive_engines": [["qwant"]]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    backend = SearxngClient("http://searxng:8080", timeout=2.0, http_client=client)
    with pytest.raises(SearchEngineUnexpectedResponseError) as exc:
        await backend.search("q", SearchFilters())
    assert exc.value.upstream_status == 200
    await backend.aclose()
    assert client.is_closed is True


@pytest.mark.asyncio
async def test_unresponsive_engine_names_are_stripped():
    parsed = parse_searxng_response(
        {"results": [], "unresponsive_engines": [[" qwant ", "timeout"]]},
        upstream_status=200,
    )
    assert parsed.unresponsive_engines == [("qwant", "timeout")]


@pytest.mark.asyncio
async def test_default_client_is_unguarded_and_does_not_follow_redirects():
    backend = SearxngClient("http://searxng:8080", timeout=2.0)
    try:
        assert backend._client.follow_redirects is False
        assert backend._client.event_hooks["request"] == []
    finally:
        await backend.aclose()
    assert backend._client.is_closed is True


@pytest.mark.asyncio
async def test_injected_following_client_cannot_follow_redirect():
    seen = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        if len(seen) == 1:
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/"})
        raise AssertionError("redirect target must not be requested")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    backend = SearxngClient("http://searxng:8080", timeout=2.0, http_client=client)
    with pytest.raises(SearchEngineUnexpectedResponseError) as exc:
        await backend.search("q", SearchFilters())
    assert exc.value.upstream_status == 302
    assert len(seen) == 1
    await backend.aclose()
