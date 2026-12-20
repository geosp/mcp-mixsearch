Get lightweight web search results from the configured SearXNG instance with only result summaries.

Use this for a quick overview of available sources without full content; it returns titles, URLs, descriptions and upstream providers for quick research before diving deeper.

Args:
    query: Search query string (1-200 characters)
    limit: Number of search result summaries to return (1-10, default 5)
    top_n: Alternative name for limit (for compatibility)
    recency_days: Days to look back for recent content (time filtering)
    source: Content type filter ("news", "images", "videos", "web")
    language: Language preference (e.g., "en", "es", "fr", "de")
    country: Geographic hint used with language as a locale (e.g., "US", "GB", "FR")

Returns:
    Formatted text containing search result summaries (title, URL, description, engines).
    SearXNG performs the multi-provider search, ranking and deduplication; MixSearch preserves
    its order and lists each result's upstream providers on the "Engines:" line. Markdown appends
    a diagnostics footer (Status, Engine outcomes with error_code/upstream_status/retryable,
    Fallback, Request ID). Structured output includes required `fallback`, `request_id` and
    outcome diagnostics; publication dates are SearXNG-sourced only and null when unknown.

## Parameter Usage Guidelines

### query (required)
- Search query string (1-200 characters)
- Use specific, descriptive search terms

### limit (optional, default 5)
- Range: 1-10 results

### Source and time filters
- `source`: maps to SearXNG categories (`web`, `news`, `images`, `videos`); coverage depends on enabled engines
- `recency_days`: maps to `1` day, `2-7` week, `8-30` month, `31-365` year buckets; other values apply no filter
- `language`/`country`: sent as a SearXNG locale (e.g. `fr-CA`); there is no separate country parameter and engines vary in support

## Usage Examples

### Basic topic exploration:
```json
{
  "query": "artificial intelligence ethics"
}
```

### Quick source discovery:
```json
{
  "query": "kubernetes security best practices",
  "limit": 3
}
```

### Recent news exploration:
```json
{
  "query": "AI developments",
  "source": "news",
  "recency_days": 7,
  "language": "en"
}
```

### Geographic research:
```json
{
  "query": "renewable energy policies",
  "country": "DE",
  "language": "en",
  "limit": 8
}
```

### Complete parameter example:
```json
{
  "query": "climate change adaptation strategies",
  "limit": 6,
  "recency_days": 30,
  "language": "en",
  "country": "US"
}
```

## When to Choose This Tool
- **Choose this for initial research**: understand what sources are available
- **Choose this for topic exploration**: get an overview before deep diving
- **Choose this for source identification**: find URLs for later extraction
- **Choose this for quick fact-checking**: verify whether sources exist
- **Choose this for research planning**: identify the scope of information

### Use `get_web_search_summaries` when:
- You need to explore what is available on a topic quickly
- You want to identify relevant sources or validate that sources exist
- Speed is more important than content depth

### Use `full_web_search` when:
- You need actual content from sources for detailed analysis or citations
- You want to compare information across sources
- Content depth is more important than speed

### Use `get_single_web_page_content` when:
- You have a specific URL to extract
- You found promising URLs in summaries

## Workflow Patterns

### Two-stage research:
1. Use `get_web_search_summaries` to identify sources
2. Use `get_single_web_page_content` on promising URLs, or `full_web_search` with a focused query

### Source validation:
1. Use `get_web_search_summaries` to check whether sources exist
2. Evaluate quality and relevance, then extract content if needed
