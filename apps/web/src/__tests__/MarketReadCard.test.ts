import { describe, expect, it } from "vitest";
import { isMarketReadFresh, marketReadAgeDays } from "@/components/screens/MarketReadCard";

describe("MarketReadCard freshness gate", () => {
  const now = Date.parse("2026-09-21T12:00:00Z");

  it("blocks stale or undated synthesized market reads", () => {
    expect(isMarketReadFresh({ run_ts: "2026-09-18T00:00:00Z" }, now)).toBe(true);
    expect(isMarketReadFresh({ run_ts: "2026-06-29T00:00:00Z" }, now)).toBe(false);
    expect(isMarketReadFresh({ run_ts: null }, now)).toBe(false);
  });

  it("computes age in days from run_ts", () => {
    expect(Math.round(marketReadAgeDays({ run_ts: "2026-09-18T12:00:00Z" }, now) || 0)).toBe(3);
  });
});
