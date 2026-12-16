"""Protocol-level compliance across transports and discovery modes (issue #26, phase 03, R6).

Adapts the kit's contract-client pattern: detect the mode, find each tool by exact name, invoke it
(direct in eager, proxied through ``call_tool`` in dynamic), branch on ``isError`` and then
``structured_content.error.code``, and ``jsonschema.validate`` the success payload against the
advertised ``outputSchema`` — over both real stdio and Streamable HTTP transports, parsing no
``content`` text anywhere. Proxied object results must be unwrapped and equal the direct call.

A deterministic fake service backs the servers so the test exercises the wire contract, not engines.
"""

import socket
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import httpx
import jsonschema
import pytest
import uvicorn
from fastmcp import Client

from tests._protocol_support import build_app

HERE = Path(__file__).resolve().parent
SCRIPTS = {"eager": HERE / "protocol_stdio_eager.py", "dynamic": HERE / "protocol_stdio_dynamic.py"}

# A success-shaped call per tool plus the args that must yield a structured error for get_single_web_page_content.
SUCCESS_ARGS = {
    "full_web_search": {"query": "q", "limit": 1, "include_content": False},
    "get_web_search_summaries": {"query": "q", "limit": 1},
    "get_single_web_page_content": {"url": "https://modelcontextprotocol.io"},
}
ERROR_ARGS = {"get_single_web_page_content": {"url": "file:///etc/passwd"}}


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _strip_clock(value: object) -> object:
    if isinstance(value, dict):
        return {k: _strip_clock(v) for k, v in value.items() if k != "retrieved_at"}
    if isinstance(value, list):
        return [_strip_clock(v) for v in value]
    return value


@asynccontextmanager
async def _clients(transport: str) -> AsyncIterator:
    """Yield a ``client(mode)`` async-CM factory for the given real transport."""
    if transport == "stdio":

        def client(mode: str) -> Client:
            return Client(SCRIPTS[mode])

        yield client
        return

    servers: list[uvicorn.Server] = []
    ports: dict[str, int] = {}
    for mode in ("eager", "dynamic"):
        port = _free_port()
        server = uvicorn.Server(uvicorn.Config(build_app(mode).http_app(), host="127.0.0.1", port=port, log_level="warning"))  # fmt: skip
        servers.append(server)
        ports[mode] = port
        threading.Thread(target=server.run, daemon=True).start()
    for mode, port in ports.items():
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.05)
        else:
            raise RuntimeError(f"{mode} HTTP server did not start on port {port}")
    try:

        def client(mode: str) -> Client:
            return Client(f"http://127.0.0.1:{ports[mode]}/mcp")

        yield client
    finally:
        for srv in servers:
            srv.should_exit = True
        time.sleep(0.2)


async def _is_direct(client: Client) -> bool:
    """Detect the server's discovery mode from the live catalog (not from test config)."""
    return "full_web_search" in {t.name for t in await client.list_tools()}


async def _advertised_schema(client: Client, name: str) -> dict:
    """Find the tool's advertised outputSchema by exact name, per detected mode."""
    if await _is_direct(client):
        return {t.name: t for t in await client.list_tools()}[name].output_schema
    found = await client.call_tool("search_tools", {"query": name})
    entry = next(e for e in found.structured_content["result"] if e["name"] == name)
    return entry["outputSchema"]


async def _invoke(client: Client, name: str, args: dict):
    if await _is_direct(client):
        return await client.call_tool(name, args, raise_on_error=False)
    return await client.call_tool(
        "call_tool", {"name": name, "arguments": args}, raise_on_error=False
    )


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_success_payloads_validate_against_advertised_schema(transport: str):
    async with _clients(transport) as client:
        for server_mode in ("eager", "dynamic"):
            async with client(server_mode) as c:
                for name, args in SUCCESS_ARGS.items():
                    schema = await _advertised_schema(c, name)
                    assert schema is not None and schema.get("type") == "object"
                    result = await _invoke(c, name, args)
                    assert not result.is_error, (server_mode, transport, name, result)
                    jsonschema.validate(result.structured_content, schema)
                    assert "result" not in result.structured_content  # never re-wrapped


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_tool_failure_carries_branchable_error_code(transport: str):
    name = "get_single_web_page_content"
    async with _clients(transport) as client:
        for server_mode in ("eager", "dynamic"):
            async with client(server_mode) as c:
                result = await _invoke(c, name, ERROR_ARGS[name])
                assert result.is_error  # branch on isError first
                code = result.structured_content["error"][
                    "code"
                ]  # then read the code, not the text
                assert code == "url_not_allowed"


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_proxied_result_equals_direct_and_is_unwrapped(transport: str):
    name = "full_web_search"
    async with _clients(transport) as client:
        async with client("eager") as eager:
            direct = await _invoke(eager, name, SUCCESS_ARGS[name])
        async with client("dynamic") as dynamic:
            proxied = await _invoke(dynamic, name, SUCCESS_ARGS[name])
    assert not direct.is_error and not proxied.is_error
    assert _strip_clock(proxied.structured_content) == _strip_clock(direct.structured_content)
    assert "result" not in proxied.structured_content
