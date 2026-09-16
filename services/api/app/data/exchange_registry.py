"""
Exchange registry — static lookup for supported international exchanges.

Maps exchange suffixes (e.g. ".L", ".T") to metadata used for symbol detection,
price routing, and FX conversion. No DB table needed; pure-Python registry.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Exchange metadata
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExchangeInfo:
    suffix: str          # e.g. ".L"
    exchange_name: str   # e.g. "London Stock Exchange"
    mic: str             # ISO 10383 Market Identifier Code
    currency: str        # ISO 4217 currency code
    timezone: str        # IANA timezone
    country: str         # Display country name
    region_code: str     # Internal region code for DB
    fmp_supported: bool  # Exchange-level override; Ultimate/global support is resolved dynamically.


EXCHANGE_REGISTRY: dict[str, ExchangeInfo] = {
    ".L": ExchangeInfo(
        suffix=".L",
        exchange_name="London Stock Exchange",
        mic="XLON",
        currency="GBP",
        timezone="Europe/London",
        country="United Kingdom",
        region_code="uk",
        fmp_supported=False,
    ),
    ".AS": ExchangeInfo(
        suffix=".AS",
        exchange_name="Euronext Amsterdam",
        mic="XAMS",
        currency="EUR",
        timezone="Europe/Amsterdam",
        country="Netherlands",
        region_code="eu",
        fmp_supported=False,
    ),
    ".PA": ExchangeInfo(
        suffix=".PA",
        exchange_name="Euronext Paris",
        mic="XPAR",
        currency="EUR",
        timezone="Europe/Paris",
        country="France",
        region_code="eu",
        fmp_supported=False,
    ),
    ".DE": ExchangeInfo(
        suffix=".DE",
        exchange_name="XETRA (Deutsche Borse)",
        mic="XETR",
        currency="EUR",
        timezone="Europe/Berlin",
        country="Germany",
        region_code="eu",
        fmp_supported=False,
    ),
    ".T": ExchangeInfo(
        suffix=".T",
        exchange_name="Tokyo Stock Exchange",
        mic="XJPX",
        currency="JPY",
        timezone="Asia/Tokyo",
        country="Japan",
        region_code="jp",
        fmp_supported=False,
    ),
    ".HK": ExchangeInfo(
        suffix=".HK",
        exchange_name="Hong Kong Stock Exchange",
        mic="XHKG",
        currency="HKD",
        timezone="Asia/Hong_Kong",
        country="Hong Kong",
        region_code="hk",
        fmp_supported=False,
    ),
    ".SI": ExchangeInfo(
        suffix=".SI",
        exchange_name="Singapore Exchange",
        mic="XSES",
        currency="SGD",
        timezone="Asia/Singapore",
        country="Singapore",
        region_code="sg",
        fmp_supported=False,
    ),
}

# All supported currencies (for FX batch refresh)
SUPPORTED_CURRENCIES: set[str] = {ei.currency for ei in EXCHANGE_REGISTRY.values()}

# All supported region codes
SUPPORTED_INTL_REGIONS: set[str] = {ei.region_code for ei in EXCHANGE_REGISTRY.values()}

# Regex: symbol ends with one of our known suffixes
_SUFFIX_PATTERN = re.compile(
    r"(" + "|".join(re.escape(s) for s in sorted(EXCHANGE_REGISTRY, key=len, reverse=True)) + r")$",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def parse_symbol(symbol: str) -> tuple[str, str | None]:
    """Split symbol into (base, suffix).

    >>> parse_symbol("HSBA.L")
    ('HSBA', '.L')
    >>> parse_symbol("AAPL")
    ('AAPL', None)
    """
    s = symbol.strip().upper()
    m = _SUFFIX_PATTERN.search(s)
    if m:
        suffix = m.group(1).upper()
        base = s[: m.start()]
        return base, suffix
    return s, None


def is_international(symbol: str) -> bool:
    """Return True if symbol has a known international exchange suffix."""
    _, suffix = parse_symbol(symbol)
    return suffix is not None and suffix in EXCHANGE_REGISTRY


def fmp_global_market_data_enabled() -> bool:
    raw = os.getenv("FMP_GLOBAL_MARKET_DATA_ENABLED")
    if raw is not None:
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    plan = (os.getenv("FMP_PLAN") or os.getenv("FMP_ENTITLEMENT") or "ultimate").strip().lower()
    return plan in {"ultimate", "build", "enterprise"}


def fmp_supports_symbol(symbol: str) -> bool:
    info = get_exchange_info(symbol)
    if info is None:
        return True
    return bool(info.fmp_supported or fmp_global_market_data_enabled())


def get_exchange_info(symbol: str) -> ExchangeInfo | None:
    """Return exchange metadata for an international symbol, or None for US."""
    _, suffix = parse_symbol(symbol)
    if suffix:
        return EXCHANGE_REGISTRY.get(suffix)
    return None


def get_currency_for_symbol(symbol: str) -> str:
    """Return the local currency for a symbol. Defaults to USD."""
    info = get_exchange_info(symbol)
    return info.currency if info else "USD"


def get_country_for_symbol(symbol: str) -> str:
    """Return the country for an international symbol, or 'United States' for US."""
    info = get_exchange_info(symbol)
    return info.country if info else "United States"


def get_region_for_symbol(symbol: str) -> str:
    """Return region code for a symbol. 'us' for domestic."""
    info = get_exchange_info(symbol)
    return info.region_code if info else "us"


# Price-only sources — the only data sources that run for international symbols
INTL_PRICE_ONLY_SOURCES = ["price"]
