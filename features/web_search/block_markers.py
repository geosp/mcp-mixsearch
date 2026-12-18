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
    "captcha",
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
    "#anomaly-form",
    ".anomaly-modal",
    ".anomaly-form",
    ".captcha",
    "#captcha",
    "[class*='anomaly']",
    "[class*='captcha']",
    "[id*='captcha']",
    "[id*='anomaly']",
    "#challenge-form",
    "#challenge-running",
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


def html_looks_blocked(html: str) -> bool:
    """Detect blocked/challenge/consent HTML using DOM selectors and short visible text."""
    soup = BeautifulSoup(html or "", "lxml")
    selectors = ", ".join(BLOCKED_PAGE_SELECTORS + CONSENT_SELECTORS)
    if soup.select(selectors):
        return True
    return short_text_looks_blocked(soup.get_text(" ", strip=True))


def html_looks_like_shell(html: str) -> bool:
    """Whether HTML looks like a client-rendered shell that still needs the browser."""
    soup = BeautifulSoup(html or "", "lxml")
    if soup.select("#root, #app, [data-reactroot], [id='root'], [id='app']"):
        return True
    return soup.find("noscript") is not None
