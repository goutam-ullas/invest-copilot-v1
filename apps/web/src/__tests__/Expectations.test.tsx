/** What the Price Needs, release 1: the four blocks render the read's own figures, and the You marker follows a typed rate. */
import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { ExpectationsBlocks, Ruler, FrontierGrid, DollarsBlock, BarOverTime } from "@/components/symbol/consult/expectations";

const x: any = {
  sentence: { text: "For today's price to be right, Data Center Revenue has to grow about +22% next year, easing toward the long run after that, with every other line on its own trend. That is below its trend (+40%) and well below the last print (+117%, July 2026). No other line can reach the price on its own.",
              sub: "A 5-point move lower on that line prices the model at $261; a 5-point move higher, $498.",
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
    expect(screen.getByText(/A 5-point move lower on that line/)).toBeTruthy();
    const ruler = screen.getByTestId("ruler");
    expect(ruler.querySelectorAll("[data-tick='needs']").length).toBe(1);        // the margin line cannot reach the price alone
    expect(ruler.querySelector("[data-tick='needs']")!.textContent).toBe("+22%");
    expect(screen.getByTestId("ruler-note").textContent).toContain("Only Data Center Revenue can reach today's price on its own");
    expect(screen.getByTestId("path-chart").querySelector("svg")!.getAttribute("aria-label")).toContain("+22%, +18%, +15%, +12%, +10%");
    const against = screen.getByTestId("against-the-bar");
    expect(against.textContent).toContain("cleared");
    expect(against.textContent).toContain("lean higher");
    expect(against.textContent).toContain("not observable");
  });

  it("takes typed values on admitted growth and ratio lines, and shows them read-only when the table is not editable", () => {
    const onUserValue = vi.fn();
    const { unmount } = render(<Ruler x={x} userValues={{}} onUserValue={onUserValue} />);
    const inputs = screen.getAllByRole("textbox");
    expect(inputs.length).toBe(2);                                              // margins/ratios are editable assumptions too
    fireEvent.change(inputs[0], { target: { value: "30" } });
    expect(onUserValue).toHaveBeenCalledWith("data_center_revenue_growth", 0.3);
    unmount();
    render(<Ruler x={x} userValues={{ data_center_revenue_growth: 0.3 }} />);
    const you = document.querySelector("[data-tick='you']");
    expect(you && you.textContent).toContain("you +30%");
  });

  it("shows a ratio line's price-needs level when the margin can carry the price", () => {
    const marginX: any = { ...x, sentence: { text: "For today's price to be right, Adjusted EBITDA margin has to hold at about 50.4% for the whole horizon.", parts: { driver_id: "adjusted_ebitda_margin", label: "Adjusted EBITDA margin", unit: "ratio", bar: 0.504, trend: 0.252, last_print: 0.162 } },
      ruler: [
        { driver_id: "adjusted_ebitda_margin", label: "Adjusted EBITDA margin", unit: "ratio", last_print: { value: 0.162, period_end: "2026-06-30", n: 6 }, trend: 0.252, street: null, price_needs: 0.504, alone_unreachable: false, unpriceable: false, span_pct: 0.7, scale: { min: 0.1, max: 0.6 } },
      ] };
    render(<Ruler x={marginX} />);
    const ruler = screen.getByTestId("ruler");
    expect(ruler.querySelector("[data-tick='needs']")!.textContent).toBe("50.4%");
    expect(ruler.textContent).not.toContain("holds");
    expect(screen.getByTestId("ruler-note").textContent).toContain("ratio bars are levels");
  });

  it("renders nothing without a sentence, so an older read still shows its table", () => {
    const { container } = render(<ExpectationsBlocks c={{ ok: true, symbol: "X", drivers: {} } as any} />);
    expect(container.textContent).toBe("");
  });

  it("the table lists every line, prints and trend as numbers, and names the one line that carries the price", () => {
    const many: any = { ...x, ruler: [
      { ...x.ruler[0], scale: { min: -0.1, max: 0.6 }, print_off_scale: true },
      { driver_id: "b", label: "B", unit: "pct", last_print: { value: 0.1 }, trend: 0.1, street: null, price_needs: null, alone_unreachable: true, unpriceable: false, scale: { min: -0.1, max: 0.3 } },
      { driver_id: "c", label: "C", unit: "pct", last_print: { value: 0.1 }, trend: 0.1, street: 0.12, price_needs: null, alone_unreachable: true, unpriceable: false, scale: { min: -0.1, max: 0.3 } },
      { driver_id: "d", label: "D", unit: "pct", last_print: { value: 0.1 }, trend: 0.1, street: null, price_needs: null, alone_unreachable: true, unpriceable: true, scale: { min: -0.1, max: 0.3 } },
    ] };
    render(<Ruler x={many} />);
    const ruler = screen.getByTestId("ruler");
    const rows = ruler.querySelectorAll(".rulerRow");
    expect(rows.length).toBe(4);
    expect(rows[0].getAttribute("data-carries")).toBe("1");
    expect(rows[0].querySelector("[data-tick='print']")!.textContent).toContain("+117%");
    expect(rows[0].querySelector("[data-tick='print']")!.textContent).toContain("Jul 2026");
    expect(rows[1].querySelector("[data-tick='needs-none']")!.textContent).toBe("—");
    expect(rows[2].querySelector("[data-tick='street']")!.textContent).toBe("+12%");   // the street column appears only when a line has one
    expect(rows[3].querySelector("[data-tick='needs-none']")!.textContent).toBe("unobserved");
    expect(screen.getByTestId("ruler-note").textContent).toContain("the other 3 lines are held at trend");
  });
  it("the frontier with one axis draws one row and says why", () => {
    const levels = [0.10, 0.15, 0.20, 0.225, 0.25, 0.30, 0.35];
    const f: any = { ok: true, spot: 218, one_row: true, why_one_row: "the next line, Gaming revenue, moves the price by less than a fifth as much as Data Center Revenue, so one row is the honest grid",
      axes: { a: { driver_id: "data_center_revenue_growth", label: "Data Center Revenue", unit: "pct", levels, center: 0.225, step: 0.05, trend: 0.40, bar: 0.225, last_print: 1.17, last_print_period: "2026-07-26" }, b: null },
      cells: [levels.map((_, j) => 150 + j * 25)], states: [levels.map((_, j) => { const v = 150 + j * 25; return Math.abs(v / 218 - 1) <= 0.02 ? "on" : v > 218 ? "above" : "below"; })],
      anchors: { at_trend: 361, at_bar: 218, read_at_trend: 361, spot: 218 }, basis: "each cell" };
    render(<FrontierGrid f={f} />);
    const grid = screen.getByTestId("frontier");
    expect(grid.getAttribute("data-one-row")).toBe("1");
    expect(grid.querySelectorAll("[role=cell]").length).toBe(7);
    expect(screen.getByTestId("frontier-axis-title").textContent).toContain("Across: Data Center Revenue");
    expect(grid.textContent).toContain("One row, because the next line, Gaming revenue");
  });

  it("the frontier grid marks the line, the last print and the trend, and a typed rate", () => {
    const levels = [0.10, 0.15, 0.20, 0.225, 0.25, 0.30, 0.35];
    const f: any = { ok: true, spot: 218, axes: {
      a: { driver_id: "data_center_revenue_growth", label: "Data Center Revenue", unit: "pct", levels, center: 0.225, step: 0.05, trend: 0.40, bar: 0.225, last_print: 1.17, last_print_period: "2026-07-26" },
      b: { driver_id: "gaap_gross_margin", label: "GAAP Gross Margin", unit: "ratio", levels: [0.70, 0.725, 0.75, 0.775, 0.80, 0.825, 0.85], center: 0.75, step: 0.025, trend: 0.75, bar: null, last_print: 0.75, last_print_period: "2026-07-26" } },
      cells: Array.from({ length: 7 }, (_, i) => levels.map((_, j) => 150 + i * 20 + j * 12)),
      states: Array.from({ length: 7 }, (_, i) => levels.map((_, j) => { const v = 150 + i * 20 + j * 12; return Math.abs(v / 218 - 1) <= 0.02 ? "on" : v > 218 ? "above" : "below"; })),
      anchors: { at_trend: 361, at_bar: 218, read_at_trend: 361, spot: 218 }, basis: "each cell is the model price" };
    render(<FrontierGrid f={f} userValues={{ data_center_revenue_growth: 0.30 }} />);
    const grid = screen.getByTestId("frontier");
    const table = screen.getByTestId("frontier-grid-table");
    expect(grid.querySelectorAll("[role=cell]").length).toBe(49);
    expect(table.getAttribute("style")).toContain("54px repeat");
    expect(table.getAttribute("style")).not.toContain("GAAP Gross Margin");
    expect(screen.getByTestId("frontier-axis-title").textContent).toContain("Down: GAAP Gross Margin");
    expect(screen.getByTestId("frontier-axis-title").textContent).toContain("Across: Data Center Revenue");
    expect(grid.querySelectorAll("[data-state=on]").length).toBeGreaterThan(0);
    expect(grid.querySelectorAll("[data-state=above]").length + grid.querySelectorAll("[data-state=below]").length + grid.querySelectorAll("[data-state=on]").length).toBe(49);
    expect(grid.querySelector("[title='trend']")).toBeNull();                          // trend 40% is off this grid; nothing is marked as trend by mistake
    expect(grid.querySelectorAll("[title='last print']").length).toBe(1);              // the margin's 75% print, on its axis
    expect(grid.querySelectorAll("[title='you']").length).toBe(1);                     // the typed 30% sits on a column
    expect(screen.getByTestId("frontier-offgrid-note").textContent).toContain("Data Center Revenue (across)");
    expect((grid.querySelector("[data-state=below]") as HTMLElement).getAttribute("style")).not.toContain("tone-bad");
    expect(grid.textContent).toContain("not good/bad calls");
  });

  it("the dollars block compounds a sourced level and lists stated figures without dividing", () => {
    const s: any = { ok: true, driver_id: "data_center_revenue_growth", label: "Data Center Revenue", unit: "pct", line: "Compute & Networking revenue", fy: "2026", level: 141e9, level_source: "company_segments", years: 5,
      at_bar: [172e9, 204e9, 236e9, 267e9, 297e9], at_trend: [197e9, 262e9, 332e9, 405e9, 480e9],
      stated_figures: [{ counterparty: "MSFT", relation: "customer", kind: "capex", title: "Capex", description: "Capital expenditure for FY26 is expected to be above $120 billion.", filed: "2026-07-30", url: "https://sec.gov/x", source: "10-K", is_guidance: true }],
      basis: "Dawo does not divide the two" };
    render(<DollarsBlock s={s} userPath={[180e9, 220e9, 260e9, 300e9, 340e9]} />);
    const d = screen.getByTestId("dollars");
    expect(d.textContent).toContain("$141.0 bn");
    expect(d.textContent).toContain("$297.0 bn");
    expect(d.textContent).toContain("$480.0 bn");
    expect(d.textContent).toContain("$340.0 bn");
    expect(d.textContent).toContain("2.1× today's");
    expect(d.textContent).toContain("above $120 billion");
    expect(d.textContent).not.toMatch(/\d+% of (their|its|the) capex/);            // no division on the page
    render(<DollarsBlock s={{ ok: false, reason: "no revenue level on file for this line", stated_figures: [] }} />);
    expect(screen.getAllByTestId("dollars")[1].textContent).toContain("no revenue level on file");
  });

  it("the bar over time draws the ledger's days and the prints, and says when it moved", () => {
    const h: any = { ok: true, symbol: "NVDA", driver_id: "data_center_revenue_growth", label: "Data Center Revenue", unit: "pct",
      bars: [{ read_at: "2026-09-07", price_needs: 0.24 }, { read_at: "2026-09-08", price_needs: 0.235 }, { read_at: "2026-09-09", price_needs: 0.232 }, { read_at: "2026-09-11", price_needs: 0.23 }, { read_at: "2026-09-12", price_needs: 0.2246 }],
      prints: [{ period_end: "2026-04-26", value: 0.78 }, { period_end: "2026-07-26", value: 1.17 }],
      first_read: "2026-09-07", n_days: 5,
      moved: { from: 0.24, to: 0.2246, since: "2026-09-07", delta: -0.0154, threshold: 0.1, material: false },
      basis: "each point is what the price needed on that day" };
    render(<BarOverTime h={h} />);
    const el = screen.getByTestId("bar-over-time");
    expect(el.querySelector("polyline")!.getAttribute("points")!.split(" ").length).toBe(5);
    expect(el.textContent).toContain("5 trading days on record since 2026-09-07");
    expect(el.textContent).toContain("moved from +24% to +22%");
    expect(el.textContent).toContain("within the prints' own spread");
    expect(el.querySelector("svg")!.getAttribute("aria-label")).toContain("prints 2026-07-26 +117%");   // the April print is outside the window
    expect(el.textContent).toContain("print +117% ↑");                                                   // off the bars' own scale, at the edge
  });

  it("under five days the bar over time says so instead of drawing a line", () => {
    render(<BarOverTime h={{ ok: true, symbol: "X", driver_id: "d", label: "Line", unit: "pct", bars: [{ read_at: "2026-09-11", price_needs: 0.2 }, { read_at: "2026-09-12", price_needs: 0.2 }], prints: [], first_read: "2026-09-11", n_days: 2 } as any} />);
    const el = screen.getByTestId("bar-over-time");
    expect(el.textContent).toContain("recorded since 2026-09-11 (2 trading days)");
    expect(el.querySelector("svg")).toBeNull();
  });
});
