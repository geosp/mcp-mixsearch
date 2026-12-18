"""Phase 01 search reliability, diagnostics, URL integrity and request correlation tests."""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
from fastmcp import Client, FastMCP

from config import WebSearchConfig
from features.web_search.filters import SearchFilters
from features.web_search.fusion import fuse_results
from features.web_search.models import (
    SearchEngineBlockedError,
    SearchEngineRateLimitError,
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
from features.web_search.row_validation import rejection_reason
from features.web_search.service import (
    WebSearchService,
    classify_engine_error,
    parse_retry_after,
)
from features.web_search.tool import register_tool
from features.web_search.url_safety import (
    ProviderURLResolver,
    UnsafeURLError,
    URLGuard,
)

from .conftest import FakeBrowser, make_resolver, mock_client


def _result(title: str, url: str = "https://example.com/a") -> SearchResult:
    return SearchResult(title=title, url=url, description="D")


class FakeEngine:
    def __init__(
        self,
        name: str,
        results=None,
        error: Exception | None = None,
        delay: float = 0.0,
        supported_sources=None,
    ):
        self.name = name
        self.supported_sources = frozenset(supported_sources or {"web"})
        self._results = list(results or [])
        self._error = error
        self._delay = delay
        self.calls = 0

    async def search(self, query, filters):
        self.calls += 1
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return list(self._results)


def _service(engines, fallback_engine=None, timeout: float = 1.0) -> WebSearchService:
    config = WebSearchConfig(brave_api_key=None, engine_timeout_seconds=timeout)
    guard = URLGuard(resolver=make_resolver({"intranet.internal": ["10.0.0.5"]}))
    client = mock_client(lambda request: httpx.Response(404), guard)
    service = WebSearchService(
        config,
        guard=guard,
        http_client=client,
        browser=FakeBrowser(),
        engines=engines,
        fallback_engine=fallback_engine,
    )
    service.retry_base_delay_seconds = 0.0
    service.retry_max_delay_seconds = 0.0
    return service


def test_parse_retry_after_seconds_and_http_date():
    assert parse_retry_after("2") == 2.0
    assert parse_retry_after("-5") == 0.0
    assert parse_retry_after("not-a-date") is None
    assert parse_retry_after(None) is None
    future = datetime.now(UTC) + timedelta(seconds=30)
    parsed = parse_retry_after(format_datetime(future, usegmt=True))
    assert parsed is not None and 20 <= parsed <= 35


def test_classify_engine_error_maps_statuses_and_retryability():
    def http_error(status: int, headers=None) -> httpx.HTTPStatusError:
        request = httpx.Request("GET", "https://search.example")
        response = httpx.Response(status, headers=headers or {}, request=request)
        return httpx.HTTPStatusError("boom", request=request, response=response)

    info = classify_engine_error(http_error(429, {"retry-after": "3"}))
    assert (info.error_code, info.retryable, info.upstream_status, info.retry_after_seconds) == (
        "rate_limited",
        True,
        429,
        3.0,
    )
    blocked = classify_engine_error(http_error(403))
    assert (blocked.error_code, blocked.retryable, blocked.upstream_status) == (
        "blocked",
        False,
        403,
    )
    server = classify_engine_error(http_error(503))
    assert (server.error_code, server.retryable, server.upstream_status) == (
        "http_error",
        True,
        503,
    )
    timeout = classify_engine_error(http_error(408))
    assert (timeout.error_code, timeout.retryable) == ("http_error", True)
    network = classify_engine_error(httpx.ConnectError("no route"))
    assert (network.error_code, network.retryable) == ("network_error", True)
    domain_block = classify_engine_error(SearchEngineBlockedError("blocked"))
    assert (domain_block.error_code, domain_block.retryable) == ("blocked", False)
    rate = classify_engine_error(SearchEngineRateLimitError("slow", upstream_status=429))
    assert (rate.error_code, rate.retryable, rate.upstream_status) == ("rate_limited", True, 429)


def test_fallback_decision_precedence():
    no_fallback = WebSearchService(
        WebSearchConfig(brave_api_key=None), engines=[], fallback_engine=None
    )
    decision = no_fallback._decide_fallback(SearchFilters(limit=2, source="web"), 2)
    assert decision.to_dict() == {
        "engine": None,
        "status": "not_configured",
        "reason": "no_fallback_engine",
    }

    fallback = FakeEngine("Brave", supported_sources={"web"})
    service = WebSearchService(
        WebSearchConfig(brave_api_key=None), engines=[], fallback_engine=fallback
    )
    assert service._decide_fallback(SearchFilters(limit=2, source="web"), 2).to_dict() == {
        "engine": "Brave",
        "status": "not_needed",
        "reason": "results_at_limit",
    }
    assert service._decide_fallback(SearchFilters(limit=2, source="web"), 1).to_dict() == {
        "engine": "Brave",
        "status": "attempted",
        "reason": "results_below_limit",
    }
    assert service._decide_fallback(SearchFilters(limit=2, source="news"), 0).to_dict() == {
        "engine": "Brave",
        "status": "not_eligible",
        "reason": "source_not_web",
    }

    unsupported = FakeEngine("Images", supported_sources={"images"})
    service = WebSearchService(
        WebSearchConfig(brave_api_key=None), engines=[], fallback_engine=unsupported
    )
    assert service._decide_fallback(SearchFilters(limit=2, source="web"), 0).to_dict() == {
        "engine": "Images",
        "status": "not_eligible",
        "reason": "fallback_unsupported_source",
    }


async def test_retryable_rate_limit_retries_and_correlates_logs(caplog):
    class RateLimitOnce:
        name = "flaky"
        supported_sources = frozenset({"web"})

        def __init__(self):
            self.calls = 0

        async def search(self, query, filters):
            self.calls += 1
            if self.calls == 1:
                raise SearchEngineRateLimitError(
                    "limited", upstream_status=429, retry_after_seconds=0
                )
            return [_result("ok")]

    engine = RateLimitOnce()
    service = _service([engine])
    caplog.set_level(logging.INFO, logger="features.web_search")
    summaries = await service.search_summaries("q", SearchFilters(limit=1))
    assert engine.calls == 2
    assert summaries["status"] == "success"
    assert summaries["engine_outcomes"][0]["error_code"] is None
    request_id = summaries["request_id"]
    assert request_id
    log_text = caplog.text
    assert f"request_id={request_id}" in log_text
    assert "duration_ms=" in log_text
    assert "code=rate_limited" in log_text
    assert "upstream_status=429" in log_text
    assert "attempt 2 started" in log_text
    await service.aclose()


async def test_blocked_unexpected_and_timeout_are_not_retried():
    blocked = FakeEngine("blocked", error=SearchEngineBlockedError("blocked page"))
    service = _service([blocked])
    with pytest.raises(SearchExecutionError) as exc_info:
        await service.search_summaries("q", SearchFilters(limit=1))
    assert blocked.calls == 1
    outcome = exc_info.value.outcomes[0]
    assert (outcome.status, outcome.error_code, outcome.retryable) == ("error", "blocked", False)
    await service.aclose()

    own_timeout = FakeEngine("own-timeout", error=TimeoutError("own timeout"))
    service = _service([own_timeout])
    with pytest.raises(SearchExecutionError) as exc_info:
        await service.search_summaries("q", SearchFilters(limit=1))
    assert own_timeout.calls == 1
    outcome = exc_info.value.outcomes[0]
    assert (outcome.status, outcome.error_code, outcome.retryable) == ("error", "timeout", False)
    await service.aclose()

    slow = FakeEngine("slow", results=[_result("late")], delay=1.0)
    service = _service([slow], timeout=0.02)
    with pytest.raises(SearchExecutionError) as exc_info:
        await service.search_summaries("q", SearchFilters(limit=1))
    assert slow.calls == 1
    outcome = exc_info.value.outcomes[0]
    assert (outcome.status, outcome.error_code, outcome.retryable) == ("timeout", "timeout", False)
    await service.aclose()


async def test_retry_after_larger_than_deadline_skips_retry_and_keeps_diagnostic(caplog):
    class AlwaysRateLimited:
        name = "ratelimited"
        supported_sources = frozenset({"web"})
        calls = 0

        async def search(self, query, filters):
            type(self).calls += 1
            raise SearchEngineRateLimitError("limited", upstream_status=429, retry_after_seconds=10)

    service = _service([AlwaysRateLimited()], timeout=0.05)
    caplog.set_level(logging.WARNING, logger="features.web_search")
    start = asyncio.get_running_loop().time()
    with pytest.raises(SearchExecutionError) as exc_info:
        await service.search_summaries("q", SearchFilters(limit=1))
    elapsed = asyncio.get_running_loop().time() - start
    assert elapsed < 0.5
    assert AlwaysRateLimited.calls == 1
    outcome = exc_info.value.outcomes[0]
    assert (outcome.error_code, outcome.retryable, outcome.upstream_status) == (
        "rate_limited",
        True,
        429,
    )
    assert "Retrying search engine" not in caplog.text
    await service.aclose()


class FakeResolver:
    def __init__(self, delays=None, fail_urls=None):
        self.delays = delays or {}
        self.fail_urls = fail_urls or set()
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


async def test_resolution_timeout_preserves_accepted_rows_and_maps_timeout(caplog):
    slow_url = "https://slow.example/a"
    good_url = "https://good.example/a"
    engine = FakeEngine("mixed", [_result("good", good_url), _result("slow", slow_url)])
    service = _service([engine])
    service.resolver = FakeResolver(delays={slow_url: 0.1})
    service.url_resolution_timeout = 0.02
    caplog.set_level(logging.INFO, logger="features.web_search")
    summaries = await service.search_summaries("q", SearchFilters(limit=1))
    assert summaries["status"] == "success"
    assert [r["url"] for r in summaries["results"]] == [good_url]
    assert summaries["engine_outcomes"][0]["status"] == "success"
    assert summaries["engine_outcomes"][0]["result_count"] == 1
    assert "rejected=" in caplog.text
    await service.aclose()

    only_slow = FakeEngine("slowonly", [_result("slow", slow_url)])
    service = _service([only_slow])
    service.resolver = FakeResolver(delays={slow_url: 0.1})
    service.url_resolution_timeout = 0.01
    with pytest.raises(SearchExecutionError) as exc_info:
        await service.search_summaries("q", SearchFilters(limit=1))
    outcome = exc_info.value.outcomes[0]
    assert (outcome.status, outcome.error_code) == ("error", "timeout")
    await service.aclose()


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
        # A destination that answers 403 is not probed; redirect target is kept.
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

        requests.clear()
        assert (
            await resolver.resolve("/l/?uddg=https%3A%2F%2Fexample.com%2Ftarget")
            == "https://example.com/target"
        )
        assert requests == []

        requests.clear()
        assert (
            await resolver.resolve("https://normal.example/a?x=1") == "https://normal.example/a?x=1"
        )
        assert requests == []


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
    async with mock_client(lambda request: httpx.Response(200), guard) as client:
        resolver = ProviderURLResolver(client, guard)
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/l/?uddg=http%3A%2F%2Fintranet.internal%2Fadmin")
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("https://duckduckgo.com/l/")
        # A wrapper path on another host is not treated as a DuckDuckGo wrapper.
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
    from features.web_search.row_validation import validate_rows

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
    repeated = SearchResult(
        title="Site - Site - Site - Site", url="https://a.example", description="d"
    )
    assert rejection_reason(repeated) == "merged_title"
    long_desc = SearchResult(title="t", url="https://a.example", description="x" * 4001)
    assert rejection_reason(long_desc) == "merged_description"


async def test_third_party_logs_suppressed_and_redacted(caplog):
    logger = logging.getLogger("ddgs.ddgs")
    primp = logging.getLogger("primp")
    httpx_logger = logging.getLogger("httpx")
    caplog.set_level(logging.INFO)
    configure_third_party_logging()
    logger.info("https://secret.example/path?token=SECRET-INFO")
    primp.info("https://secret.example/path?token=SECRET-INFO")
    httpx_logger.info("HTTP Request: GET https://secret.example/path?q=SECRET-HTTPS")
    httpx_logger.warning("HTTP Request: GET https://secret.example/path?q=SECRET-HTTPS-WARN")
    logger.warning("failed https://secret.example/path?token=SECRET-WARN")
    assert "SECRET-INFO" not in caplog.text
    assert "secret.example/path" not in caplog.text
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
    from pydantic import ValidationError

    from features.web_search.schemas import EngineOutcomeItem

    valid = EngineOutcomeItem(
        engine="a",
        role="primary",
        status="success",
        result_count=1,
        error_code=None,
        retryable=False,
        upstream_status=None,
    )
    assert valid.status == "success"
    with pytest.raises(ValidationError):
        EngineOutcomeItem(
            engine="a",
            role="primary",
            status="success",
            result_count=1,
            error_code="rate_limited",
            retryable=True,
            upstream_status=429,
        )
    with pytest.raises(ValidationError):
        EngineOutcomeItem(
            engine="a",
            role="primary",
            status="timeout",
            result_count=0,
            error_code="timeout",
            retryable=True,
            upstream_status=None,
        )


async def test_tool_text_footer_and_provider_logs_correlate(caplog):
    good = FakeEngine("Good", [_result("Kept", "https://good.example/a")])
    broken = FakeEngine("Broken", error=RuntimeError("secret detail"))
    service = _service([broken, good])
    mcp = FastMCP("test")
    register_tool(mcp, service)
    caplog.set_level(logging.INFO, logger="features.web_search")
    try:
        async with Client(mcp) as client:
            result = await client.call_tool(
                "full_web_search", {"query": "SECRET-QUERY", "limit": 1, "include_content": False}
            )
    finally:
        await service.aclose()
    assert not result.is_error
    payload = result.structured_content
    text = result.content[0].text
    request_id = payload["request_id"]
    assert f"Status: {payload['status']}" in text
    assert "Fallback: none (not_configured: no_fallback_engine)" in text
    assert f"Request ID: {request_id}" in text
    assert "code=execution_failed" in text
    assert "retryable=true" in text
    assert request_id in caplog.text
    assert "duration_ms=" in caplog.text
    assert "SECRET-QUERY" not in caplog.text
    assert "secret detail" not in caplog.text
    assert "secret detail" not in text


def test_safe_url_identifier_does_not_leak_query_or_path():
    assert (
        safe_url_identifier("https://example.com:8443/a?secret=1#f") == "https://example.com:8443"
    )


def test_published_date_uses_first_occurrence_by_rank_and_engine_order():
    first = SearchResult(
        title="a",
        url="https://shared.example/x",
        description="",
        published_date="2026-01-01",
    )
    second = SearchResult(
        title="b",
        url="https://www.shared.example/x/",
        description="",
        published_date="2026-02-01",
    )
    fused = fuse_results([("first", [first]), ("second", [second])])
    assert len(fused) == 1
    assert fused[0].published_date == "2026-01-01"
    assert fused[0].engines == ["first", "second"]


async def test_all_rejected_rows_report_invalid_result():
    engine = FakeEngine("bad", [SearchResult(title="merged", url="", description="")])
    service = _service([engine])
    with pytest.raises(SearchExecutionError) as exc_info:
        await service.search_summaries("q", SearchFilters(limit=1))
    outcome = exc_info.value.outcomes[0]
    assert (outcome.status, outcome.error_code, outcome.result_count) == (
        "error",
        "invalid_result",
        0,
    )
    await service.aclose()


def test_inline_snippet_date_is_not_guessed():
    from features.web_search.engines import convert_ddgs_result

    result = convert_ddgs_result(
        {"title": "T 2026-01-01", "href": "https://example.com/a", "body": "Published Jan 1, 2026"},
        "text",
    )
    assert result.published_date is None


async def test_retries_stop_at_max_attempts_for_shared_provider_failures():
    class Limited:
        supported_sources = frozenset({"web"})

        def __init__(self, name):
            self.name = name
            self.calls = 0

        async def search(self, query, filters):
            self.calls += 1
            raise SearchEngineRateLimitError("limited", upstream_status=429, retry_after_seconds=0)

    ddgs, duck = Limited("ddgs"), Limited("duckduckgo")
    service = _service([ddgs, duck], timeout=1.0)
    with pytest.raises(SearchExecutionError) as exc_info:
        await service.search_summaries("q", SearchFilters(limit=1))
    assert ddgs.calls == 2 and duck.calls == 2
    assert [o.error_code for o in exc_info.value.outcomes] == ["rate_limited", "rate_limited"]
    assert all(o.retryable and o.upstream_status == 429 for o in exc_info.value.outcomes)
    await service.aclose()


async def test_tiny_deadline_skips_retry_and_preserves_rate_limit_diagnostic():
    class Limited:
        name = "ddgs"
        supported_sources = frozenset({"web"})
        calls = 0

        async def search(self, query, filters):
            type(self).calls += 1
            raise SearchEngineRateLimitError("limited", upstream_status=429, retry_after_seconds=0)

    service = _service([Limited()], timeout=0.02)
    with pytest.raises(SearchExecutionError) as exc_info:
        await service.search_summaries("q", SearchFilters(limit=1))
    assert Limited.calls == 1
    assert exc_info.value.outcomes[0].error_code == "rate_limited"
    await service.aclose()


async def test_relative_probe_budget_is_per_engine_not_shared():
    class Rows:
        supported_sources = frozenset({"web"})

        def __init__(self, name, urls):
            self.name = name
            self.urls = urls

        async def search(self, query, filters):
            return [_result(f"{self.name}-{i}", url) for i, url in enumerate(self.urls)]

    rows_a = [f"/go/v1/a{i}" for i in range(5)]
    rows_b = [f"/go/v1/b{i}" for i in range(3)]
    service = _service([Rows("a", rows_a), Rows("b", rows_b)])
    service.resolver = FakeResolver()
    try:
        result = await service.search_summaries("q", SearchFilters(limit=5))
    finally:
        await service.aclose()
    assert result["status"] == "success"
    outcomes = {o["engine"]: o for o in result["engine_outcomes"]}
    assert outcomes["a"]["status"] == "success"
    assert outcomes["a"]["result_count"] == 5
    assert outcomes["b"]["status"] == "success"
    assert outcomes["b"]["result_count"] == 3


async def test_malformed_urls_are_isolated_without_terminating_search():
    from fastmcp import Client, FastMCP

    from features.web_search.tool import register_tool

    class MixedEngine:
        name = "mixed"
        supported_sources = frozenset({"web"})

        async def search(self, query, filters):
            return [
                _result("bad-ipv6", "https://[invalid"),
                _result("bad-port", "https://example.com:badport/a"),
                _result("port-out-of-range", "https://example.com:99999/a"),
                _result("private", "http://intranet.internal/secret"),
                _result("control", "https://example.com/\x00bad"),
                _result("newline", "https://example.com/\nbad"),
                _result("idna", "https://" + "a" * 70 + ".com/bad"),
                _result("format", "https://exa\u200bmple.com/path"),
                _result("surrogate", "https://example.com/\ud800"),
                _result("c1", "https://example.com/\x80"),
                _result("punycode", "https://xn--a.com/"),
                _result("soft-hyphen", "https://exa\xadmple.com/"),
                _result("good", "https://good.example/a"),
            ]

    class GoodEngine:
        name = "goodengine"
        supported_sources = frozenset({"web"})

        async def search(self, query, filters):
            return [_result("other-good", "https://other-good.example/a")]

    service = _service([MixedEngine(), GoodEngine()])
    mcp = FastMCP("test")
    register_tool(mcp, service)
    try:
        async with Client(mcp) as client:
            for tool_name in ("full_web_search", "get_web_search_summaries"):
                args = {"query": "q", "limit": 5}
                if tool_name == "full_web_search":
                    args["include_content"] = False
                result = await client.call_tool(tool_name, args, raise_on_error=False)
                assert not result.is_error
                payload = result.structured_content
                urls = [item["url"] for item in payload["results"]]
                assert set(urls) == {
                    "https://good.example/a",
                    "https://other-good.example/a",
                }
                assert all("invalid" not in u and "badport" not in u for u in urls)
                assert all("intranet.internal" not in u for u in urls)
                outcomes = {o["engine"]: o for o in payload["engine_outcomes"]}
                assert outcomes["mixed"]["status"] == "success"
                assert outcomes["mixed"]["result_count"] == 1
                assert outcomes["goodengine"]["status"] == "success"
    finally:
        await service.aclose()


async def test_all_malformed_engine_rows_report_invalid_result_and_preserve_other_engine():
    class BadEngine:
        name = "bad"
        supported_sources = frozenset({"web"})

        async def search(self, query, filters):
            return [_result("bad", "https://[invalid")]

    service = _service([BadEngine(), FakeEngine("good", [_result("kept")])])
    try:
        result = await service.search_summaries("q", SearchFilters(limit=5))
    finally:
        await service.aclose()
    assert result["status"] == "partial"
    assert [r["title"] for r in result["results"]] == ["kept"]
    outcomes = {o["engine"]: o for o in result["engine_outcomes"]}
    assert (outcomes["bad"]["status"], outcomes["bad"]["error_code"]) == ("error", "invalid_result")
    assert outcomes["good"]["status"] == "success"


async def test_resolver_rejects_malformed_urls_without_raising(guard):
    from features.web_search.url_safety import ProviderURLResolver, UnsafeURLError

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


async def test_ddg_redirect_provenance_and_private_target_rejection(guard):
    from features.web_search.engines import parse_ddg_html
    from features.web_search.url_safety import ProviderURLResolver, UnsafeURLError

    page = """
    <div class="result"><h2 class="result__title">
      <a href="//duckduckgo.com/l/?uddg=http%3A%2F%2Fintranet.internal%2Fsecret">Private</a>
    </h2><a class="result__snippet">S</a></div>
    <div class="result"><h2 class="result__title">
      <a href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fok">Public</a>
    </h2><a class="result__snippet">S</a></div>
    """
    parsed = parse_ddg_html(page, 10)
    assert parsed[0].url.startswith("https://duckduckgo.com/l/?uddg=")
    assert parsed[1].url.startswith("https://duckduckgo.com/l/?uddg=")

    def handler(request):
        raise AssertionError("DDG redirect unwrap must not fetch destination")

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard)
        with pytest.raises(UnsafeURLError):
            await resolver.resolve(parsed[0].url)
        assert await resolver.resolve(parsed[1].url) == "https://example.com/ok"


async def test_ddg_redirect_private_row_dropped_and_public_duplicates_fuse(guard):
    from features.web_search.engines import parse_ddg_html

    page = """
    <div class="result"><h2 class="result__title">
      <a href="//duckduckgo.com/l/?uddg=http%3A%2F%2Fintranet.internal%2Fsecret">Private</a>
    </h2><a class="result__snippet">S</a></div>
    """
    private_results = parse_ddg_html(page, 10)
    public_results = parse_ddg_html(
        '<div class="result"><h2 class="result__title">'
        '<a href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fshared">Public</a>'
        '</h2><a class="result__snippet">S</a></div>',
        10,
    )
    other = [_result("other", "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fshared")]
    service = _service(
        [FakeEngine("ddgs", private_results + public_results), FakeEngine("other", other)]
    )
    try:
        result = await service.search_summaries("q", SearchFilters(limit=5))
    finally:
        await service.aclose()
    assert result["status"] == "success"
    assert [r["url"] for r in result["results"]] == ["https://example.com/shared"]
    assert result["results"][0]["engines"] == ["ddgs", "other"]
    assert "intranet.internal" not in json.dumps(result)


async def test_third_party_exception_tracebacks_are_redacted(caplog):
    loggers = [
        logging.getLogger("primp"),
        logging.getLogger("ddgs.ddgs"),
        logging.getLogger("httpx"),
        logging.getLogger("httpcore"),
    ]
    caplog.set_level(logging.CRITICAL, logger="unrelated")
    caplog.set_level(logging.DEBUG)
    configure_third_party_logging()
    secret_url = (
        "HTTPS://user:pass@secret.example/private/path?token=SECRET-TB "
        "//SECRET.EXAMPLE/private?token=SECRET-PROTO"
    )
    proto_secrets = (
        "//user:pass@secret.example/private?token=SECRET-PROTO-USERINFO "
        "//10.0.0.5/private?token=SECRET-PROTO-IP "
        "//localhost/private?token=SECRET-PROTO-LOCAL "
        "//intranet/private?token=SECRET-PROTO-INTRANET "
        "//[::ffff:192.168.0.1]/private?token=SECRET-PROTO-MAPPED "
        "//[fe80::1%25eth0]/private?token=SECRET-PROTO-ZONE"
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
    assert "localhost" not in caplog.text
    assert "RuntimeError" in caplog.text
    assert "https://secret.example" in caplog.text


async def test_playwright_timeout_is_non_retryable_and_fallback_runs_once():
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError

    info = classify_engine_error(PlaywrightTimeoutError("timed out"))
    assert (info.error_code, info.retryable) == ("timeout", False)

    primary = FakeEngine("primary", [])
    fallback = FakeEngine(
        "Brave", error=PlaywrightTimeoutError("timed out"), supported_sources={"web"}
    )
    service = _service([primary], fallback_engine=fallback, timeout=1.0)
    try:
        result = await service.search_summaries("q", SearchFilters(limit=5))
    finally:
        await service.aclose()
    assert fallback.calls == 1
    outcomes = {o["engine"]: o for o in result["engine_outcomes"]}
    assert outcomes["Brave"]["status"] == "error"
    assert outcomes["Brave"]["error_code"] == "timeout"
    assert outcomes["Brave"]["retryable"] is False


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
        raise AssertionError("unexpected destination request")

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
    from urllib.parse import quote

    wrapped = "/l/?uddg=" + quote(inner, safe="")
    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=3)
        assert await resolver.resolve(wrapped) == "https://target.example/final"
    assert len(calls) == 1

    nested_ddg = "https://duckduckgo.com/l/?uddg=" + quote("https://example.com/final", safe="")
    wrapped2 = "/l/?uddg=" + quote(nested_ddg, safe="")
    calls2 = []

    def handler2(request: httpx.Request):
        calls2.append(str(request.url))
        raise AssertionError("nested wrappers must not be fetched")

    async with mock_client(handler2, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=3)
        assert await resolver.resolve(wrapped2) == "https://example.com/final"
    assert calls2 == []


async def test_concurrent_tool_calls_have_distinct_correlated_request_ids(caplog):
    from fastmcp import Client, FastMCP

    from features.web_search.tool import register_tool

    engine = FakeEngine("Good", [_result("Kept", "https://good.example/a")])
    service = _service([engine])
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


async def test_resolver_rejects_malformed_redirect_location(guard):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://[invalid"})

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/go/v1/start")


async def test_tool_failure_logs_include_request_id_and_duration(caplog):
    from fastmcp import Client, FastMCP

    from features.web_search.tool import register_tool

    broken = FakeEngine("Broken", error=RuntimeError("secret detail"))
    service = _service([broken])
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
        import re

        match = re.search(
            rf"MCP tool '{tool_name}' failed: code=search_failed .*request_id=[0-9a-f]+ duration_ms=[0-9.]+",
            caplog.text,
        )
        assert match, caplog.text
    assert re.search(
        r"MCP tool 'get_single_web_page_content' failed: code=url_not_allowed request_id=[0-9a-f]+ duration_ms=[0-9.]+",
        caplog.text,
    )


async def test_resolver_probe_timeout_is_resolution_timeout(guard):
    from features.web_search.url_safety import URLResolutionTimeout

    def handler(request):
        raise httpx.ReadTimeout("slow provider", request=request)

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        with pytest.raises(URLResolutionTimeout):
            await resolver.resolve("/go/v1/timeout")


async def test_resolver_rejects_non_allowlisted_provider_scheme_or_port(guard):
    calls = []

    def handler(request):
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


async def test_resolver_rejects_non_allowlisted_provider_location_without_following(guard):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if request.url.host == "search.brave.com":
            return httpx.Response(302, headers={"location": "http://search.brave.com/go/v1/next"})
        raise AssertionError("unexpected follow-up request")

    async with mock_client(handler, guard) as client:
        resolver = ProviderURLResolver(client, guard, max_hops=2)
        with pytest.raises(UnsafeURLError):
            await resolver.resolve("/go/v1/start")
    assert len(calls) == 1
