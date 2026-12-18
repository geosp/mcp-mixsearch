"""Protocol-level compliance across transports and discovery modes (issues #26, #28).

Exercises the wire contract over real stdio and Streamable HTTP servers: discovery, advertised
outputSchema validation, branchable isError/error.code handling, unwrapped proxied results, and
safe framework errors from Service Kit v0.4.1. A controlled real WebSearchService backs both
servers, with query strings selecting success/empty/partial/failure/extraction/internal scenarios.
"""

import asyncio
import dataclasses
import socket
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, List

import jsonschema
import pytest
import uvicorn
from fastmcp import Client

from tests._protocol_support import build_app

HERE = Path(__file__).resolve().parent
SCRIPTS = {"eager": HERE / "protocol_stdio_eager.py", "dynamic": HERE / "protocol_stdio_dynamic.py"}


def _strip_clock(value: object) -> object:
    if isinstance(value, dict):
        return {
            k: _strip_clock(v) for k, v in value.items() if k not in ("retrieved_at", "request_id")
        }
    if isinstance(value, list):
        return [_strip_clock(v) for v in value]
    return value


@dataclasses.dataclass
class _HTTPHandle:
    name: str
    server: uvicorn.Server
    sock: socket.socket
    thread: threading.Thread
    errors: List[BaseException]


def _start_http_server(name: str, app) -> _HTTPHandle:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        config = uvicorn.Config(app, log_level="warning", access_log=False)
        server = uvicorn.Server(config)
        errors: List[BaseException] = []

        def run() -> None:
            try:
                server.run(sockets=[sock])
            except BaseException as exc:  # SystemExit reports uvicorn startup failure
                errors.append(exc)

        thread = threading.Thread(target=run, name=f"uvicorn-{name}", daemon=True)
        thread.start()
    except BaseException:
        sock.close()
        raise
    return _HTTPHandle(name=name, server=server, sock=sock, thread=thread, errors=errors)


async def _wait_started(handle: _HTTPHandle, timeout: float = 15.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not handle.server.started:
        if handle.errors:
            raise RuntimeError(f"{handle.name} server failed to start") from handle.errors[0]
        if not handle.thread.is_alive():
            if handle.errors:
                raise RuntimeError(f"{handle.name} server failed to start") from handle.errors[0]
            raise RuntimeError(f"{handle.name} server thread exited before starting")
        if loop.time() >= deadline:
            raise RuntimeError(f"{handle.name} HTTP server did not start within {timeout}s")
        await asyncio.sleep(0.02)


async def _stop_http_handles(handles: List[_HTTPHandle], join_timeout: float = 10.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + join_timeout
    alive: List[str] = []
    try:
        for handle in handles:
            handle.server.should_exit = True
        for handle in handles:
            if handle.thread.is_alive():
                remaining = max(0.0, deadline - loop.time())
                if remaining > 0:
                    await asyncio.to_thread(handle.thread.join, remaining)
            if handle.thread.is_alive():
                alive.append(handle.name)
    finally:
        for handle in handles:
            handle.sock.close()
    if alive:
        raise RuntimeError(f"HTTP servers did not stop cleanly: {', '.join(alive)}")


@asynccontextmanager
async def _clients(transport: str) -> AsyncIterator:
    """Yield a ``client(mode)`` async-CM factory backed by the given real transport."""
    if transport == "stdio":

        def client(mode: str) -> Client:
            return Client(SCRIPTS[mode])

        yield client
        return

    handles: List[_HTTPHandle] = []
    ports: dict[str, int] = {}
    try:
        for mode in ("eager", "dynamic"):
            handle = _start_http_server(mode, build_app(mode).http_app())
            handles.append(handle)
            ports[mode] = handle.sock.getsockname()[1]
        for handle in handles:
            await _wait_started(handle)

        def client(mode: str) -> Client:
            return Client(f"http://127.0.0.1:{ports[mode]}/mcp")

        yield client
    except BaseException:
        try:
            await _stop_http_handles(handles)
        except Exception:
            pass
        raise
    else:
        await _stop_http_handles(handles)


async def _is_direct(client: Client) -> bool:
    """Treat only the eager catalog as direct; dynamic mode proxies via call_tool."""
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
    calls = {
        "full_web_search": {"query": "q", "limit": 1, "include_content": False},
        "get_web_search_summaries": {"query": "q", "limit": 1},
        "get_single_web_page_content": {"url": "https://modelcontextprotocol.io"},
    }
    async with _clients(transport) as client:
        for server_mode in ("eager", "dynamic"):
            async with client(server_mode) as c:
                for name, args in calls.items():
                    schema = await _advertised_schema(c, name)
                    assert schema is not None and schema.get("type") == "object"
                    result = await _invoke(c, name, args)
                    assert not result.is_error, (server_mode, transport, name, result)
                    jsonschema.validate(result.structured_content, schema)
                    assert "result" not in result.structured_content


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_search_state_payloads_validate_against_advertised_schema(transport: str):
    cases = [
        ("full_web_search", {"query": "empty", "limit": 1, "include_content": False}, "empty", 0),
        ("get_web_search_summaries", {"query": "empty", "limit": 1}, "empty", 0),
        (
            "full_web_search",
            {"query": "partial", "limit": 1, "include_content": False},
            "partial",
            1,
        ),
        ("get_web_search_summaries", {"query": "partial", "limit": 1}, "partial", 1),
        (
            "full_web_search",
            {"query": "partial_zero", "limit": 1, "include_content": False},
            "partial",
            0,
        ),
        ("get_web_search_summaries", {"query": "partial_zero", "limit": 1}, "partial", 0),
        (
            "full_web_search",
            {"query": "fallback", "limit": 1, "include_content": False},
            "partial",
            1,
        ),
        (
            "full_web_search",
            {"query": "fallback_fail", "limit": 2, "include_content": False},
            "partial",
            1,
        ),
        (
            "full_web_search",
            {"query": "q", "limit": 1, "include_content": False, "source": "images"},
            "success",
            1,
        ),
    ]
    async with _clients(transport) as client:
        for server_mode in ("eager", "dynamic"):
            async with client(server_mode) as c:
                for name, args, expected_status, expected_count in cases:
                    schema = await _advertised_schema(c, name)
                    result = await _invoke(c, name, args)
                    assert not result.is_error, (server_mode, transport, name, args, result)
                    payload = result.structured_content
                    jsonschema.validate(payload, schema)
                    assert payload["status"] == expected_status
                    assert len(payload["results"]) == expected_count
                    assert payload["engine_outcomes"]
                    if args["query"] == "partial_zero":
                        assert any(o["status"] == "error" for o in payload["engine_outcomes"])
                        assert any(o["status"] == "empty" for o in payload["engine_outcomes"])
                    if args["query"] == "fallback":
                        assert payload["engine_outcomes"][-1]["role"] == "fallback"
                        assert payload["engine_outcomes"][-1]["status"] == "success"


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_extraction_states_over_wire(transport: str):
    async with _clients(transport) as client:
        for server_mode in ("eager", "dynamic"):
            async with client(server_mode) as c:
                schema = await _advertised_schema(c, "full_web_search")
                # skipped extraction is not "success"
                skipped = await _invoke(
                    c,
                    "full_web_search",
                    {"query": "q", "limit": 1, "include_content": False},
                )
                item = skipped.structured_content["results"][0]
                assert item["fetch_status"] == "not_requested"
                assert item["full_content"] is None and item["word_count"] == 0
                # successful extraction
                extracted = await _invoke(
                    c, "full_web_search", {"query": "q", "limit": 1, "include_content": True}
                )
                item = extracted.structured_content["results"][0]
                assert item["fetch_status"] == "success"
                assert item["full_content"] and item["content_preview"]
                assert item["word_count"] > 0
                # empty extraction
                empty = await _invoke(
                    c,
                    "full_web_search",
                    {"query": "extract_empty", "limit": 1, "include_content": True},
                )
                item = empty.structured_content["results"][0]
                assert item["fetch_status"] == "empty"
                assert item["full_content"] is None
                assert item["error_code"] is None and item["error"] is None
                # blocked URL extraction is a sanitized per-result error_code, not raw exception text
                failed = await _invoke(
                    c,
                    "full_web_search",
                    {"query": "blocked", "limit": 1, "include_content": True},
                )
                assert not failed.is_error
                jsonschema.validate(failed.structured_content, schema)
                item = failed.structured_content["results"][0]
                assert item["fetch_status"] == "error"
                assert item["error_code"] == "url_not_allowed"
                assert item["error"] == "URL is not allowed by the safety policy"
                assert item["full_content"] is None
                assert "not a public address" not in str(failed.structured_content)
                assert "Content Extraction Failed" in failed.content[0].text
                # extraction exception is sanitized by code; raw internal detail never leaves provider
                extraction_failed = await _invoke(
                    c,
                    "full_web_search",
                    {"query": "extract_fail", "limit": 1, "include_content": True},
                )
                assert not extraction_failed.is_error
                jsonschema.validate(extraction_failed.structured_content, schema)
                item = extraction_failed.structured_content["results"][0]
                assert item["fetch_status"] == "error"
                assert item["error_code"] == "extraction_failed"
                assert item["error"] == "Could not extract page content"
                assert "secret extractor internal detail" not in str(
                    extraction_failed.structured_content
                )
                assert "**Content Extraction Failed:** Could not extract page content" in (
                    extraction_failed.content[0].text
                )
                assert "Status: success" in extraction_failed.content[0].text
                assert "Engine outcomes:" in extraction_failed.content[0].text
                assert "Fallback:" in extraction_failed.content[0].text
                assert "Request ID:" in extraction_failed.content[0].text
                crash = await _invoke(
                    c,
                    "full_web_search",
                    {"query": "service_crash", "limit": 1, "include_content": False},
                )
                assert not crash.is_error
                outcomes = {o["engine"]: o for o in crash.structured_content["engine_outcomes"]}
                assert outcomes["Primary"]["status"] == "error"
                assert outcomes["Primary"]["error_code"] == "invalid_result"
                assert outcomes["Flaky"]["status"] == "success"
                assert crash.structured_content["results"]


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_extraction_blocked_json_and_single_page_codes_over_wire(transport: str):
    async with _clients(transport) as client:
        for server_mode in ("eager", "dynamic"):
            async with client(server_mode) as c:
                schema = await _advertised_schema(c, "full_web_search")
                blocked = await _invoke(
                    c,
                    "full_web_search",
                    {"query": "extract_blocked", "limit": 1, "include_content": True},
                )
                assert not blocked.is_error
                jsonschema.validate(blocked.structured_content, schema)
                item = blocked.structured_content["results"][0]
                assert item["title"] == "MCP"
                assert item["fetch_status"] == "error"
                assert item["error_code"] == "blocked"
                assert item["error"] == "Page is blocked or requires verification"
                assert "Could not extract" not in item["error"]

                extracted = await _invoke(
                    c,
                    "full_web_search",
                    {"query": "extract_json", "limit": 1, "include_content": True},
                )
                assert not extracted.is_error
                jsonschema.validate(extracted.structured_content, schema)
                assert extracted.structured_content["results"][0]["fetch_status"] == "success"
                assert '"name": "mcp"' in extracted.structured_content["results"][0]["full_content"]

                single = await _invoke(
                    c,
                    "get_single_web_page_content",
                    {"url": "https://challenge.example/page"},
                )
                assert single.is_error
                error = single.structured_content["error"]
                assert error["code"] == "extraction_blocked"
                assert error["message"] == "Page is blocked or requires verification"
                assert "request_id" in error["details"]
                assert "Error code: extraction_blocked" in single.content[0].text


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_search_failures_are_search_failed(transport: str):
    async with _clients(transport) as client:
        for server_mode in ("eager", "dynamic"):
            async with client(server_mode) as c:
                for name, args, reason in [
                    ("full_web_search", {"query": "fail", "limit": 1}, "all_engines_failed"),
                    (
                        "get_web_search_summaries",
                        {"query": "fail", "limit": 1},
                        "all_engines_failed",
                    ),
                    (
                        "full_web_search",
                        {"query": "q", "limit": 1, "source": "videos"},
                        "no_applicable_engine",
                    ),
                    (
                        "get_web_search_summaries",
                        {"query": "q", "limit": 1, "source": "videos"},
                        "no_applicable_engine",
                    ),
                ]:
                    result = await _invoke(c, name, args)
                    assert result.is_error
                    error = result.structured_content["error"]
                    assert error["code"] == "search_failed"
                    assert error["details"]["reason"] == reason
                    assert error["details"]["engine_outcomes"]
                    assert "secret" not in result.content[0].text
                    assert "secret" not in str(result.structured_content)
                    if reason == "all_engines_failed":
                        assert error["message"] == (
                            "Search failed: all applicable search engines failed or timed out"
                        )
                        assert error["details"]["engine_outcomes"] == [
                            {
                                "engine": "Primary",
                                "role": "primary",
                                "status": "error",
                                "result_count": 0,
                                "error_code": "execution_failed",
                                "retryable": True,
                                "upstream_status": None,
                            },
                            {
                                "engine": "Flaky",
                                "role": "primary",
                                "status": "error",
                                "result_count": 0,
                                "error_code": "execution_failed",
                                "retryable": True,
                                "upstream_status": None,
                            },
                            {
                                "engine": "Fallback",
                                "role": "fallback",
                                "status": "error",
                                "result_count": 0,
                                "error_code": "execution_failed",
                                "retryable": True,
                                "upstream_status": None,
                            },
                        ]
                    else:
                        assert error["message"] == (
                            "Search failed: no search engine supports the requested source"
                        )
                        assert error["details"]["engine_outcomes"] == [
                            {
                                "engine": "Primary",
                                "role": "primary",
                                "status": "unsupported",
                                "result_count": 0,
                                "error_code": None,
                                "retryable": False,
                                "upstream_status": None,
                            },
                            {
                                "engine": "Flaky",
                                "role": "primary",
                                "status": "unsupported",
                                "result_count": 0,
                                "error_code": None,
                                "retryable": False,
                                "upstream_status": None,
                            },
                        ]


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_tool_failure_carries_branchable_error_code(transport: str):
    async with _clients(transport) as client:
        for server_mode in ("eager", "dynamic"):
            async with client(server_mode) as c:
                result = await _invoke(
                    c, "get_single_web_page_content", {"url": "file:///etc/passwd"}
                )
                assert result.is_error
                error = result.structured_content["error"]
                assert error["code"] == "url_not_allowed"
                assert error["message"] == (
                    "URL not allowed: scheme 'file' is not allowed, only http and https"
                )
                assert "request_id" in error["details"]
                assert "scheme 'file' is not allowed" in result.content[0].text


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_internal_errors_are_safe(transport: str):
    async with _clients(transport) as client:
        for server_mode in ("eager", "dynamic"):
            async with client(server_mode) as c:
                for name, args in [
                    ("full_web_search", {"query": "malformed", "limit": 1}),
                    ("get_web_search_summaries", {"query": "malformed", "limit": 1}),
                    ("get_single_web_page_content", {"url": "https://boom.example"}),
                ]:
                    result = await _invoke(c, name, args)
                    assert result.is_error
                    expected_message = (
                        "Tool 'get_single_web_page_content' failed with an internal error"
                        if name == "get_single_web_page_content"
                        else f"Tool '{name}' failed with an internal error"
                    )
                    error = result.structured_content["error"]
                    assert error["code"] == "internal_error"
                    assert error["message"] == expected_message
                    assert "request_id" in error["details"]
                    text = result.content[0].text + str(result.structured_content)
                    for forbidden in (
                        "secret",
                        "ValidationError",
                        "AttributeError",
                        "published_date",
                        "Traceback",
                    ):
                        assert forbidden not in text


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_framework_errors_have_structured_codes(transport: str):
    async with _clients(transport) as client:
        for server_mode in ("eager", "dynamic"):
            async with client(server_mode) as c:
                invalid = await _invoke(c, "full_web_search", {"limit": 1})
                assert invalid.is_error
                assert invalid.structured_content["error"]["code"] == "invalid_arguments"
                assert "Traceback" not in str(invalid.structured_content)
                assert invalid.structured_content["error"]["details"]["tool"] == "full_web_search"
                unknown = await _invoke(c, "no_such_tool", {})
                assert unknown.is_error
                assert unknown.structured_content["error"]["code"] == "unknown_tool"
                assert unknown.structured_content["error"]["message"] == "Unknown tool"


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_proxied_result_equals_direct_and_is_unwrapped(transport: str):
    name = "full_web_search"
    args = {"query": "q", "limit": 1, "include_content": False}
    async with _clients(transport) as client:
        async with client("eager") as eager:
            direct = await _invoke(eager, name, args)
        async with client("dynamic") as dynamic:
            proxied = await _invoke(dynamic, name, args)
    assert not direct.is_error and not proxied.is_error
    assert _strip_clock(proxied.structured_content) == _strip_clock(direct.structured_content)
    assert "result" not in proxied.structured_content


async def test_http_startup_failure_propagates_and_cleans_up():
    async def failing_app(scope, receive, send):
        if scope["type"] == "lifespan":
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.failed", "message": "boom"})

    handle = _start_http_server("failing", failing_app)
    try:
        assert handle.thread.daemon is True
        with pytest.raises(RuntimeError, match="failed to start") as exc_info:
            await _wait_started(handle)
        assert isinstance(exc_info.value.__cause__, SystemExit)
    finally:
        await _stop_http_handles([handle])
    assert handle.sock.fileno() == -1
    assert not handle.thread.is_alive()


def test_http_start_setup_failure_closes_socket(monkeypatch: pytest.MonkeyPatch):
    import socket as socket_module

    created = []
    real_socket = socket_module.socket

    def tracking_socket(*args, **kwargs):
        sock = real_socket(*args, **kwargs)
        created.append(sock)
        return sock

    def failing_start(self):
        raise RuntimeError("start failed")

    monkeypatch.setattr(socket_module, "socket", tracking_socket)
    monkeypatch.setattr(threading.Thread, "start", failing_start)
    with pytest.raises(RuntimeError, match="start failed"):
        _start_http_server("bad", lambda scope, receive, send: None)
    assert created and created[0].fileno() == -1


async def test_stop_http_handles_bounds_hung_daemon_thread_and_closes_socket():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    stop = threading.Event()
    thread = threading.Thread(target=stop.wait, daemon=True)
    thread.start()
    server = type("Server", (), {"should_exit": False})()
    handle = _HTTPHandle(name="hung", server=server, sock=sock, thread=thread, errors=[])
    try:
        with pytest.raises(RuntimeError, match="did not stop cleanly"):
            await _stop_http_handles([handle], join_timeout=0.05)
        assert sock.fileno() == -1
        assert thread.daemon is True
    finally:
        stop.set()
        thread.join(1)
