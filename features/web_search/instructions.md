Get web search results from the configured SearXNG instance with full page content extraction.

Use this when you need detailed content from web sources for comprehensive research and analysis. Results keep SearXNG's ranked order; each result's `Engines:` line names the upstream providers that returned it.

Args:
    query: Search query string (1-200 characters)
    limit: Number of results to return with full content (1-10, default 5)
    include_content: Whether to extract full page content (default true)
    max_content_length: Maximum characters per result content (default: server limit, 500,000)
    top_n: Alternative name for limit (for compatibility)
    recency_days: Days to look back for recent content (time filtering)
    source: Content type filter ("news", "images", "videos", "web")
    language: Language preference (e.g., "en", "es", "fr", "de")
    country: Geographic hint used with language as a locale (e.g., "US", "GB", "FR", "DE")

Returns:
    Formatted text containing search results with extracted content. SearXNG performs the
    multi-provider search, ranking and deduplication; MixSearch preserves its order, validates
    result URLs and extracts pages. Markdown appends a diagnostics footer (Status, Engine outcomes
    with error_code/upstream_status/retryable, Fallback, Request ID). Structured output includes
    per-outcome diagnostics, required `fallback` and `request_id`; publication dates come only from
    SearXNG results (null when unknown), extraction routes JSON pretty-text/raw text/XML/HTML by
    media type, and blocked/challenge pages report fetch_status=error with error_code=blocked.

## Parameter Usage Guidelines

### query (required)
- Search query string (1-200 characters)
- Use specific, descriptive search terms

### limit (optional, default 5)
- Range: 1-10 results
- Higher limits take longer due to content extraction

### include_content (optional, default true)
- Set to `true` for full content extraction (default)
- Set to `false` to return titles, URLs and descriptions only

### max_content_length (optional, default: server limit)
- Limits characters per result; truncated content ends with a `[Content truncated ...]` note
- Common values: `10000`, `50000`, or `null` (server limit, 500,000 by default)

### top_n (optional, compatibility parameter)
- Alternative name for `limit` parameter (1-10)

### recency_days (optional, time filtering)
- Maps to SearXNG time ranges: `1` day, `2-7` week, `8-30` month, `31-365` year
- Other values (or `-1`/`null`) apply no time filter
- Upstream engines vary in whether they honor time filters

### source (optional, content type filtering)
- Maps to SearXNG categories: `"web"`/null -> general (default), `"news"`, `"images"`, `"videos"`
- Category coverage depends on the engines enabled in SearXNG

### language (optional, language preference)
- Preferred language code such as `"en"`, `"es"`, `"fr"`, `"de"`
- Sent to SearXNG as a language locale; when `country` is also given it sets the locale region (e.g. `language: "fr"` + `country: "CA"` -> `fr-CA`)

### country (optional, geographic hint)
- Country code such as `"US"`, `"GB"`, `"FR"`, `"DE"`; combined with language into a locale
- SearXNG has no separate country parameter and engines treat locale as a hint, not a strict filter

## Usage Examples

### Basic search:
```json
{
  "query": "sustainable energy solutions",
  "limit": 5
}
```

### Recent news search:
```json
{
  "query": "AI technology breakthroughs",
  "source": "news",
  "recency_days": 7,
  "language": "en"
}
```

### Geographic and language filtering:
```json
{
  "query": "climate change policy",
  "country": "FR",
  "language": "fr",
  "limit": 5
}
```

### Comprehensive research:
```json
{
  "query": "machine learning frameworks comparison",
  "limit": 8,
  "include_content": true,
  "max_content_length": 25000,
  "recency_days": 30,
  "language": "en"
}
```

### Source identification only:
```json
{
  "query": "quantum computing breakthroughs",
  "limit": 5,
  "include_content": false
}
```

## When to Use This
- Use when you need detailed content from multiple sources
- Use for comprehensive research, analysis or gathering supporting evidence
- Use when you need the full context from web pages

## Related Functionality
- For quick topic exploration without content, use the search summaries functionality
- When you have a specific URL to extract, use the single page content extraction functionality
