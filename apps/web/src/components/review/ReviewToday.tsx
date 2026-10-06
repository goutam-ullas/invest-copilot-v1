"use client";

import React from "react";
import { getWealthReviewToday, type WealthReviewToday } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";


export function ReviewToday() {
  const [state, setState] = React.useState<WealthReviewToday | null>(null);

  React.useEffect(() => {
    let alive = true;
    getWealthReviewToday().then((value) => { if (alive) setState(value); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  if (!state || state.all_clear) return null;
  const hasCommitments = state.commitments.length > 0;
  const destination = hasCommitments ? "#decisions/monitor" : "#review";

  return (
    <section className="reviewToday" aria-labelledby="review-today-title">
      <div className="reviewTodayHead">
        <div>
          <span>From your review record</span>
          <h2 id="review-today-title">{state.headline}</h2>
        </div>
        <button type="button" onClick={() => {
          trackEvent("wealth_review_today_opened", {
            commitments: state.commitments.length,
            proposals: state.unresolved_proposals.length,
            days_until_review: state.days_until_review,
          });
          window.location.hash = destination;
        }}>{hasCommitments ? "Open follow-up" : "Open review"}</button>
      </div>
      <div className="reviewTodayItems">
        {state.days_until_review != null && state.days_until_review >= 0 && state.days_until_review <= 30 && (
          <span>{state.days_until_review === 0 ? "Review is today" : `${state.days_until_review} days until the review`}</span>
        )}
        {state.commitments.slice(0, 2).map((item) => <span key={item.id}>{item.owner_role === "adviser" ? "Adviser" : item.owner_role === "shared" ? "Shared" : "You"}: {item.title}</span>)}
        {state.unresolved_proposals.slice(0, 1).map((proposal) => <span key={proposal.id}>{proposal.title}: source details still need review</span>)}
      </div>
    </section>
  );
}
