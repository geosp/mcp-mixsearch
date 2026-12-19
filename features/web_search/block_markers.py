"""Shared block/consent marker vocabulary for search engines and extraction."""

from typing import Any

from bs4 import BeautifulSoup, Comment

SHORT_PAGE_CHARS = 2000

BLOCKED_PAGE_PHRASES = (
    "verify you are human",
    "are you a robot",
    "unusual traffic",
    "bot detection",
    "access denied",
    "complete the captcha",
    "enable javascript and cookies",
    "just a moment...",
    "attention required!",
    "access to this page has been denied",
)
CONSENT_PHRASES = (
    "accept all cookies",
    "manage consent",
    "cookie consent",
    "we value your privacy",
    "consent to the use of cookies",
    "before you continue",
)
BLOCKED_PAGE_SELECTORS = (
    "#challenge-form",
    "#challenge-running",
    "#cf-challenge-running",
    ".cf-browser-verification",
    "form[action*='challenge']",
)
SEARCH_ENGINE_BLOCKED_SELECTORS = (
    "#anomaly-form",
    ".anomaly-modal",
    ".anomaly-form",
    ".captcha",
    "#captcha",
    "[class*='anomaly']",
    "[class*='captcha']",
    "[id*='anomaly']",
    "[id*='captcha']",
) + BLOCKED_PAGE_SELECTORS
CONSENT_SELECTORS = (
    "#onetrust-consent-sdk",
    ".cookie-consent",
    ".consent-wall",
    "[id*='cookie-consent']",
    "[class*='cookie-consent']",
    "[class*='consent-banner']",
    ".cookie-banner",
    ".cookie-notice",
    ".cookie-bar",
    ".cookie-popup",
    "#cookie-banner",
    "#cookie-notice",
    "[id*='cookie-banner']",
    "[id*='cookie-notice']",
    "[class*='cookie-banner']",
    "[class*='cookie-notice']",
    ".cc-window",
    ".cmplz-cookiebanner",
)


def page_text_looks_blocked(text: str) -> bool:
    """Whether a search-engine page text matches a blocked/challenge marker."""
    lower = text.lower()
    return any(phrase in lower for phrase in BLOCKED_PAGE_PHRASES)


def short_text_looks_blocked(text: str) -> bool:
    """Blocked/consent markers on short visible text only; long articles may mention them."""
    if len(text) >= SHORT_PAGE_CHARS:
        return False
    lower = text.lower()
    return any(phrase in lower for phrase in BLOCKED_PAGE_PHRASES + CONSENT_PHRASES)


def _remove_consent_elements(soup: BeautifulSoup) -> None:
    for selector in CONSENT_SELECTORS:
        for element in soup.select(selector):
            element.decompose()


def clean_html_for_extraction(html: str) -> str:
    """Remove scripts, styles, noscript placeholders, comments and consent banners."""
    soup = BeautifulSoup(html or "", "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()
    _remove_consent_elements(soup)
    return str(soup)


def html_looks_blocked(html: str) -> bool:
    """Detect blocked/challenge or consent-only pages without flagging content+banner pages."""
    soup = BeautifulSoup(html or "", "lxml")
    for tag in soup(["script", "style"]):
        tag.decompose()
    if soup.select(", ".join(BLOCKED_PAGE_SELECTORS)):
        return True
    container = soup.body or soup
    consent_elements: list[Any] = []
    for selector in CONSENT_SELECTORS:
        consent_elements.extend(container.select(selector))
    for element in consent_elements:
        element.decompose()
    noscript_text = " ".join(tag.get_text(" ", strip=True) for tag in soup.find_all("noscript"))
    for tag in soup.find_all("noscript"):
        tag.decompose()
    remaining = container.get_text(" ", strip=True)
    if not remaining.strip():
        if consent_elements:
            return True
        return short_text_looks_blocked(noscript_text)
    return short_text_looks_blocked(remaining)


def html_looks_like_shell(html: str) -> bool:
    """Whether HTML looks like a client-rendered shell that still needs the browser."""
    soup = BeautifulSoup(html or "", "lxml")
    return bool(
        soup.select("#root, #app, [data-reactroot], #__next, #__nuxt, app-root, [ng-app], .nuxt")
    )
