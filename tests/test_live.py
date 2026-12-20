"""
Live tests against a real SearXNG instance and websites.

Skipped by default; run with: uv run pytest -m live (SEARXNG_BASE_URL must point at SearXNG).
"""

import pytest

from config import WebSearchConfig
from features.web_search.filters import SearchFilters
from features.web_search.service import WebSearchService

pytestmark = pytest.mark.live


@pytest.fixture
async def service():
    service = WebSearchService(WebSearchConfig())
    yield service
    await service.aclose()


async def test_search_summaries(service):
    summaries = await service.search_summaries(
        "python programming language", SearchFilters(limit=3)
    )
    assert summaries["total_results"] > 0
    assert all(r["url"].startswith("http") for r in summaries["results"])


async def test_full_search_extracts_content(service):
    response = await service.search_and_extract(
        "python programming language", SearchFilters(limit=2)
    )
    assert response["status"] in ("success", "partial")
    assert response["results"]
    assert any(
        item["fetch_status"] == "success"
        and item["full_content"]
        and item["content_preview"]
        and item["word_count"] > 0
        for item in response["results"]
    )


async def test_extract_single_page(service):
    content = await service.extract_single_page("https://example.com/")
    assert "Example Domain" in content or "documentation examples" in content


async def test_unsafe_url_is_blocked(service):
    with pytest.raises(ValueError):
        await service.extract_single_page("file:///etc/os-release")
