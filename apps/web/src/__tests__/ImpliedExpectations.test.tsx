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
const getExpectationsDisagreement = vi.fn();
vi.mock("@/lib/client", () => ({
  getImpliedExpectations: (...a: unknown[]) => getImpliedExpectations(...a),
  getExpectationsDisagreement: (...a: unknown[]) => getExpectationsDisagreement(...a),
}));

const AVGO = {
  symbol: "AVGO",
  invertible: true as const,
  spot: 372.5,
  implied_5y_cagr: 0.359,
  // Mirrors the route, which derives this from prior_point.mstar. It read a
  // `terminal_margin` key that never existed and published null for every
  // symbol; this fixture carried an invented 0.4 that hid it.
  terminal_margin: 0.3701,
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

const OFF_FRONTIER = {
  ...AVGO,
  symbol: "AMD",
  position: {
    scenario: "base",
    as_of: "2026-08-29",
    authored_growth_cagr: 0.20,
    frontier_position: "off_frontier" as const,
    frontier_cagr_lo: 0.339,
    frontier_cagr_hi: 0.469,
    distance_outside_pp: 13.9,
    distance_frac_of_span: 1.07,
  },
  range: { cagr_min: 0.339, cagr_max: 0.469, is_slice_not_manifold: true },
  disagreement: {
    ok: true,
    spot: 372.5,
    value_under_our_view: 208.4,
    our_five_year_cagr: 0.20,
    holding_fixed: "fade rate and terminal growth as the price implies them; only the level moves",
    is_conditional_not_a_target: true,
  },
};

const ON_FRONTIER = {
  ...AVGO,
  position: {
    scenario: "base",
    as_of: "2026-08-29",
    authored_growth_cagr: 0.32,
    frontier_position: "on_frontier" as const,
    frontier_cagr_lo: 0.285,
    frontier_cagr_hi: 0.366,
    distance_outside_pp: 0,
    distance_frac_of_span: 0,
  },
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

// RETIRED by architecture v1.3, not deleted for failing.
//
// This block asserted that the Brief led with a gap computed from the LEDGER's
// authored position — the Lead Analyst's scenario growth. That number has no
// guaranteed relationship to the price being valued: on AVGO it fed a DCF the
// same run discarded as unreliable, and publishing it as "our view" is how the
// retired pipeline leaked back into the new surface.
//
// With the 2.9 gate failed and Track A shipping alone, no sanctioned source for
// an "our view" growth rate exists at all, so the Brief now claims nothing until
// the reader authors a number. The replacement coverage is in
// "the gap is the USER's, not ours" at the bottom of this file. `position` is
// still SERVED by the route — the forward ledger needs it — it just no longer
// drives the page.

describe("feasibility", () => {
  const withFeas = (f: unknown) => ({ ...AVGO, feasibility: f });

  it("names the binding leg AND the one that is not the problem", async () => {
    // AVGO's real shape: p95 growth on a p50 margin assumption. A single
    // percentile cannot say that the stretch is in one leg only.
    getImpliedExpectations.mockResolvedValue(withFeas({
      growth: { required: 0.347, percentile: 0.95, cohort_n: 50, reading: "extreme" },
      margin: { required: -0.030, percentile: 0.50, cohort_n: 50, reading: "ordinary" },
      binding_leg: "growth", binding_percentile: 0.95,
      burden: "reachability", verdict: "not_supported", both_legs_scored: true,
    }));
    render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/more than this reference class has delivered/i)).toBeInTheDocument(),
    );
    // The percentile is stated ONCE — the headline gives it for the growth leg,
    // so the feasibility block must not repeat it.
    expect(screen.getAllByText(/p95/)).toHaveLength(1);
    expect(screen.getByText(/burden sits on/i)).toBeInTheDocument();
    // Must NOT claim the split is evidence: the point is chosen to keep the
    // other leg near the cohort centre, so the split is an artifact.
    expect(screen.queryByText(/stretch is in one leg, not both/i)).toBeNull();
    expect(screen.getByText(/not evidence in itself/i)).toBeInTheDocument();
  });

  it("flips the burden when the price asks for something ordinary", async () => {
    getImpliedExpectations.mockResolvedValue(withFeas({
      growth: { required: 0.08, percentile: 0.42, cohort_n: 56, reading: "ordinary" },
      margin: { required: 0.01, percentile: 0.38, cohort_n: 56, reading: "ordinary" },
      binding_leg: "growth", binding_percentile: 0.42,
      burden: "disagreement", verdict: "ordinary", both_legs_scored: true,
    }));
    render(<ImpliedExpectations symbol="GOOGL" />);
    await waitFor(() =>
      expect(screen.getByText(/ordinary requirement/i)).toBeInTheDocument(),
    );
    expect(screen.getByText(/doubting it is the claim that needs a mechanism/i)).toBeInTheDocument();
  });

  it("says an unscored leg is UNMEASURED, never cleared", async () => {
    getImpliedExpectations.mockResolvedValue(withFeas({
      growth: { required: 0.347, percentile: 0.95, cohort_n: 50, reading: "extreme" },
      margin: null,
      binding_leg: "growth", binding_percentile: 0.95,
      burden: "reachability", verdict: "not_supported", both_legs_scored: false,
    }));
    render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/unmeasured, not cleared/i)).toBeInTheDocument(),
    );
    expect(screen.queryByText(/not evidence in itself/i)).toBeNull();
  });

  it("renders nothing at all when feasibility is absent", async () => {
    // Absence must not read as a pass.
    getImpliedExpectations.mockResolvedValue(AVGO);
    render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() => expect(screen.getByText(/compound revenue at/i)).toBeInTheDocument());
    expect(screen.queryByText(/burden sits on/i)).toBeNull();
    expect(screen.queryByText(/ordinary requirement/i)).toBeNull();
  });
});

describe("whole-curve robustness", () => {
  const base = {
    growth: { required: 0.347, percentile: 0.95, cohort_n: 50, reading: "extreme" },
    margin: { required: -0.038, percentile: 0.46, cohort_n: 50, reading: "ordinary" },
    binding_leg: "growth", binding_percentile: 0.95,
    burden: "reachability", verdict: "not_supported", both_legs_scored: true,
  };

  it("says trading buys nothing when the curve is no easier", async () => {
    getImpliedExpectations.mockResolvedValue({ ...AVGO, feasibility: { ...base,
      best_on_curve: { percentile: 0.94, margin_delta_pp: 5.0,
        growth_percentile: 0.94, margin_percentile: 0.91, materially_easier: false } } });
    render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/no point on this curve is materially easier/i)).toBeInTheDocument());
    expect(screen.getByText(/moves the difficulty, it does not remove it/i)).toBeInTheDocument();
  });

  it("reports a genuinely easier combination when one exists", async () => {
    getImpliedExpectations.mockResolvedValue({ ...AVGO, feasibility: { ...base,
      best_on_curve: { percentile: 0.55, margin_delta_pp: 5.0,
        growth_percentile: 0.55, margin_percentile: 0.50, materially_easier: true } } });
    render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/curve does offer an easier combination/i)).toBeInTheDocument());
    expect(screen.queryByText(/no point on this curve/i)).toBeNull();
  });

  it("claims nothing about the curve when it was not computed", async () => {
    getImpliedExpectations.mockResolvedValue({ ...AVGO, feasibility: base });
    render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() => expect(screen.getByText(/burden sits on/i)).toBeInTheDocument());
    expect(screen.queryByText(/no point on this curve/i)).toBeNull();
    expect(screen.queryByText(/curve does offer/i)).toBeNull();
  });
});

describe("the gap is the USER's, not ours", () => {
  beforeEach(() => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    getExpectationsDisagreement.mockReset();
  });

  it("claims nothing until the reader has authored a number", async () => {
    // v1.3: with the 2.9 gate failed there is no sanctioned source for an
    // "our view" growth rate, so the Brief must stay silent about any gap.
    render(<ImpliedExpectations symbol="AVGO" />);
    await waitFor(() => expect(screen.getByText(/compound revenue at/i)).toBeInTheDocument());
    expect(getExpectationsDisagreement).not.toHaveBeenCalled();
    expect(screen.queryByText(/not reachable/i)).toBeNull();
    expect(screen.queryByText(/inside.*that range/i)).toBeNull();
  });

  it("shows the gap and the conditional price from the reader's number", async () => {
    getExpectationsDisagreement.mockResolvedValue({
      symbol: "AVGO", your_cagr: 0.17,
      frontier_cagr_lo: 0.2727, frontier_cagr_hi: 0.3541,
      position: "off_frontier", gap_pp: 10.27, direction: "below",
      disagreement: { spot: 368.79, value_under_our_view: 133.02,
        holding_fixed: "fade rate and terminal growth as the price implies them",
        is_conditional_not_a_target: true },
    });
    render(<ImpliedExpectations symbol="AVGO" yourGrowth={0.17} />);
    await waitFor(() =>
      expect(screen.getByText(/your view says this price is not reachable/i)).toBeInTheDocument());
    expect(screen.getByText(/10\.3pp below/i)).toBeInTheDocument();
    expect(screen.getByText(/\$133/)).toBeInTheDocument();
    expect(screen.getByText(/not a target/i)).toBeInTheDocument();
    expect(getExpectationsDisagreement).toHaveBeenCalledWith("AVGO", 0.17);
  });

  it("says the reader is selecting within the range when on-frontier", async () => {
    getExpectationsDisagreement.mockResolvedValue({
      symbol: "AVGO", your_cagr: 0.31,
      frontier_cagr_lo: 0.2727, frontier_cagr_hi: 0.3541,
      position: "on_frontier", gap_pp: null, direction: null, disagreement: null,
    });
    render(<ImpliedExpectations symbol="AVGO" yourGrowth={0.31} />);
    await waitFor(() =>
      expect(screen.getByText(/not disagreeing with the price/i)).toBeInTheDocument());
    expect(screen.queryByText(/not reachable/i)).toBeNull();
  });
});
