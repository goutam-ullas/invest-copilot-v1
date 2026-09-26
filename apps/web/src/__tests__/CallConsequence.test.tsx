/**
 * The seam: what a holding call costs at the portfolio level, before it is
 * recorded.
 *
 * Plan has known the lot-by-lot tax cost of trimming for months and the symbol
 * page has known what the company is worth. Neither asked the other. These
 * tests hold the properties that make joining them honest rather than decorative.
 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { CallConsequence } from "@/components/symbol/hero/CallConsequence";

const getCostToReduce = vi.fn();
const getSymbolFit = vi.fn();
vi.mock("@/lib/client", () => ({
  getCostToReduce: (...a: unknown[]) => getCostToReduce(...a),
  getSymbolFit: (...a: unknown[]) => getSymbolFit(...a),
}));

const COST = {
  ok: true, symbol: "NVDA", currency: "USD", current_weight: 0.293,
  to_weight: 0.2, nothing_to_do: false, realised_gain: 18400,
  estimated_tax: 4100, trading_cost: 62, lots_used: 5, wash_sale_risks: [],
};

beforeEach(() => { getCostToReduce.mockReset(); getSymbolFit.mockReset(); });

describe("CallConsequence", () => {
  it("prices a trim in tax, not just in percent", async () => {
    getCostToReduce.mockResolvedValue(COST);
    render(<CallConsequence symbol="NVDA" action="trim" toWeight={0.2} />);
    expect(await screen.findByText(/\$4,100/)).toBeTruthy();
    expect(screen.getByText(/across 5 lots/)).toBeTruthy();
  });

  it("prices an EXIT at zero weight without being told", async () => {
    getCostToReduce.mockResolvedValue({ ...COST, to_weight: 0 });
    render(<CallConsequence symbol="NVDA" action="exit" />);
    await waitFor(() => expect(getCostToReduce).toHaveBeenCalledWith(
      expect.objectContaining({ to_weight: 0 })));
  });

  it("a HOLD prices nothing", () => {
    // It has no portfolio consequence, and inventing one to fill the space
    // would be noise dressed as diligence.
    const { container } = render(<CallConsequence symbol="NVDA" action="hold" />);
    expect(container.textContent).toBe("");
    expect(getCostToReduce).not.toHaveBeenCalled();
    expect(getSymbolFit).not.toHaveBeenCalled();
  });

  it("uses the FIT engine for an add, not the tax engine", async () => {
    getSymbolFit.mockResolvedValue({
      ok: true, symbol: "NVDA", has_portfolio: true,
      already_owned: { directly: 0.29, through_funds: 0.04, total: 0.33,
                       lookthrough_available: true, material: true },
      if_you_added: { added: 5000, direct_weight: 0.32, via_funds_weight: 0.04,
                      owned_weight: 0.36 },
      band_breach: { asset_class: "US equity", target_weight: 0.6,
                     weight_after: 0.72, drift_points: 12, band_points: 5,
                     outside_band: true },
    });
    render(<CallConsequence symbol="NVDA" action="add" addAmount={5000} />);
    expect(await screen.findByText(/adding takes it to/)).toBeTruthy();
    expect(screen.getByText(/36\.0%/)).toBeTruthy();
    expect(getCostToReduce).not.toHaveBeenCalled();
  });

  it("surfaces a wash-sale risk beside the decision", async () => {
    // The kind of thing a person otherwise discovers in April.
    getCostToReduce.mockResolvedValue({
      ...COST,
      wash_sale_risks: {
        applies: true,
        losses_to_protect: [{ symbol: "NVDA", loss_at_stake: 900, tax_year: 2026 }],
      },
    });
    render(<CallConsequence symbol="NVDA" action="trim" toWeight={0.2} />);
    expect(await screen.findByText(/wash-sale risk/)).toBeTruthy();
  });

  it("says plainly when there is nothing to sell", async () => {
    getCostToReduce.mockResolvedValue({
      ...COST, nothing_to_do: true,
      detail: "That is at or above what you already hold, so nothing is sold." });
    render(<CallConsequence symbol="NVDA" action="trim" toWeight={0.9} />);
    expect(await screen.findByText(/nothing is sold/)).toBeTruthy();
  });

  it("renders nothing when the engines cannot answer", async () => {
    // A user with no lots or no policy must still be able to record a call.
    getCostToReduce.mockResolvedValue(null);
    const { container } = render(<CallConsequence symbol="NVDA" action="trim" toWeight={0.2} />);
    await waitFor(() => expect(container.querySelector('[aria-label]')).toBeNull());
  });
});
