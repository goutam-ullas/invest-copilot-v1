/**
 * Handles on the assumptions, and the payback block.
 *
 * These two components are where the user's own judgement enters the product,
 * so the properties worth protecting are about not overstepping: our number
 * stays on screen beside theirs, a broken model refuses rather than renders,
 * and the record never grades the call.
 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { fireEvent } from "@testing-library/react";
import { AssumptionHandles } from "@/components/symbol/scenarios/AssumptionHandles";
import { ConvictionPayback } from "@/components/symbol/hero/ConvictionPayback";

const repriceValuation = vi.fn();
const getConvictionPayback = vi.fn();
const trackEvent = vi.fn();

vi.mock("@/lib/client", () => ({
  repriceValuation: (...a: unknown[]) => repriceValuation(...a),
  getConvictionPayback: (...a: unknown[]) => getConvictionPayback(...a),
}));
vi.mock("@/providers/PostHogProvider", () => ({
  trackEvent: (...a: unknown[]) => trackEvent(...a),
}));

const VAL = { ok: true, spot: 217.55, sensitivity_rows: [{ assumption: "base_growth" }] };

const REPRICED = {
  ok: true, spot: 217.55, user_anchor: 320.0, our_anchor: 338.87,
  delta_vs_ours_pct: -5.6, is_conditional_not_a_target: true,
  cases: { base_price: 320.0, scenarios: [
    { kind: "bull", price: 358.4, vs_spot_pct: 64.7 },
    { kind: "bear", price: 262.4, vs_spot_pct: 20.6 },
    { kind: "base", price: 310.0, vs_spot_pct: 42.5 },
  ] },
};

beforeEach(() => {
  repriceValuation.mockReset(); getConvictionPayback.mockReset(); trackEvent.mockReset();
});

describe("AssumptionHandles", () => {
  it("keeps OUR anchor on screen beside theirs", async () => {
    // A page that swapped one for the other would present the user's own guess
    // back to them as research.
    repriceValuation.mockResolvedValue(REPRICED);
    render(<AssumptionHandles symbol="NVDA" valuation={VAL as never} />);
    fireEvent.change(screen.getByLabelText("Company revenue growth"), { target: { value: "0.30" } });
    await waitFor(() => expect(screen.getByText(/\$320\.00/)).toBeTruthy(), { timeout: 2000 });
    expect(screen.getByText(/\$338\.87/)).toBeTruthy();
    expect(screen.getByText(/-5\.6%/)).toBeTruthy();
  });

  it("labels the result a conditional, never a target", async () => {
    repriceValuation.mockResolvedValue(REPRICED);
    render(<AssumptionHandles symbol="NVDA" valuation={VAL as never} />);
    fireEvent.change(screen.getByLabelText("Company revenue growth"), { target: { value: "0.30" } });
    await waitFor(() => expect(screen.getByText(/A conditional, not a target/)).toBeTruthy(),
                   { timeout: 2000 });
  });

  it("refuses assumptions that break the model rather than rendering a price", async () => {
    // A negative fair value is a broken model, not a bear case.
    repriceValuation.mockResolvedValue(null);
    render(<AssumptionHandles symbol="NVDA" valuation={VAL as never} />);
    fireEvent.change(screen.getByLabelText("Company revenue growth"), { target: { value: "-0.10" } });
    await waitFor(() => expect(screen.getByText(/break the model/)).toBeTruthy(),
                   { timeout: 2000 });
  });

  it("emits the interrogation signal when a handle actually moves", async () => {
    // This is what separates a reader from someone who used the analysis.
    repriceValuation.mockResolvedValue(REPRICED);
    render(<AssumptionHandles symbol="NVDA" valuation={VAL as never} />);
    fireEvent.change(screen.getByLabelText("EBITDA margin"), { target: { value: "0.40" } });
    await waitFor(() => expect(trackEvent).toHaveBeenCalledWith("assumption_moved",
      expect.objectContaining({ symbol: "NVDA" })), { timeout: 2000 });
  });

  it("renders nothing without a valuation behind it", () => {
    // A slider with no model behind it is a control that lies about being
    // connected to something.
    const { container } = render(<AssumptionHandles symbol="NVDA" valuation={null} />);
    expect(container.querySelector("section")).toBeNull();
  });
});

const PAYBACK = {
  ok: true, symbol: "NVDA",
  prior: { action: "hold", reason: "datacenter growth holds",
           recorded_at: "2026-05-01 09:00:00" },
  then_required_cagr: 0.31, now_required_cagr: 0.221, bar_moved_pp: -8.9,
  reasons_under_pressure: ["datacenter growth"],
  verdict_on_the_call: null,
};

describe("ConvictionPayback", () => {
  it("says what you said, and when", async () => {
    getConvictionPayback.mockResolvedValue(PAYBACK);
    render(<ConvictionPayback symbol="NVDA" />);
    expect(await screen.findByText(/In May 2026 you/)).toBeTruthy();
    expect(screen.getByText(/datacenter growth holds/)).toBeTruthy();
  });

  it("names which of YOUR reasons is under pressure", async () => {
    // Restating their own sentence back at them is the journaling trap with
    // better typography. This is the half that makes the record worth keeping.
    getConvictionPayback.mockResolvedValue(PAYBACK);
    render(<ConvictionPayback symbol="NVDA" />);
    expect(await screen.findByText(/The reason under pressure is/)).toBeTruthy();
  });

  it("says how far the bar moved", async () => {
    getConvictionPayback.mockResolvedValue(PAYBACK);
    render(<ConvictionPayback symbol="NVDA" />);
    await screen.findByText(/In May 2026 you/);
    const txt = screen.getByLabelText("You, before").textContent || "";
    expect(txt).toContain("31.0%");
    expect(txt).toContain("22.1%");
    expect(txt).toMatch(/a lower bar/);
  });

  it("never says whether the call was right", async () => {
    getConvictionPayback.mockResolvedValue(PAYBACK);
    render(<ConvictionPayback symbol="NVDA" />);
    await screen.findByText(/In May 2026 you/);
    const txt = (screen.getByLabelText("You, before").textContent || "").toLowerCase();
    expect(txt).not.toMatch(/you were right|you were wrong|good call|bad call/);
  });

  it("says plainly when nothing has changed", async () => {
    getConvictionPayback.mockResolvedValue({
      ...PAYBACK, bar_moved_pp: null, then_required_cagr: null,
      reasons_under_pressure: [],
    });
    render(<ConvictionPayback symbol="NVDA" />);
    expect(await screen.findByText(/Nothing material has changed/)).toBeTruthy();
  });

  it("renders nothing when there is no prior call", async () => {
    getConvictionPayback.mockResolvedValue(null);
    const { container } = render(<ConvictionPayback symbol="NVDA" />);
    await new Promise((r) => setTimeout(r, 0));
    expect(container.querySelector("section")).toBeNull();
  });
});

describe("AssumptionHandles — the model's own limits", () => {
  it("says when an assumption is CAPPED rather than going quiet", async () => {
    // Measured on production: at 45%, 50%, 60% and 80% the anchor returned an
    // identical $338.87. The handle was inert above the cap with nothing on
    // screen to explain it, which reads as a broken slider rather than a limit.
    repriceValuation.mockResolvedValue({
      ...REPRICED,
      clamped: { base_growth: { requested: 0.8, applied: 0.4, limit: 0.4 } },
    });
    render(<AssumptionHandles symbol="NVDA" valuation={VAL as never} />);
    fireEvent.change(screen.getByLabelText("Company revenue growth"), { target: { value: "0.80" } });
    await waitFor(() => expect(screen.getByText(/caps growth at/)).toBeTruthy(),
                   { timeout: 2000 });
  });

  it("stays quiet when the assumption is within range", async () => {
    repriceValuation.mockResolvedValue({ ...REPRICED, clamped: null });
    render(<AssumptionHandles symbol="NVDA" valuation={VAL as never} />);
    fireEvent.change(screen.getByLabelText("Company revenue growth"), { target: { value: "0.30" } });
    await waitFor(() => expect(screen.getByText(/\$320\.00/)).toBeTruthy(), { timeout: 2000 });
    expect(screen.queryByText(/caps growth at/)).toBeNull();
  });
});
