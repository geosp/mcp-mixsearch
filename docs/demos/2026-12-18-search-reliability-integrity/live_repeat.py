"""Safe live repeat client for issue #30 over HTTP MCP (dynamic or eager discovery)."""

import argparse
import asyncio
import json
import time
from typing import Any, Dict

from fastmcp import Client

QUERIES = [
    (
        "full_web_search",
        {
            "query": "AT-SPI accessibility API inspect interact Linux desktop applications pyatspi",
            "limit": 8,
            "include_content": False,
        },
    ),
    (
        "full_web_search",
        {
            "query": "xlang-ai OSWorld github computer use",
            "limit": 6,
            "include_content": False,
        },
    ),
    (
        "full_web_search",
        {
            "query": "Who-T libei XDG RemoteDesktop InputCapture portals blog",
            "limit": 5,
            "include_content": False,
        },
    ),
    (
        "get_single_web_page_content",
        {"url": "https://api.github.com/repos/xlang-ai/OSWorld"},
    ),
    (
        "get_single_web_page_content",
        {"url": "https://stackoverflow.com/questions/67318357"},
    ),
]


async def run(base_url: str) -> None:
    async with Client(base_url) as client:
        tools = {tool.name for tool in await client.list_tools()}
        direct = "full_web_search" in tools

        async def invoke(name: str, arguments: Dict[str, Any]):
            if direct:
                return await client.call_tool(name, arguments, raise_on_error=False)
            return await client.call_tool(
                "call_tool",
                {"name": name, "arguments": arguments},
                raise_on_error=False,
            )

        print(json.dumps({"direct_discovery": direct, "tool_names": sorted(tools)}))
        for name, arguments in QUERIES:
            started = time.monotonic()
            result = await invoke(name, arguments)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            structured = result.structured_content or {}
            summary: Dict[str, Any] = {
                "tool": name,
                "is_error": result.is_error,
                "elapsed_ms": elapsed_ms,
            }
            if result.is_error:
                error = structured.get("error", {})
                details = error.get("details") or {}
                summary["error_code"] = error.get("code")
                summary["message"] = error.get("message")
                summary["request_id_present"] = bool(details.get("request_id"))
                summary["upstream_status"] = details.get("upstream_status")
            elif name == "full_web_search":
                summary.update(
                    status=structured.get("status"),
                    total_results=structured.get("total_results"),
                    fallback=structured.get("fallback"),
                    outcomes=[
                        {
                            key: outcome.get(key)
                            for key in (
                                "engine",
                                "role",
                                "status",
                                "result_count",
                                "error_code",
                                "retryable",
                                "upstream_status",
                            )
                        }
                        for outcome in structured.get("engine_outcomes", [])
                    ],
                    relative_urls=sum(
                        1
                        for item in structured.get("results", [])
                        if str(item.get("url", "")).startswith("/")
                    ),
                )
            else:
                content = structured.get("content") or ""
                summary.update(
                    word_count=structured.get("word_count"),
                    content_looks_json=content.lstrip().startswith("{"),
                    request_id_present=bool(structured.get("request_id")),
                )
            print(json.dumps(summary))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("url", help="HTTP MCP endpoint, e.g. http://127.0.0.1:4010/mcp")
    args = parser.parse_args()
    asyncio.run(run(args.url))


if __name__ == "__main__":
    main()
