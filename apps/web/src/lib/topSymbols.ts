// Single source of truth for the public /research/<ticker> SEO pages.
// Imported by BOTH app/sitemap.ts (to emit URLs) and
// app/research/[symbol]/page.tsx (generateStaticParams) so the prebuilt set
// and the sitemap can never drift. Use the URL-safe form (BRK-B, not BRK.B).
export const TOP_SYMBOLS = [
  "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA", "BRK-B", "JPM", "V",
  "UNH", "MA", "HD", "PG", "JNJ", "ABBV", "MRK", "AVGO", "COST", "PEP",
  "KO", "WMT", "ADBE", "CRM", "NFLX", "AMD", "CSCO", "TMO", "ACN", "LIN",
  "TXN", "QCOM", "DHR", "AMGN", "PM", "LOW", "NEE", "UNP", "HON", "RTX",
  "INTC", "BA", "CAT", "GE", "ISRG", "SPGI", "BLK", "ADP", "MDLZ", "GILD",
] as const;
