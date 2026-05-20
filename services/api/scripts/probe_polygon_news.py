"""Probe Polygon's /v2/reference/news output to assess credibility for D7.

Reports:
- raw article count + sample
- publisher distribution (Reuters / AP / Bloomberg / etc.)
- whether `insights` (sentiment per ticker — premium) is present
- per-symbol coverage for a 10-symbol active_coverage sample
"""
from __future__ import annotations

import sys
import json
from collections import Counter

sys.path.insert(0, ".")

from app.integrations.polygon import get_ticker_news


def main():
    syms = ["AAPL", "MSFT", "NVDA", "JPM", "UBER", "TSLA", "AMZN", "GOOGL", "META", "AMD"]
    all_articles = []
    print("Per-symbol Polygon news count (last 30 days, limit=50):")
    for s in syms:
        arts = get_ticker_news(s, limit=50, lookback_days=30)
        print(f"  {s:6s}  {len(arts)} articles")
        all_articles.extend(arts)
    print(f"\nTotal: {len(all_articles)} articles across {len(syms)} symbols\n")

    if not all_articles:
        print("No articles — API key may lack news entitlement")
        return

    # Publisher distribution
    publishers = Counter()
    insights_present = 0
    description_present = 0
    for a in all_articles:
        pub = a.get("publisher", {}) if isinstance(a.get("publisher"), dict) else {}
        publishers[pub.get("name") or "(unknown)"] += 1
        if a.get("insights"):
            insights_present += 1
        if a.get("description"):
            description_present += 1
    print("=" * 60)
    print(f"Publisher distribution (top 15 of {len(publishers)} publishers):")
    print("=" * 60)
    for pub, n in publishers.most_common(15):
        print(f"  {n:4d}  {pub}")
    print()
    print(f"Articles with `insights` (sentiment per ticker): {insights_present}/{len(all_articles)}")
    print(f"Articles with `description` body:               {description_present}/{len(all_articles)}")

    # Show 2 sample articles in full detail
    print("\n" + "=" * 60)
    print("Sample articles (first 2):")
    print("=" * 60)
    for a in all_articles[:2]:
        pub = a.get("publisher", {}) if isinstance(a.get("publisher"), dict) else {}
        print(f"\n  publisher_name: {pub.get('name')}")
        print(f"  publisher_url:  {pub.get('homepage_url')}")
        print(f"  published_utc:  {a.get('published_utc')}")
        print(f"  title:          {(a.get('title') or '')[:100]}")
        desc = a.get("description") or ""
        print(f"  description:    {desc[:200]}")
        print(f"  keywords:       {a.get('keywords')}")
        print(f"  tickers:        {a.get('tickers') or []}")
        if a.get("insights"):
            ins = a.get("insights")[:2] if isinstance(a.get("insights"), list) else []
            print(f"  insights[0:2]:  {json.dumps(ins, indent=2)[:400]}")


if __name__ == "__main__":
    main()
