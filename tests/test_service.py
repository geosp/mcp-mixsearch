"""Focused service tests for the SearXNG-backed search pipeline and extraction."""

import asyncio
import logging

import httpx
import pytest

from config import WebSearchConfig
from features.web_search.filters import SearchFilters
from features.web_search.models import (
    SearchEngineRateLimitError,
    SearchEngineUnexpectedResponseError,
    SearchExecutionError,
    SearchResult,
    exception_class_chain,
)
from features.web_search.url_safety import UnsafeURLError, URLGuard

from .conftest import FakeBrowser, FakePage, FakeSearxng, make_resolver, make_service


def result(title, url="https://example.com/a", description=""):
    return SearchResult(title=title, url=url, description=description)


class FakeResolver:
    def __init__(self, delays=None, fail_urls=None):
        self.delays = delays or {}
        self.fail_urls = set(fail_urls or ())
        self.calls = []

    def needs_network_probe(self, url) -> bool:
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


async def test_success_passes_filters_and_preserves_order_and_provenance(guard):
    searxng = FakeSearxng(
        [
            SearchResult(
                title="First",
                url="https://first.example/a",
                description="A",
                engines=["bing", "startpage"],
                published_date="2026-01-02",
            ),
            result("Second", "https://second.example/b"),
        ]
    )
    service = make_service(guard, searxng_client=searxng)
    try:
        filters = SearchFilters.from_tool_args(limit=5, source="news", recency_days=7)
        payload = await service.search_summaries("query", filters)
    finally:
        await service.aclose()
    assert searxng.queries == ["query"]
    assert searxng.filters == [filters]
    assert [r["title"] for r in payload["results"]] == ["First", "Second"]
    assert payload["results"][0]["engines"] == ["bing", "startpage"]
    assert payload["results"][0]["published_date"] == "2026-01-02"
    assert payload["status"] == "success"
    assert payload["total_results"] == 2
    assert payload["engine_outcomes"] == [
        {
            "engine": "SearXNG",
            "role": "primary",
            "status": "success",
            "result_count": 2,
            "error_code": None,
            "retryable": False,
            "upstream_status": None,
        }
    ]
    assert payload["fallback"] == {
        "engine": None,
        "status": "not_configured",
        "reason": "no_fallback_engine",
    }


async def test_limit_and_result_count_post_limit(guard):
    searxng = FakeSearxng([result(f"r{i}", f"https://e.example/{i}") for i in range(5)])
    service = make_service(guard, searxng_client=searxng)
    try:
        payload = await service.search_summaries("q", SearchFilters(limit=2))
    finally:
        await service.aclose()
    assert len(payload["results"]) == 2
    assert payload["total_results"] == 2
    assert payload["engine_outcomes"][0]["result_count"] == 2


async def test_partial_with_unresponsive_providers(guard):
    searxng = FakeSearxng(
        [result("Kept")],
        unresponsive=[("qwant", "access denied"), ("ddg", "too many requests")],
    )
    service = make_service(guard, searxng_client=searxng)
    try:
        payload = await service.search_summaries("q", SearchFilters(limit=1))
    finally:
        await service.aclose()
    assert payload["status"] == "partial"
    assert [r["title"] for r in payload["results"]] == ["Kept"]
    assert payload["engine_outcomes"] == [
        {
            "engine": "SearXNG",
            "role": "primary",
            "status": "success",
            "result_count": 1,
            "error_code": None,
            "retryable": False,
            "upstream_status": None,
        },
        {
            "engine": "qwant",
            "role": "primary",
            "status": "error",
            "result_count": 0,
            "error_code": "blocked",
            "retryable": False,
            "upstream_status": None,
        },
        {
            "engine": "ddg",
            "role": "primary",
            "status": "error",
            "result_count": 0,
            "error_code": "rate_limited",
            "retryable": False,
            "upstream_status": None,
        },
    ]


async def test_empty_and_zero_raw_with_unresponsive(guard):
    empty_service = make_service(guard, searxng_client=FakeSearxng([]))
    try:
        payload = await empty_service.search_summaries("q", SearchFilters())
    finally:
        await empty_service.aclose()
    assert payload["status"] == "empty"
    assert payload["engine_outcomes"][0]["status"] == "empty"

    partial_service = make_service(
        guard,
        searxng_client=FakeSearxng([], unresponsive=[("qwant", "CAPTCHA")], raw_result_count=0),
    )
    try:
        partial = await partial_service.search_summaries("q", SearchFilters())
    finally:
        await partial_service.aclose()
    assert partial["status"] == "partial"
    assert partial["results"] == []
    assert [(o["engine"], o["status"]) for o in partial["engine_outcomes"]] == [
        ("SearXNG", "empty"),
        ("qwant", "error"),
    ]


async def test_all_malformed_or_invalid_rows_fail_even_with_unresponsive(guard):
    for searxng in (
        FakeSearxng([], raw_result_count=3, malformed_count=3),
        FakeSearxng(
            [SearchResult(title="merged", url="", description="")],
            unresponsive=[("qwant", "CAPTCHA")],
        ),
    ):
        service = make_service(guard, searxng_client=searxng)
        try:
            with pytest.raises(SearchExecutionError) as exc:
                await service.search_summaries("q", SearchFilters(limit=5))
        finally:
            await service.aclose()
        assert exc.value.reason == "all_engines_failed"
        assert exc.value.outcomes[0].engine == "SearXNG"
        assert (exc.value.outcomes[0].status, exc.value.outcomes[0].error_code) == (
            "error",
            "invalid_result",
        )
        assert [o.status for o in exc.value.outcomes if o.status in ("success", "empty")] == []


async def test_valid_row_resolution_timeout_and_partial_acceptance(guard):
    good_url = "https://good.example/a"
    slow_url = "https://slow.example/a"
    searxng = FakeSearxng([result("good", good_url), result("slow", slow_url)])
    service = make_service(guard, searxng_client=searxng)
    service.resolver = FakeResolver(delays={slow_url: 0.1})
    service.url_resolution_timeout = 0.02
    try:
        payload = await service.search_summaries("q", SearchFilters(limit=2))
        assert payload["status"] == "success"
        assert [r["url"] for r in payload["results"]] == [good_url]
        assert payload["engine_outcomes"][0]["result_count"] == 1
    finally:
        await service.aclose()

    only_slow = make_service(guard, searxng_client=FakeSearxng([result("slow", slow_url)]))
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


async def test_resolution_lookahead_is_bounded(guard):
    resolver = FakeResolver()
    searxng = FakeSearxng([result(f"r{i}", f"https://e.example/{i}") for i in range(40)])
    service = make_service(guard, searxng_client=searxng)
    service.resolver = resolver
    try:
        payload = await service.search_summaries("q", SearchFilters(limit=5))
    finally:
        await service.aclose()
    assert len(payload["results"]) == 5
    assert len(resolver.calls) == 15  # limit + RESOLUTION_LOOKAHEAD


async def test_canonical_dedupe_merges_provenance_and_preserves_order(guard):
    searxng = FakeSearxng(
        [
            SearchResult(
                title="",
                url="https://shared.example/page",
                description="short",
                engines=["duckduckgo"],
                published_date="2026-01-01",
            ),
            SearchResult(
                title="Better",
                url="https://www.shared.example/page/?utm_source=x",
                description="a longer description",
                engines=["bing", "qwant"],
                published_date="2026-02-01",
            ),
            result("Other", "https://other.example/x"),
        ]
    )
    service = make_service(guard, searxng_client=searxng)
    try:
        payload = await service.search_summaries("q", SearchFilters(limit=5))
    finally:
        await service.aclose()
    assert [r["url"] for r in payload["results"]] == [
        "https://shared.example/page",
        "https://other.example/x",
    ]
    shared = payload["results"][0]
    assert shared["title"] == "Better"
    assert shared["description"] == "a longer description"
    assert shared["published_date"] == "2026-01-01"
    assert shared["engines"] == ["duckduckgo", "bing", "qwant"]


async def test_endpoint_failures_retry_bounded_and_classify(guard, caplog):
    request = httpx.Request("GET", "http://searxng:8080/search")
    rate_error = httpx.HTTPStatusError(
        "busy", request=request, response=httpx.Response(429, request=request)
    )
    searxng = FakeSearxng(error=rate_error)
    service = make_service(guard, searxng_client=searxng)
    caplog.set_level(logging.WARNING)
    try:
        with pytest.raises(SearchExecutionError) as exc:
            await service.search_summaries("q", SearchFilters())
    finally:
        await service.aclose()
    assert searxng.calls == 2
    outcome = exc.value.outcomes[0]
    assert (outcome.engine, outcome.status, outcome.error_code) == (
        "SearXNG",
        "error",
        "rate_limited",
    )
    assert outcome.retryable is True and outcome.upstream_status == 429
    assert "secret" not in caplog.text

    malformed = FakeSearxng(
        error=SearchEngineUnexpectedResponseError("bad payload", upstream_status=200)
    )
    service = make_service(guard, searxng_client=malformed)
    try:
        with pytest.raises(SearchExecutionError) as exc:
            await service.search_summaries("q", SearchFilters())
    finally:
        await service.aclose()
    assert malformed.calls == 1
    outcome = exc.value.outcomes[0]
    assert (outcome.status, outcome.error_code, outcome.retryable, outcome.upstream_status) == (
        "error",
        "unexpected_response",
        False,
        200,
    )


async def test_endpoint_timeout_and_engine_raised_timeout(guard):
    slow = FakeSearxng([result("late")], delay=0.2)
    service = make_service(
        guard, searxng_client=slow, config=WebSearchConfig(searxng_timeout_seconds=0.02)
    )
    try:
        with pytest.raises(SearchExecutionError) as exc:
            await service.search_summaries("q", SearchFilters())
    finally:
        await service.aclose()
    assert slow.calls == 1
    outcome = exc.value.outcomes[0]
    assert (outcome.status, outcome.error_code, outcome.retryable) == ("timeout", "timeout", False)

    raised = FakeSearxng(error=TimeoutError("inner timeout"))
    service = make_service(guard, searxng_client=raised)
    try:
        with pytest.raises(SearchExecutionError) as exc:
            await service.search_summaries("q", SearchFilters())
    finally:
        await service.aclose()
    assert raised.calls == 1
    outcome = exc.value.outcomes[0]
    assert (outcome.status, outcome.error_code, outcome.retryable) == ("error", "timeout", False)


async def test_tiny_deadline_skips_retry_and_preserves_rate_limit(guard):
    searxng = FakeSearxng(
        error=SearchEngineRateLimitError("limited", upstream_status=429, retry_after_seconds=0)
    )
    service = make_service(
        guard, searxng_client=searxng, config=WebSearchConfig(searxng_timeout_seconds=0.01)
    )
    try:
        with pytest.raises(SearchExecutionError) as exc:
            await service.search_summaries("q", SearchFilters())
    finally:
        await service.aclose()
    assert searxng.calls == 1
    assert exc.value.outcomes[0].error_code == "rate_limited"


async def test_private_result_urls_are_rejected_before_advertising(guard):
    article = (
        "<html><body><article><p>"
        + "Readable python content. " * 30
        + "</p></article></body></html>"
    )
    searxng = FakeSearxng(
        [
            result("python good", "https://example.com/good"),
            result("python internal", "http://intranet.internal/admin"),
        ]
    )
    service = make_service(
        guard,
        searxng_client=searxng,
        handler=lambda request: httpx.Response(
            200, headers={"content-type": "text/html"}, text=article
        ),
    )
    try:
        response = await service.search_and_extract("python", SearchFilters())
    finally:
        await service.aclose()
    assert [item["title"] for item in response["results"]] == ["python good"]
    assert response["engine_outcomes"][0]["result_count"] == 1
    assert "intranet.internal" not in str(response)


async def test_include_content_false_reports_not_requested(guard):
    service = make_service(guard, searxng_client=FakeSearxng([result("python")]))
    try:
        response = await service.search_and_extract(
            "python", SearchFilters(), include_content=False
        )
    finally:
        await service.aclose()
    item = response["results"][0]
    assert item["fetch_status"] == "not_requested"
    assert item["full_content"] == ""
    assert item["content_preview"] == ""
    assert item["word_count"] == 0
    assert item["error_code"] is None
    assert item["error"] is None


async def test_empty_extraction_is_reported_as_empty(guard):
    service = make_service(
        guard,
        searxng_client=FakeSearxng([result("python", "https://example.com/blank")]),
        handler=lambda request: httpx.Response(
            200, headers={"content-type": "text/html"}, text="<html><body></body></html>"
        ),
        browser=FakeBrowser(FakePage(evaluate_result="")),
    )
    try:
        response = await service.search_and_extract("python", SearchFilters())
    finally:
        await service.aclose()
    item = response["results"][0]
    assert item["fetch_status"] == "empty"
    assert item["error_code"] is None


async def test_extraction_logs_redact_exception_message(guard, caplog):
    caplog.set_level(logging.WARNING)
    service = make_service(
        guard,
        searxng_client=FakeSearxng([result("blocked", "https://example.com/redirect")]),
        handler=lambda request: httpx.Response(
            302, headers={"Location": "http://intranet.internal/secret"}
        ),
    )
    try:
        await service.search_and_extract("q", SearchFilters())
    finally:
        await service.aclose()
    assert "UnsafeURLError" in caplog.text
    assert "not a public address" not in caplog.text
    assert "intranet.internal" not in caplog.text


async def test_extract_single_page_applies_configured_max_length(guard):
    article = (
        "<html><body><article><p>"
        + "Readable content here. " * 100
        + "</p></article></body></html>"
    )
    service = make_service(
        guard,
        handler=lambda request: httpx.Response(
            200, headers={"content-type": "text/html"}, text=article
        ),
    )
    service.max_content_length = 100
    try:
        content = await service.extract_single_page("https://example.com/")
    finally:
        await service.aclose()
    assert content.endswith("[Content truncated at 100 characters]")


async def test_config_env_and_validation(monkeypatch):
    monkeypatch.setenv("SEARXNG_BASE_URL", "http://searxng:8080/searxng/")
    config = WebSearchConfig()
    assert config.searxng_base_url == "http://searxng:8080/searxng"

    monkeypatch.setenv("SEARXNG_TIMEOUT_SECONDS", "7")
    config = WebSearchConfig()
    assert config.searxng_timeout_seconds == 7.0
    guard = URLGuard(resolver=make_resolver({}))
    service = make_service(guard, config=config)
    assert service.searxng_timeout == 7.0
    await service.aclose()


@pytest.mark.parametrize(
    "bad_url",
    [
        "ftp://host",
        "http://user:pass@host",
        "http://host?x=1",
        "http://host#frag",
        "http://",
        "http://host:bad",
        "not a url",
    ],
)
def test_config_rejects_invalid_searxng_urls(bad_url):
    with pytest.raises(ValueError):
        WebSearchConfig(searxng_base_url=bad_url)


@pytest.mark.parametrize("value", [0, -0.1])
def test_config_rejects_non_positive_timeout(value):
    with pytest.raises(ValueError):
        WebSearchConfig(searxng_timeout_seconds=value)


@pytest.mark.parametrize("env, expected", [({}, False), ({"ALLOW_PRIVATE_URLS": "true"}, True)])
def test_allow_private_urls_from_environment(monkeypatch, env, expected):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert WebSearchConfig().allow_private_urls is expected


def test_exception_class_chain_handles_cause_cycles_and_truncation():
    leaf = ValueError("secret")
    middle = RuntimeError("secret")
    middle.__cause__ = leaf
    assert exception_class_chain(middle) == "RuntimeError->ValueError"
    cycle = RuntimeError("x")
    cycle.__cause__ = cycle
    assert exception_class_chain(cycle) == "RuntimeError"
    deep = ValueError("x")
    for _ in range(6):
        nxt = RuntimeError("x")
        nxt.__cause__ = deep
        deep = nxt
    assert exception_class_chain(deep).endswith("->...")


async def test_info_logs_do_not_include_raw_query_or_url(guard, caplog):
    caplog.set_level(logging.INFO, logger="features.web_search")
    service = make_service(guard, searxng_client=FakeSearxng([result("python")]))
    try:
        await service.search_and_extract(
            "SECRET-QUERY-VALUE", SearchFilters(), include_content=False
        )
        await service.extract_single_page("https://example.com/path?token=SECRET-URL-VALUE")
    finally:
        await service.aclose()
    assert "SECRET-QUERY-VALUE" not in caplog.text
    assert "SECRET-URL-VALUE" not in caplog.text
