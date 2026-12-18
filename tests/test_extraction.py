import json

import httpx
import pytest

from features.web_search import extraction as extraction_module
from features.web_search.extraction import (
    ContentExtractor,
    ExtractionError,
    html_to_text,
    is_meaningful_content,
    truncate,
)
from features.web_search.url_safety import UnsafeURLError

from .conftest import FakeBrowser, FakePage, FakeResponse, mock_client

ARTICLE = " ".join(["This is a sentence about the robot uprising in modern fiction."] * 40)
ARTICLE_HTML = f"""
<html><head><title>Robots</title></head><body>
<nav>Home | Login | Register</nav>
<article><h1>Robots in fiction</h1><p>{ARTICLE}</p></article>
<footer>Copyright</footer>
</body></html>
"""
SHELL = "<html><body><div id='root'></div><noscript>Loading application</noscript></body></html>"


@pytest.mark.parametrize(
    "content, meaningful",
    [
        ("normal short page", True),
        ("Please complete the CAPTCHA to continue.", False),
        ("Access denied", False),
        ("Accept all cookies and manage consent", False),
        ("A long article that merely mentions a robot and a 403 status code. " * 40, True),
    ],
)
def test_is_meaningful_content(content, meaningful):
    assert is_meaningful_content(content) is meaningful


def test_html_to_text_keeps_main_content_and_drops_boilerplate():
    text = html_to_text(ARTICLE_HTML, "https://example.com/robots")
    assert "robot uprising" in text
    assert "Home | Login | Register" not in text


def test_truncate():
    assert truncate("abcdef", None) == "abcdef"
    assert truncate("abcdef", 10) == "abcdef"
    assert truncate("abcdef", 3) == "abc\n\n[Content truncated at 3 characters]"


async def test_extract_uses_http_article_without_browser(guard):
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(
            200, headers={"content-type": "text/html"}, text=ARTICLE_HTML
        ),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/robots"
        )
    assert "robot uprising" in content
    assert browser.pages_opened == 0


async def test_extract_falls_back_to_browser_for_html_shell(guard):
    browser = FakeBrowser(FakePage(html=ARTICLE_HTML))
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=SHELL),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://spa.example/", max_length=50
        )
    assert browser.pages_opened == 1
    assert content.endswith("[Content truncated at 50 characters]")


@pytest.mark.parametrize(
    "status, expected_code",
    [
        (401, "blocked"),
        (403, "blocked"),
        (429, "blocked"),
        (202, "fetch_failed"),
        (500, "fetch_failed"),
    ],
)
async def test_http_status_without_browser_fallback(guard, status, expected_code):
    browser = FakeBrowser(FakePage(html=ARTICLE_HTML))

    def handler(request):
        return httpx.Response(status)

    async with mock_client(handler, guard) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/page"
            )
    assert exc_info.value.error_code == expected_code
    assert exc_info.value.upstream_status == status
    assert browser.pages_opened == 0


@pytest.mark.parametrize(
    "body",
    [
        "<html><body><p>Enable JavaScript and cookies to continue</p></body></html>",
        "<html><body><div id='consent'>Accept all cookies to continue</div></body></html>",
    ],
)
async def test_http_challenge_and_consent_pages_are_blocked(guard, body):
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body), guard
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/"
            )
    assert exc_info.value.error_code == "blocked"
    assert exc_info.value.upstream_status == 200
    assert browser.pages_opened == 0


async def test_short_legitimate_html_page_is_success(guard):
    body = "<html><body><main><h1>Example Domain</h1><p>This domain is for examples.</p></main></body></html>"
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body), guard
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/"
        )
    assert "Example Domain" in content
    assert browser.pages_opened == 0


async def test_json_media_type_pretty_prints_without_trafilatura_or_browser(guard, monkeypatch):
    payload = {"name": "mcp-mixsearch", "stars": 10, "nested": {"ok": True}}
    browser = FakeBrowser()

    def explode(*args, **kwargs):
        raise AssertionError("trafilatura should not run for JSON")

    monkeypatch.setattr(extraction_module, "html_to_text", explode)
    async with mock_client(
        lambda request: httpx.Response(
            200, headers={"content-type": "application/json"}, text=json.dumps(payload)
        ),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://api.github.com/repos/a/b"
        )
    assert content == json.dumps(payload, ensure_ascii=False, indent=2)
    assert browser.pages_opened == 0


async def test_text_plain_json_looking_with_markers_is_raw(guard):
    body = '{"notice": "captcha access denied", "ok": true}'
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(
            200, headers={"content-type": "text/plain; charset=utf-8"}, text=body
        ),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/"
        )
    assert content == body
    assert browser.pages_opened == 0


@pytest.mark.parametrize(
    "content_type, body, expected",
    [
        (
            "application/xml",
            "<root><captcha>access denied</captcha></root>",
            "<root><captcha>access denied</captcha></root>",
        ),
        ("text/markdown", "# Title\n\nAccess denied note", "# Title\n\nAccess denied note"),
    ],
)
async def test_text_and_xml_media_types_are_raw(guard, content_type, body, expected):
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": content_type}, text=body),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/"
        )
    assert content == expected
    assert browser.pages_opened == 0


@pytest.mark.parametrize(
    "content_type, body, expected_code",
    [
        ("application/json", "{not json", "extraction_failed"),
        ("application/pdf", "%PDF-1.4", "extraction_failed"),
        ("application/octet-stream", "binary", "extraction_failed"),
        ("image/png", "PNG", "extraction_failed"),
    ],
)
async def test_invalid_json_and_binary_media_types_fail(guard, content_type, body, expected_code):
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": content_type}, text=body),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/file"
            )
    assert exc_info.value.error_code == expected_code
    assert browser.pages_opened == 0


async def test_missing_or_unparseable_content_type_uses_html_sniff_or_fails(guard):
    browser = FakeBrowser()
    html = b"<html><body><p>Hello world</p></body></html>"
    for headers in ({}, {"content-type": "garbage/"}):
        async with mock_client(
            lambda request, headers=headers: httpx.Response(200, content=html, headers=headers),
            guard,
        ) as client:
            content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/html"
            )
        assert "Hello" in content
    assert browser.pages_opened == 0

    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, content=b"\x00\x01\x02binary"),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/bin"
            )
    assert exc_info.value.error_code == "extraction_failed"
    assert browser.pages_opened == 0


async def test_browser_empty_result_stays_empty(guard):
    browser = FakeBrowser(FakePage(html="<html><body></body></html>", evaluate_result=""))
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=SHELL),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/shell"
        )
    assert content == ""
    assert browser.pages_opened == 1


async def test_article_with_noscript_is_not_replaced_by_browser(guard):
    body = f"<html><body><noscript>Analytics please</noscript><article><p>{ARTICLE}</p></article></body></html>"
    from .conftest import FakeResponse

    browser = FakeBrowser(FakePage(html=ARTICLE_HTML, response=FakeResponse(403)))
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body), guard
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/article"
        )
    assert "robot uprising" in content
    assert browser.pages_opened == 0


async def test_204_and_empty_200_are_empty_without_browser(guard):
    browser = FakeBrowser()
    for response in (httpx.Response(204), httpx.Response(200, content=b"")):
        async with mock_client(lambda request, response=response: response, guard) as client:
            content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/empty"
            )
        assert content == ""
    assert browser.pages_opened == 0


async def test_long_html_article_mentioning_bot_words_is_not_blocked(guard):
    body = f"<html><body><article><p>{ARTICLE} CAPTCHA and access denied history.</p></article></body></html>"
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body), guard
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/long"
        )
    assert len(content) > 2000
    assert browser.pages_opened == 0


@pytest.mark.parametrize(
    "status, expected_code",
    [(403, "blocked"), (500, "fetch_failed")],
)
async def test_browser_navigation_status_is_classified(guard, status, expected_code):
    browser = FakeBrowser(FakePage(html=ARTICLE_HTML, response=_response(status)))
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=SHELL),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/page"
            )
    assert exc_info.value.error_code == expected_code
    assert browser.pages_opened == 1


def _response(status):
    from .conftest import FakeResponse

    return FakeResponse(status)


async def test_browser_challenge_page_is_blocked(guard):
    challenge = "<html><body><form class='captcha'>Verify you are human</form></body></html>"
    browser = FakeBrowser(FakePage(html=challenge))
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=SHELL),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/challenge"
            )
    assert exc_info.value.error_code == "blocked"


async def test_browser_legitimate_short_page_is_accepted(guard):
    browser = FakeBrowser(FakePage(html="<html><body></body></html>", evaluate_result="Small page"))
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=SHELL),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/small"
        )
    assert content == "Small page"
    assert browser.pages_opened == 1


async def test_http_timeout_is_timeout(guard):
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    browser = FakeBrowser()
    async with mock_client(handler, guard) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/slow"
            )
    assert exc_info.value.error_code == "timeout"
    assert browser.pages_opened == 0


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://169.254.169.254/"])
async def test_extract_rejects_unsafe_urls_before_any_fetch(guard, url):
    browser = FakeBrowser()

    def handler(request):
        raise AssertionError("should not fetch")

    async with mock_client(handler, guard) as client:
        with pytest.raises(UnsafeURLError):
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(url)
    assert browser.pages_opened == 0


async def test_redirect_to_private_does_not_fall_back_to_browser(guard):
    browser = FakeBrowser()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://intranet.internal/"})

    async with mock_client(handler, guard) as client:
        with pytest.raises(UnsafeURLError):
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://public.example/"
            )
    assert browser.pages_opened == 0


@pytest.mark.parametrize(
    "extra",
    [
        '<div class="g-recaptcha"></div>',
        '<div id="onetrust-consent-sdk">Accept all cookies</div>',
        '<div class="cookie-consent-banner">Accept all cookies</div>',
        '<article class="anomaly-detection-post"></article>',
    ],
)
async def test_long_article_with_normal_widgets_is_not_blocked(guard, extra):
    body = f"<html><body><article><p>{ARTICLE}</p></article>{extra}</body></html>"
    browser = FakeBrowser(FakePage(response=FakeResponse(403)))
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/post"
        )
    assert "robot uprising" in content
    assert browser.pages_opened == 0


async def test_short_content_with_consent_banner_is_not_blocked(guard):
    body = (
        "<html><body><article><p>Real article content here.</p></article>"
        '<div class="cookie-consent-banner">Accept all cookies</div></body></html>'
    )
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/short"
        )
    assert "Real article content" in content
    assert browser.pages_opened == 0


async def test_app_root_with_good_http_content_skips_browser(guard):
    body = f"<html><body><div id='app'><article><p>{ARTICLE}</p></article></div></body></html>"
    browser = FakeBrowser(FakePage(response=FakeResponse(403)))
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/app"
        )
    assert "robot uprising" in content
    assert browser.pages_opened == 0


@pytest.mark.parametrize(
    "shell",
    [
        "<html><body><div id='__next'></div><script>boot()</script></body></html>",
        "<html><body><div id='__nuxt'></div><script>boot()</script></body></html>",
        "<html><body><app-root></app-root><script>boot()</script></body></html>",
    ],
)
async def test_modern_spa_shells_fall_back_to_browser(guard, shell):
    browser = FakeBrowser(FakePage(html=ARTICLE_HTML))
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=shell),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/"
        )
    assert "robot uprising" in content
    assert browser.pages_opened == 1


async def test_consent_only_http_page_is_blocked_without_browser(guard):
    body = (
        "<html><body><div class='consent-wall'>Accept all cookies to continue</div></body></html>"
    )
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/consent"
            )
    assert exc_info.value.error_code == "blocked"
    assert browser.pages_opened == 0


async def test_consent_only_browser_page_is_blocked(guard):
    consent = (
        "<html><body><div class='consent-wall'>Accept all cookies to continue</div></body></html>"
    )
    browser = FakeBrowser(FakePage(html=consent))
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=SHELL),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/consent"
            )
    assert exc_info.value.error_code == "blocked"
    assert browser.pages_opened == 1


async def test_browser_inner_text_consent_fallback_is_blocked(guard):
    browser = FakeBrowser(
        FakePage(
            html="<html><body></body></html>", evaluate_result="Accept all cookies to continue"
        )
    )
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=SHELL),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/consent"
            )
    assert exc_info.value.error_code == "blocked"


@pytest.mark.parametrize(
    "banner",
    [
        "<div class='cookie-banner'>Accept all cookies</div>",
        "<div id='cookie-notice'>Accept all cookies</div>",
    ],
)
async def test_short_content_with_uncommon_consent_banner_is_not_blocked(guard, banner):
    body = f"<html><body><article><p>Real article content here.</p></article>{banner}</body></html>"
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/short"
        )
    assert "Real article content" in content
    assert browser.pages_opened == 0


async def test_xhtml_challenge_is_blocked_and_xhtml_article_extracts(guard):
    challenge = "<html><body><p>Enable JavaScript and cookies to continue</p></body></html>"
    async with mock_client(
        lambda request: httpx.Response(
            200, headers={"content-type": "application/xhtml+xml"}, text=challenge
        ),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, FakeBrowser(), guard, lambda: "agent").extract(
                "https://example.com/xhtml"
            )
    assert exc_info.value.error_code == "blocked"

    browser = FakeBrowser()
    article_xhtml = f"<html><body><article><p>{ARTICLE}</p></article></body></html>"
    async with mock_client(
        lambda request: httpx.Response(
            200, headers={"content-type": "application/xhtml+xml"}, text=article_xhtml
        ),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/xhtml"
        )
    assert "robot uprising" in content
    assert browser.pages_opened == 0


async def test_short_legit_content_with_noscript_phrase_is_not_blocked(guard):
    body = (
        "<html><body><article><p>Real article content.</p></article>"
        "<noscript>Please enable JavaScript and cookies to continue</noscript></body></html>"
    )
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/short"
        )
    assert "Real article content" in content
    assert browser.pages_opened == 0


async def test_noscript_only_challenge_page_is_blocked(guard):
    body = (
        "<html><body><noscript>Please enable JavaScript and cookies to continue"
        "</noscript></body></html>"
    )
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=body),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, FakeBrowser(), guard, lambda: "agent").extract(
                "https://example.com/challenge"
            )
    assert exc_info.value.error_code == "blocked"


async def test_svg_xml_is_binary_failure_not_raw_text(guard):
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(
            200,
            headers={"content-type": "image/svg+xml"},
            text="<svg xmlns='http://www.w3.org/2000/svg'></svg>",
        ),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, browser, guard, lambda: "agent").extract(
                "https://example.com/image.svg"
            )
    assert exc_info.value.error_code == "extraction_failed"
    assert browser.pages_opened == 0


def test_playwright_error_classified_fetch_failed():
    from playwright.async_api import Error as PlaywrightError

    from features.web_search.extraction import classify_extraction_error

    assert classify_extraction_error(PlaywrightError("browser failed")) == "fetch_failed"


async def test_browser_parser_failure_is_classified_extraction_failed(guard, monkeypatch):
    from features.web_search import extraction as extraction_module

    real = extraction_module.html_to_text

    def flaky(html: str, url: str | None = None) -> str:
        if "browser-bad" in html:
            raise ValueError("parser failure")
        return real(html, url)

    monkeypatch.setattr(extraction_module, "html_to_text", flaky)
    shell = "<html><body><div id='root'></div></body></html>"
    page = FakePage(html="<html><body>browser-bad content</body></html>")
    async with mock_client(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text=shell),
        guard,
    ) as client:
        with pytest.raises(ExtractionError) as exc_info:
            await ContentExtractor(client, FakeBrowser(page), guard, lambda: "agent").extract(
                "https://example.com/broken"
            )
    assert exc_info.value.error_code == "extraction_failed"


@pytest.mark.parametrize(
    "fragment",
    [b"<h1>Heading</h1><p>Some text</p>", b"<!-- note --><div>Body text</div>"],
)
async def test_missing_content_type_sniffs_html_fragments(guard, fragment):
    browser = FakeBrowser()
    async with mock_client(
        lambda request: httpx.Response(200, content=fragment),
        guard,
    ) as client:
        content = await ContentExtractor(client, browser, guard, lambda: "agent").extract(
            "https://example.com/fragment"
        )
    assert content
    assert browser.pages_opened == 0
