/** What the Price Needs, release 1: the four blocks render the read's own figures, and the You marker follows a typed rate. */
import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { ExpectationsBlocks, Ruler } from "@/components/symbol/consult/expectations";

const x: any = {
  sentence: { text: "For today's price to be right, Data Center Revenue has to grow about +22% next year, easing toward the long run after that, with every other line on its own trend. That is below its trend (+40%) and well below the last print (+117%, July 2026). No other line can reach the price on its own.",
              sub: "A 5-point miss on that line prices the model at $261; a 5-point beat, $498.",
              parts: { driver_id: "data_center_revenue_growth", label: "Data Center Revenue", unit: "pct", bar: 0.2246, trend: 0.40, last_print: 1.17 } },
  ruler: [
    { driver_id: "data_center_revenue_growth", label: "Data Center Revenue", unit: "pct", last_print: { value: 1.17, period_end: "2026-07-26", n: 8 }, trend: 0.40, street: null, price_needs: 0.2246, alone_unreachable: false, unpriceable: false, span_pct: 0.66, scale: { min: -0.2, max: 1.27 } },
    { driver_id: "gaap_gross_margin", label: "GAAP Gross Margin", unit: "ratio", last_print: { value: 0.75, period_end: "2026-07-26", n: 7 }, trend: 0.75, street: null, price_needs: null, alone_unreachable: true, unpriceable: false, span_pct: 0.2, scale: { min: 0.65, max: 0.85 } },
  ],
  path: { driver_id: "data_center_revenue_growth", label: "Data Center Revenue", unit: "pct", years: [1, 2, 3, 4, 5], price_needs: [0.2246, 0.18, 0.15, 0.12, 0.10], trend: [0.40, 0.33, 0.27, 0.22, 0.18], street: null, last_print: { value: 1.17, period_end: "2026-07-26" }, basis: "the bar is the first-year rate on a path fading to the model's long run" },
  against: { driver_id: "data_center_revenue_growth", label: "Data Center Revenue", bar: 0.2246, unit: "pct",
             lines: [{ yardstick: "The last print", state: "cleared", detail: "+117% for the period to 2026-07-26, against today's bar of +22%", source: "filing" },
                     { yardstick: "Filings and calls", state: "lean higher", detail: "14 claims for, 9 against, on this line", source: "tagged claims" },
                     { yardstick: "The watch: Data-center overcapacity", state: "not observable", detail: "2 of 5 conditions observable; 0 fired", source: "watch" }] },
};
const c: any = { ok: true, symbol: "NVDA", expectations: x, drivers: {} };

describe("What the Price Needs", () => {
  it("renders the sentence, the ruler, the path and the yardsticks from the read", () => {
    render(<ExpectationsBlocks c={c} />);
    expect(screen.getByTestId("expectations-sentence").textContent).toContain("has to grow about +22% next year, easing toward the long run");
    expect(screen.getByText(/A 5-point miss on that line/)).toBeTruthy();
    const ruler = screen.getByTestId("ruler");
    expect(ruler.querySelectorAll("[data-tick='needs']").length).toBe(1);        // the margin line cannot reach the price alone
    expect(ruler.textContent).toContain("alone, cannot reach the price");
    expect(screen.getByTestId("path-chart").querySelector("svg")!.getAttribute("aria-label")).toContain("+22%, +18%, +15%, +12%, +10%");
    const against = screen.getByTestId("against-the-bar");
    expect(against.textContent).toContain("cleared");
    expect(against.textContent).toContain("lean higher");
    expect(against.textContent).toContain("not observable");
  });

  it("puts the You marker on the ruler the moment a rate is typed, and only on growth lines", () => {
    const onUserValue = vi.fn();
    const { rerender } = render(<Ruler x={x} userValues={{}} onUserValue={onUserValue} />);
    const inputs = screen.getAllByRole("textbox");
    expect(inputs.length).toBe(1);                                              // the ratio line holds; no input
    fireEvent.change(inputs[0], { target: { value: "30" } });
    expect(onUserValue).toHaveBeenCalledWith("data_center_revenue_growth", 0.3);
    rerender(<Ruler x={x} userValues={{ data_center_revenue_growth: 0.3 }} onUserValue={onUserValue} />);
    const you = document.querySelector("[data-tick='you']");
    expect(you && you.textContent).toContain("you +30%");
  });

  it("renders nothing without a sentence, so an older read still shows its table", () => {
    const { container } = render(<ExpectationsBlocks c={{ ok: true, symbol: "X", drivers: {} } as any} />);
    expect(container.textContent).toBe("");
  });
});
