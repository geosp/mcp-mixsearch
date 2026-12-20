"""Search filter normalization and native SearXNG parameter mapping."""

import re
from dataclasses import dataclass
from typing import Dict, Optional

MAX_LIMIT = 10
SOURCES = ("web", "news", "images", "videos")
SEARXNG_CATEGORIES = {
    "web": "general",
    "news": "news",
    "images": "images",
    "videos": "videos",
}
_TIME_RANGE_BY_BUCKET = {"d": "day", "w": "week", "m": "month", "y": "year"}
_LANGUAGE_RE = re.compile(r"^([a-z]{2,3})(?:[-_]([a-z]{2}))?$")
_COUNTRY_RE = re.compile(r"^[a-z]{2}$")

# Used when only a country is given to derive a language; region is the uppercase country code
_DEFAULT_LANGUAGE = {
    "br": "pt",
    "cn": "zh",
    "de": "de",
    "es": "es",
    "fr": "fr",
    "it": "it",
    "jp": "ja",
    "kr": "ko",
    "mx": "es",
    "nl": "nl",
    "pl": "pl",
    "pt": "pt",
    "ru": "ru",
    "se": "sv",
}


@dataclass(frozen=True)
class SearchFilters:
    """Normalized search filters"""

    limit: int = 5
    recency_days: Optional[int] = None
    source: str = "web"
    language: Optional[str] = None
    country: Optional[str] = None

    @classmethod
    def from_tool_args(
        cls,
        limit: int = 5,
        top_n: Optional[int] = None,
        recency_days: Optional[int] = None,
        source: Optional[str] = None,
        language: Optional[str] = None,
        country: Optional[str] = None,
    ) -> "SearchFilters":
        """
        Build filters from MCP tool arguments

        top_n is an alias for limit and wins when given. The limit is clamped
        to 1-10, and unknown sources fall back to "web".
        """
        requested = top_n if top_n is not None else limit
        source = (source or "web").strip().lower()
        return cls(
            limit=max(1, min(requested, MAX_LIMIT)),
            recency_days=recency_days,
            source=source if source in SOURCES else "web",
            language=language.strip().lower() if language else None,
            country=country.strip().lower() if country else None,
        )

    @property
    def time_bucket(self) -> Optional[str]:
        """Recency as d/w/m/y, or None for no time filter (None, <= 0 or > 365 days)"""
        days = self.recency_days
        if days is None or days <= 0 or days > 365:
            return None
        if days == 1:
            return "d"
        if days <= 7:
            return "w"
        if days <= 30:
            return "m"
        return "y"

    @property
    def searxng_time_range(self) -> Optional[str]:
        """SearXNG ``time_range`` value for the normalized recency bucket."""
        bucket = self.time_bucket
        return _TIME_RANGE_BY_BUCKET.get(bucket) if bucket else None

    @property
    def searxng_language(self) -> Optional[str]:
        """Normalized SearXNG ``language`` locale, e.g. ``en``, ``en-US`` or ``pt-BR``."""
        language = self.language.strip().lower() if self.language else None
        country = self.country.strip().lower() if self.country else None
        lang: Optional[str] = None
        region: Optional[str] = None
        if language:
            match = _LANGUAGE_RE.fullmatch(language)
            if match:
                lang = match.group(1)
                if match.group(2):
                    region = match.group(2).upper()
        if country and _COUNTRY_RE.fullmatch(country):
            region = country.upper()
            if lang is None:
                lang = _DEFAULT_LANGUAGE.get(country, "en")
        if lang is None:
            return None
        return f"{lang}-{region}" if region else lang

    def searxng_params(self) -> Dict[str, str]:
        """SearXNG query parameters (without q or format)."""
        params = {"categories": SEARXNG_CATEGORIES.get(self.source, "general")}
        time_range = self.searxng_time_range
        if time_range:
            params["time_range"] = time_range
        language = self.searxng_language
        if language:
            params["language"] = language
        return params
