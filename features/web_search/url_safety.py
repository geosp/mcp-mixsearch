"""
URL safety checks for content extraction

Only public http(s) URLs may be fetched. This blocks local file reads
(file://) and requests to loopback, private, link-local and other
non-public addresses, including cloud metadata endpoints. The check
runs before a fetch, on every httpx redirect hop and on every request
the browser makes.

DNS rebinding between the check and the connection is not prevented.
"""

import asyncio
import ipaddress
import logging
import socket
import time
import unicodedata
from typing import Awaitable, Callable, Dict, List, Optional, Tuple
from urllib.parse import SplitResult, parse_qs, urljoin, urlsplit

import httpx
import idna
from playwright.async_api import Route

logger = logging.getLogger(__name__)

ALLOWED_SCHEMES = ("http", "https")
# Browser-internal schemes that never reach the network
BROWSER_LOCAL_SCHEMES = ("data", "blob", "about")

CACHE_TTL_SECONDS = 60.0
CACHE_MAX_HOSTS = 1024

Resolver = Callable[[str], Awaitable[List[str]]]


class UnsafeURLError(ValueError):
    """Raised when a URL is not a public http(s) URL"""


def _has_unsafe_chars(value: str) -> bool:
    return any(ch.isspace() or unicodedata.category(ch).startswith("C") for ch in value)


def _validate_host_value(host: str) -> None:
    try:
        ipaddress.ip_address(host)
        return
    except ValueError:
        pass
    try:
        idna.encode(host, uts46=False, std3_rules=True)
    except (idna.IDNAError, UnicodeError, ValueError) as exc:
        raise UnsafeURLError("URL has an invalid host") from exc


async def resolve_host(host: str) -> List[str]:
    """Resolve a hostname to its IP addresses"""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [str(info[4][0]).split("%", 1)[0] for info in infos]


def is_public_ip(address: str) -> bool:
    """Whether an IP address is globally routable (not private, loopback, link-local, ...)"""
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


class URLGuard:
    """Checks that URLs point at public http(s) hosts"""

    def __init__(self, allow_private: bool = False, resolver: Optional[Resolver] = None):
        """
        Args:
            allow_private: Skip the address check (scheme is still enforced)
            resolver: Hostname resolver, for tests. Defaults to DNS.
        """
        self.allow_private = allow_private
        self._resolver = resolver or resolve_host
        self._cache: Dict[str, Tuple[bool, float]] = {}

    async def check(self, url: str) -> None:
        """Raise UnsafeURLError unless url is a public http(s) URL."""
        if not isinstance(url, str) or not url.strip() or _has_unsafe_chars(url):
            raise UnsafeURLError("URL is malformed")
        try:
            parts = urlsplit(url)
        except (ValueError, TypeError, UnicodeError) as exc:
            raise UnsafeURLError("URL is malformed") from exc
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https"):
            raise UnsafeURLError(
                f"scheme '{scheme or '(none)'}' is not allowed, only http and https"
            )
        try:
            host = parts.hostname
            port = parts.port
        except (ValueError, TypeError) as exc:
            raise UnsafeURLError("URL is malformed") from exc
        if not host:
            raise UnsafeURLError("URL has no host")
        if port is not None and not (1 <= port <= 65535):
            raise UnsafeURLError("URL has an invalid port")
        _validate_host_value(host)
        if self.allow_private:
            return
        if not await self._is_public_host(host):
            raise UnsafeURLError(f"host '{host}' is not a public address")

    async def _is_public_host(self, host: str) -> bool:
        try:
            return is_public_ip(host)
        except ValueError:
            pass  # Not an IP literal, resolve it

        now = time.monotonic()
        cached = self._cache.get(host)
        if cached and now - cached[1] < CACHE_TTL_SECONDS:
            return cached[0]

        try:
            addresses = await self._resolver(host)
        except (OSError, UnicodeError, ValueError) as e:
            raise UnsafeURLError(f"could not resolve host '{host}'") from e
        if not addresses:
            raise UnsafeURLError(f"could not resolve host '{host}'")

        public = all(is_public_ip(address) for address in addresses)
        if len(self._cache) >= CACHE_MAX_HOSTS:
            self._cache.clear()
        self._cache[host] = (public, now)
        return public

    async def httpx_hook(self, request: httpx.Request) -> None:
        """httpx request event hook: runs for the first request and every redirect"""
        await self.check(str(request.url))

    async def route_handler(self, route: Route) -> None:
        """Playwright route handler: aborts browser requests to non-public hosts"""
        url = route.request.url
        if urlsplit(url).scheme.lower() in BROWSER_LOCAL_SCHEMES:
            await route.continue_()
            return
        try:
            await self.check(url)
        except UnsafeURLError as e:
            logger.warning("Blocked browser request: exception=%s", type(e).__name__)
            await route.abort("blockedbyclient")
            return
        await route.continue_()


class URLResolutionTimeout(TimeoutError):
    """Raised when a supported provider redirect cannot be resolved within its hop timeout."""


DEFAULT_HOP_TIMEOUT_SECONDS = 5.0
DEFAULT_RESOLUTION_TIMEOUT_SECONDS = 5.0
MAX_HOPS = 5
DEFAULT_RESOLUTION_MAX_HOPS = 5
DEFAULT_RESOLUTION_MAX_CONCURRENCY = 5

# Relative provider redirects are resolved only against explicit, supported origins.
RELATIVE_PROVIDER_ORIGINS: Dict[str, str] = {
    "/l/": "https://duckduckgo.com",
    "/go/v1/": "https://search.brave.com",
}


class ProviderURLResolver:
    """Validates result URLs and resolves supported provider redirects with guarded bounded hops."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        guard: URLGuard,
        *,
        max_hops: int = DEFAULT_RESOLUTION_MAX_HOPS,
        hop_timeout_seconds: float = DEFAULT_HOP_TIMEOUT_SECONDS,
        resolution_timeout_seconds: float = DEFAULT_RESOLUTION_TIMEOUT_SECONDS,
        max_concurrency: int = DEFAULT_RESOLUTION_MAX_CONCURRENCY,
        relative_origins: Optional[Dict[str, str]] = None,
    ):
        self._http = http_client
        self._guard = guard
        self.max_hops = max_hops
        self.hop_timeout_seconds = hop_timeout_seconds
        self.resolution_timeout_seconds = resolution_timeout_seconds
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self.relative_origins = dict(relative_origins or RELATIVE_PROVIDER_ORIGINS)

    def _validated_parts(self, url: str) -> SplitResult:
        if not isinstance(url, str) or not url.strip() or _has_unsafe_chars(url):
            raise UnsafeURLError("result URL is malformed")
        try:
            parts = urlsplit(url)
            scheme = parts.scheme.lower()
            host = parts.hostname
            port = parts.port
        except (ValueError, TypeError, UnicodeError) as exc:
            raise UnsafeURLError("result URL is malformed") from exc
        if scheme not in ALLOWED_SCHEMES or not host:
            raise UnsafeURLError("result URL is not an allowed absolute http(s) URL")
        if port is not None and not (1 <= port <= 65535):
            raise UnsafeURLError("result URL has an invalid port")
        _validate_host_value(host)
        return parts

    def _provider_origin_match(self, url: str) -> Optional["tuple[SplitResult, SplitResult]"]:
        try:
            parts = self._validated_parts(url)
        except UnsafeURLError:
            raise
        host = (parts.hostname or "").lower()
        for prefix, origin in self.relative_origins.items():
            origin_parts = self._validated_parts(origin)
            if host == (origin_parts.hostname or "").lower() and parts.path.startswith(prefix):
                return parts, origin_parts
        return None

    def _looks_like_provider_redirect_url(self, url: str) -> bool:
        try:
            return self._provider_origin_match(url) is not None
        except UnsafeURLError:
            return False

    def _is_provider_redirect_url(self, url: str) -> bool:
        try:
            match = self._provider_origin_match(url)
        except UnsafeURLError:
            return False
        if match is None:
            return False
        parts, origin_parts = match
        if parts.scheme.lower() != origin_parts.scheme.lower():
            return False
        origin_port = origin_parts.port or (443 if origin_parts.scheme.lower() == "https" else 80)
        parts_port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
        return parts_port == origin_port

    def _unwrap_uddg(self, url: str) -> Optional[str]:
        parts = self._validated_parts(url)
        if not parts.path.startswith("/l/"):
            return None
        if (parts.hostname or "").lower() != "duckduckgo.com":
            return None
        if not self._is_provider_redirect_url(url):
            raise UnsafeURLError("unsupported provider redirect origin")
        target = parse_qs(parts.query).get("uddg")
        if not target or not target[0].strip():
            raise UnsafeURLError("redirect wrapper has no target")
        candidate = target[0].strip()
        self._validated_parts(candidate)
        return candidate

    def _prepare(self, url: object) -> "tuple[str, bool, bool]":
        """Return (candidate_url, needs_redirect_probe, is_provider_redirect)."""
        if not isinstance(url, str):
            raise UnsafeURLError("result URL is not a string")
        raw = url
        if not raw or _has_unsafe_chars(raw):
            raise UnsafeURLError("result URL is malformed")

        if raw.startswith("/") and not raw.startswith("//"):
            for prefix, origin in self.relative_origins.items():
                if raw.startswith(prefix):
                    candidate = origin.rstrip("/") + raw
                    self._validated_parts(candidate)
                    unwrapped = self._unwrap_uddg(candidate)
                    if unwrapped is not None:
                        return unwrapped, False, True
                    return candidate, True, True
            raise UnsafeURLError("result URL is not an allowed absolute http(s) URL")

        self._validated_parts(raw)
        if self._looks_like_provider_redirect_url(raw) and not self._is_provider_redirect_url(raw):
            raise UnsafeURLError("unsupported provider redirect origin")
        unwrapped = self._unwrap_uddg(raw)
        if unwrapped is not None:
            return unwrapped, False, True
        if self._is_provider_redirect_url(raw):
            return raw, True, True
        return raw, False, False

    def needs_network_probe(self, url: object) -> bool:
        try:
            _, needs_probe, _ = self._prepare(url)
            return needs_probe
        except (UnsafeURLError, ValueError, TypeError):
            return False

    async def resolve(self, url: object) -> str:
        """Return a validated absolute URL or raise UnsafeURLError/URLResolutionTimeout."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.resolution_timeout_seconds
        current_input: object = url
        probes = 0
        unwraps = 0
        while True:
            candidate, needs_probe, provider_redirect = self._prepare(current_input)
            if not needs_probe:
                if provider_redirect:
                    unwraps += 1
                    if unwraps > self.max_hops:
                        raise UnsafeURLError("provider redirect exceeded hop limit")
                    current_input = candidate
                    continue
                await self._guard.check(candidate)
                return candidate

            if probes >= self.max_hops:
                raise UnsafeURLError("provider redirect exceeded hop limit")
            probes += 1
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise URLResolutionTimeout("provider redirect resolution budget expired")
            await self._guard.check(candidate)
            try:
                async with self._semaphore:
                    async with asyncio.timeout(min(self.hop_timeout_seconds, remaining)):
                        async with self._http.stream(
                            "GET", candidate, follow_redirects=False
                        ) as response:
                            status = response.status_code
                            location = response.headers.get("location")
            except (TimeoutError, httpx.TimeoutException) as exc:
                raise URLResolutionTimeout("provider redirect timed out") from exc
            except (httpx.HTTPError, OSError, ValueError, UnicodeError) as exc:
                raise UnsafeURLError("provider redirect request failed") from exc

            if 300 <= status < 400:
                if not location:
                    raise UnsafeURLError("redirect response has no location")
                try:
                    next_url = str(urljoin(candidate, location))
                except (ValueError, UnicodeError) as exc:
                    raise UnsafeURLError("redirect target is malformed") from exc
                self._validated_parts(next_url)
                if not self._is_provider_redirect_url(next_url):
                    if self._looks_like_provider_redirect_url(next_url):
                        raise UnsafeURLError("unsupported provider redirect origin")
                    await self._guard.check(next_url)
                    return next_url
                current_input = next_url
                continue
            if 200 <= status < 300:
                raise UnsafeURLError("provider redirect did not redirect")
            raise UnsafeURLError("provider redirect returned an unusable status")
