import type { MetadataRoute } from "next";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://www.dawo.ai";

// Top 50 stocks for public research pages
const TOP_SYMBOLS = [
  "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA", "BRK.B", "JPM", "V",
  "UNH", "XOM", "JNJ", "WMT", "MA", "PG", "HD", "COST", "ABBV", "MRK",
  "CVX", "KO", "PEP", "AVGO", "LLY", "TMO", "ADBE", "CRM", "NFLX", "AMD",
  "ORCL", "INTC", "CSCO", "ACN", "TXN", "QCOM", "IBM", "NOW", "INTU", "AMAT",
  "ISRG", "MDLZ", "ADP", "GE", "CAT", "DE", "MMM", "BA", "UPS", "RTX",
];

export default function sitemap(): MetadataRoute.Sitemap {
  const now = new Date().toISOString();

  const staticPages: MetadataRoute.Sitemap = [
    { url: SITE_URL, lastModified: now, changeFrequency: "daily", priority: 1.0 },
    { url: `${SITE_URL}/login`, lastModified: now, changeFrequency: "monthly", priority: 0.5 },
    { url: `${SITE_URL}/demo`, lastModified: now, changeFrequency: "monthly", priority: 0.6 },
    // Phase 7.23n — /accuracy hidden from public. Internal-only route; not
    // in sitemap. Remove the page files + /accuracy/internal route when the
    // benchmarks system is re-greenlit.
    { url: `${SITE_URL}/privacy`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/terms`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/contact`, lastModified: now, changeFrequency: "monthly", priority: 0.4 },
  ];

  const researchPages: MetadataRoute.Sitemap = TOP_SYMBOLS.map((sym) => ({
    url: `${SITE_URL}/research/${sym.toLowerCase()}`,
    lastModified: now,
    changeFrequency: "daily" as const,
    priority: 0.8,
  }));

  return [...staticPages, ...researchPages];
}
