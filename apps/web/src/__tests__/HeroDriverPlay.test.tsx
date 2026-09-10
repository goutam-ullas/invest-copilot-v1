/** The hero's live driver table: the demo above the fold. A visitor types a
 *  rate and the card reprices on the illustrative sensitivity; untouched it
 *  states the at-trend price against today's. */
import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { HeroDriverPlay } from "@/components/landing/LandingInteractive";

describe("HeroDriverPlay", () => {
  it("states the at-trend price until a rate is typed, then reprices on it", () => {
    render(<HeroDriverPlay />);
    expect(screen.getByText(/At trend it prices \$344 against today/)).toBeTruthy();
    const dc = screen.getByLabelText("your rate for Data Center revenue") as HTMLInputElement;
    fireEvent.change(dc, { target: { value: "24" } });
    // 16 points below the +40% trend at 1.9% a point: 344 × (1 − 0.304) ≈ 239, above today's 230 by 4%.
    expect(screen.getByText("$239")).toBeTruthy();
    expect(screen.getByText(/above today's \$230 by 4%/)).toBeTruthy();
    fireEvent.change(dc, { target: { value: "+10%" } });
    expect(screen.getByText(/below today's \$230/)).toBeTruthy();
    fireEvent.change(dc, { target: { value: "" } });
    expect(screen.getByText(/At trend it prices \$344/)).toBeTruthy();
  });
});

describe("carrying the typed rate into the demo", () => {
  it("writes the rates as fractions keyed by the live driver ids when the link is followed", () => {
    sessionStorage.clear();
    render(<HeroDriverPlay />);
    fireEvent.change(screen.getByLabelText("your rate for Data Center revenue"), { target: { value: "24" } });
    fireEvent.change(screen.getByLabelText("your rate for GAAP gross margin"), { target: { value: "72" } });
    fireEvent.click(screen.getByText("record it in the demo"), { button: 0 });
    const raw = sessionStorage.getItem("dawo_demo_you");
    expect(raw).toBeTruthy();
    expect(JSON.parse(raw as string)).toEqual({ symbol: "NVDA", values: { data_center_revenue_growth: 0.24, gaap_gross_margin: 0.72 } });
  });
});
