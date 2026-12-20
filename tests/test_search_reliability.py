"""Search diagnostics, URL integrity, row validation and observability tests."""

import asyncio
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from urllib.parse import quote

import httpx
import pytest
from fastmcp import Client, FastMCP
from pydantic import ValidationError

from config import WebSearchConfig
from features.web_search.filters import SearchFilters
from features.web_search.models import (
    SearchEngineBlockedError,
    SearchEngineRateLimitError,
    SearchEngineUnexpectedResponseError,
    SearchExecutionError,
    SearchResult,
)
from features.web_search.observability import (
    configure_third_party_logging,
    current_request_id,
    new_request_id,
    request_scope,
    safe_url_identifier,
)
from features.web_search.row_validation import (
    dedupe_results,
    normalize_url,
    rejection_reason,
    validate_rows,
)
from features.web_search.schemas import EngineOutcomeItem
from features.web_search.searxng import SearxngResponse
from features.web_search.service import classify_engine_error, parse_retry_after
from features.web_search.tool import register_tool
from features.web_search.url_safety import (
    ProviderURLResolver,
    UnsafeURLError,
    URLResolutionTimeout,
)

from .conftest import FakeSearxng, make_service, mock_client


def _result(title: str, url: str = "https://example.com/a") -> SearchResult:
    return SearchResult(title=title, url=url, description="D")


class FakeResolver:
    def __init__(self, delays=None, fail_urls=None):
        self.delays = delays or {}
        self.fail_urls = set(fail_urls or ())
        self.calls = []

    def needs_network_probe(self, url: object) -> bool:
        return isinstance(url, str) and url.startswith("/")

    async def resolve(self, url: str) -> str:
        self.calls.append(url)
        delay = self.delays.get(url, 0)
        if delay:
            await asyncio.sleep(delay)
        if url in self.fail_urls:
            raise UnsafeURLError("rejected")
        if url.startswith("/"):
            return "https://resolved.example" + url
        return url


def test_parse_retry_after_seconds_and_http_date():
    assert parse_retry_after("2") == 2.0
    assert parse_retry_after("-5") == 0.0
    assert parse_retry_after("not-a-date") is None
    assert parse_retry_after(None) is None
    future = datetime.now(UTC) + timedelta(seconds=30)
    parsed = parse_retry_after(format_datetime(future, usegmt=True))
    assert parsed is not None and 20 <= parsed <= 35


def test_classify_engine_error_maps_statuses_and_retryability():
    assert (
        classify_engine_error(
            SearchEngineRateLimitError("slow", upstream_status=429)
        ).upstream_status
        == 429
    )
    request = httpx.Request("GET", "https://search.example")
    response = httpx.Response(429, headers={"retry-after": "3"}, request=request)
    info = classify_engine_error(httpx.HTTPStatusError("boom", request=request, response=response))
    assert (info.error_code, info.retryable, info.upstream_status, info.retry_after_seconds) == (
        "rate_limited",
        True,
        429,
        3.0,
    )
    blocked = classify_engine_error(
        httpx.HTTPStatusError(
            "b",
            request=request,
            response=httpx.Response(403, request=request),
        )
    )
    assert (blocked.error_code, blocked.retryable, blocked.upstream_status) == (
        "blocked",
        False,
        403,
    )
    server = classify_engine_error(
        httpx.HTTPStatusError("s", request=request, response=httpx.Response(503, request=request))
    )
    assert (server.error_code, server.retryable, server.upstream_status) == (
        "http_error",
        True,
        503,
    )
    network = classify_engine_error(httpx.ConnectError("no route"))
    assert (network.error_code, network.retryable) == ("network_error", True)
    timeout = classify_engine_error(httpx.ReadTimeout("slow", request=request))
    assert (timeout.error_code, timeout.retryable) == ("timeout", False)
    malformed = classify_engine_error(
        SearchEngineUnexpectedResponseError("bad", upstream_status=200)
    )
    assert (malformed.error_code, malformed.retryable, malformed.upstream_status) == (
        "unexpected_response",
        False,
        200,
    )
    assert classify_engine_error(SearchEngineBlockedError("blocked")).error_code == "blocked"


class FlakySearxng(FakeSearxng):
    async def search(self, query, filters):
        self.calls += 1
        if self.calls == 1:
            raise SearchEngineRateLimitError("limited", upstream_status=429, retry_after_seconds=0)
        return SearxngResponse(
            results=list(self.results),
            raw_result_count=len(self.results),
            malformed_count=0,
            unresponsive_engines=[],
        )


async def test_retryable_rate_limit_retries_and_correlates_logs(caplog, guard):
    searxng = FlakySearxng([_result("ok")])
    service = make_service(guard, searxng_client=searxng)
    caplog.set_level(logging.INFO, logger="features.web_search")
    try:
        summaries = await service.search_summaries("q", SearchFilters(limit=1))
    finally:
        await service.aclose()
    assert searxng.calls == 2
    assert summaries["status"] == "success"
    request_id = summaries["request_id"]
    assert f"request_id={request_id}" in caplog.text
    assert "duration_ms=" in caplog.text
    assert "code=rate_limited" in caplog.text
    assert "upstream_status=429" in caplog.text
    assert "attempt 2 started" in caplog.text


async def test_blocked_unexpected_and_timeout_are_not_retried(guard):
    for error, expected in (
        (SearchEngineBlockedError("blocked page"), ("error", "blocked", False)),
        (TimeoutError("own timeout"), ("error", "timeout", False)),
        (
            SearchEngineUnexpectedResponseError("bad payload", upstream_status=200),
            ("error", "unexpected_response", False),
        ),
    ):
        searxng = FakeSearxng(error=error)
        service = make_service(guard, searxng_client=searxng)
        try:
            with pytest.raises(SearchExecutionError) as exc:
                await service.search_summaries("q", SearchFilters(limit=1))
        finally:
            await service.aclose()
        assert searxng.calls == 1
        outcome = exc.value.outcomes[0]
        assert (outcome.status, outcome.error_code, outcome.retryable) == expected


async def test_retry_after_larger_than_deadline_skips_retry_and_keeps_diagnostic(caplog, guard):
    searxng = FakeSearxng(
        error=SearchEngineRateLimitError("limited", upstream_status=429, retry_after_seconds=10)
    )
    service = make_service(
        guard, searxng_client=searxng, config=WebSearchConfig(searxng_timeout_seconds=0.05)
    )
    caplog.set_level(logging.WARNING, logger="features.web_search")
    loop = asyncio.get_running_loop()
    start = loop.time()
    try:
        with pytest.raises(SearchExecutionError) as exc:
            await service.search_summaries("q", SearchFilters(limit=1))
    finally:
        await service.aclose()
    assert loop.time() - start < 0.5
    assert searxng.calls == 1
    outcome = exc.value.outcomes[0]
    assert (outcome.error_code, outcome.retryable, outcome.upstream_status) == (
        "rate_limited",
        True,
        429,
    )
    assert "Retrying search engine" not in caplog.text


async def test_resolution_timeout_preserves_accepted_rows_and_maps_timeout(guard):
    slow_url = "https://slow.example/a"
    good_url = "https://good.example/a"
    searxng = FakeSearxng([_result("good", good_url), _result("slow", slow_url)])
    service = make_service(guard, searxng_client=searxng)
    service.resolver = FakeResolver(delays={slow_url: 0.1})
    service.url_resolution_timeout = 0.02
    try:
        summaries = await service.search_summaries("q", SearchFilters(limit=1))
    finally:
        await service.aclose()
    assert summaries["status"] == "success"
    assert [r["url"] for r in summaries["results"]] == [good_url]
    assert summaries["engine_outcomes"][0]["result_count"] == 1

    only_slow = make_service(guard, searxng_client=FakeSearxng([_result("slow", slow_url)]))
    only_slow.resolver = FakeResolver(delays={slow_url: 0.1})
    only_slow.url_resolution_timeout = 0.01
    try:
        with pytest.raises(SearchExecutionError) as exc:
            await only_slow.search_summaries("q", SearchFilters(limit=1))
    finally:
        await only_slow.aclose()
    assert (exc.value.outcomes[0].status, exc.value.outcomes[0].error_code) == (
        "error",
        "timeout",
    )


async def test_resolver_relative_redirect_streamed_and_guarded(guard):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, str(request.url)))
        if request.url.host == "search.brave.com" and request.url.path.startswith("/go/v1/"):
            return httpx.Response(
                302,
                headers={"location": "https://canonical.example/page"},
                content=b"x" * 50000,
            )
        if request.url.host == "canonical.example":
            return httpx.Response(200)
        return httpx.Response(404)

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        assert await resolver.resolve("/go/v1/Ae9") == "https://canonical.example/page"
    assert requests == [("GET", "https://search.brave.com/go/v1/Ae9")]
    async with mock_client(
        lambda request: httpx.Response(
            302, headers={"location": "https://stackoverflow.com/questions/1"}
        ),
        guard,
    ) as client2:
        resolver2 = ProviderURLResolver(client2, guard, max_hops=2)
        assert (
            await resolver2.resolve("/go/v1/stackoverflow")
            == "https://stackoverflow.com/questions/1"
        )
    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        assert (
            await resolver.resolve("/l/?uddg=https%3A%2F%2Fexample.com%2Ftarget")
            == "https://example.com/target"
        )
        assert requests == [("GET", "https://search.brave.com/go/v1/Ae9")]
        assert (
            await resolver.resolve("https://normal.example/a?x=1") == "https://normal.example/a?x=1"
        )
        assert requests == [("GET", "https://search.brave.com/go/v1/Ae9")]


async def test_resolver_rejects_unlisted_private_and_hop_cap(guard):
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "search.brave.com":
            if request.url.path.endswith("/private"):
                return httpx.Response(302, headers={"location": "http://intranet.internal/secret"})
            if request.url.path.endswith("/loop"):
                return httpx.Response(302, headers={"location": "/go/v1/loop"})
            if request.url.path.endswith("/bad"):
                return httpx.Response(302, headers={"location": "file:///etc/passwd"})
        return httpx.Response(200)

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/other/x")
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/go/v1/private")
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/go/v1/loop")
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/go/v1/bad")
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("file:///etc/passwd")


async def test_resolver_guards_uddg_redirect_targets_and_only_unwraps_duckduckgo(guard):
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200)

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard)
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/l/?uddg=http%3A%2F%2Fintranet.internal%2Fadmin")
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("https://duckduckgo.com/l/")
        assert (
            await resolver.resolve("https://other.example/l/?uddg=https%3A%2F%2Fexample.com%2Fa")
            == "https://other.example/l/?uddg=https%3A%2F%2Fexample.com%2Fa"
        )


async def test_resolver_hop_cap_bounds_probe_count(guard):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "/go/v1/next"})

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/go/v1/start")
    assert len(calls) <= 2


def test_row_validation_rejects_non_result_items_and_safe_identifier_handles_bad_port():
    accepted, rejected = validate_rows([None, _result("ok")])
    assert [r.title for r in accepted] == ["ok"]
    assert rejected == ["malformed_item"]
    assert safe_url_identifier("https://example.com:badport/x") == "redacted-url"


def test_row_validation_rejects_merged_rows_and_accepts_valid_titles():
    assert rejection_reason(_result("ok")) is None
    assert rejection_reason(_result("A - B - C | D", "https://a.example")) is None
    assert rejection_reason(SearchResult(title="t", url="", description="")) == "missing_url"
    assert (
        rejection_reason(
            SearchResult(title="t", url="https://a.example https://b.example", description="")
        )
        == "multiple_urls"
    )
    merged = SearchResult(title=("Title " * 70), url="https://a.example", description="d")
    assert rejection_reason(merged) == "merged_title"
    long_desc = SearchResult(title="t", url="https://a.example", description="x" * 4001)
    assert rejection_reason(long_desc) == "merged_description"


@pytest.mark.parametrize(
    "url, key",
    [
        ("https://www.Example.com/a/?utm_source=x#top", "https://example.com/a"),
        ("HTTPS://example.com:443/", "https://example.com/"),
        ("https://example.com", "https://example.com/"),
        ("https://example.com/a?b=2&a=1", "https://example.com/a?a=1&b=2"),
        ("https://example.com/A", "https://example.com/A"),
        ("http://example.com/a", "http://example.com/a"),
        ("http://example.com:8080/a", "http://example.com:8080/a"),
        ("https://example.com/a?UTM_Medium=x&gclid=1&ref=home", "https://example.com/a?ref=home"),
        ("https://example.com/a?q=", "https://example.com/a?q="),
        ("https://example.com/a//", "https://example.com/a/"),
        ("  mailto:someone@example.com ", "mailto:someone@example.com"),
        ("not a url", "not a url"),
    ],
)
def test_normalize_url(url, key):
    assert normalize_url(url) == key


def test_normalize_url_keeps_distinct_queries_apart():
    assert normalize_url("https://example.com/a?id=1") != normalize_url(
        "https://example.com/a?id=2"
    )


def test_dedupe_preserves_first_order_and_merges_provenance_and_fields():
    merged = dedupe_results(
        [
            SearchResult(
                title="",
                url="https://www.example.com/a/",
                description="short",
                engines=["duckduckgo"],
                published_date="2026-01-01",
                timestamp="first",
            ),
            SearchResult(
                title="Title",
                url="https://example.com/a?utm_source=x#frag",
                description="full summary",
                engines=["bing", "duckduckgo"],
                published_date="2026-02-01",
                timestamp="second",
            ),
        ]
    )
    assert len(merged) == 1
    assert merged[0].url == "https://www.example.com/a/"
    assert merged[0].title == "Title"
    assert merged[0].description == "full summary"
    assert merged[0].published_date == "2026-01-01"
    assert merged[0].engines == ["duckduckgo", "bing"]
    assert merged[0].timestamp == "first"


def test_dedupe_drops_empty_urls_and_keeps_distinct_queries():
    results = dedupe_results(
        [
            SearchResult(title="empty", url="", description=""),
            SearchResult(title="blank", url="  ", description=""),
            SearchResult(title="one", url="https://example.com/a?id=1", description=""),
            SearchResult(title="two", url="https://example.com/a?id=2", description=""),
        ]
    )
    assert [r.title for r in results] == ["one", "two"]


async def test_third_party_logs_suppressed_and_redacted(caplog):
    httpcore_logger = logging.getLogger("httpcore")
    httpx_logger = logging.getLogger("httpx")
    caplog.set_level(logging.INFO)
    configure_third_party_logging()
    httpcore_logger.info("https://secret.example/path?token=SECRET-INFO")
    httpx_logger.info("HTTP Request: GET https://secret.example/path?q=SECRET-HTTPS")
    httpx_logger.warning("HTTP Request: GET https://secret.example/path?q=SECRET-HTTPS-WARN")
    assert "SECRET-INFO" not in caplog.text
    assert "secret.example/path" not in caplog.text
    assert "https://secret.example" in caplog.text


async def test_third_party_exception_tracebacks_are_redacted(caplog):
    loggers = [logging.getLogger("httpx"), logging.getLogger("httpcore")]
    caplog.set_level(logging.CRITICAL, logger="unrelated")
    caplog.set_level(logging.DEBUG)
    configure_third_party_logging()
    secret_url = (
        "HTTPS://user:pass@secret.example/private/path?token=SECRET-TB "
        "//SECRET.EXAMPLE/private?token=SECRET-PROTO"
    )
    proto_secrets = (
        "//user:pass@secret.example/private?token=SECRET-PROTO-USERINFO"
        "//10.0.0.5/private?token=SECRET-PROTO-IP"
        "//localhost/private?token=SECRET-PROTO-LOCAL"
    )
    try:
        raise RuntimeError(f"request failed for {secret_url} {proto_secrets}")
    except RuntimeError:
        for logger in loggers:
            logger.exception("provider failed for %s %s", secret_url, proto_secrets)
            logger.error("ordinary %s %s", secret_url, proto_secrets)
            logger.warning("traceback test", exc_info=True)
    assert "SECRET" not in caplog.text
    assert "user:pass" not in caplog.text
    assert "/private" not in caplog.text
    assert "token=" not in caplog.text
    assert "10.0.0.5" not in caplog.text
    assert "RuntimeError" in caplog.text
    assert "https://secret.example" in caplog.text


async def test_request_id_context_isolation_and_safe_identifier():
    async def one(value: str) -> str:
        with request_scope():
            await asyncio.sleep(0)
            return current_request_id() or ""

    first, second = await asyncio.gather(one("a"), one("b"))
    assert first and second and first != second
    assert safe_url_identifier("https://secret.example/path?token=x") == "https://secret.example"
    assert safe_url_identifier("not a url") == "redacted-url"
    assert new_request_id() != new_request_id()


async def test_engine_outcome_schema_rejects_inconsistent_fields():
    valid = EngineOutcomeItem(
        engine="SearXNG",
        role="primary",
        status="success",
        result_count=1,
        error_code=None,
        retryable=False,
        upstream_status=None,
    )
    assert valid.status == "success"
    valid_unresponsive = EngineOutcomeItem(
        engine="qwant",
        role="primary",
        status="error",
        result_count=0,
        error_code="rate_limited",
        retryable=False,
        upstream_status=None,
    )
    assert valid_unresponsive.error_code == "rate_limited"
    with pytest.raises(ValidationError):
        EngineOutcomeItem(
            engine="SearXNG",
            role="primary",
            status="success",
            result_count=1,
            error_code="rate_limited",
            retryable=True,
            upstream_status=429,
        )
    with pytest.raises(ValidationError):
        EngineOutcomeItem(
            engine="SearXNG",
            role="primary",
            status="timeout",
            result_count=0,
            error_code="timeout",
            retryable=True,
            upstream_status=None,
        )


async def test_tool_text_footer_and_provider_logs_correlate(caplog, guard):
    searxng = FakeSearxng(
        [
            SearchResult(
                title="Kept", url="https://good.example/a", description="D", engines=["bing"]
            )
        ],
        unresponsive=[("qwant", "CAPTCHA")],
    )
    service = make_service(guard, searxng_client=searxng)
    mcp = FastMCP("test")
    register_tool(mcp, service)
    caplog.set_level(logging.INFO, logger="features.web_search")
    try:
        async with Client(mcp) as client:
            result = await client.call_tool(
                "full_web_search",
                {"query": "SECRET-QUERY", "limit": 1, "include_content": False},
            )
    finally:
        await service.aclose()
    assert not result.is_error
    payload = result.structured_content
    text = result.content[0].text
    assert f"Status: {payload['status']}" in text
    assert "Fallback: none (not_configured: no_fallback_engine)" in text
    assert "qwant" in text and "blocked" in text
    assert f"Request ID: {payload['request_id']}" in text
    assert payload["request_id"] in caplog.text
    assert "SECRET-QUERY" not in caplog.text
    assert "secret detail" not in caplog.text


def test_safe_url_identifier_does_not_leak_query_or_path():
    assert (
        safe_url_identifier("https://example.com:8443/a?secret=1#f") == "https://example.com:8443"
    )


async def test_malformed_urls_are_isolated_without_terminating_search(guard):
    bad_urls = [
        "https://[invalid",
        "https://example.com:badport/a",
        "https://example.com:99999/a",
        "http://intranet.internal/secret",
        "https://example.com/\x00bad",
        "https://example.com/\nbad",
        "https://" + "a" * 70 + ".com/bad",
        "https://exa\u200bmple.com/path",
        "https://example.com/\ud800",
        "https://example.com/\x80",
        "https://xn--a.com/",
        "https://exa\xadmple.com/",
    ]
    results = [_result(f"bad-{i}", url) for i, url in enumerate(bad_urls)]
    results.append(_result("good", "https://good.example/a"))
    service = make_service(guard, searxng_client=FakeSearxng(results))
    mcp = FastMCP("test")
    register_tool(mcp, service)
    try:
        async with Client(mcp) as client:
            for tool_name in ("full_web_search", "get_web_search_summaries"):
                args = {"query": "q", "limit": 5}
                if tool_name == "full_web_search":
                    args["include_content"] = False
                response = await client.call_tool(tool_name, args, raise_on_error=False)
                assert not response.is_error
                payload = response.structured_content
                assert [item["url"] for item in payload["results"]] == ["https://good.example/a"]
                assert payload["engine_outcomes"][0]["status"] == "success"
                assert payload["engine_outcomes"][0]["result_count"] == 1
                assert "intranet.internal" not in json.dumps(payload)
    finally:
        await service.aclose()


async def test_resolver_rejects_malformed_urls_without_raising(guard):
    async with mock_client(lambda request: httpx.Response(404), guard) as client:
        resolver = ProviderURLResolver(client, guard)
        for malformed in (
            "https://[invalid",
            "https://example.com:badport/a",
            "https://example.com:99999/a",
            "https://example.com/\x00bad",
            "https://example.com/\nbad",
            "https://" + "a" * 70 + ".com/bad",
            "https://exa\u200bmple.com/path",
            "https://example.com/\ud800",
            "https://example.com/\x80",
            "https://xn--a.com/",
            "https://exa\xadmple.com/",
            "https://example.com/\n",
            "https://example.com/ ",
        ):
            assert resolver.needs_network_probe(malformed) is False
            with pytest.raises(UnsafeURLError):
                await resolver.resolve(malformed)


async def test_resolver_rejects_unresolved_provider_redirect_200(guard):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path.endswith("/start"):
            return httpx.Response(302, headers={"location": "/go/v1/next"})
        return httpx.Response(200, headers={"content-type": "text/html"}, text="interstitial")

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=3)
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/go/v1/start")
    assert len(calls) <= 2


async def test_resolver_unwraps_ddg_location_target_without_fetching_it(guard):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.host == "search.brave.com":
            return httpx.Response(
                302,
                headers={
                    "location": (
                        "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Ftarget"
                    )
                },
            )
        return httpx.Response(200)

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        assert await resolver.resolve("/go/v1/abc") == "https://example.com/target"
    assert len(calls) == 1


async def test_resolver_unwraps_nested_provider_wrappers(guard):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.host == "search.brave.com":
            return httpx.Response(302, headers={"location": "https://target.example/final"})
        raise AssertionError("unexpected request")

    inner = "https://search.brave.com/go/v1/nested"
    wrapped = "/l/?uddg=" + quote(inner, safe="")
    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=3)
        assert await resolver.resolve(wrapped) == "https://target.example/final"
    assert len(calls) == 1


async def test_resolver_rejects_malformed_redirect_location(guard):
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://[invalid"})

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/go/v1/start")


async def test_resolver_probe_timeout_is_resolution_timeout(guard):
    async def handler(request):
        raise httpx.ReadTimeout("slow provider", request=request)

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        with pytest.raises(URLResolutionTimeout):
            await resolver.resolve("/go/v1/timeout")


async def test_resolver_rejects_non_allowlisted_provider_scheme_or_port(guard):
    calls = []

    async def handler(request):
        calls.append(str(request.url))
        raise AssertionError("non-allowlisted provider origin must not be probed")

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        for bad in (
            "http://search.brave.com/go/v1/x",
            "https://search.brave.com:8443/go/v1/x",
            "http://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa",
            "https://duckduckgo.com:8443/l/?uddg=https%3A%2F%2Fexample.com%2Fa",
        ):
            assert resolver.needs_network_probe(bad) is False
            with pytest.raises(UnsafeURLError):
                await resolver.resolve(bad)
    assert calls == []


async def test_concurrent_tool_calls_have_distinct_correlated_request_ids(caplog, guard):
    service = make_service(
        guard, searxng_client=FakeSearxng([_result("Kept", "https://good.example/a")])
    )
    mcp = FastMCP("test")
    register_tool(mcp, service)
    caplog.set_level(logging.INFO, logger="features.web_search")
    try:
        async with Client(mcp) as client:
            first, second = await asyncio.gather(
                client.call_tool("get_web_search_summaries", {"query": "q"}),
                client.call_tool("get_web_search_summaries", {"query": "q2"}),
            )
    finally:
        await service.aclose()
    ids = [first.structured_content["request_id"], second.structured_content["request_id"]]
    assert len(set(ids)) == 2
    for request_id in ids:
        assert f"request_id={request_id}" in caplog.text


async def test_tool_failure_logs_include_request_id_and_duration(caplog, guard):
    service = make_service(guard, searxng_client=FakeSearxng(error=RuntimeError("secret detail")))
    mcp = FastMCP("test")
    register_tool(mcp, service)
    caplog.set_level(logging.INFO)
    try:
        async with Client(mcp) as client:
            full = await client.call_tool(
                "full_web_search", {"query": "q", "limit": 1}, raise_on_error=False
            )
            summaries = await client.call_tool(
                "get_web_search_summaries", {"query": "q"}, raise_on_error=False
            )
            single = await client.call_tool(
                "get_single_web_page_content",
                {"url": "file:///etc/passwd"},
                raise_on_error=False,
            )
    finally:
        await service.aclose()
    assert full.is_error and summaries.is_error and single.is_error
    for tool_name in ("full_web_search", "get_web_search_summaries"):
        match = re.search(
            rf"MCP tool '{tool_name}' failed: code=search_failed .*request_id=[0-9a-f]+ duration_ms=[0-9.]+",
            caplog.text,
        )
        assert match, caplog.text
    assert re.search(
        r"MCP tool 'get_single_web_page_content' failed: code=url_not_allowed request_id=[0-9a-f]+ duration_ms=[0-9.]+",
        caplog.text,
    )
