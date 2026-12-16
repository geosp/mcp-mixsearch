"""
Typed MCP output boundary models for the web search tools (issue #26).

These pydantic models declare each tool's ``outputSchema``; the FastMCP tool layer renders them
alongside the unchanged human Markdown via a ``ToolResult``. They are deliberately separate from the
transport-agnostic ``SearchResult`` dataclass in ``models.py``.
"""

from typing import Any, Dict, List, Optional

from fastmcp.tools import ToolResult
from mcp.types import TextContent
from pydantic import BaseModel, ConfigDict

from .models import utc_now_iso


class SearchResultItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    url: str
    description: str
    engines: List[str]
    published_date: Optional[str]
    retrieved_at: str
    full_content: Optional[str]
    content_preview: Optional[str]
    word_count: int
    fetch_status: str
    error: Optional[str]


class SearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    results: List[SearchResultItem]
    total_results: int
    status: str


class SummaryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    url: str
    description: str
    engines: List[str]
    published_date: Optional[str]
    retrieved_at: str


class SummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    results: List[SummaryItem]
    total_results: int
    status: str


class PageContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    content: str
    word_count: int
    retrieved_at: str


def _blank_to_none(value: Any) -> Optional[str]:
    """An empty extracted-text value is exposed as null, not an empty string (R4)."""
    return value or None


def build_search_response(data: Dict[str, Any]) -> SearchResponse:
    """Build the full search boundary model from a service ``search_and_extract`` dict."""
    items = [
        SearchResultItem(
            title=result.get("title") or "",
            url=result.get("url") or "",
            description=result.get("description") or "",
            engines=result.get("engines", []) or [],
            published_date=result.get("published_date") or None,
            retrieved_at=utc_now_iso(),
            full_content=_blank_to_none(result.get("full_content", "")),
            content_preview=_blank_to_none(result.get("content_preview", "")),
            word_count=result.get("word_count", 0),
            fetch_status=result.get("fetch_status", "success"),
            error=result.get("error") or None,
        )
        for result in data["results"]
    ]
    return SearchResponse(
        query=data["query"],
        results=items,
        total_results=data["total_results"],
        status=data.get("status", "success"),
    )


def build_summary_response(data: Dict[str, Any]) -> SummaryResponse:
    """Build the summary boundary model from a service ``search_summaries`` dict."""
    items = [
        SummaryItem(
            title=result.get("title") or "",
            url=result.get("url") or "",
            description=result.get("description") or "",
            engines=result.get("engines", []) or [],
            published_date=result.get("published_date") or None,
            retrieved_at=utc_now_iso(),
        )
        for result in data["results"]
    ]
    return SummaryResponse(
        query=data["query"],
        results=items,
        total_results=data["total_results"],
        status=data.get("status", "success"),
    )


def build_page_content(url: str, content: str) -> PageContent:
    """Build the single-page boundary model."""
    return PageContent(
        url=url,
        content=content,
        word_count=len(content.split()),
        retrieved_at=utc_now_iso(),
    )


def error_envelope(code: str, message: str, details: Optional[Dict[str, Any]] = None) -> ToolResult:
    """A tool failure: human-readable content plus the structured error the client branches on (R5)."""
    error: Dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return ToolResult(
        content=[TextContent(type="text", text=message)],
        structured_content={"error": error},
        is_error=True,
    )
