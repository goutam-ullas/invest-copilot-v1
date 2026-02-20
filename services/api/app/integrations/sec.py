import requests
from sec_api import QueryApi
from ..core.config import settings

_sec = QueryApi(api_key=settings.SEC_API_KEY) if settings.SEC_API_KEY else None

def fetch_recent_filings_us(symbol: str, form_types: list[str], max_n: int):
    if _sec is None:
        return []
    query = {
        "query": f"ticker:{symbol} AND formType:({' OR '.join(form_types)})",
        "from": "0",
        "size": str(max_n),
        "sort": [{"filedAt": {"order": "desc"}}],
    }
    data = _sec.get_filings(query)
    return (data or {}).get("filings", [])

def download_filing_html(url: str) -> str:
    r = requests.get(url, timeout=20)
    r.raise_for_status()
    return r.text
