/**
 * The expectations block renders behind auth, so the only other way to check it
 * was to read the JSX and hope — and a demo session against a local backend
 * would not mint, so the browser route was closed.
 *
 * The fixtures below are the REAL API responses captured from
 * `GET /engines/expectations/{symbol}`, not invented shapes.
 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import ImpliedExpectations from "@/components/symbol/ImpliedExpectations";

const getImpliedExpectations = vi.fn();
vi.mock("@/lib/client", () => ({
  getImpliedExpectations: (...a: unknown[]) => getImpliedExpectations(...a),
}));

const AVGO = {
  symbol: "AVGO",
  invertible: true as const,
  spot: 372.5,
  implied_5y_cagr: 0.359,
  terminal_margin: 0.4,
  growth_percentile: 0.95,
  required_path: [
    { year: 1, revenue: 93.1e9, revenue_growth: 0.457, ebitda_margin: 0.4 },
    { year: 2, revenue: 130.5e9, revenue_growth: 0.402, ebitda_margin: 0.393 },
    { year: 3, revenue: 176.8e9, revenue_growth: 0.354, ebitda_margin: 0.386 },
  ],
  cohort: { key: "Technology|sd9|gq3", n: 52, level: "size", low_confidence: true, fell_back: true },
  range: { cagr_min: 0.285, cagr_max: 0.366, is_slice_not_manifold: true },
  fragility: { headroom_pp: 2.7, required_growth_y1: 0.457, cohort_growth_cap: 0.342 },
};

const JPM = {
  symbol: "JPM",
  invertible: false as const,
  reason: "sector_not_fcf_invertible",
  use_instead: ["P/B vs ROE regression", "Excess return model"],
};

beforeEach(() => getImpliedExpectations.mockReset());

describe("ImpliedExpectations", () => {
  it("leads with what the price requires and how unusual it is", async () => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() => expect(screen.getByText(/35\.9%/)).toBeTruthy());
    expect(screen.getByText(/p95/)).toBeTruthy();
  });

  it("renders the required path in business units, not a price", async () => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    const { container } = render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() => expect(screen.getByText("$93.1bn")).toBeTruthy());
    // no explicit "+" on the growth column — negatives carry their own sign,
    // and the required path genuinely goes negative for some names (EOG, ADBE)
    expect(screen.getByText("45.7%")).toBeTruthy();
    expect(screen.getAllByText("40.0%").length).toBeGreaterThan(0);
    // the spot must not appear — this block is about the business
    expect(container.textContent).not.toContain("372.5");
  });

  it("publishes the RANGE and says the point is not identified by the price", async () => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    const { container } = render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() => expect(container.textContent).toContain("28.5%"));
    expect(container.textContent).toContain("36.6%");
    expect(container.textContent).toMatch(/8\.1pp wide/);
    expect(container.textContent).toMatch(/not.*the one the price identifies/i);
  });

  it("calls a thin-headroom path fragile", async () => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    const { container } = render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() => expect(container.textContent).toMatch(/Fragile to one print/));
    expect(container.textContent).toMatch(/2\.7pp of room/);
  });

  it("calls a wide-headroom path resilient", async () => {
    getImpliedExpectations.mockResolvedValue({
      ...AVGO, fragility: { ...AVGO.fragility, headroom_pp: 53.1 },
    });
    const { container } = render(<ImpliedExpectations symbol="MSFT" />);
    await waitFor(() => expect(container.textContent).toMatch(/Resilient to a single miss/));
  });

  it("puts the reference class's weakness next to the percentile that depends on it", async () => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    const { container } = render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() => expect(container.textContent).toMatch(/52 companies/));
    expect(container.textContent).toMatch(/coarser match/);
    expect(container.textContent).toMatch(/small sample/);
  });

  it("gives an honest absence for a name that does not invert", async () => {
    getImpliedExpectations.mockResolvedValue(JPM);
    const { container } = render(<ImpliedExpectations symbol="JPM" />);
    await waitFor(() => expect(container.textContent).toMatch(/don't publish an implied-expectations read/i));
    expect(container.textContent).toMatch(/sector not fcf invertible/);
    expect(container.textContent).toMatch(/P\/B vs ROE regression/);
    // no invented number in place of the absent one
    expect(container.textContent).not.toMatch(/%/);
  });

  it("renders nothing rather than an error when the read is unavailable", async () => {
    getImpliedExpectations.mockResolvedValue(null);
    const { container } = render(<ImpliedExpectations symbol="XYZ" />);
    await waitFor(() => expect(container.textContent).not.toMatch(/Reading the price/));
    expect(container.textContent).toBe("");
  });
});

describe("ImpliedExpectations — narration", () => {
  it("renders the explanation after the numbers when one exists", async () => {
    getImpliedExpectations.mockResolvedValue({
      ...AVGO,
      narration: {
        why: "Sole-source relationships give pricing power that generic peers lack.",
        cited_claim_ids: ["a", "b", "c"],
        cached: true,
      },
    });
    const { container } = render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() => expect(container.textContent).toMatch(/What would have to go right/));
    expect(container.textContent).toMatch(/Sole-source relationships/);
    expect(container.textContent).toMatch(/3 cited filing and transcript claims/);
    // the numbers still lead — the prose explains them, it does not replace them
    const numIdx = container.textContent!.indexOf("$93.1bn");
    const proseIdx = container.textContent!.indexOf("Sole-source");
    expect(numIdx).toBeLessThan(proseIdx);
  });

  it("reads fine with no narration — most names will not have one", async () => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    const { container } = render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() => expect(container.textContent).toContain("$93.1bn"));
    expect(container.textContent).not.toMatch(/What would have to go right/);
  });
});
