/**
 * The engine-priced cases.
 *
 * What matters here is not that three numbers render — it is that they are the
 * ENGINE's numbers, that they are ordered, that they are stated against the
 * price, and that when they cannot be produced the reader is told which of
 * three different things went wrong rather than seeing a blank.
 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { ComposedCases, refusalSentence } from "@/components/symbol/scenarios/ComposedCases";

const getSymbolValuation = vi.fn();
const getSymbolCase = vi.fn();
vi.mock("@/lib/client", () => ({
  getSymbolValuation: (...a: unknown[]) => getSymbolValuation(...a),
  getSymbolCase: (...a: unknown[]) => getSymbolCase(...a),
}));

/** NVDA's live L2 read, 2026-08-30. */
const NVDA = {
  ok: true,
  symbol: "NVDA",
  spot: 217.55,
  baseline: { price: 338.87, basis: "history + computed WACC" },
  anchor: {
    cases_anchored_on: 338.87,
    published_dcf_base: 188.04,
    anchor_vs_published_dcf_pct: 80.2,
    why_they_differ: "the published DCF runs the agent's authored assumptions",
  },
  cases: {
    base_price: 338.87,
    scenarios: [
      { kind: "bull", price: 408.0, vs_spot_pct: 87.5,
        drivers: [{ name: "datacenter growth FY27", move_pct: 12.0 }] },
      { kind: "bear", price: 258.0, vs_spot_pct: 18.6,
        drivers: [{ name: "hyperscaler in-house shift", move_pct: -18.0 }] },
      { kind: "base", price: 326.0, vs_spot_pct: 49.9, drivers: [] },
    ],
    drivers_used: 8,
    drivers_unpriced: [],
  },
};

/** NVDA's live L4 case, 2026-08-30 — prose only, no figure anywhere. */
const CASE = {
  ok: true,
  story: "The argument is whether pricing power is durable.",
  bear_mechanism: "A hyperscaler scales back and custom chips displace GPU orders.",
  base_mechanism: "Cluster build-outs continue and CUDA switching costs hold share.",
  bull_mechanism: "Inference and sovereign AI open a second procurement wave.",
  street_where_we_differ: "We part ways on the distribution of risk, not the central case.",
  street_driving_assumption: "Discount rate embedded in the long-run multiple",
};

beforeEach(() => {
  getSymbolValuation.mockReset();
  getSymbolCase.mockReset();
  getSymbolCase.mockResolvedValue(null);
});

describe("ComposedCases", () => {
  it("renders the three cases in bear → base → bull order regardless of payload order", async () => {
    // The payload arrives bull-first. A reader scanning left to right must
    // still see the cases ascend.
    getSymbolValuation.mockResolvedValue(NVDA);
    render(<ComposedCases symbol="NVDA" />);
    await screen.findByText("$258.00");
    // Scope to the case tiles. Reading every dollar figure in the section
    // also picks up the two anchor prices in the note below it.
    const grid = screen.getByLabelText("The three cases")
      .querySelector("div[style*='flex-wrap']") as HTMLElement;
    const shown = [...grid.children]
      .map((tile) => (tile.querySelector(".tnum")?.textContent || "").trim());
    expect(shown).toEqual(["$258.00", "$326.00", "$408.00"]);
  });

  it("states each case against the PRICE, not just as a number", async () => {
    getSymbolValuation.mockResolvedValue(NVDA);
    render(<ComposedCases symbol="NVDA" />);
    expect(await screen.findByText(/\+87\.5% vs \$217\.55/)).toBeTruthy();
  });

  it("shows the driver that produced each move, with its measured size", async () => {
    // "$339 plus 12% because datacenter growth holds" is the claim. A bare
    // price is the thing this replaces.
    getSymbolValuation.mockResolvedValue(NVDA);
    render(<ComposedCases symbol="NVDA" />);
    expect(await screen.findByText("datacenter growth FY27")).toBeTruthy();
    expect(screen.getByText("+12.0%")).toBeTruthy();
    expect(screen.getByText("-18.0%")).toBeTruthy();
  });

  it("names the anchor and reconciles it with the other DCF on the page", async () => {
    // Publishing $408 cases beside a $188 DCF without a word reads as an error.
    getSymbolValuation.mockResolvedValue(NVDA);
    render(<ComposedCases symbol="NVDA" />);
    await screen.findByText("$258.00");
    const txt = screen.getByLabelText("The three cases").textContent || "";
    expect(txt).toContain("$338.87");
    expect(txt).toContain("$188.04");
    expect(txt).toMatch(/analyst's own\s+assumptions rather than the history/);
  });

  it("stays quiet about the two DCFs when they agree", async () => {
    // A reconciliation sentence for a 1% gap is noise.
    getSymbolValuation.mockResolvedValue({
      ...NVDA,
      anchor: { ...NVDA.anchor, published_dcf_base: 335.0, anchor_vs_published_dcf_pct: 1.2 },
    });
    render(<ComposedCases symbol="NVDA" />);
    await screen.findByText("$258.00");
    expect(screen.getByLabelText("The three cases").textContent || "")
      .not.toContain("$335.00");
  });

  it("tells the three refusals apart", () => {
    // AVGO, TSM and MSFT all decline, for reasons a reader would act on
    // differently. One shared sentence would flatten them.
    const a = refusalSentence("dcf_not_trusted_for_this_symbol", "AVGO");
    const b = refusalSentence("no_dcf_inputs", "TSM");
    const c = refusalSentence("no_priced_drivers", "MSFT");
    expect(new Set([a, b, c]).size).toBe(3);
    expect(a).toMatch(/set this company's DCF aside/);
    expect(b).toMatch(/TSM/);
    expect(c).toMatch(/measurable model input/);
  });

  it("renders the reason, not an empty panel, when cases are unavailable", async () => {
    getSymbolValuation.mockResolvedValue({
      ok: true, symbol: "AVGO", spot: 368.79, cases: null,
      cases_unavailable_reason: "dcf_not_trusted_for_this_symbol",
    });
    render(<ComposedCases symbol="AVGO" />);
    expect(await screen.findByText(/set this company's DCF aside/)).toBeTruthy();
  });

  it("renders nothing at all when there is no valuation", async () => {
    getSymbolValuation.mockResolvedValue(null);
    const { container } = render(<ComposedCases symbol="XYZ" />);
    await new Promise((r) => setTimeout(r, 0));
    expect(container.querySelector("section")).toBeNull();
  });

  it("lists drivers that were named but could not be sized", async () => {
    // Silence here would let the page imply every named driver is in the price.
    getSymbolValuation.mockResolvedValue({
      ...NVDA,
      cases: { ...NVDA.cases, drivers_unpriced: ["n-2 node pricing"] },
    });
    render(<ComposedCases symbol="NVDA" />);
    expect(await screen.findByText(/n-2 node pricing/)).toBeTruthy();
  });
});

describe("ComposedCases — the words beside the numbers", () => {
  it("puts each case's mechanism under its price", async () => {
    // A case price with no account of what would have to happen is a number to
    // argue with and nothing to argue about.
    getSymbolValuation.mockResolvedValue(NVDA);
    getSymbolCase.mockResolvedValue(CASE);
    render(<ComposedCases symbol="NVDA" />);
    expect(await screen.findByText(/custom chips displace GPU orders/)).toBeTruthy();
    expect(screen.getByText(/CUDA switching costs hold share/)).toBeTruthy();
    expect(screen.getByText(/sovereign AI open a second procurement wave/)).toBeTruthy();
  });

  it("shows the street contrast and the one assumption behind it", async () => {
    getSymbolValuation.mockResolvedValue(NVDA);
    getSymbolCase.mockResolvedValue(CASE);
    render(<ComposedCases symbol="NVDA" />);
    expect(await screen.findByText(/distribution of risk/)).toBeTruthy();
    expect(screen.getByText(/Discount rate embedded/)).toBeTruthy();
  });

  it("still prices the cases when no case has been generated", async () => {
    // The layers fail independently BY DESIGN: L4 is generated in batch and a
    // card that has moved since has no case yet. The prices must not vanish
    // with the prose.
    getSymbolValuation.mockResolvedValue(NVDA);
    getSymbolCase.mockResolvedValue(null);
    render(<ComposedCases symbol="NVDA" />);
    expect(await screen.findByText("$408.00")).toBeTruthy();
    expect(screen.queryByText(/Where we differ from the street/)).toBeNull();
  });

  it("does not attach a mechanism to the wrong case", async () => {
    // The three read `${kind}_mechanism`; an off-by-one here would put the
    // bear's account under the bull's price, which is worse than showing none.
    getSymbolValuation.mockResolvedValue(NVDA);
    getSymbolCase.mockResolvedValue(CASE);
    render(<ComposedCases symbol="NVDA" />);
    await screen.findByText(/custom chips displace GPU orders/);
    const grid = screen.getByLabelText("The three cases")
      .querySelector("div[style*='flex-wrap']") as HTMLElement;
    const tiles = [...grid.children].map((t) => t.textContent || "");
    expect(tiles[0]).toContain("custom chips displace");        // bear
    expect(tiles[2]).toContain("sovereign AI");                 // bull
    expect(tiles[0]).not.toContain("sovereign AI");
  });
});

describe("ComposedCases — levers carry the number", () => {
  const LEVERED = {
    ...NVDA,
    cases: {
      base_price: 338.87, levers_used: 3,
      at_bound: [{ lever: "base_growth",
                   detail: "this model caps base-case growth at 40%, and 68.3% is above it" }],
      scenarios: [
        { kind: "bull", price: 372.0, vs_spot_pct: 71.0, levers: [
          { lever: "margin_y5", label: "Margin", move_pct: 7.9,
            drivers: ["Software and ecosystem monetisation"] },
          { lever: "terminal_growth", label: "Terminal growth", move_pct: 1.8,
            drivers: ["Inference demand wave"] },
        ] },
        { kind: "bear", price: 258.0, vs_spot_pct: 18.6, levers: [
          { lever: "margin_y5", label: "Margin", move_pct: -8.1,
            drivers: ["Custom silicon displacement"] },
        ] },
        { kind: "base", price: 311.0, vs_spot_pct: 43.0, levers: [] },
      ],
    },
  };

  it("shows one number per LEVER, with its drivers underneath", async () => {
    // Not one number per driver. Export controls and an inference wave were
    // both 1.8% because both map to terminal growth; showing them as separately
    // sized lines implied a precision that never existed.
    getSymbolValuation.mockResolvedValue(LEVERED);
    render(<ComposedCases symbol="NVDA" />);
    await screen.findByText("$372.00");
    expect(screen.getByText(/via Software and ecosystem monetisation/)).toBeTruthy();
    expect(screen.getAllByText("Margin").length).toBeGreaterThan(0);
  });

  it("names the lever the model cannot respond to", async () => {
    getSymbolValuation.mockResolvedValue(LEVERED);
    render(<ComposedCases symbol="NVDA" />);
    expect(await screen.findByText(/caps base-case growth at 40%/)).toBeTruthy();
  });

  it("no longer claims the moves are 'measured'", async () => {
    // Measured meant "recomputed by our own model", not observed. The copy was
    // borrowing the authority of an empirical measurement.
    getSymbolValuation.mockResolvedValue(LEVERED);
    render(<ComposedCases symbol="NVDA" />);
    await screen.findByText("$372.00");
    const txt = screen.getByLabelText("The three cases").textContent || "";
    expect(txt).toMatch(/recomputed, not observed/);
    expect(txt).not.toMatch(/measured, not chosen/);
  });

  it("falls back to per-driver display where levers are absent", async () => {
    // Nothing loses its cases while the new path proves itself.
    getSymbolValuation.mockResolvedValue(NVDA);
    render(<ComposedCases symbol="NVDA" />);
    expect(await screen.findByText("datacenter growth FY27")).toBeTruthy();
  });
});
