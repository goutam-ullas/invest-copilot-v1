import requests
import os
from datetime import datetime, timedelta, UTC
from ..core.config import settings


def _marketaux_token() -> str:
    return str(
        (getattr(settings, "MARKETAUX_API_TOKEN", "") or os.getenv("MARKETAUX_API_KEY", "") or "").strip()
    )


def fetch_news_us_by_symbol(symbol: str):
    end = datetime.now(UTC).date()
    start = end - timedelta(days=settings.NEWS_LOOKBACK_DAYS)
    url = "https://api.marketaux.com/v1/news/all"
    params = {
        "api_token": _marketaux_token(),
        "symbols": symbol,
        "limit": settings.NEWS_LIMIT,
        "published_after": start.isoformat(),
        "language": "en",
        "filter_entities": "true",
        "must_have_entities": "true",
        "group_similar": "true",
    }
    r = requests.get(url, params=params, timeout=15)
    r.raise_for_status()
    return (r.json() or {}).get("data", [])

def fetch_news_india_by_name(company_name: str):
    end = datetime.now(UTC).date()
    start = end - timedelta(days=settings.NEWS_LOOKBACK_DAYS)
    url = "https://api.marketaux.com/v1/news/all"
    params = {
        "api_token": _marketaux_token(),
        "search": company_name,
        "countries": "in",
        "limit": settings.NEWS_LIMIT,
        "published_after": start.isoformat(),
        "language": "en",
        "group_similar": "true",
    }
    r = requests.get(url, params=params, timeout=15)
    r.raise_for_status()
    return (r.json() or {}).get("data", [])
