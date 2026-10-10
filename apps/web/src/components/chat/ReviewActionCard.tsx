"use client";

import { useState } from "react";
import { Check, LoaderCircle } from "lucide-react";
import {
  addWealthReviewItem,
  updateWealthReview,
  updateWealthReviewItem,
} from "@/lib/client";

type ReviewAction =
  | "add_question"
  | "add_priority"
  | "add_commitment"
  | "add_note"
  | "mark_item_discussed"
  | "mark_item_deferred"
  | "mark_item_done"
  | "record_outcome";

export type ReviewActionProposal = {
  type?: "review_action_proposal";
  action?: ReviewAction;
  review_id?: string;
  item_id?: string;
  title?: string;
  detail?: string;
  owner_role?: "client" | "adviser" | "shared";
  due_at?: string;
  outcome_summary?: string;
  reason?: string;
};

const ACTION_LABELS: Record<ReviewAction, string> = {
  add_question: "Add to review questions",
  add_priority: "Add to review priorities",
  add_commitment: "Add follow-up",
  add_note: "Add review note",
  mark_item_discussed: "Mark discussed",
  mark_item_deferred: "Defer this item",
  mark_item_done: "Mark complete",
  record_outcome: "Save review outcome",
};

export function ReviewActionCard({ proposal }: { proposal: ReviewActionProposal }) {
  const [state, setState] = useState<"ready" | "saving" | "saved" | "dismissed" | "error">("ready");
  const action = proposal.action;
  if (!action || !proposal.review_id) return null;

  const confirm = async () => {
    setState("saving");
    try {
      if (action === "add_question" || action === "add_priority" || action === "add_commitment" || action === "add_note") {
        const itemType = action.replace("add_", "") as "question" | "priority" | "commitment" | "note";
        await addWealthReviewItem(proposal.review_id!, {
          item_type: itemType,
          title: proposal.title?.trim() || "Review follow-up",
          detail: proposal.detail?.trim() || null,
          owner_role: proposal.owner_role || (itemType === "commitment" ? "shared" : "client"),
          due_at: proposal.due_at || null,
        });
      } else if (action === "record_outcome") {
        await updateWealthReview(proposal.review_id!, {
          outcome_summary: proposal.outcome_summary?.trim() || proposal.detail?.trim() || proposal.title?.trim() || "",
        });
      } else {
        if (!proposal.item_id) throw new Error("This review item is no longer available.");
        const status = action === "mark_item_discussed"
          ? "discussed"
          : action === "mark_item_deferred" ? "deferred" : "done";
        await updateWealthReviewItem(proposal.item_id, { status });
      }
      setState("saved");
      window.dispatchEvent(new CustomEvent("wealth-review-updated"));
    } catch {
      setState("error");
    }
  };

  if (state === "dismissed") return null;

  return (
    <div
      aria-live="polite"
      style={{
        display: "grid",
        gap: 10,
        padding: 12,
        border: "1px solid var(--border)",
        borderRadius: 8,
        background: "var(--surface, var(--panel))",
      }}
    >
      <div style={{ display: "grid", gap: 3 }}>
        <strong style={{ color: "var(--text)", fontSize: "0.82rem" }}>
          {state === "saved" ? "Saved to your review" : ACTION_LABELS[action]}
        </strong>
        {(proposal.title || proposal.outcome_summary) && (
          <span style={{ color: "var(--text-2)", fontSize: "0.78rem", lineHeight: 1.45 }}>
            {proposal.title || proposal.outcome_summary}
          </span>
        )}
        {proposal.reason && state !== "saved" && (
          <span style={{ color: "var(--muted)", fontSize: "0.72rem", lineHeight: 1.4 }}>
            {proposal.reason}
          </span>
        )}
      </div>

      {state === "error" && (
        <span role="alert" style={{ color: "var(--tone-bad)", fontSize: "0.74rem" }}>
          That did not save. Your review was not changed.
        </span>
      )}

      {state === "saved" ? (
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6, color: "var(--text-2)", fontSize: "0.74rem" }}>
          <Check size={14} aria-hidden /> Review workspace updated
        </span>
      ) : (
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            onClick={() => void confirm()}
            disabled={state === "saving"}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 7,
              minHeight: 34,
              padding: "0 12px",
              border: "1px solid var(--text)",
              borderRadius: 6,
              background: "var(--text)",
              color: "var(--bg)",
              font: "inherit",
              fontSize: "0.76rem",
              fontWeight: 700,
              cursor: state === "saving" ? "wait" : "pointer",
            }}
          >
            {state === "saving" && <LoaderCircle size={14} className="spin" aria-hidden />}
            {state === "error" ? "Try again" : ACTION_LABELS[action]}
          </button>
          <button
            type="button"
            onClick={() => setState("dismissed")}
            disabled={state === "saving"}
            style={{
              minHeight: 34,
              padding: "0 10px",
              border: 0,
              background: "transparent",
              color: "var(--text-2)",
              font: "inherit",
              fontSize: "0.76rem",
              fontWeight: 650,
              cursor: "pointer",
            }}
          >
            Not now
          </button>
        </div>
      )}
    </div>
  );
}
