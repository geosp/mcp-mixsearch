"""Support for protocol-level compliance tests (issues #26, #28).

Builds the kit server app around a real ``WebSearchService`` with controlled engines, an offline
HTTP client and browser, and a controlled extractor wrapper. Query strings choose deterministic
success/empty/partial/failure/extraction scenarios without network access.
"""

import sys
from pathlib import Path
from typing import List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:  # so a spawned stdio subprocess can import the app
    sys.path.insert(0, str(REPO_ROOT))

import httpx  # noqa: E402

import server  # noqa: E402
from config import AppConfig  # noqa: E402
from features.web_search.extraction import ExtractionError  # noqa: E402
from features.web_search.models import SearchResult  # noqa: E402
from features.web_search.service import WebSearchService  # noqa: E402
from features.web_search.url_safety import UnsafeURLError, URLGuard  # noqa: E402
from tests.conftest import FakeBrowser, make_resolver, mock_client  # noqa: E402

ARTICLE_HTML = (
    "<html><body><article><p>"
    + "Protocol compliance article content for extraction. " * 30
    + "</p></article></body></html>"
)


def _mcp_result(url: str = "https://modelcontextprotocol.io") -> SearchResult:
    return SearchResult(
        title="MCP",
        url=url,
        description="The Model Context Protocol",
        engines=["Primary"],
        published_date="2026-12-01",
    )


class _ProtocolEngine:
    """Controlled primary/fallback engine whose behavior depends on the query string."""

    def __init__(self, name: str, kind: str, supported_sources: frozenset[str]):
        self.name = name
        self.kind = kind
        self.supported_sources = supported_sources

    async def search(self, query: str, filters) -> List[SearchResult]:
        if self.kind == "fallback":
            if query in ("fail", "fallback_fail"):
                raise RuntimeError("secret fallback failure detail")
            if query == "fallback":
                return [_mcp_result()]
            return []
        if self.kind == "primary":
            if query in ("fail", "fallback"):
                raise RuntimeError("secret primary failure detail")
            if query in ("empty", "partial_zero"):
                return []
            if query == "partial":
                return [_mcp_result()]
            if query == "service_crash":
                return [None]  # type: ignore[list-item]
            if query == "malformed":
                return [
                    SearchResult(
                        title="Malformed",
                        url="https://malformed.example",
                        description="D",
                        published_date=123,  # type: ignore[arg-type]
                        engines=[self.name],
                    )
                ]
            if query == "blocked":
                return [_mcp_result("https://blocked.example/admin")]
            if query == "extract_empty":
                return [_mcp_result("https://blank.example")]
            if query == "extract_fail":
                return [_mcp_result("https://boom.example")]
            if query == "extract_blocked":
                return [_mcp_result("https://challenge.example/blocked")]
            if query == "extract_json":
                return [_mcp_result("https://api.example/repo")]
            if query == "fallback_fail":
                return [_mcp_result()]
            return [_mcp_result()]
        # flaky primary
        if query == "fail":
            raise RuntimeError("secret flaky failure detail")
        if query in ("partial", "partial_zero"):
            raise RuntimeError("secret partial failure detail")
        if query in (
            "empty",
            "fallback",
            "fallback_fail",
            "malformed",
            "blocked",
            "extract_empty",
            "extract_fail",
            "extract_blocked",
            "extract_json",
            "partial_zero",
        ):
            return []
        return [_mcp_result()]


class _ControlledExtractor:
    """Delegates to the real extractor, with one URL forcing an internal error."""

    def __init__(self, real):
        self._real = real

    async def extract(self, url: str, max_length: Optional[int] = None) -> str:
        if url.startswith("https://boom.example"):
            raise RuntimeError("secret extractor internal detail")
        if url.startswith("https://blocked.example"):
            raise UnsafeURLError("blocked URL fixture")
        if url.startswith("https://blank.example"):
            return ""
        if url.startswith("https://challenge.example"):
            raise ExtractionError("blocked", upstream_status=403)
        if url.startswith("https://api.example/repo"):
            return '{\n  "name": "mcp"\n}'
        return await self._real.extract(url, max_length)


def _build_service() -> WebSearchService:
    guard = URLGuard(
        resolver=make_resolver(
            {
                "localhost": ["127.0.0.1", "::1"],
                "intranet.internal": ["10.0.0.5"],
            }
        )
    )
    http_client = mock_client(
        lambda request: httpx.Response(
            200, headers={"content-type": "text/html"}, text=ARTICLE_HTML
        ),
        guard,
    )
    service = WebSearchService(
        AppConfig().web_search,
        guard=guard,
        http_client=http_client,
        browser=FakeBrowser(),
        engines=[
            _ProtocolEngine("Primary", "primary", frozenset({"web", "news"})),
            _ProtocolEngine("Flaky", "flaky", frozenset({"web", "news", "images"})),
        ],
        fallback_engine=_ProtocolEngine("Fallback", "fallback", frozenset({"web"})),
    )
    service.extractor = _ControlledExtractor(service.extractor)  # type: ignore[assignment]
    service.retry_base_delay_seconds = 0.0
    service.retry_max_delay_seconds = 0.0
    return service


def build_app(mode: str):
    """The kit server app (create_mcp_app) with discovery installed and a controlled real service."""
    config = AppConfig()
    config.server.tool_discovery = mode
    service = server.MixSearchService(config)
    service.web_search_service = _build_service()
    return server.MixSearchServer(config.server, service).create_mcp_app()
