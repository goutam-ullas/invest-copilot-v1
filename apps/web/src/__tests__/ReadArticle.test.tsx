/** The public read page: the same figures, no user data, no verdict, two doors in. */
import React from "react";
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ReadArticle } from "@/components/public/ReadArticle";

const row = (label: string, over: Record<string, unknown> = {}) => ({
  label, unit: "pct", kind: "growth",
  reported: { value: 1.17, period_end: "2026-07-26", basis: "quarterly" },
  trend: { path: [0.40, 0.3], basis: "fading" },
  price_implied: { value: 0.225, basis: "solved alone" },
  ...over,
}) as any;

const c: any = {
  ok: true, symbol: "NVDA", public: true,
  structure: { archetype: "general_segments", status: "active", version: 12, reviewed_by: "claude-review" },
  price: { spot: 218.36, at_trend: 361.01, needs_common_growth_delta: { value: -0.068 }, stamp: { as_of: "2026-09-11" } },
  drivers: { data_center_revenue_growth: row("Data Center revenue"), gaming_revenue_growth: row("Gaming revenue", { price_implied: { value: null } }) },
  evidence: { data_center_revenue_growth: { net: 24, for: 34, against: 10, claims: [{ claim_id: "c1", polarity: "positive", source: "press_release", tier: "A", text: "Alphabet guides 2026 capex to $180–190B." }] } },
  fragile: [{ driver_id: "data_center_revenue_growth", label: "Data Center revenue", trend: 0.40, price_implied: 0.225, delta: -0.175, span_pct: 0.9 }],
  watches: [{ id: 1, driver_id: "data_center_revenue_growth", label: "Data-center overcapacity", conditions: [{ id: "a", note: "GPU rental rates down 30% year on year", fired: false, last_print: null, source_url: "https://example/x" }] }],
  events: [{ filed: "2026-09-03", headline: "Hugging Face acquisition", url: "https://sec.gov/x", n_claims: 6 }],
  note: "Research, not advice.",
};

describe("ReadArticle", () => {
  it("renders the lede, the table, the evidence, the watches, the filing and the two doors, with no verdict", () => {
    render(<ReadArticle c={c} asOf="2026-09-11" />);
    expect(screen.getByTestId("lede").textContent).toContain("At $218.36, the model at each driver's own trend prices NVDA at $361.01");
    expect(screen.getByTestId("lede").textContent).toContain("which reported driver, if any, closes that gap alone");
    expect(screen.getByTestId("lede").textContent).toContain("Data Center revenue");
    expect(screen.getAllByText("+117.0%").length).toBeGreaterThan(0);              // last print
    expect(screen.getByText("+22.5%")).toBeTruthy();                              // price needs
    expect(screen.getByText("can't reach it alone")).toBeTruthy();
    expect(screen.getByText(/↑ leans higher · 34 for, 10 against/)).toBeTruthy();
    expect(screen.getByText(/Alphabet guides 2026 capex/)).toBeTruthy();
    expect(screen.getByText(/GPU rental rates down 30%/)).toBeTruthy();
    expect(screen.getByText(/no print on file yet/)).toBeTruthy();
    expect(screen.getByText(/Hugging Face acquisition/)).toBeTruthy();
    expect(screen.getByText("See it live — no signup").getAttribute("href")).toBe("/demo");
    expect(screen.getByText(/Use this from Claude or ChatGPT/).getAttribute("href")).toBe("/connect");
    expect(document.body.textContent).not.toMatch(/POSITIVE|NEGATIVE|BUY|SELL|You\b|reprice/);
  });
});
