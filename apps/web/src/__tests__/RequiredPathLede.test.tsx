/**
 * The hero's lead claim under architecture v1.3.
 *
 * The verdict, the conviction score and the price target are retired as
 * HEADLINE claims — `view` stays in the record because the measurement depends
 * on it, and is demoted on the surface. This component is what leads instead,
 * so the tests that matter are about what it REFUSES to say: nothing for a name
 * that does not invert, and nothing reassuring when feasibility could not be
 * scored.
 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { RequiredPathLede, assignRows } from "@/components/symbol/hero/RequiredPathLede";

const getImpliedExpectations = vi.fn();
vi.mock("@/lib/client", () => ({
  getImpliedExpectations: (...a: unknown[]) => getImpliedExpectations(...a),
}));

/** AVGO's live read, 2026-08-30. */
const AVGO = {
  symbol: "AVGO",
  invertible: true as const,
  spot: 368.79,
  implied_5y_cagr: 0.3473,
  growth_percentile: 0.95,
  range: { cagr_min: 0.2727, cagr_max: 0.3541 },
  fragility: { headroom_pp: 7.8, cohort_growth_cap: 0.3419 },
  // AVGO's OWN measured path. The first draft of this fixture carried NVDA's
  // numbers under an AVGO label — real figures, wrong company, which is the
  // same invented-fixture failure wearing a disguise.
  revenue_now: 63.9e9,
  margin_now: 0.4079,
  required_path: [
    { year: 1, revenue: 92.5e9, revenue_growth: 0.447, ebitda_margin: 0.400 },
    { year: 5, revenue: 283.7e9, revenue_growth: 0.264, ebitda_margin: 0.370 },
  ],
  cohort: { n: 52, level: "size", low_confidence: true, fell_back: true },
  feasibility: {
    growth: { required: 0.3473, percentile: 0.95, reading: "extreme" },
    margin: { required: -0.0378, percentile: 0.46, reading: "ordinary" },
    binding_leg: "growth",
    binding_percentile: 0.95,
    burden: "reachability",
    verdict: "not_supported",
    both_legs_scored: true,
    best_on_curve: { percentile: 0.94, materially_easier: false },
  },
};

beforeEach(() => getImpliedExpectations.mockReset());

describe("RequiredPathLede", () => {
  it("makes an INTRINSIC-VALUE claim, not a price prediction", async () => {
    // The kernel solves for the path at which the model's fair value equals the
    // current price. It says nothing about where the price goes — a stock can
    // require p92 growth and still rise 40%. "For today's price to be right"
    // read as "for the market to be vindicated", which is not our claim.
    getImpliedExpectations.mockResolvedValue(AVGO);
    render(<RequiredPathLede symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/to be worth today.s price/i)).toBeInTheDocument(),
    );
    expect(screen.queryByText(/price to be right/i)).toBeNull();
    // Model-relative, and said so.
    expect(screen.getByText(/on our model, at our discount rate/i)).toBeInTheDocument();
  });

  it("anchors the requirement to where the business is TODAY", async () => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    render(<RequiredPathLede symbol="AVGO" />);
    await waitFor(() => expect(screen.getByText(/\$64bn/)).toBeInTheDocument());
    expect(screen.getByText(/40\.8%/)).toBeInTheDocument();   // margin today
    expect(screen.getByText(/\$284bn/)).toBeInTheDocument();  // required by y5
    expect(screen.getByText(/4\.4×/)).toBeInTheDocument();    // the multiple
    expect(screen.getByText(/37\.0%/)).toBeInTheDocument();   // margin required
    expect(screen.getByText(/easing/i)).toBeInTheDocument();   // direction, not just level
  });

  it("leads with the requirement and its percentile", async () => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    render(<RequiredPathLede symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/to be worth today.s price/i)).toBeInTheDocument(),
    );
    // Twice by design: once in the sentence, once as the marker on the rail.
    expect(screen.getAllByText(/34\.7%/)).toHaveLength(2);
    // The sentence's "p95" (where the requirement sits) and the rail's
    // "p95 34.2%" (the cohort's level at that percentile) are DIFFERENT claims
    // and must not read as one repeated twice.
    expect(screen.getByText(/^p95$/)).toBeInTheDocument();
    expect(screen.getByText(/p95 34\.2%/)).toBeInTheDocument();
    expect(
      screen.getByText(/more than this reference class has delivered/i),
    ).toBeInTheDocument();
    // The whole-curve line: trading along the curve buys nothing.
    expect(screen.getByText(/no point on the curve is materially easier/i)).toBeInTheDocument();
  });

  it("names the leg that is NOT binding", async () => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    render(<RequiredPathLede symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/binding constraint is/i)).toBeInTheDocument(),
    );
    expect(screen.getByText(/margin sits at p46/i)).toBeInTheDocument();
  });

  it("renders NOTHING for a name that does not invert", async () => {
    // Banks, REITs and insurers route out by design. A hero lead that fell back
    // to a number here would be inventing one for exactly the businesses the
    // kernel refuses to value.
    getImpliedExpectations.mockResolvedValue({
      symbol: "JPM",
      invertible: false,
      reason: "sector_not_fcf_invertible",
    });
    const { container } = render(<RequiredPathLede symbol="JPM" />);
    await waitFor(() => expect(getImpliedExpectations).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("says nothing about feasibility when it could not be scored", async () => {
    // Absence is not a pass. The claim still renders; the judgement does not.
    getImpliedExpectations.mockResolvedValue({ ...AVGO, feasibility: null });
    render(<RequiredPathLede symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/to be worth today.s price/i)).toBeInTheDocument(),
    );
    expect(screen.queryByText(/binding constraint/i)).toBeNull();
    expect(screen.queryByText(/more than this reference class/i)).toBeNull();
    expect(screen.queryByText(/ordinary requirement/i)).toBeNull();
  });

  it("renders the claim without a rail when the band is missing", async () => {
    getImpliedExpectations.mockResolvedValue({ ...AVGO, range: null });
    render(<RequiredPathLede symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/to be worth today.s price/i)).toBeInTheDocument(),
    );
    expect(screen.queryByText(/growth and margin are substitutes/i)).toBeNull();
  });
});

describe("rail label collision", () => {
  // Shipped colliding: NVDA rendered "18.9%p95 34.2%22.1%" because three
  // absolutely-positioned, centre-aligned labels overlapped. Exported so the
  // test drives the REAL function rather than reproducing it — a test that
  // reimplements the logic cannot fail when the logic changes.
  it("drops a crowded label to the next row", () => {
    // NVDA on a 0-45% scale: band-low 18.9%, cohort p95 34.2%, required 22.1%
    expect(assignRows([42.0, 76.0, 49.1])).toEqual([0, 0, 1]);
  });

  it("separates p95 and the requirement when they nearly coincide", () => {
    // AVGO: cohort p95 34.2% and required 34.7% are 1.2 units apart.
    expect(assignRows([60.7, 76.0, 77.2])).toEqual([0, 0, 1]);
  });

  it("leaves well-separated labels on one row", () => {
    expect(assignRows([10, 50, 90])).toEqual([0, 0, 0]);
  });

  it("ignores missing positions without shifting the others", () => {
    expect(assignRows([10, null, 90])).toEqual([0, 0, 0]);
  });
});
