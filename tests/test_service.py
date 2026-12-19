import asyncio
import itertools
import logging
from typing import List

import httpx
import pytest

from config import WebSearchConfig
from features.web_search import service as service_module
from features.web_search.engines import BraveApiEngine, DdgsEngine
from features.web_search.filters import SOURCES, SearchFilters
from features.web_search.models import SearchExecutionError, SearchResult, exception_class_chain
from features.web_search.service import WebSearchService

from .conftest import FakeBrowser, mock_client

_urls = itertools.count()


class FakeEngine:
    def __init__(
        self,
        name,
        results: List[SearchResult] = None,
        error: Exception = None,
        delay: float = 0.0,
        supported_sources=None,
    ):
        self.name = name
        self.supported_sources = (
            frozenset(supported_sources) if supported_sources is not None else frozenset(SOURCES)
        )
        self._results = results or []
        self._error = error
        self._delay = delay
        self.calls = 0
        self.filters_seen = []

    async def search(self, query, filters):
        self.calls += 1
        self.filters_seen.append(filters)
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error:
            raise self._error
        return list(self._results)


def result(title, url=None, description=""):
    """A search result; each gets its own URL unless one is given"""
    return SearchResult(
        title=title, url=url or f"https://example.com/{next(_urls)}", description=description
    )


def make_service(guard, engines, handler=None, browser=None, config=None, fallback_engine=None):
    client = mock_client(handler or (lambda request: httpx.Response(404)), guard)
    return WebSearchService(
        config or WebSearchConfig(brave_api_key=None),
        guard=guard,
        http_client=client,
        browser=browser or FakeBrowser(),
        engines=engines,
        fallback_engine=fallback_engine,
    )


async def test_overlapping_results_are_fused_by_rrf_without_duplicates(guard):
    shared = "https://shared.example/page"
    first = FakeEngine(
        "first",
        [result("only first"), result("shared", url=shared)],
    )
    second = FakeEngine(
        "second",
        [result("only second"), result("shared again", url="https://www.shared.example/page/")],
    )
    summaries = await make_service(guard, [first, second]).search_summaries(
        "query", SearchFilters(limit=5)
    )

    urls = [r["url"] for r in summaries["results"]]
    assert urls[0] == shared
    assert summaries["results"][0]["engines"] == ["first", "second"]
    assert summaries["results"][0]["title"] == "shared"
    assert [r["title"] for r in summaries["results"][1:]] == ["only first", "only second"]
    assert summaries["total_results"] == 3


async def test_failing_and_slow_engines_are_logged_and_skipped(guard, caplog):
    engines = [
        FakeEngine("broken", error=RuntimeError("boom secret-token=abc")),
        FakeEngine("slow", [result("too late")], delay=1.0),
        FakeEngine("empty"),
        FakeEngine("good", [result("python release")]),
    ]
    config = WebSearchConfig(brave_api_key=None, engine_timeout_seconds=0.05)
    caplog.set_level(logging.INFO)
    loop = asyncio.get_running_loop()
    start = loop.time()

    summaries = await make_service(guard, engines, config=config).search_summaries(
        "python release", SearchFilters()
    )

    assert loop.time() - start < 0.5

    assert [r["title"] for r in summaries["results"]] == ["python release"]
    assert summaries["results"][0]["engines"] == ["good"]
    assert summaries["status"] == "partial"
    assert [(o["engine"], o["status"]) for o in summaries["engine_outcomes"]] == [
        ("broken", "error"),
        ("slow", "timeout"),
        ("empty", "empty"),
        ("good", "success"),
    ]
    messages = caplog.text
    assert "broken failed: RuntimeError" in messages
    assert "boom" not in messages
    assert "secret-token" not in messages
    assert "slow timed out" in messages
    assert "Search engine good: 1 results in" in messages


async def test_engines_run_concurrently(guard):
    engines = [FakeEngine(f"e{i}", [result(f"r{i}")], delay=0.2) for i in range(3)]
    loop = asyncio.get_running_loop()
    start = loop.time()
    summaries = await make_service(guard, engines).search_summaries("q", SearchFilters(limit=3))
    assert loop.time() - start < 0.5
    assert summaries["total_results"] == 3


async def test_all_applicable_engines_failing_raises_search_execution_error(guard):
    engines = [
        FakeEngine("a", error=RuntimeError("secret engine detail")),
        FakeEngine("b", error=RuntimeError("another secret")),
    ]
    with pytest.raises(SearchExecutionError) as exc_info:
        await make_service(guard, engines).search_summaries("query", SearchFilters())
    exc = exc_info.value
    assert exc.reason == "all_engines_failed"
    assert [o.to_dict() for o in exc.outcomes] == [
        {
            "engine": "a",
            "role": "primary",
            "status": "error",
            "result_count": 0,
            "error_code": "execution_failed",
            "retryable": True,
            "upstream_status": None,
        },
        {
            "engine": "b",
            "role": "primary",
            "status": "error",
            "result_count": 0,
            "error_code": "execution_failed",
            "retryable": True,
            "upstream_status": None,
        },
    ]
    assert "secret" not in str(exc)


async def test_timeout_outcome_is_recorded_and_fails_when_no_engine_succeeds(guard):
    config = WebSearchConfig(brave_api_key=None, engine_timeout_seconds=0.02)
    engines = [FakeEngine("slow", [result("late")], delay=1.0)]
    with pytest.raises(SearchExecutionError) as exc_info:
        await make_service(guard, engines, config=config).search_summaries("query", SearchFilters())
    assert exc_info.value.reason == "all_engines_failed"
    assert exc_info.value.outcomes[0].status == "timeout"
    assert exc_info.value.outcomes[0].result_count == 0


async def test_every_engine_returning_no_matches_is_legitimate_empty_success(guard):
    engines = [FakeEngine("a"), FakeEngine("b")]
    summaries = await make_service(guard, engines).search_summaries("query", SearchFilters())
    assert summaries["results"] == []
    assert summaries["total_results"] == 0
    assert summaries["status"] == "empty"
    assert [o["status"] for o in summaries["engine_outcomes"]] == ["empty", "empty"]


async def test_mixed_success_and_failure_is_partial_with_outcomes(guard):
    engines = [
        FakeEngine("broken", error=RuntimeError("nope")),
        FakeEngine("good", [result("kept")]),
    ]
    summaries = await make_service(guard, engines).search_summaries("query", SearchFilters())
    assert summaries["status"] == "partial"
    assert [r["title"] for r in summaries["results"]] == ["kept"]
    assert [(o["engine"], o["status"]) for o in summaries["engine_outcomes"]] == [
        ("broken", "error"),
        ("good", "success"),
    ]


async def test_unsupported_engine_is_recorded_without_being_called(guard):
    engine = FakeEngine("webonly", supported_sources={"web"})
    other = FakeEngine("image", supported_sources={"images"})
    summaries = await make_service(guard, [engine, other]).search_summaries(
        "query", SearchFilters(source="images")
    )
    assert engine.calls == 0
    assert summaries["status"] == "empty"
    assert summaries["engine_outcomes"] == [
        {
            "engine": "webonly",
            "role": "primary",
            "status": "unsupported",
            "result_count": 0,
            "error_code": None,
            "retryable": False,
            "upstream_status": None,
        },
        {
            "engine": "image",
            "role": "primary",
            "status": "empty",
            "result_count": 0,
            "error_code": None,
            "retryable": False,
            "upstream_status": None,
        },
    ]


async def test_no_applicable_engine_raises_search_execution_error(guard):
    engine = FakeEngine("webonly", supported_sources={"web"})
    with pytest.raises(SearchExecutionError) as exc_info:
        await make_service(guard, [engine]).search_summaries(
            "query", SearchFilters(source="videos")
        )
    assert exc_info.value.reason == "no_applicable_engine"
    assert engine.calls == 0
    assert exc_info.value.outcomes[0].status == "unsupported"


async def test_fallback_success_after_primary_failures_is_partial(guard):
    fallback = FakeEngine("Brave", [result("from browser")])
    engine = FakeEngine("cheap", error=RuntimeError("nope"))
    summaries = await make_service(guard, [engine], fallback_engine=fallback).search_summaries(
        "q", SearchFilters(limit=5)
    )
    assert summaries["status"] == "partial"
    assert [r["title"] for r in summaries["results"]] == ["from browser"]
    assert summaries["engine_outcomes"][-1] == {
        "engine": "Brave",
        "role": "fallback",
        "status": "success",
        "result_count": 1,
        "error_code": None,
        "retryable": False,
        "upstream_status": None,
    }


async def test_fallback_failure_is_partial_but_keeps_primary_results(guard):
    fallback = FakeEngine("Brave", error=RuntimeError("fallback down"))
    engine = FakeEngine("cheap", [result("from cheap")])
    summaries = await make_service(guard, [engine], fallback_engine=fallback).search_summaries(
        "q", SearchFilters(limit=5)
    )
    assert summaries["status"] == "partial"
    assert [r["title"] for r in summaries["results"]] == ["from cheap"]
    assert summaries["engine_outcomes"][-1]["engine"] == "Brave"
    assert summaries["engine_outcomes"][-1]["status"] == "error"


async def test_results_are_limited(guard):
    engine = FakeEngine("many", [result(f"python {i}") for i in range(8)])
    summaries = await make_service(guard, [engine]).search_summaries(
        "python", SearchFilters(limit=3)
    )
    assert summaries["total_results"] == 3
    assert summaries["status"] == "success"
    assert summaries["engine_outcomes"] == [
        {
            "engine": "many",
            "role": "primary",
            "status": "success",
            "result_count": 8,
            "error_code": None,
            "retryable": False,
            "upstream_status": None,
        }
    ]


async def test_fallback_not_used_when_results_reach_limit(guard):
    fallback = FakeEngine("Brave", [result("from browser")])
    engine = FakeEngine("cheap", [result(f"r{i}") for i in range(3)])
    summaries = await make_service(guard, [engine], fallback_engine=fallback).search_summaries(
        "q", SearchFilters(limit=3)
    )
    assert fallback.calls == 0
    assert summaries["total_results"] == 3


async def test_fallback_fills_short_results(guard):
    shared = "https://shared.example/"
    fallback = FakeEngine("Brave", [result("shared", url=shared), result("browser only")])
    engine = FakeEngine("cheap", [result("shared", url=shared)])
    summaries = await make_service(guard, [engine], fallback_engine=fallback).search_summaries(
        "q", SearchFilters(limit=5)
    )
    assert fallback.calls == 1
    assert [r["engines"] for r in summaries["results"]] == [["cheap", "Brave"], ["Brave"]]


async def test_failing_fallback_keeps_cheap_results(guard, caplog):
    fallback = FakeEngine("Brave", error=RuntimeError("no browser"))
    engine = FakeEngine("cheap", [result("a"), result("b")])
    caplog.set_level(logging.WARNING)
    summaries = await make_service(guard, [engine], fallback_engine=fallback).search_summaries(
        "q", SearchFilters(limit=5)
    )
    assert summaries["total_results"] == 2
    assert "Brave failed" in caplog.text


async def test_slow_fallback_times_out(guard, caplog, monkeypatch):
    monkeypatch.setattr(service_module, "FALLBACK_TIMEOUT_SECONDS", 0.05)
    fallback = FakeEngine("Brave", [result("late")], delay=1.0)
    engine = FakeEngine("cheap", [result("a"), result("b")])
    caplog.set_level(logging.WARNING)
    summaries = await make_service(guard, [engine], fallback_engine=fallback).search_summaries(
        "q", SearchFilters(limit=5)
    )
    assert [r["title"] for r in summaries["results"]] == ["a", "b"]
    assert summaries["status"] == "partial"
    assert summaries["engine_outcomes"][-1]["status"] == "timeout"
    assert "Brave timed out" in caplog.text


async def test_every_engine_gets_the_same_filters(guard):
    filters = SearchFilters.from_tool_args(limit=3, recency_days=7, language="fr", country="ca")
    engines = [FakeEngine("a"), FakeEngine("b")]
    fallback = FakeEngine("Brave")
    await make_service(guard, engines, fallback_engine=fallback).search_summaries("q", filters)
    assert [e.filters_seen for e in [*engines, fallback]] == [[filters]] * 3


async def test_search_and_extract_results_include_engines(guard):
    engine = FakeEngine("cheap", [result("a", url="https://example.com/x")])
    response = await make_service(guard, [engine]).search_and_extract("q", SearchFilters(limit=1))
    assert response["results"][0]["engines"] == ["cheap"]


async def test_private_result_urls_are_rejected_before_advertising(guard):
    article = (
        "<html><body><article><p>"
        + "Readable python content. " * 30
        + "</p></article></body></html>"
    )
    engine = FakeEngine(
        "engine",
        [
            result("python good", url="https://example.com/good"),
            result("python internal", url="http://intranet.internal/admin"),
        ],
    )
    service = make_service(
        guard,
        [engine],
        handler=lambda request: httpx.Response(
            200, headers={"content-type": "text/html"}, text=article
        ),
    )

    response = await service.search_and_extract("python", SearchFilters())
    assert [item["title"] for item in response["results"]] == ["python good"]
    assert response["engine_outcomes"][0]["result_count"] == 1
    assert "intranet.internal" not in str(response)


async def test_include_content_false_reports_not_requested_extraction(guard):
    engine = FakeEngine("engine", [result("python")])
    response = await make_service(guard, [engine]).search_and_extract(
        "python", SearchFilters(), include_content=False
    )
    item = response["results"][0]
    assert item["fetch_status"] == "not_requested"
    assert item["full_content"] == ""
    assert item["content_preview"] == ""
    assert item["word_count"] == 0
    assert item["error_code"] is None
    assert item["error"] is None


async def test_empty_extraction_is_reported_as_empty(guard):
    from .conftest import FakePage

    engine = FakeEngine("engine", [result("python", url="https://example.com/blank")])
    service = make_service(
        guard,
        [engine],
        handler=lambda request: httpx.Response(
            200, headers={"content-type": "text/html"}, text="<html><body></body></html>"
        ),
        browser=FakeBrowser(FakePage(evaluate_result="")),
    )
    response = await service.search_and_extract("python", SearchFilters())
    item = response["results"][0]
    assert item["fetch_status"] == "empty"
    assert item["full_content"] == ""
    assert item["content_preview"] == ""
    assert item["word_count"] == 0
    assert item["error_code"] is None
    assert item["error"] is None


async def test_extraction_logs_redact_exception_message(guard, caplog):
    engine = FakeEngine("engine", [result("blocked", url="https://example.com/redirect")])
    caplog.set_level(logging.WARNING)
    service = make_service(
        guard,
        [engine],
        handler=lambda request: httpx.Response(
            302, headers={"Location": "http://intranet.internal/secret"}
        ),
    )
    await service.search_and_extract("q", SearchFilters())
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
        [],
        handler=lambda request: httpx.Response(
            200, headers={"content-type": "text/html"}, text=article
        ),
    )
    service.max_content_length = 100

    content = await service.extract_single_page("https://example.com/")

    assert content.endswith("[Content truncated at 100 characters]")


async def test_engine_with_missing_url_does_not_sink_search(guard):
    bad = FakeEngine("bad", [SearchResult(title="no url", url=None, description="")])
    good = FakeEngine("good", [result("kept")])
    summaries = await make_service(guard, [bad, good]).search_summaries("q", SearchFilters())
    assert [r["title"] for r in summaries["results"]] == ["kept"]


async def test_fallback_skipped_for_non_web_sources(guard):
    fallback = FakeEngine("Brave", [result("browser")])
    engine = FakeEngine("cheap", [result("one news story")])
    summaries = await make_service(guard, [engine], fallback_engine=fallback).search_summaries(
        "q", SearchFilters(source="news")
    )
    assert fallback.calls == 0
    assert summaries["total_results"] == 1


async def test_engines_listed_in_configured_order_not_response_order(guard):
    shared = "https://shared.example/"
    slow_first = FakeEngine("BraveAPI", [result("a", url=shared)], delay=0.1)
    fast_second = FakeEngine("DDGS", [result("b", url=shared)])
    summaries = await make_service(guard, [slow_first, fast_second]).search_summaries(
        "q", SearchFilters()
    )
    assert summaries["results"][0]["engines"] == ["BraveAPI", "DDGS"]


async def test_three_engines_cut_to_limit(guard):
    engines = [FakeEngine(f"e{i}", [result(f"e{i} r{j}") for j in range(5)]) for i in range(3)]
    summaries = await make_service(guard, engines).search_summaries("q", SearchFilters(limit=5))
    assert summaries["total_results"] == 5
    assert len({r["url"] for r in summaries["results"]}) == 5


def test_engine_order_depends_on_brave_api_key(guard):
    client = mock_client(lambda request: httpx.Response(404), guard)
    without_key = WebSearchService(
        WebSearchConfig(brave_api_key=None), guard=guard, http_client=client
    )
    with_key = WebSearchService(
        WebSearchConfig(brave_api_key="key", ddgs_backend="bing"), guard=guard, http_client=client
    )

    assert [e.name for e in without_key.engines] == ["DDGS", "DuckDuckGo"]
    assert [e.name for e in with_key.engines] == ["BraveAPI", "DDGS", "DuckDuckGo"]
    assert without_key.fallback_engine is not None and without_key.fallback_engine.name == "Brave"
    assert (
        isinstance(without_key.engines[0], DdgsEngine) and without_key.engines[0]._backend is None
    )
    assert isinstance(with_key.engines[0], BraveApiEngine)
    assert isinstance(with_key.engines[1], DdgsEngine) and with_key.engines[1]._backend == "bing"


def test_engines_override_has_no_fallback_by_default(guard):
    assert make_service(guard, [FakeEngine("a")]).fallback_engine is None


def test_engine_timeout_from_environment(monkeypatch):
    monkeypatch.setenv("ENGINE_TIMEOUT_SECONDS", "2")
    assert WebSearchService().engine_timeout == 2.0
    assert WebSearchConfig().engine_timeout_seconds == 2.0


def test_ddgs_backend_defaults_to_unset(monkeypatch):
    monkeypatch.delenv("DDGS_BACKEND", raising=False)
    assert WebSearchConfig().ddgs_backend is None


def test_ddgs_backend_blank_environment_uses_safe_default(monkeypatch):
    monkeypatch.setenv("DDGS_BACKEND", "   ")
    engine = WebSearchService().engines[0]
    assert isinstance(engine, DdgsEngine)
    assert engine._resolve_backend("web") == "startpage"
    assert engine._resolve_backend("news") == "auto"


@pytest.mark.parametrize("env, expected", [({}, False), ({"ALLOW_PRIVATE_URLS": "true"}, True)])
def test_allow_private_urls_from_environment(monkeypatch, env, expected):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert WebSearchService().guard.allow_private is expected


async def test_partial_with_zero_fused_results_stays_partial(guard):
    engines = [FakeEngine("broken", error=RuntimeError("nope")), FakeEngine("empty")]
    summaries = await make_service(guard, engines).search_summaries("query", SearchFilters())
    assert summaries["status"] == "partial"
    assert summaries["results"] == []
    assert summaries["total_results"] == 0
    assert [o["status"] for o in summaries["engine_outcomes"]] == ["error", "empty"]


async def test_three_primaries_plus_attempted_fallback_preserves_ordered_outcomes(guard):
    engines = [
        FakeEngine("one", [result("A")]),
        FakeEngine("two", []),
        FakeEngine("three", error=RuntimeError("x")),
    ]
    fallback = FakeEngine("Brave", [result("F", url="https://f.example")])
    summaries = await make_service(guard, engines, fallback_engine=fallback).search_summaries(
        "q", SearchFilters(limit=5)
    )
    assert summaries["status"] == "partial"
    assert [r["title"] for r in summaries["results"]] == ["A", "F"]
    assert summaries["engine_outcomes"] == [
        {
            "engine": "one",
            "role": "primary",
            "status": "success",
            "result_count": 1,
            "error_code": None,
            "retryable": False,
            "upstream_status": None,
        },
        {
            "engine": "two",
            "role": "primary",
            "status": "empty",
            "result_count": 0,
            "error_code": None,
            "retryable": False,
            "upstream_status": None,
        },
        {
            "engine": "three",
            "role": "primary",
            "status": "error",
            "result_count": 0,
            "error_code": "execution_failed",
            "retryable": True,
            "upstream_status": None,
        },
        {
            "engine": "Brave",
            "role": "fallback",
            "status": "success",
            "result_count": 1,
            "error_code": None,
            "retryable": False,
            "upstream_status": None,
        },
    ]


async def test_test_engine_without_declared_sources_supports_every_source(guard):
    class BareEngine:
        name = "bare"

        async def search(self, query, filters):
            return [result("bare result")]

    summaries = await make_service(guard, [BareEngine()]).search_summaries(
        "q", SearchFilters(source="images")
    )
    assert summaries["status"] == "success"
    assert summaries["engine_outcomes"] == [
        {
            "engine": "bare",
            "role": "primary",
            "status": "success",
            "result_count": 1,
            "error_code": None,
            "retryable": False,
            "upstream_status": None,
        }
    ]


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
    chain = exception_class_chain(deep)
    assert chain.count("->") == 5
    assert chain.endswith("->...")


async def test_info_logs_do_not_include_raw_query_or_url(guard, caplog):
    import httpx

    caplog.set_level(logging.INFO, logger="features.web_search")
    engine = FakeEngine("engine", [result("python")])
    article = "<html><body><article><p>" + "extracted words " * 30 + "</p></article></body></html>"
    service = make_service(
        guard,
        [engine],
        handler=lambda request: httpx.Response(
            200, headers={"content-type": "text/html"}, text=article
        ),
    )
    await service.search_and_extract("SECRET-QUERY-VALUE", SearchFilters(), include_content=False)
    await service.extract_single_page("https://example.com/path?token=SECRET-URL-VALUE")
    assert "SECRET-QUERY-VALUE" not in caplog.text
    assert "SECRET-URL-VALUE" not in caplog.text


async def test_only_missing_url_rows_are_rejected_with_invalid_result(guard):
    engines = [
        FakeEngine("bad", [SearchResult(title="no url", url=None, description="")]),
        FakeEngine("good", [result("kept")]),
    ]
    summaries = await make_service(guard, engines).search_summaries("q", SearchFilters())
    assert summaries["status"] == "partial"
    assert [r["title"] for r in summaries["results"]] == ["kept"]
    assert summaries["engine_outcomes"][0] == {
        "engine": "bad",
        "role": "primary",
        "status": "error",
        "result_count": 0,
        "error_code": "invalid_result",
        "retryable": False,
        "upstream_status": None,
    }


async def test_all_failing_primaries_and_fallback_keep_fallback_outcome(guard):
    fallback = FakeEngine("Brave", error=RuntimeError("fallback down"))
    primary = FakeEngine("primary", error=RuntimeError("primary down"))
    with pytest.raises(SearchExecutionError) as exc_info:
        await make_service(guard, [primary], fallback_engine=fallback).search_summaries(
            "q", SearchFilters()
        )
    assert exc_info.value.reason == "all_engines_failed"
    assert [o.to_dict() for o in exc_info.value.outcomes] == [
        {
            "engine": "primary",
            "role": "primary",
            "status": "error",
            "result_count": 0,
            "error_code": "execution_failed",
            "retryable": True,
            "upstream_status": None,
        },
        {
            "engine": "Brave",
            "role": "fallback",
            "status": "error",
            "result_count": 0,
            "error_code": "execution_failed",
            "retryable": True,
            "upstream_status": None,
        },
    ]


async def test_unsupported_fallback_is_not_attempted_or_recorded(guard):
    fallback = FakeEngine("fallback", supported_sources={"images"})
    primary = FakeEngine("primary", [])
    summaries = await make_service(guard, [primary], fallback_engine=fallback).search_summaries(
        "q", SearchFilters(source="web", limit=5)
    )
    assert fallback.calls == 0
    assert summaries["status"] == "empty"
    assert summaries["engine_outcomes"] == [
        {
            "engine": "primary",
            "role": "primary",
            "status": "empty",
            "result_count": 0,
            "error_code": None,
            "retryable": False,
            "upstream_status": None,
        }
    ]


async def test_timeout_plus_success_is_partial(guard):
    config = WebSearchConfig(brave_api_key=None, engine_timeout_seconds=0.02)
    engines = [
        FakeEngine("slow", [result("late")], delay=1.0),
        FakeEngine("good", [result("kept")]),
    ]
    summaries = await make_service(guard, engines, config=config).search_summaries(
        "q", SearchFilters()
    )
    assert summaries["status"] == "partial"
    assert [r["title"] for r in summaries["results"]] == ["kept"]
    assert [(o["engine"], o["status"]) for o in summaries["engine_outcomes"]] == [
        ("slow", "timeout"),
        ("good", "success"),
    ]


async def test_engine_returning_non_list_is_error_outcome_not_internal_error(guard, caplog):
    class BadReturnEngine:
        name = "badreturn"

        async def search(self, query, filters):
            return None

    good = FakeEngine("good", [result("kept")])
    caplog.set_level(logging.WARNING)
    summaries = await make_service(guard, [BadReturnEngine(), good]).search_summaries(
        "q", SearchFilters()
    )
    assert summaries["status"] == "partial"
    assert [r["title"] for r in summaries["results"]] == ["kept"]
    assert [(o["engine"], o["status"]) for o in summaries["engine_outcomes"]] == [
        ("badreturn", "error"),
        ("good", "success"),
    ]
    assert "badreturn failed: SearchEngineUnexpectedResponseError" in caplog.text


async def test_engine_raising_timeout_error_is_error_not_provider_timeout(guard, caplog):
    broken = FakeEngine("own-timeout", error=TimeoutError("engine's own timeout"))
    good = FakeEngine("good", [result("kept")])
    caplog.set_level(logging.WARNING)
    summaries = await make_service(guard, [broken, good]).search_summaries("q", SearchFilters())
    assert summaries["status"] == "partial"
    assert summaries["engine_outcomes"][0]["status"] == "error"
    assert "own-timeout failed: _EngineRaisedTimeout->TimeoutError" in caplog.text
    assert "timed out after" not in caplog.text


async def test_broken_extraction_exception_str_still_keeps_search_successful(guard):
    import httpx

    class BrokenStrError(Exception):
        def __str__(self):
            raise RuntimeError("__str__ exploded")

    class BrokenExtractor:
        async def extract(self, url, max_length=None):
            raise BrokenStrError()

    article = "<html><body><article><p>" + "extracted words " * 30 + "</p></article></body></html>"
    engine = FakeEngine("engine", [result("python")])
    service = make_service(
        guard,
        [engine],
        handler=lambda request: httpx.Response(
            200, headers={"content-type": "text/html"}, text=article
        ),
    )
    service.extractor = BrokenExtractor()
    response = await service.search_and_extract("python", SearchFilters())
    item = response["results"][0]
    assert item["fetch_status"] == "error"
    assert item["error_code"] == "extraction_failed"
    assert item["error"] == "Could not extract page content"


async def test_unsupported_engine_first_keeps_fusion_ranking_and_provenance(guard):
    shared = "https://shared.example/"
    unsupported = FakeEngine(
        "z-unsupported", error=RuntimeError("must not run"), supported_sources={"web"}
    )
    first = FakeEngine(
        "first", [result("shared", url=shared), result("a only", url="https://a.example")]
    )
    second = FakeEngine(
        "second", [result("shared", url=shared), result("b only", url="https://b.example")]
    )
    summaries = await make_service(guard, [unsupported, first, second]).search_summaries(
        "q", SearchFilters(source="news", limit=5)
    )
    assert unsupported.calls == 0
    assert summaries["status"] == "success"
    assert [r["title"] for r in summaries["results"]] == ["shared", "a only", "b only"]
    assert summaries["results"][0]["engines"] == ["first", "second"]
    assert summaries["engine_outcomes"][0] == {
        "engine": "z-unsupported",
        "role": "primary",
        "status": "unsupported",
        "result_count": 0,
        "error_code": None,
        "retryable": False,
        "upstream_status": None,
    }


async def test_blocked_scraping_engine_response_is_error_not_empty(guard):
    from features.web_search.models import SearchEngineBlockedError

    blocked = FakeEngine("blocked", error=SearchEngineBlockedError("blocked page"))
    good = FakeEngine("good", [result("kept")])
    summaries = await make_service(guard, [blocked, good]).search_summaries("q", SearchFilters())
    assert summaries["status"] == "partial"
    assert [r["title"] for r in summaries["results"]] == ["kept"]
    assert summaries["engine_outcomes"][0]["status"] == "error"

    alone = FakeEngine("blocked", error=SearchEngineBlockedError("blocked page"))
    with pytest.raises(SearchExecutionError) as exc_info:
        await make_service(guard, [alone]).search_summaries("q", SearchFilters())
    assert exc_info.value.reason == "all_engines_failed"
