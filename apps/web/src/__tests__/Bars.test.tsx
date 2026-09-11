/** The shared bar forms draw the relation they are given, from tokens only. */
import React from "react";
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { BuildBar, CompareBars, EvidenceBar } from "@/components/charts/Bars";

describe("Bars", () => {
  it("BuildBar lays the parts end to end and puts the total at their sum", () => {
    const { container } = render(<BuildBar label="x" total="41.5%" parts={[
      { label: "Broker shows", pct: 22, swatch: "var(--accent)" },
      { label: "Unvested grants", pct: 16.4, swatch: "var(--tone-warn)" },
      { label: "Through your funds", pct: 3.1, swatch: "var(--bars-warn-soft)" },
    ]} />);
    const segs = container.querySelectorAll(".barsBuildSeg");
    expect(segs.length).toBe(3);
    expect((segs[0] as HTMLElement).style.width).toBe("22%");
    expect((container.querySelector(".barsBuildTotal") as HTMLElement).style.left).toBe("41.5%");
    expect(screen.getByRole("img", { name: "x" })).toBeTruthy();
  });

  it("CompareBars scales every row to the largest", () => {
    const { container } = render(<CompareBars label="c" rows={[
      { label: "Sell today", value: "$4,210", amt: 4210, tone: "var(--tone-warn)" },
      { label: "In 47 days", value: "$3,180", amt: 3180, tone: "var(--accent)" },
    ]} />);
    const fills = container.querySelectorAll(".barsCmpFill") as NodeListOf<HTMLElement>;
    expect(fills[0].style.width).toBe("100%");
    expect(parseFloat(fills[1].style.width)).toBeCloseTo((3180 / 4210) * 100, 3);
  });

  it("EvidenceBar draws for and against in proportion, and no bar when there are no claims", () => {
    const { container, rerender } = render(<EvidenceBar lean="higher" claimsFor={14} claimsAgainst={9}>↑ higher</EvidenceBar>);
    expect((container.querySelector(".barsEvFor") as HTMLElement).style.flexGrow).toBe("14");
    expect((container.querySelector(".barsEvAgainst") as HTMLElement).style.flexGrow).toBe("9");
    rerender(<EvidenceBar lean="noted" claimsFor={0} claimsAgainst={0}>· noted</EvidenceBar>);
    expect(container.querySelector(".barsEvBar")).toBeNull();
  });
});
