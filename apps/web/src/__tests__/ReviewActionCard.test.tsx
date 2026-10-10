import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const client = vi.hoisted(() => ({
  addWealthReviewItem: vi.fn(),
  updateWealthReview: vi.fn(),
  updateWealthReviewItem: vi.fn(),
}));

vi.mock("@/lib/client", () => client);

import { ReviewActionCard } from "@/components/chat/ReviewActionCard";

describe("ReviewActionCard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    client.addWealthReviewItem.mockResolvedValue({ ok: true, item: {} });
  });

  it("requires confirmation before adding a review question", async () => {
    const user = userEvent.setup();
    render(<ReviewActionCard proposal={{
      type: "review_action_proposal",
      action: "add_question",
      review_id: "review_1",
      title: "What is the all-in fee?",
      reason: "The proposal does not state it.",
    }} />);

    expect(client.addWealthReviewItem).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Add to review questions" }));

    expect(client.addWealthReviewItem).toHaveBeenCalledWith("review_1", expect.objectContaining({
      item_type: "question",
      title: "What is the all-in fee?",
    }));
    expect(await screen.findByText("Saved to your review")).toBeInTheDocument();
  });
});
