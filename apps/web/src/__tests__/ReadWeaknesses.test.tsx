/** The read audit's flags on the model card (2026-09-13). */
import React from "react";
import { describe, it, expect, vi } from "vitest";

vi.mock("@/lib/client", () => ({
  getDriverConsultation: vi.fn(), repriceDrivers: vi.fn(), recordExaminedConviction: vi.fn(),
  getDriverFrontier: vi.fn().mockResolvedValue({ ok: false }), getDriverHistory: vi.fn().mockResolvedValue({ ok: false }),
  getWatchSeries: vi.fn(), recordWatchPrint: vi.fn(), recordVendorClaim: vi.fn(),
}));
vi.mock("@/providers/AuthProvider", () => ({ useAuth: () => ({ isDemoSession: false }) }));
import { render, screen } from "@testing-library/react";
import { ReadWeaknesses } from "@/components/symbol/consult/blocks";

describe("ReadWeaknesses", () => {
  it("lists the findings with their severity, serious ones first", () => {
    render(<ReadWeaknesses audit={{ n_high: 1, n_medium: 1, flags: [
      { code: "stale_print", severity: "high", driver_id: "mobility_growth", text: "Mobility revenue: the trend starts from a print for 2025-12-31, 2 quarters behind the newest reported period (2026-06-30)." },
      { code: "broken_shock", severity: "medium", driver_id: "operating_margin", text: "GAAP operating margin: the shock is 35 points from the whole history; the history spans a regime break." }] }} />);
    const box = screen.getByTestId("read-weaknesses");
    expect(box.textContent).toContain("2 findings, 1 serious");
    const items = box.querySelectorAll("li");
    expect(items.length).toBe(2);
    expect(items[0].getAttribute("data-code")).toBe("stale_print");
    expect(items[0].querySelector("[aria-label='high']")).toBeTruthy();
  });

  it("says so when the checks find nothing, and renders nothing without an audit", () => {
    const { unmount } = render(<ReadWeaknesses audit={{ n_high: 0, n_medium: 0, flags: [] }} />);
    expect(screen.getByTestId("read-weaknesses").textContent).toContain("Nothing the checks can see");
    unmount();
    const { container } = render(<ReadWeaknesses audit={undefined} />);
    expect(container.textContent).toBe("");
  });

  it("shows the critic's findings with their fixes when a critique is stored", () => {
    render(<ReadWeaknesses audit={{ n_high: 0, n_medium: 0, flags: [], critic: { ok: true, critiqued_at: "2026-09-13T10:00:00Z", read_summary: "The read leans on an annual print.",
      findings: [{ code: "wrong_lever", severity: "high", driver_id: "operating_margin", text: "The headline is the margin; the business is being decided on the take rate.", fix: "Lead with the mobility take rate." }] } }} />);
    const box = screen.getByTestId("critic-findings");
    expect(box.textContent).toContain("being decided on the take rate");
    expect(box.textContent).toContain("Fix: Lead with the mobility take rate.");
    expect(box.querySelector("li")!.getAttribute("data-code")).toBe("wrong_lever");
  });
});
