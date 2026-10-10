import type { WealthReviewWorkspace } from "@/lib/client";

export type ReviewAssistantItem = {
  id: string;
  type: "priority" | "question" | "note" | "commitment";
  title: string;
  detail?: string | null;
  owner: "client" | "adviser" | "shared";
  status: "open" | "discussed" | "done" | "deferred";
  dueAt?: string | null;
  sourceRef?: string | null;
};

export type ReviewAssistantProposal = {
  id: string;
  title: string;
  status: "draft" | "ready" | "discussed" | "accepted" | "declined";
  verificationStatus: "review_required" | "verified" | "incomplete";
  unresolved?: string | null;
  sourceFilename?: string | null;
  sourceExcerpt?: string | null;
  updatedAt?: string | null;
};

export type ReviewAssistantContext = {
  version: 1;
  mode: "prepare" | "followup";
  reviewId: string;
  title: string;
  scheduledFor?: string | null;
  status: "preparing" | "ready" | "held" | "complete" | "cancelled";
  adviserName?: string | null;
  firmName?: string | null;
  meetingNotes?: string | null;
  outcomeSummary?: string | null;
  summary: {
    priorities: number;
    openQuestions: number;
    openCommitments: number;
    proposals: number;
  };
  items: ReviewAssistantItem[];
  proposals: ReviewAssistantProposal[];
  updatedAt?: string | null;
};

function cleanText(value: unknown, max: number): string | null {
  return typeof value === "string" && value.trim() ? value.trim().slice(0, max) : null;
}

export function buildReviewAssistantContext(
  workspace: WealthReviewWorkspace | null,
  mode: "prepare" | "followup",
): ReviewAssistantContext | null {
  const review = mode === "followup"
    ? workspace?.followup_review ?? workspace?.active_review
    : workspace?.active_review;
  if (!review) return null;

  return {
    version: 1,
    mode,
    reviewId: review.id,
    title: cleanText(review.title, 180) ?? "Wealth review",
    scheduledFor: cleanText(review.scheduled_for, 40),
    status: review.status,
    adviserName: cleanText(workspace?.relationship?.adviser_name, 120),
    firmName: cleanText(workspace?.relationship?.firm_name, 160),
    meetingNotes: cleanText(review.meeting_notes, 2500),
    outcomeSummary: cleanText(review.outcome_summary, 1200),
    summary: {
      priorities: Math.max(0, Number(workspace?.summary?.priorities) || 0),
      openQuestions: Math.max(0, Number(workspace?.summary?.open_questions) || 0),
      openCommitments: Math.max(0, Number(workspace?.summary?.open_commitments) || 0),
      proposals: Math.max(0, Number(workspace?.summary?.proposals) || 0),
    },
    items: (workspace?.items ?? []).slice(0, 40).map((item) => ({
      id: item.id,
      type: item.item_type,
      title: cleanText(item.title, 240) ?? "Untitled item",
      detail: cleanText(item.detail, 800),
      owner: item.owner_role,
      status: item.status,
      dueAt: cleanText(item.due_at, 40),
      sourceRef: cleanText(item.source_ref, 240),
    })),
    proposals: (workspace?.proposals ?? []).slice(0, 12).map((proposal) => ({
      id: proposal.id,
      title: cleanText(proposal.title, 240) ?? "Adviser proposal",
      status: proposal.status,
      verificationStatus: proposal.extraction_status,
      unresolved: cleanText(proposal.unresolved_notes, 1200),
      sourceFilename: cleanText(proposal.source_filename, 240),
      sourceExcerpt: cleanText(proposal.source_text, 2200),
      updatedAt: cleanText(proposal.updated_at, 40),
    })),
    updatedAt: cleanText(review.updated_at, 40),
  };
}

export function reviewContextSummary(context: ReviewAssistantContext | null | undefined): string | null {
  if (!context) return null;
  const open = context.summary.openQuestions + context.summary.openCommitments;
  if (context.mode === "followup") {
    return open > 0 ? `${context.title} · ${open} open follow-up${open === 1 ? "" : "s"}` : `${context.title} · follow-up clear`;
  }
  return context.summary.openQuestions > 0
    ? `${context.title} · ${context.summary.openQuestions} open question${context.summary.openQuestions === 1 ? "" : "s"}`
    : `${context.title} · agenda ready`;
}
