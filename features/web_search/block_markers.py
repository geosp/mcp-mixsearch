"""Shared block/consent marker vocabulary for search engines and extraction."""

from bs4 import BeautifulSoup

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
CONSENT_SELECTORS = (
    "#onetrust-consent-sdk",
    ".cookie-consent",
    ".consent-wall",
    "[id*='cookie-consent']",
    "[class*='cookie-consent']",
    "[class*='consent-banner']",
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
    """Remove scripts, styles, noscript placeholders and consent banners before extraction."""
    soup = BeautifulSoup(html or "", "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    _remove_consent_elements(soup)
    return str(soup)


def html_looks_blocked(html: str) -> bool:
    """Detect blocked/challenge or consent-only pages without flagging content+banner pages."""
    soup = BeautifulSoup(html or "", "lxml")
    for tag in soup(["script", "style"]):
        tag.decompose()
    _remove_consent_elements(soup)
    if soup.select(", ".join(BLOCKED_PAGE_SELECTORS)):
        return True
    return short_text_looks_blocked(soup.get_text(" ", strip=True))


def html_looks_like_shell(html: str) -> bool:
    """Whether HTML looks like a client-rendered shell that still needs the browser."""
    soup = BeautifulSoup(html or "", "lxml")
    return bool(
        soup.select("#root, #app, [data-reactroot], #__next, #__nuxt, app-root, [ng-app], .nuxt")
    )
