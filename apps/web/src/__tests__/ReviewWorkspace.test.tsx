import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const client = vi.hoisted(() => ({
  getWealthReviewWorkspace: vi.fn(),
  addWealthReviewItem: vi.fn(),
  updateWealthReviewItem: vi.fn(),
  createWealthReview: vi.fn(),
  saveWealthRelationship: vi.fn(),
  updateWealthReview: vi.fn(),
  addWealthProposal: vi.fn(),
  updateWealthProposal: vi.fn(),
  importDocumentContext: vi.fn(),
}));

vi.mock("@/lib/client", () => client);
vi.mock("@/providers/PostHogProvider", () => ({ trackEvent: vi.fn() }));

import { ReviewWorkspace } from "@/components/review/ReviewWorkspace";

const candidate = {
  id: "cluster:high-growth",
  type: "theme_cluster" as const,
  targetKind: "cluster" as const,
  action: "review_cluster" as const,
  actionLabel: "Review cluster",
  title: "High Growth · 43%",
  subtitle: "TSM, MSFT, NVDA",
  symbols: ["TSM", "MSFT", "NVDA"],
  symbol: null,
  weightPct: 43,
  dollarValue: 43_000,
  score: 100,
  reason: "Three holdings share the same growth exposure.",
  evidence: [],
};

function payload() {
  return {
    ok: true,
    relationship: {
      id: "rel_1",
      management_style: "advised",
      adviser_name: "Maya Chen",
      firm_name: "Northstar Wealth",
      adviser_email: null,
      base_currency: "USD",
      review_cadence: "quarterly",
      next_review_at: "2026-11-12",
      status: "active",
    },
    active_review: {
      id: "review_1",
      title: "November portfolio review",
      scheduled_for: "2026-11-12",
      status: "preparing",
      meeting_notes: null,
      outcome_summary: null,
      completed_at: null,
      updated_at: "2026-10-06",
    },
    followup_review: {
      id: "review_1",
      title: "November portfolio review",
      scheduled_for: "2026-11-12",
      status: "preparing",
      meeting_notes: null,
      outcome_summary: null,
      completed_at: null,
      updated_at: "2026-10-06",
    },
    items: [],
    proposals: [],
    recent_reviews: [],
    events: [],
    summary: { open_questions: 0, priorities: 0, open_commitments: 0, proposals: 0 },
  };
}

describe("ReviewWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    client.getWealthReviewWorkspace.mockResolvedValue(payload());
    client.addWealthReviewItem.mockResolvedValue({ ok: true, item: {} });
  });

  it("turns a ranked portfolio priority into an examinable meeting agenda item", async () => {
    const examine = vi.fn();
    render(<ReviewWorkspace candidates={[candidate]} onExamine={examine} />);

    expect(await screen.findByRole("heading", { name: "November portfolio review" })).toBeInTheDocument();
    expect(screen.getByText("With Maya Chen · Northstar Wealth")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Examine" }));
    expect(examine).toHaveBeenCalledWith(candidate);

    fireEvent.click(screen.getByRole("button", { name: "Add to agenda" }));
    await waitFor(() => expect(client.addWealthReviewItem).toHaveBeenCalledWith("review_1", expect.objectContaining({
      item_type: "priority",
      source_ref: "cluster:high-growth",
    })));
  });

  it("captures a question without forcing the user into an investment action", async () => {
    render(<ReviewWorkspace candidates={[candidate]} onExamine={vi.fn()} />);
    await screen.findByRole("heading", { name: "November portfolio review" });
    fireEvent.change(screen.getByLabelText("Question for the meeting"), { target: { value: "How was this exposure measured?" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(client.addWealthReviewItem).toHaveBeenCalledWith("review_1", expect.objectContaining({
      item_type: "question",
      title: "How was this exposure measured?",
    })));
  });
});
