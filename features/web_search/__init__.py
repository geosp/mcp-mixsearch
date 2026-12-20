"""
Web Search feature for the MCP MixSearch

Provides SearXNG-backed web search capabilities and content extraction.
"""

from .service import WebSearchService
from .tool import register_tool

__all__ = ["WebSearchService", "register_tool"]
