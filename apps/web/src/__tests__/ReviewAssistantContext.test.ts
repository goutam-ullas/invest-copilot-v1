import { describe, expect, it } from "vitest";
import { buildReviewAssistantContext, reviewContextSummary } from "@/lib/reviewAssistantContext";

describe("review assistant context", () => {
  it("builds a bounded context from the active review workspace", () => {
    const context = buildReviewAssistantContext({
      ok: true,
      relationship: {
        id: "relationship_1",
        management_style: "advised",
        adviser_name: "Maya",
        firm_name: "Northstar",
        adviser_email: null,
        base_currency: "USD",
        review_cadence: "quarterly",
        next_review_at: "2026-10-22",
        status: "active",
      },
      active_review: {
        id: "review_1",
        title: "October portfolio review",
        scheduled_for: "2026-10-22",
        status: "preparing",
        meeting_notes: "Ask about fees.",
        outcome_summary: null,
        completed_at: null,
        updated_at: "2026-10-09T08:00:00Z",
      },
      followup_review: null,
      items: [{
        id: "question_1",
        review_id: "review_1",
        item_type: "question",
        title: "What is the all-in fee?",
        detail: null,
        source_ref: "proposal_1",
        owner_role: "adviser",
        status: "open",
        sort_order: 0,
        due_at: null,
        created_at: "2026-10-09T08:00:00Z",
      }],
      proposals: [{
        id: "proposal_1",
        review_id: "review_1",
        title: "Growth allocation proposal",
        source_filename: "proposal.pdf",
        source_format: "pdf",
        source_text: "Move 10% into the growth mandate.",
        extraction_status: "review_required",
        unresolved_notes: "Fee and tax impact are missing.",
        status: "ready",
        updated_at: "2026-10-09T08:00:00Z",
      }],
      recent_reviews: [],
      events: [],
      summary: { open_questions: 1, priorities: 0, open_commitments: 0, proposals: 1 },
    }, "prepare");

    expect(context?.reviewId).toBe("review_1");
    expect(context?.adviserName).toBe("Maya");
    expect(context?.items[0].id).toBe("question_1");
    expect(context?.proposals[0].verificationStatus).toBe("review_required");
    expect(reviewContextSummary(context)).toBe("October portfolio review · 1 open question");
  });
});
