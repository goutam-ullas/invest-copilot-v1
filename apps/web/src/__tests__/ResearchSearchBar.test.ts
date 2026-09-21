import { describe, it, expect, vi } from "vitest";

// Avoid loading the real API client (pulls in supabase, which needs env vars).
vi.mock("@/lib/client", () => ({
  searchSymbols: vi.fn().mockResolvedValue({ candidates: [] }),
  nlScreen: vi.fn().mockResolvedValue({ ok: true, results: [] }),
}));

import { looksLikeScreen } from "@/components/screens/ResearchSearchBar";
import { rankSymbolCandidates } from "@/lib/symbolRanking";

describe("looksLikeScreen — ticker/company lookup vs NL screen routing", () => {
  it("treats single tokens as lookups (ticker or one-word name)", () => {
    expect(looksLikeScreen("AAPL")).toBe(false);
    expect(looksLikeScreen("nvda")).toBe(false);
    expect(looksLikeScreen("Tesla")).toBe(false);
    expect(looksLikeScreen("")).toBe(false);
    expect(looksLikeScreen("   ")).toBe(false);
  });

  it("treats multi-word company names without criteria as lookups", () => {
    expect(looksLikeScreen("Bank of America")).toBe(false);
    expect(looksLikeScreen("Taiwan Semiconductor")).toBe(false);
    expect(looksLikeScreen("Berkshire Hathaway")).toBe(false);
  });

  it("routes phrases with screening criteria to the screener", () => {
    expect(looksLikeScreen("large-cap quality value, P/E under 18")).toBe(true);
    expect(looksLikeScreen("dividend stocks with yield above 3%")).toBe(true);
    expect(looksLikeScreen("GARP, market cap > $5B")).toBe(true);
    expect(looksLikeScreen("find high growth tech")).toBe(true);
    expect(looksLikeScreen("growth at a reasonable price")).toBe(true);
    expect(looksLikeScreen("defensive utilities")).toBe(true);
    expect(looksLikeScreen("companies with EPS growth above 15%")).toBe(true);
  });

  it("catches operator/symbol signals", () => {
    expect(looksLikeScreen("market cap > 5000000000")).toBe(true);
    expect(looksLikeScreen("price below 50")).toBe(true);
  });

  it("keeps an exact ticker above related funds or wrappers", () => {
    const ranked = rankSymbolCandidates("JPM", [
      { ticker: "BBAG", name: "JPMorgan BetaBuilders Aggregate Bond ETF", exchange: "NYSE", match_tier: 2, confidence: 0.7 },
      { ticker: "JPMB", name: "JPMorgan USD Emerging Markets Sovereign Bond ETF", exchange: "NYSE", match_tier: 2, confidence: 0.7 },
      { ticker: "JPM", name: "JPMorgan Chase & Co.", exchange: "NYSE", match_tier: 1, confidence: 1.0 },
    ]);
    expect(ranked[0].ticker).toBe("JPM");
  });
});
