"use client";

import React from "react";
import { trackEvent } from "@/providers/PostHogProvider";

type InsightFeedbackValue = "useful" | "obvious" | "wrong";

export function InsightFeedback({
  insightId,
  surface,
  score,
}: {
  insightId: string;
  surface: "portfolio" | "decisions" | "research" | "watch";
  score?: number;
}) {
  const [selected, setSelected] = React.useState<InsightFeedbackValue | null>(null);
  const options: Array<{ value: InsightFeedbackValue; label: string }> = [
    { value: "useful", label: "Useful" },
    { value: "obvious", label: "Obvious" },
    { value: "wrong", label: "Wrong" },
  ];

  return (
    <div className="insightFeedback" aria-label="Rate this insight" data-insight-id={insightId}>
      <span>Was this new?</span>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={selected === option.value}
          onClick={() => {
            setSelected(option.value);
            try {
              trackEvent("insight_feedback", {
                surface,
                rating: option.value,
                score_band: score == null ? "unknown" : score >= 80 ? "high" : score >= 55 ? "medium" : "low",
              });
            } catch {
              /* analytics must never block the product */
            }
          }}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
