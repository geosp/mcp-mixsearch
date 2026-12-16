"""Support for the protocol-level compliance test (issue #26, phase 03).

Holds a deterministic fake service and the kit-app factory so the real stdio/HTTP transports can be
driven without touching the network: the point of the protocol test is the wire contract (discovery,
schema validation, error branching, unwrapped proxied results), not engine accuracy.
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:  # so a spawned stdio subprocess can import the app
    sys.path.insert(0, str(REPO_ROOT))

import server  # noqa: E402
from config import AppConfig  # noqa: E402
from features.web_search.url_safety import UnsafeURLError  # noqa: E402


class ProtocolFakeService:
    """Deterministic results in the real service's shape for all three tools."""

    async def search_and_extract(
        self, query, filters, include_content=True, max_content_length=None
    ):
        return {
            "query": query,
            "total_results": 1,
            "status": "success",
            "results": [
                {
                    "title": "MCP",
                    "url": "https://modelcontextprotocol.io",
                    "description": "The Model Context Protocol",
                    "full_content": "Protocol body text.",
                    "content_preview": "Protocol body…",
                    "word_count": 3,
                    "engines": ["DDGS", "BraveAPI"],
                    "published_date": "2026-12-01",
                    "fetch_status": "success",
                    "error": None,
                }
            ],
        }

    async def search_summaries(self, query, filters):
        return {
            "query": query,
            "total_results": 1,
            "status": "success",
            "results": [
                {
                    "title": "MCP",
                    "url": "https://modelcontextprotocol.io",
                    "description": "The Model Context Protocol",
                    "timestamp": "t",
                    "engines": ["DDGS"],
                    "published_date": "2026-12-01",
                }
            ],
        }

    async def extract_single_page(self, url, max_content_length=None):
        # Mirror the real service's safety guard so the error path is exercised without network.
        from urllib.parse import urlsplit

        if urlsplit(url).scheme not in ("http", "https"):
            raise UnsafeURLError(
                f"scheme '{urlsplit(url).scheme}' is not allowed, only http and https"
            )
        return "one two three four"


def build_app(mode: str):
    """The kit server app (create_mcp_app) with discovery installed and a deterministic service."""
    config = AppConfig()
    config.server.tool_discovery = mode
    service = server.MixSearchService(config)
    service.web_search_service = ProtocolFakeService()  # type: ignore[assignment]
    return server.MixSearchServer(config.server, service).create_mcp_app()
