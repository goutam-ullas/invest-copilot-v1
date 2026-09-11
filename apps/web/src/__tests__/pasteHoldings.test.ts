/** Paste-your-holdings: free text in, the importer's CSV out, deterministic. */
import { describe, it, expect } from "vitest";
import { normalizePastedHoldings } from "@/lib/pasteHoldings";

const rows = (t: string) => normalizePastedHoldings(t).rows.map((r) => [r.symbol, r.quantity, r.avg_cost]);

describe("normalizePastedHoldings", () => {
  it("leaves a CSV with a header untouched", () => {
    const csv = "symbol,qty,avg_cost\nNVDA,120,95.5";
    const r = normalizePastedHoldings(csv);
    expect(r.changed).toBe(false); expect(r.csv).toBe(csv);
  });

  it("reads a markdown table the way ChatGPT prints one", () => {
    const t = "| Symbol | Shares | Avg cost |\n|---|---:|---:|\n| NVDA | 120 | $95.50 |\n| GOOGL | 40 | $138 |\n| VTI | 15.5 | |";
    expect(rows(t)).toEqual([["NVDA", 120, 95.5], ["GOOGL", 40, 138], ["VTI", 15.5, null]]);
    expect(normalizePastedHoldings(t).csv).toBe("symbol,quantity,avg_cost\nNVDA,120,95.5\nGOOGL,40,138\nVTI,15.5,");
  });

  it("reads sentences, bullets and the common shorthand", () => {
    const t = [
      "- NVDA 120 shares",
      "2. 40 x GOOGL @ 138",
      "META: 25 @ $410.20",
      "AMZN - 30 sh, avg cost 155",
      "BRK.B 3",
    ].join("\n");
    expect(rows(t)).toEqual([["NVDA", 120, null], ["GOOGL", 40, 138], ["META", 25, 410.2], ["AMZN", 30, 155], ["BRK.B", 3, null]]);
  });

  it("reads a tab-separated table with a header and skips what it cannot read, naming it", () => {
    const t = "Ticker\tQuantity\tCost basis\nNVDA\t120\t95.5\nApple Inc\t10\t\nSome note about the account";
    const r = normalizePastedHoldings(t);
    expect(r.rows.map((x) => x.symbol)).toEqual(["NVDA"]);
    expect(r.skipped).toEqual(["Apple Inc\t10", "Some note about the account"]);
  });

  it("adds up repeated symbols and averages their cost by quantity", () => {
    expect(rows("NVDA 100 @ 90\nNVDA 100 @ 110")).toEqual([["NVDA", 200, 100]]);
  });

  it("never invents a holding from a line with no quantity", () => {
    const r = normalizePastedHoldings("I mostly hold NVDA and some GOOGL");
    expect(r.rows).toEqual([]); expect(r.changed).toBe(false);
  });
});
