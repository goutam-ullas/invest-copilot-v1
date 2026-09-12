/**
 * The occasion card and the Today block.
 *
 * The behaviours worth protecting are the ones that make the metric mean what
 * it says: every affordance resolves, the dismissal carries a reason, opening
 * is recorded separately from consulting, and "nothing needs you" renders as an
 * answer rather than an empty list.
 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { OccasionCard } from "@/components/occasions/OccasionCard";
import { TodayOccasions } from "@/components/occasions/TodayOccasions";

const getOccasions = vi.fn();
const getImpliedExpectations = vi.fn();
const getSymbolCase = vi.fn();
const markOccasionOpened = vi.fn();
const resolveOccasion = vi.fn();
const trackEvent = vi.fn();

vi.mock("@/lib/client", () => ({
  getOccasions: (...a: unknown[]) => getOccasions(...a),
  markOccasionOpened: (...a: unknown[]) => markOccasionOpened(...a),
  resolveOccasion: (...a: unknown[]) => resolveOccasion(...a),
  getImpliedExpectations: (...a: unknown[]) => getImpliedExpectations(...a),
  getSymbolCase: (...a: unknown[]) => getSymbolCase(...a),
}));
vi.mock("@/providers/PostHogProvider", () => ({
  trackEvent: (...a: unknown[]) => trackEvent(...a),
}));

const NVDA = {
  id: 7, symbol: "NVDA", kind: "price_move",
  headline: "NVDA is down 8.4% over 7d",
  exposure_pct: 29.3, materiality: 1.2,
  surfaced_at: "2026-08-31 08:00:00",
};

beforeEach(() => {
  getOccasions.mockReset(); markOccasionOpened.mockReset();
  resolveOccasion.mockReset(); trackEvent.mockReset();
  markOccasionOpened.mockResolvedValue(undefined);
  resolveOccasion.mockResolvedValue(undefined);
  getImpliedExpectations.mockReset(); getSymbolCase.mockReset();
  getImpliedExpectations.mockResolvedValue(null);
  getSymbolCase.mockResolvedValue(null);
});

describe("OccasionCard", () => {
  it("shows the exposure that put this card first", async () => {
    // A user should be able to see the ranking, not just obey it.
    render(<OccasionCard occasion={NVDA} />);
    expect(screen.getByText(/29% of your portfolio/)).toBeTruthy();
  });

  it("leads with what the price now REQUIRES, not just that it moved", () => {
    render(<OccasionCard occasion={NVDA} priceLine="The price now needs 22.1% a year, down from 26.4%." />);
    expect(screen.getByText(/needs 22\.1% a year/)).toBeTruthy();
  });

  it("offers a real question, never a 'learn more'", () => {
    render(<OccasionCard occasion={NVDA} question="does the capex cycle still support this?" />);
    expect(screen.getByText(/Ask: does the capex cycle still support this\?/)).toBeTruthy();
    expect(screen.queryByText(/learn more/i)).toBeNull();
  });

  it("resolves the occasion as 'unchanged' on a one-tap dismissal", async () => {
    // The cheapest honest capture there is: a dismissal WITH a reason.
    const onResolved = vi.fn();
    render(<OccasionCard occasion={NVDA} onResolved={onResolved} />);
    await userEvent.click(screen.getByText(/Nothing's changed for me/));
    expect(resolveOccasion).toHaveBeenCalledWith(7, "unchanged");
    expect(onResolved).toHaveBeenCalledWith(7);
  });

  it("marks opened AND resolves when the user goes to look", async () => {
    // Consultation requires both. Resolving without opening would score as
    // un-consulted; opening without resolving would leave the card live forever.
    render(<OccasionCard occasion={NVDA} onOpen={vi.fn()} />);
    await userEvent.click(screen.getByText(/Show me why/));
    expect(markOccasionOpened).toHaveBeenCalledWith(7);
    expect(resolveOccasion).toHaveBeenCalledWith(7, "adjusted");
  });

  it("routes the question to chat rather than to the page", async () => {
    const onAsk = vi.fn(); const onOpen = vi.fn();
    render(<OccasionCard occasion={NVDA} question="does capex hold?" onAsk={onAsk} onOpen={onOpen} />);
    await userEvent.click(screen.getByText(/Ask: does capex hold\?/));
    expect(onAsk).toHaveBeenCalledWith("NVDA", "does capex hold?");
    expect(onOpen).not.toHaveBeenCalled();
    expect(resolveOccasion).toHaveBeenCalledWith(7, "asked");
  });

  it("puts symbol and exposure on every event, or the metric cannot be weighted", async () => {
    render(<OccasionCard occasion={NVDA} onOpen={vi.fn()} />);
    await userEvent.click(screen.getByText(/Show me why/));
    const payloads = trackEvent.mock.calls.map((c) => c[1]);
    expect(payloads.length).toBeGreaterThan(0);
    payloads.forEach((p) => {
      expect(p.symbol).toBe("NVDA");
      expect(p.exposure_pct).toBe(29.3);
    });
  });
});

describe("TodayOccasions", () => {
  it("says nothing needs you, rather than rendering an empty slot", async () => {
    getOccasions.mockResolvedValue({ ok: true, occasions: [], cap: 3,
      nothing_needs_you: true, all_clear: true, nothing_examined: false,
      checked: [{ name: "holdings", ran: true, detail: "8 holdings" },
                { name: "policy_drift", ran: true, detail: "your mix vs your policy" }] });
    render(<TodayOccasions />);
    expect(await screen.findByText(/Nothing needs you today/)).toBeTruthy();
  });

  it("renders the occasions it is given and does not paginate", async () => {
    // A "show more" would quietly undo the cap the whole design rests on.
    getOccasions.mockResolvedValue({
      ok: true, cap: 3, nothing_needs_you: false,
      occasions: [NVDA, { ...NVDA, id: 8, symbol: "AAPL" }], checked: [],
    });
    render(<TodayOccasions />);
    await screen.findByText(/2 things on your money/);
    expect(screen.queryByText(/show more/i)).toBeNull();
  });

  it("emits occasion_surfaced so an unopened card differs from an unshown one", async () => {
    getOccasions.mockResolvedValue({ ok: true, cap: 3, nothing_needs_you: false, occasions: [NVDA], checked: [] });
    render(<TodayOccasions />);
    await waitFor(() =>
      expect(trackEvent).toHaveBeenCalledWith("occasion_surfaced",
        expect.objectContaining({ symbol: "NVDA", exposure_pct: 29.3 })),
    );
  });

  it("removes a card once it is resolved", async () => {
    getOccasions.mockResolvedValue({ ok: true, cap: 3, nothing_needs_you: false, occasions: [NVDA], checked: [] });
    render(<TodayOccasions />);
    await screen.findByText(/NVDA is down 8\.4%/);
    await userEvent.click(screen.getByText(/Nothing's changed for me/));
    await waitFor(() => expect(screen.queryByText(/NVDA is down 8\.4%/)).toBeNull());
  });
});

describe("OccasionCard — the card fills in its own analysis", () => {
  it("derives the price line from the inversion when the caller supplies none", async () => {
    // The card was shipped mounted WITHOUT this prop, so the distinctive half
    // of it — what today's price actually requires — never rendered. The card
    // now fetches its own rather than depending on a caller to remember.
    getImpliedExpectations.mockResolvedValue({
      symbol: "NVDA", invertible: true, implied_5y_cagr: 0.221,
      own_history: { required_vs_own_ratio: 0.32, reading: "undemanding" },
    });
    render(<OccasionCard occasion={NVDA} />);
    expect(await screen.findByText(/has to grow revenue 22\.1% a year for five years/))
      .toBeTruthy();
    expect(screen.getByText(/0\.3× its own pace\./)).toBeTruthy();                       // the ratio, no reading word
  });

  it("derives the Ask affordance from the case's suggested questions", async () => {
    getSymbolCase.mockResolvedValue({
      ok: true, suggested_questions: ["How much of the case rests on datacenter growth?"],
    });
    render(<OccasionCard occasion={NVDA} />);
    expect(await screen.findByText(/Ask: How much of the case rests on datacenter growth\?/))
      .toBeTruthy();
  });

  it("still stands when neither is available", async () => {
    // A name with no inversion and no case must not produce a broken card.
    getImpliedExpectations.mockResolvedValue(null);
    getSymbolCase.mockResolvedValue(null);
    render(<OccasionCard occasion={NVDA} />);
    expect(await screen.findByText(/NVDA is down 8\.4%/)).toBeTruthy();
    expect(screen.getByText(/Nothing's changed for me/)).toBeTruthy();
  });

  it("does not refetch when the caller already supplied both", async () => {
    render(<OccasionCard occasion={NVDA} priceLine="given line" question="given q" />);
    expect(await screen.findByText("given line")).toBeTruthy();
    expect(getImpliedExpectations).not.toHaveBeenCalled();
  });
});

describe("Today — the audited all-clear", () => {
  it("NAMES what it checked when nothing needs you", async () => {
    // The property the older policy engine had and mine did not. Without it,
    // "nothing needs you" and "we looked at nothing" are the same sentence.
    getOccasions.mockResolvedValue({
      ok: true, occasions: [], cap: 3, all_clear: true, nothing_examined: false,
      checked: [{ name: "holdings", ran: true, detail: "8 holdings" },
                { name: "policy_drift", ran: true, detail: "your mix vs your policy" }],
    });
    render(<TodayOccasions />);
    expect(await screen.findByText(/Nothing needs you today/)).toBeTruthy();
    expect(screen.getByText(/8 holdings · your mix vs your policy/)).toBeTruthy();
  });

  it("refuses to call it an all-clear when nothing ran", async () => {
    getOccasions.mockResolvedValue({
      ok: true, occasions: [], cap: 3, all_clear: false, nothing_examined: true,
      checked: [{ name: "holdings", ran: false, reason: "engine down" }],
    });
    render(<TodayOccasions />);
    expect(await screen.findByText(/couldn't check your holdings/i)).toBeTruthy();
    expect(screen.getByText(/not an all-clear/)).toBeTruthy();
    expect(screen.queryByText(/Nothing needs you today/)).toBeNull();
  });

  it("omits the dismiss button on a portfolio card", async () => {
    // A policy card is computed per request and clears when the drift clears.
    // "Nothing's changed for me" on it would be a button that cannot do what
    // it says.
    getOccasions.mockResolvedValue({
      ok: true, cap: 3, checked: [], occasions: [{
        id: "policy:tech", altitude: "portfolio", symbol: "tech",
        kind: "policy_drift", headline: "Tech is 78% of your portfolio",
        exposure_pct: 78, materiality: 2,
      }],
    });
    render(<TodayOccasions />);
    await screen.findByText(/Tech is 78%/);
    expect(screen.queryByText(/Nothing's changed for me/)).toBeNull();
    expect(screen.getByText(/Show me why/)).toBeTruthy();
  });
});
