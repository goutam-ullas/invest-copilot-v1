/** Register item 8 (decided 2026-09-12): the driver read leads the Lab's Dawo tile; its rail line replaces bear/bull. */
import React from "react";
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { FairValueTile } from "@/components/symbol/lab/FairValueTile";

describe("FairValueTile", () => {
  it("shows the bear/bull rail by default", () => {
    render(<FairValueTile symbol="X" currentPrice={100} baseTargetPrice={120} bearPrice={80} bullPrice={150} viewLabel="Dawo's view" fairValueLabel="Fair value" />);
    expect(screen.getByText(/bear \$80 · bull \$150/)).toBeTruthy();
    expect(screen.getByText("$120")).toBeTruthy();
    expect(screen.getByText("+20.0% vs today")).toBeTruthy();
  });

  it("lets the driver read lead: the rail note replaces bear/bull and names the prior", () => {
    render(<FairValueTile symbol="X" currentPrice={100} baseTargetPrice={132} bearPrice={80} bullPrice={150} viewLabel="Dawo's read"
                          upsidePct={0.32} headerNote={<span data-testid="published-number-note">the driver read</span>}
                          railNote={<span data-testid="driver-led-rail">At trend, every line on its own · the price needs +23% on Data Center Revenue · the market-anchored prior $120</span>} />);
    expect(screen.getByText("$132")).toBeTruthy();
    expect(screen.getByText("+32.0% vs today")).toBeTruthy();
    expect(screen.queryByText(/bear \$80/)).toBeNull();
    expect(screen.getByTestId("driver-led-rail").textContent).toContain("the market-anchored prior $120");
    expect(screen.getByTestId("published-number-note").textContent).toBe("the driver read");
  });
});
