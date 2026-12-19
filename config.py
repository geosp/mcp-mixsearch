"""
Configuration for MCP MixSearch Server

Each section is a pydantic-settings model that reads its own environment
variables when instantiated. Loading .env is handled by mcp-service-kit.
"""

import os
from typing import Optional

from mcp_service_kit import BaseServerConfig
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class WebSearchConfig(BaseSettings):
    """
    Web search configuration

    Environment variables: BRAVE_API_KEY, MAX_CONTENT_LENGTH, MAX_CONCURRENT_REQUESTS,
    ALLOW_PRIVATE_URLS, DDGS_BACKEND, ENGINE_TIMEOUT_SECONDS
    """

    model_config = SettingsConfigDict(extra="ignore")

    brave_api_key: Optional[str] = Field(
        default=None, description="Brave Search API key; enables the Brave API engine"
    )
    max_content_length: int = Field(default=500000, description="Max content length for extraction")
    max_concurrent_requests: int = Field(
        default=5, description="Max concurrent content extraction requests"
    )
    allow_private_urls: bool = Field(
        default=False,
        description="Allow fetching loopback, private and link-local addresses (only for trusted networks)",
    )
    ddgs_backend: Optional[str] = Field(
        default=None,
        description=(
            "Optional ddgs backend override. Unset or blank uses startpage for web and auto for "
            "news/images/videos; explicit nonblank values pass through for all sources."
        ),
    )
    engine_timeout_seconds: float = Field(
        default=10.0, gt=0, description="Seconds to wait for each search engine queried in parallel"
    )


def _default_server_config() -> BaseServerConfig:
    """
    Server config with dynamic discovery as the shipped default (issue #26).

    Service Kit v0.4.0 defaults discovery to dynamic; issue #26 pins this explicitly so an unset or
    empty MCP_TOOL_DISCOVERY falls back to dynamic instead of crashing on a blank value, while an
    explicit MCP_TOOL_DISCOVERY (e.g. eager) still wins.
    """
    if not os.environ.get("MCP_TOOL_DISCOVERY"):
        return BaseServerConfig(tool_discovery="dynamic")
    return BaseServerConfig()


class AppConfig(BaseModel):
    """
    Application configuration

    The server section goes to the server; the rest goes to the service.
    """

    server: BaseServerConfig = Field(default_factory=_default_server_config)
    web_search: WebSearchConfig = Field(default_factory=WebSearchConfig)
