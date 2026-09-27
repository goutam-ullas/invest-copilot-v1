import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("@/lib/useIsMobile", () => ({ useIsMobile: () => false }));

import { ForensicsGrid } from "@/components/symbol/financials/ForensicsGrid";

describe("ForensicsGrid", () => {
  it("explains a Beneish warning without presenting the screen as an allegation", () => {
    render(<ForensicsGrid forensic={{
      symbol: "NVDA",
      beneish_m: -1.1586,
      beneish_flag: true,
      beneish_band: "flag",
      beneish_coverage: { complete: true },
      piotroski_f: 6,
      altman_z: null,
      altman_applicability: { status: "market_cap_dominated" },
      fcf_conversion: 0.7867,
      run_ts: "2026-09-26T04:00:00Z",
      fact_provenance: {
        revenue: {
          source_table: "company_facts_canonical",
          rows: [{ filed: "2026-02-25", period_end: "2026-01-25" }],
        },
      },
    }} />);

    expect(screen.getByTestId("forensic-interpretation")).toBeTruthy();
    expect(screen.getByText("Signal")).toBeTruthy();
    expect(screen.getByText("Limitation")).toBeTruthy();
    expect(screen.getByText("Inspect next")).toBeTruthy();
    expect(screen.getByText(/crossed the model's -2\.22 review threshold/)).toBeTruthy();
    expect(screen.getAllByText(/not proof of manipulation/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/receivables versus sales, gross-margin direction, asset quality, depreciation, and total accruals/i)).toBeTruthy();
    expect(screen.getByText(/Source: SEC company facts · Period: Jan 25, 2026 · Filed: Feb 25, 2026 · Checked:/)).toBeTruthy();
    expect(screen.getByText(/Not shown because market value dominates the classic manufacturing model/)).toBeTruthy();
  });

  it("does not manufacture a warning when every available screen is healthy", () => {
    render(<ForensicsGrid forensic={{
      beneish_m: -2.8,
      beneish_flag: false,
      beneish_coverage: { complete: true },
      piotroski_f: 8,
      altman_z: 3.4,
      fcf_conversion: 0.95,
    }} />);

    expect(screen.queryByTestId("forensic-interpretation")).toBeNull();
  });

  it("does not present an impossible filing date as provenance", () => {
    render(<ForensicsGrid forensic={{
      beneish_m: -2.8,
      beneish_flag: false,
      beneish_coverage: { complete: true },
      run_ts: "2026-09-26T04:00:00Z",
      fact_provenance: {
        revenue: {
          source_table: "company_facts_canonical",
          rows: [{ filed: "2021-01-28", period_end: "2025-12-31" }],
        },
      },
    }} />);

    expect(screen.getByText(/Period: Dec 31, 2025 · Filed: not available · Checked:/)).toBeTruthy();
  });
});
