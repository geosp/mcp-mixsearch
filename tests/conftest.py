"""
Shared test fixtures

Tests run offline: DNS goes through a fake resolver, HTTP through
httpx.MockTransport, and the browser is replaced by FakeBrowser.
"""

from contextlib import asynccontextmanager
from typing import Callable, Dict, List, Optional, Sequence

import httpx
import pytest

from config import WebSearchConfig
from features.web_search.models import SearchResult
from features.web_search.searxng import SearxngResponse
from features.web_search.service import WebSearchService
from features.web_search.url_safety import URLGuard

PUBLIC_IP = "93.184.215.14"


def make_resolver(hosts: Dict[str, List[str]]) -> Callable:
    """Resolver that maps known hosts to fixed IPs and everything else to a public IP"""

    async def resolve(host: str) -> List[str]:
        return hosts.get(host, [PUBLIC_IP])

    return resolve


@pytest.fixture
def guard() -> URLGuard:
    """URL guard whose resolver maps *.internal hosts to private addresses"""
    return URLGuard(
        resolver=make_resolver(
            {
                "localhost": ["127.0.0.1", "::1"],
                "intranet.internal": ["10.0.0.5"],
                "metadata.internal": ["169.254.169.254"],
                "mixed.internal": [PUBLIC_IP, "192.168.1.10"],
            }
        )
    )


def mock_client(
    handler: Callable[[httpx.Request], httpx.Response], guard: URLGuard
) -> httpx.AsyncClient:
    """httpx client wired like the service's, but served by handler"""
    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
        event_hooks={"request": [guard.httpx_hook]},
    )


class FakeResponse:
    """Minimal stand-in for a Playwright navigation response"""

    def __init__(self, status: int = 200):
        self.status = status


class FakePage:
    """Minimal stand-in for a Playwright page"""

    def __init__(self, html: str = "", evaluate_result=None, response=None):
        self.html = html
        self.evaluate_result = evaluate_result
        self.response = response or FakeResponse(200)
        self.visited: List[str] = []

    async def goto(self, url: str, **kwargs):
        self.visited.append(url)
        return self.response

    async def wait_for_load_state(self, *args, **kwargs) -> None:
        pass

    async def content(self) -> str:
        return self.html

    async def evaluate(self, script: str):
        return self.evaluate_result


class FakeBrowser:
    """Stand-in for BrowserManager that hands out one FakePage"""

    def __init__(self, page: FakePage = None):
        self.fake_page = page or FakePage()
        self.pages_opened = 0

    @asynccontextmanager
    async def page(self):
        self.pages_opened += 1
        yield self.fake_page

    async def close(self) -> None:
        pass


class FakeSearxng:
    """Controlled SearxngBackend returning normalized responses or raising."""

    def __init__(
        self,
        results: Optional[Sequence[SearchResult]] = None,
        *,
        error: Optional[BaseException] = None,
        delay: float = 0.0,
        unresponsive: Sequence[tuple[str, str]] = (),
        raw_result_count: Optional[int] = None,
        malformed_count: int = 0,
    ):
        self.results = list(results or [])
        self.error = error
        self.delay = delay
        self.unresponsive = list(unresponsive)
        self.raw_result_count = len(self.results) if raw_result_count is None else raw_result_count
        self.malformed_count = malformed_count
        self.calls = 0
        self.queries: List[str] = []
        self.filters = []

    async def search(self, query: str, filters):
        import asyncio

        self.calls += 1
        self.queries.append(query)
        self.filters.append(filters)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return SearxngResponse(
            results=list(self.results),
            raw_result_count=self.raw_result_count,
            malformed_count=self.malformed_count,
            unresponsive_engines=list(self.unresponsive),
        )

    async def aclose(self) -> None:
        pass


def make_service(
    guard: URLGuard,
    searxng_client=None,
    handler: Optional[Callable[[httpx.Request], httpx.Response]] = None,
    browser=None,
    config: Optional[WebSearchConfig] = None,
    resolver=None,
) -> WebSearchService:
    """WebSearchService wired to MockTransport, FakeBrowser and a controlled SearXNG backend."""
    http_handler = handler or (lambda request: httpx.Response(200, text="ok"))
    client = mock_client(http_handler, guard)
    service = WebSearchService(
        config or WebSearchConfig(),
        guard=guard,
        http_client=client,
        browser=browser or FakeBrowser(),
        searxng_client=searxng_client or FakeSearxng(),
        resolver=resolver,
    )
    service.retry_base_delay_seconds = 0.0
    service.retry_max_delay_seconds = 0.0
    return service


class FakeResolver:
    def __init__(self, delays=None, fail_urls=None):
        self.delays = delays or {}
        self.fail_urls = set(fail_urls or ())
        self.calls = []

    def needs_network_probe(self, url: object) -> bool:
        return isinstance(url, str) and (url.startswith("/") or "/go/v1/" in url)

    async def resolve(self, url: str) -> str:
        import asyncio

        from features.web_search.url_safety import UnsafeURLError

        self.calls.append(url)
        delay = self.delays.get(url, 0)
        if delay:
            await asyncio.sleep(delay)
        if url in self.fail_urls:
            raise UnsafeURLError("rejected")
        if url.startswith("/"):
            return "https://resolved.example" + url
        return url
