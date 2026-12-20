"""
Configuration for MCP MixSearch Server

Each section is a pydantic-settings model that reads its own environment
variables when instantiated. Loading .env is handled by mcp-service-kit.
"""

import os
import unicodedata
from urllib.parse import urlsplit, urlunsplit

from mcp_service_kit import BaseServerConfig
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class WebSearchConfig(BaseSettings):
    """
    Web search configuration

    Environment variables: SEARXNG_BASE_URL, SEARXNG_TIMEOUT_SECONDS, MAX_CONTENT_LENGTH,
    MAX_CONCURRENT_REQUESTS, ALLOW_PRIVATE_URLS
    """

    model_config = SettingsConfigDict(extra="ignore")

    searxng_base_url: str = Field(
        default="http://localhost:8080",
        description="Base URL of the trusted SearXNG instance (http/https, no credentials/query/fragment)",
    )
    searxng_timeout_seconds: float = Field(
        default=15.0,
        gt=0,
        description="Seconds allowed for a SearXNG search request including bounded retries",
    )
    max_content_length: int = Field(default=500000, description="Max content length for extraction")
    max_concurrent_requests: int = Field(
        default=5, description="Max concurrent content extraction requests"
    )
    allow_private_urls: bool = Field(
        default=False,
        description="Allow fetching loopback, private and link-local addresses (only for trusted networks)",
    )

    @field_validator("searxng_base_url")
    @classmethod
    def _validate_searxng_base_url(cls, value: str) -> str:
        raw = value.strip()
        if (
            not raw
            or "?" in raw
            or "#" in raw
            or any(unicodedata.category(ch) in {"Cc", "Cf", "Cs"} for ch in value)
            or any(ch.isspace() for ch in raw)
        ):
            raise ValueError("SEARXNG_BASE_URL must be an http(s) base URL without query/fragment")
        try:
            parts = urlsplit(raw)
            parts.port
        except ValueError as exc:
            raise ValueError("SEARXNG_BASE_URL is not a valid URL") from exc
        if parts.netloc.endswith(":"):
            raise ValueError("SEARXNG_BASE_URL has an invalid port")
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https"):
            raise ValueError("SEARXNG_BASE_URL must use http or https")
        if not parts.hostname:
            raise ValueError("SEARXNG_BASE_URL must include a host")
        if parts.username is not None or parts.password is not None:
            raise ValueError("SEARXNG_BASE_URL must not include credentials")
        path = parts.path.rstrip("/")
        return urlunsplit((scheme, parts.netloc, path, "", ""))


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
