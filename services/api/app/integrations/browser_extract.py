from __future__ import annotations

"""Browser-automation body extractor (Tier B3.c Phase 3a — scaffolding).

For URLs whose HTTP-only path (Phase 1 trafilatura) can't reach the body
because the publisher requires a logged-in subscriber session — primarily
wsj.com and bloomberg.com today — load the URL through a headless
Chromium browser with persistent subscriber cookies, then hand the
rendered HTML to the same `article_extract.extract_from_html` from
Phase 1. Same cleaned-text shape, same downstream persistence path.

Architecture notes:

  - Playwright is imported lazily INSIDE `fetch()` so this module can be
    imported in environments where playwright isn't installed (CI,
    local-dev without the heavyweight Chromium download). Tests mock
    `fetch` at the module level rather than mocking playwright itself.

  - Cookies are loaded from Fly secrets at call time:
      BLOOMBERG_COOKIE_JSON, WSJ_COOKIE_JSON
    Each holds the full content of a browser-exported cookie JSON
    (Playwright's `context.storage_state()` format or a flat
    `{"cookies": [...]}` shape — `load_cookies` accepts both).

  - The browser context is created fresh per call rather than reused;
    a single sweep job runs ≤100 URLs and the per-call overhead
    (~2s) is small compared to subscription auth-state refresh risk.

  - Paywall detection: after rendering, if the extracted body is shorter
    than `MIN_BODY_CHARS=500`, assume the cookie is stale or the page
    is gated and return None instead of persisting the wall text.

All entry points return dict | None and never raise. The engine layer
is responsible for orchestration + persistence.
"""

import json
import logging
import os
import re
from typing import Optional

log = logging.getLogger(__name__)

# Per-publisher selector hints — when the URL is from this publisher,
# wait for the listed CSS selector to appear before extracting (helps
# avoid extracting an in-progress JS-rendered shell).
_PUBLISHER_SELECTORS = {
    "wsj.com": "article",
}

# Cookie env-var names per publisher domain.
#
# Note on Barrons + MarketWatch: a WSJ Digital subscription nominally
# covers all three Dow Jones properties via shared SSO. Verified
# 2026-05-29: DJ uses DIFFERENT bot detection on the sister sites —
# WSJ uses PerimeterX (defeatable with real Chrome via
# `channel="chrome"`), but Barrons + MarketWatch use DataDome which is
# materially harder to evade (TLS fingerprinting + behavioral analysis
# + canvas fingerprinting). Even with valid subscriber cookies + real
# Chrome, DataDome served a 1.5 KB CAPTCHA stub. Removed from publisher
# list so the engine doesn't waste browser cycles.
#
# Note on Bloomberg: also dropped 2026-05-29. Bloomberg uses Auth0 on a
# separate auth.bloomberg.com subdomain — EditThisCookie's default
# current-domain export only captures .bloomberg.com cookies, missing
# the Auth0 session state needed for subscriber authentication. Even
# with all 64 bloomberg.com cookies replayed and real Chrome, Bloomberg
# rendered the article in logged-out preview mode (~660 char excerpt
# instead of full body). Cookies likely also CSRF-bound to the original
# Chrome session so replay fails by design. Without a paid bypass API
# (ScrapingBee/ZenRows ~$50-100/mo on top of subscription) Bloomberg
# automation is not viable. Personal Bloomberg subscription still
# valuable for human reading; just not automated extraction.
#
# Phase 1 trafilatura still attempts the public-HTTP path for any
# non-paywalled portions of all these domains (op-eds, free articles).
_PUBLISHER_COOKIE_ENV = {
    "wsj.com": "WSJ_COOKIE_JSON",
}

# Headless Chromium default. Override via env for local debugging.
_HEADLESS = os.getenv("BROWSER_EXTRACT_HEADLESS", "1").lower() in ("1", "true", "yes")

# Browser channel — "chrome" uses the system-installed Google Chrome
# binary (NOT Playwright's bundled Chromium). This is CRITICAL for
# evading TLS-fingerprint bot detection. PerimeterX (Dow Jones) +
# Akamai (Bloomberg) both reject bundled Chromium's JA3 hash at the
# TLS-handshake level — verified empirically 2026-05-29: bundled
# Chromium got served a 1,552-byte stub on a real subscriber session,
# while `channel="chrome"` returned the full 870 KB authenticated
# article. The Dockerfile installs google-chrome-stable on the
# worker image; on macOS Playwright resolves to
# /Applications/Google Chrome.app.
_BROWSER_CHANNEL = os.getenv("BROWSER_EXTRACT_CHANNEL", "chrome")

# Wait-after-render timeout. Some publishers' subscriber pages render
# the body via React/Vue on a delay; 5s is enough for ~95% of pages.
_RENDER_WAIT_MS = int(os.getenv("BROWSER_EXTRACT_RENDER_WAIT_MS", "5000"))

# Anti-detection User-Agent — matches a real Chrome 130 on macOS. Bot
# detection (PerimeterX, Akamai) commonly flags Playwright's default
# Chromium UA. Override via env if a publisher rotates UA fingerprints.
_BROWSER_UA = os.getenv(
    "BROWSER_EXTRACT_USER_AGENT",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
)

# Chrome launch flags that disable the most obvious automation markers.
# `--disable-blink-features=AutomationControlled` removes the
# `navigator.webdriver=true` signal at the renderer level (paired with
# the init-script mask below as belt-and-suspenders).
_LAUNCH_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--disable-features=IsolateOrigins,site-per-process",
]

# Init script — runs on every navigation in the context before any
# page script. Masks the most common navigator properties bot detection
# checks. Bloomberg + Dow Jones use these properties to distinguish
# real Chrome from headless Playwright.
_STEALTH_INIT_JS = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
window.chrome = window.chrome || { runtime: {} };
"""

# Min body length to treat as a successful extract. Same threshold as
# Phase 1 — shorter = paywall wall, parse failure, or login redirect.
MIN_BODY_CHARS = int(os.getenv("BROWSER_EXTRACT_MIN_BODY_CHARS", "500"))


def domain_from_url(url: str) -> Optional[str]:
    """Extract the lowercased registered domain from a URL. Returns None
    on invalid input — never raises. Strips `www.` prefix for matching."""
    if not url or not isinstance(url, str):
        return None
    try:
        from urllib.parse import urlparse
        netloc = urlparse(url).netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        return netloc or None
    except Exception:
        return None


def publisher_for_url(url: str) -> Optional[str]:
    """Map a URL to the publisher key we have cookies for, or None.
    Currently recognizes wsj.com + bloomberg.com (case-insensitive
    substring match on netloc)."""
    netloc = domain_from_url(url)
    if not netloc:
        return None
    for key in _PUBLISHER_COOKIE_ENV.keys():
        if key in netloc:
            return key
    return None


def load_cookies(publisher: str) -> Optional[dict]:
    """Read the Fly-secret cookie JSON for the publisher and parse it
    into a dict shape Playwright can consume.

    Accepts either:
      - Playwright `storage_state()` output:
        `{"cookies": [...], "origins": [...]}`
      - Flat cookie array: `{"cookies": [...]}` (origins omitted)

    Returns the parsed dict or None when the env var is missing /
    malformed."""
    env_name = _PUBLISHER_COOKIE_ENV.get(publisher)
    if not env_name:
        return None
    raw = os.getenv(env_name, "").strip()
    if not raw:
        log.debug("browser_extract: %s not set; cannot fetch %s", env_name, publisher)
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as e:
        log.warning("browser_extract: %s is not valid JSON: %s", env_name, e)
        return None
    if not isinstance(parsed, dict):
        log.warning(
            "browser_extract: %s parsed to %s (expected dict)",
            env_name, type(parsed).__name__,
        )
        return None
    if "cookies" not in parsed or not isinstance(parsed["cookies"], list):
        log.warning("browser_extract: %s missing 'cookies' array", env_name)
        return None
    return parsed


def is_paywall_html(html: str) -> bool:
    """Heuristic detection of a paywall / login wall in the rendered
    HTML. Used to fail-fast when the cookie has expired or the page is
    soft-gated. Public for testability."""
    if not html:
        return True
    lower = html.lower()
    # Common paywall language fragments across WSJ + Bloomberg
    paywall_markers = (
        "subscribe to read",
        "subscribe to continue",
        "monthly free article limit",
        "already a subscriber? sign in",
        "you've reached your article limit",
        "this content is for subscribers",
    )
    hits = sum(1 for m in paywall_markers if m in lower)
    return hits >= 1


def _selector_for_url(url: str) -> Optional[str]:
    pub = publisher_for_url(url)
    if not pub:
        return None
    return _PUBLISHER_SELECTORS.get(pub)


def fetch(url: str, publisher: Optional[str] = None) -> Optional[dict]:
    """Fetch the URL through headless Chromium with subscriber cookies
    loaded, return the same `{"full_text", "char_count", "extractor",
    "source_url"}` shape as `article_extract.extract_from_url`.

    Returns None when:
      - publisher cookie env var not set (cookie missing)
      - publisher not recognized (wsj.com / bloomberg.com)
      - playwright not installed (CI / minimal worker)
      - rendered HTML is empty / paywall wall / extract < MIN_BODY_CHARS
      - any exception inside the browser lifecycle

    The function does not retry. Caller (article_extractor_engine)
    decides retry policy.
    """
    pub = publisher or publisher_for_url(url)
    if not pub:
        return None

    cookies = load_cookies(pub)
    if not cookies:
        return None

    # Lazy import — keeps the module importable without playwright.
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log.warning(
            "browser_extract: playwright not installed; "
            "run `pip install playwright && playwright install chromium`"
        )
        return None

    selector_hint = _selector_for_url(url)

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel=_BROWSER_CHANNEL,
                headless=_HEADLESS,
                args=_LAUNCH_ARGS,
            )
            try:
                # Build a fresh context with the loaded cookies attached
                # + realistic viewport + Chrome-130 UA. Bot detection
                # (PerimeterX on Dow Jones / Akamai on Bloomberg) is
                # very aggressive about flagging Playwright's default
                # headless UA + 800x600 viewport.
                context = browser.new_context(
                    storage_state=cookies,
                    user_agent=_BROWSER_UA,
                    viewport={"width": 1920, "height": 1080},
                    device_scale_factor=2,
                    locale="en-US",
                    timezone_id="America/New_York",
                )
                # Mask the most common automation fingerprints before
                # any page script runs.
                context.add_init_script(_STEALTH_INIT_JS)
                page = context.new_page()
                try:
                    page.goto(url, timeout=20_000, wait_until="domcontentloaded")
                    # Best-effort wait for the publisher's article container.
                    if selector_hint:
                        try:
                            page.wait_for_selector(
                                selector_hint, timeout=_RENDER_WAIT_MS,
                            )
                        except Exception:
                            # Selector didn't appear — could mean paywall,
                            # different layout, or just slow render. Proceed
                            # to grab whatever is in the DOM and let the
                            # paywall / extract checks downstream decide.
                            pass
                    html = page.content()
                finally:
                    page.close()
                    context.close()
            finally:
                browser.close()
    except Exception as e:
        log.warning("browser_extract.fetch(%s) crashed: %s", url, e)
        return None

    if is_paywall_html(html):
        log.debug("browser_extract: paywall detected on %s", url)
        return None

    # Hand to Phase 1's extractor for the same cleaned-text output shape.
    try:
        from . import article_extract
        out = article_extract.extract_from_html(html, min_chars=MIN_BODY_CHARS)
    except Exception as e:
        log.debug("browser_extract: article_extract failed on %s: %s", url, e)
        return None

    if not out:
        return None
    out["source_url"] = url
    out["extractor"] = f"browser+{out.get('extractor', 'trafilatura')}"
    return out
