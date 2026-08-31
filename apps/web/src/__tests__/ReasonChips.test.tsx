/**
 * Capture without composition.
 *
 * The blank box is what turned an authored-conviction metric into a journaling
 * metric. These tests hold the properties that make selection a real
 * replacement rather than a lossy one: the chips are specific, they are
 * direction-aware, they stay machine-readable, and free text remains possible
 * without ever being required.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ReasonChips, buildChips, chipsToReason } from "@/components/symbol/hero/ReasonChips";

const SRC = {
  drivers: [
    { name: "datacenter growth", direction: "up", maps_to: "base_growth" },
    { name: "custom silicon displacement", direction: "down", maps_to: "margin_y5" },
  ],
  streetAssumption: "the discount rate",
};

describe("buildChips", () => {
  it("reads a favourable driver as a reason FOR when holding", () => {
    const c = buildChips(SRC, "hold");
    expect(c[0].label).toBe("datacenter growth holds");
  });

  it("reads an adverse driver as something you are betting AGAINST", () => {
    const c = buildChips(SRC, "hold");
    expect(c[1].label).toMatch(/I disagree — custom silicon displacement won't bite/);
  });

  it("FLIPS with the direction of the call", () => {
    // Holding because growth holds and trimming because it does not are
    // opposite claims. Offering the same chip for both would record two
    // opposite convictions identically — and calibration would then score
    // them as agreeing.
    const hold = buildChips(SRC, "hold")[0].label;
    const trim = buildChips(SRC, "trim")[0].label;
    expect(hold).not.toBe(trim);
    expect(trim).toMatch(/I disagree/);
  });

  it("keeps the model input, so a reason can become a monitorable condition", () => {
    expect(buildChips(SRC, "hold")[0].maps_to).toBe("base_growth");
  });

  it("offers the street disagreement as a reason in its own right", () => {
    expect(buildChips(SRC, "hold").some((c) => c.label.includes("the street is wrong on the discount rate"))).toBe(true);
  });

  it("caps the list, because a wall of chips is a blank box with extra steps", () => {
    const many = { drivers: Array.from({ length: 12 }, (_, i) => ({ name: `d${i}`, direction: "up" })) };
    expect(buildChips(many, "hold").length).toBeLessThanOrEqual(6);
  });

  it("returns nothing when there is no analysis behind the symbol", () => {
    // Those mounts must fall back to free text rather than showing an empty
    // chip row and no way through.
    expect(buildChips({}, "hold")).toEqual([]);
  });
});

describe("chipsToReason", () => {
  it("composes a readable sentence from taps alone", () => {
    const chips = buildChips(SRC, "hold");
    const r = chipsToReason(chips, [chips[0].id, chips[1].id]);
    expect(r).toBe("datacenter growth holds; I disagree — custom silicon displacement won't bite");
  });

  it("appends free text when there is any, without requiring it", () => {
    const chips = buildChips(SRC, "hold");
    expect(chipsToReason(chips, [chips[0].id], "and I like the buyback"))
      .toBe("datacenter growth holds; and I like the buyback");
    expect(chipsToReason(chips, [chips[0].id], "   ")).toBe("datacenter growth holds");
  });

  it("is empty when nothing is chosen, so submit stays gated on SOMETHING", () => {
    // A conviction with no reason at all is the hollow record the anti-hollow
    // guard existed to prevent. Selection replaces writing; it does not
    // replace having a reason.
    expect(chipsToReason(buildChips(SRC, "hold"), [])).toBe("");
  });
});

describe("ReasonChips", () => {
  it("toggles on and off and reports pressed state to assistive tech", async () => {
    const onToggle = vi.fn();
    const chips = buildChips(SRC, "hold");
    render(<ReasonChips chips={chips} selected={[chips[0].id]} onToggle={onToggle} />);
    const first = screen.getByText("datacenter growth holds");
    expect(first.getAttribute("aria-pressed")).toBe("true");
    await userEvent.click(first);
    expect(onToggle).toHaveBeenCalledWith(chips[0].id);
  });
});
