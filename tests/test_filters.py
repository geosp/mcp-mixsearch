import pytest

from features.web_search.filters import SearchFilters


@pytest.mark.parametrize(
    "days, bucket, time_range",
    [
        (None, None, None),
        (-1, None, None),
        (0, None, None),
        (1, "d", "day"),
        (2, "w", "week"),
        (7, "w", "week"),
        (8, "m", "month"),
        (30, "m", "month"),
        (31, "y", "year"),
        (365, "y", "year"),
        (366, None, None),
    ],
)
def test_time_bucket_and_time_range(days, bucket, time_range):
    filters = SearchFilters(recency_days=days)
    assert filters.time_bucket == bucket
    assert filters.searxng_time_range == time_range


def test_top_n_overrides_limit():
    assert SearchFilters.from_tool_args(limit=3, top_n=7).limit == 7


@pytest.mark.parametrize("requested, expected", [(0, 1), (-5, 1), (5, 5), (10, 10), (50, 10)])
def test_limit_is_clamped(requested, expected):
    assert SearchFilters.from_tool_args(limit=requested).limit == expected


def test_source_normalized_and_unknown_falls_back_to_web():
    assert SearchFilters.from_tool_args(source=" NEWS ").source == "news"
    assert SearchFilters.from_tool_args(source="podcasts").source == "web"
    assert SearchFilters.from_tool_args().source == "web"
    assert SearchFilters(source="web").searxng_params()["categories"] == "general"
    assert SearchFilters.from_tool_args(source="videos").searxng_params() == {
        "categories": "videos"
    }


@pytest.mark.parametrize(
    "language, country, expected",
    [
        (None, None, None),
        ("fr", None, "fr"),
        ("en-us", None, "en-US"),
        ("fr_FR", None, "fr-FR"),
        (None, "us", "en-US"),
        (None, "fr", "fr-FR"),
        (None, "gb", "en-GB"),
        (None, "br", "pt-BR"),
        (None, "cn", "zh-CN"),
        (None, "de", "de-DE"),
        (None, "es", "es-ES"),
        (None, "it", "it-IT"),
        (None, "jp", "ja-JP"),
        (None, "kr", "ko-KR"),
        (None, "mx", "es-MX"),
        (None, "nl", "nl-NL"),
        (None, "pl", "pl-PL"),
        (None, "pt", "pt-PT"),
        (None, "ru", "ru-RU"),
        (None, "se", "sv-SE"),
        (None, "zz", "en-ZZ"),
        (" fr ", " ca ", "fr-CA"),
        ("fr", "ca", "fr-CA"),
        ("fr", "gb", "fr-GB"),
        ("de", "br", "de-BR"),
        ("bad!", None, None),
        ("bad!", "mx", "es-MX"),
        ("en", "invalid", "en"),
    ],
)
def test_searxng_language_mapping(language, country, expected):
    assert SearchFilters(language=language, country=country).searxng_language == expected


def test_searxng_params_full():
    filters = SearchFilters.from_tool_args(
        limit=4, recency_days=7, source="news", language="EN", country="GB"
    )
    assert filters.searxng_params() == {
        "categories": "news",
        "time_range": "week",
        "language": "en-GB",
    }
    assert SearchFilters().searxng_params() == {"categories": "general"}
