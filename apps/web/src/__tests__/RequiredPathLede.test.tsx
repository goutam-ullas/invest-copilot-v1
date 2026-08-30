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
import { RequiredPathLede } from "@/components/symbol/hero/RequiredPathLede";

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
  it("leads with the requirement and its percentile", async () => {
    getImpliedExpectations.mockResolvedValue(AVGO);
    render(<RequiredPathLede symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/has to compound revenue at/i)).toBeInTheDocument(),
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
      expect(screen.getByText(/has to compound revenue at/i)).toBeInTheDocument(),
    );
    expect(screen.queryByText(/binding constraint/i)).toBeNull();
    expect(screen.queryByText(/more than this reference class/i)).toBeNull();
    expect(screen.queryByText(/ordinary requirement/i)).toBeNull();
  });

  it("renders the claim without a rail when the band is missing", async () => {
    getImpliedExpectations.mockResolvedValue({ ...AVGO, range: null });
    render(<RequiredPathLede symbol="AVGO" />);
    await waitFor(() =>
      expect(screen.getByText(/has to compound revenue at/i)).toBeInTheDocument(),
    );
    expect(screen.queryByText(/growth and margin are substitutes/i)).toBeNull();
  });
});
