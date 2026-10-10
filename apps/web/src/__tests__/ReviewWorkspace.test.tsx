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
vi.mock("@/providers/AuthProvider", () => ({ useAuth: () => ({ displayCurrency: "EUR" }) }));
vi.mock("@/providers/PostHogProvider", () => ({ trackEvent: vi.fn() }));

import { ReviewWorkspace } from "@/components/review/ReviewWorkspace";

const candidate = {
  id: "cluster:growth-style",
  type: "theme_cluster" as const,
  targetKind: "cluster" as const,
  action: "review_cluster" as const,
  actionLabel: "Review cluster",
  title: "Growth style · 44%",
  subtitle: "TSM, MSFT, NVDA",
  symbols: ["TSM", "MSFT", "NVDA"],
  symbol: null,
  weightPct: 44,
  dollarValue: 44_000,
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
    client.updateWealthProposal.mockResolvedValue({ ok: true, proposal: {} });
    client.updateWealthReview.mockResolvedValue({ ok: true, review: {} });
  });

  it("turns a ranked portfolio priority into an examinable meeting agenda item", async () => {
    const examine = vi.fn();
    render(<ReviewWorkspace candidates={[candidate]} onExamine={examine} />);

    expect(await screen.findByRole("heading", { name: "November portfolio review" })).toBeInTheDocument();
    expect(screen.getByText("With Maya Chen · Northstar Wealth")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Examine" }));
    expect(examine).toHaveBeenCalledWith(candidate);

    fireEvent.click(screen.getByRole("button", { name: "Add to review" }));
    await waitFor(() => expect(client.addWealthReviewItem).toHaveBeenCalledWith("review_1", expect.objectContaining({
      item_type: "priority",
      source_ref: "cluster:growth-style",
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

  it("publishes the active review as structured assistant context", async () => {
    const onContext = vi.fn();
    render(<ReviewWorkspace candidates={[candidate]} onExamine={vi.fn()} onAssistantContextChange={onContext} />);

    await screen.findByRole("heading", { name: "November portfolio review" });
    await waitFor(() => expect(onContext).toHaveBeenCalledWith(expect.objectContaining({
      reviewId: "review_1",
      adviserName: "Maya Chen",
      mode: "prepare",
    })));
  });

  it("does not offer a dead Examine action for a priority that no longer resolves", async () => {
    client.getWealthReviewWorkspace.mockResolvedValue({
      ...payload(),
      items: [{
        id: "stale_priority",
        review_id: "review_1",
        item_type: "priority",
        title: "Old cluster",
        detail: "This priority came from an older portfolio snapshot.",
        source_ref: "cluster:old-growth",
        owner_role: "client",
        status: "open",
        sort_order: 0,
        due_at: null,
        created_at: "2026-10-01",
      }],
      summary: { open_questions: 0, priorities: 1, open_commitments: 0, proposals: 0 },
    });

    render(<ReviewWorkspace candidates={[candidate]} onExamine={vi.fn()} />);

    expect(await screen.findByText("Priority changed")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Examine" })).toHaveLength(1);
  });

  it("keeps authored text when saving a question fails", async () => {
    client.addWealthReviewItem.mockRejectedValueOnce(new Error("offline"));
    render(<ReviewWorkspace candidates={[candidate]} onExamine={vi.fn()} />);
    const input = await screen.findByLabelText("Question for the meeting");
    fireEvent.change(input, { target: { value: "Keep this question" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("offline");
    expect(input).toHaveValue("Keep this question");
  });

  it("verifies proposal text without silently clearing unresolved inputs", async () => {
    client.getWealthReviewWorkspace.mockResolvedValue({
      ...payload(),
      proposals: [{
        id: "proposal_1",
        review_id: "review_1",
        title: "Manager proposal",
        source_filename: "proposal.docx",
        source_format: "docx",
        source_text: "Reduce growth exposure.",
        extraction_status: "review_required",
        unresolved_notes: "Confirm fees and tax lots.",
        status: "draft",
        updated_at: "2026-10-07",
      }],
      summary: { open_questions: 0, priorities: 0, open_commitments: 0, proposals: 1 },
    });
    render(<ReviewWorkspace candidates={[candidate]} onExamine={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: "Confirm source text" }));
    await waitFor(() => expect(client.updateWealthProposal).toHaveBeenCalledWith("proposal_1", {
      extraction_status: "verified",
      status: "draft",
    }));
  });

  it("requires the agenda to be resolved before completing a review", async () => {
    client.getWealthReviewWorkspace.mockResolvedValue({
      ...payload(),
      items: [{
        id: "question_1",
        review_id: "review_1",
        item_type: "question",
        title: "What are the total fees?",
        detail: null,
        source_ref: null,
        owner_role: "client",
        status: "open",
        sort_order: 0,
        due_at: null,
        created_at: "2026-10-01",
      }],
      summary: { open_questions: 1, priorities: 0, open_commitments: 0, proposals: 0 },
    });
    render(<ReviewWorkspace candidates={[candidate]} onExamine={vi.fn()} />);
    fireEvent.change(await screen.findByPlaceholderText("What did you agree, defer, or decide not to change?"), { target: { value: "Keep the portfolio." } });

    expect(screen.getByRole("button", { name: "Save review and follow-up" })).toBeDisabled();
    expect(screen.getByText(/Discuss or defer 1 agenda item/)).toBeInTheDocument();
  });
});
