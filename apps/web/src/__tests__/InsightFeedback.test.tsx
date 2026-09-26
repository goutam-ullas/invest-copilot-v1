import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { trackEvent } = vi.hoisted(() => ({ trackEvent: vi.fn() }));

vi.mock("@/providers/PostHogProvider", () => ({ trackEvent }));

import { InsightFeedback } from "@/components/insights/InsightFeedback";

describe("InsightFeedback", () => {
  beforeEach(() => trackEvent.mockClear());

  it("captures usefulness without sending a ticker-bearing insight id", () => {
    render(<InsightFeedback insightId="decision:META:trim:0.1" surface="decisions" score={88} />);

    fireEvent.click(screen.getByRole("button", { name: "Obvious" }));

    expect(trackEvent).toHaveBeenCalledWith("insight_feedback", {
      surface: "decisions",
      rating: "obvious",
      score_band: "high",
    });
    expect(JSON.stringify(trackEvent.mock.calls)).not.toContain("META");
  });
});
