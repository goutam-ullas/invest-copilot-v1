import { describe, expect, it } from "vitest";
import { fallbackMessageForContext } from "@/lib/chatFallback";

describe("analyst fallback copy", () => {
  it("keeps Plan failures grounded in the computed decision brief", () => {
    const message = fallbackMessageForContext({ screen: "strategy" });
    expect(message).toContain("live decision brief");
    expect(message).toContain("decision scope");
    expect(message).not.toContain("unexpected error");
  });

  it("does not manufacture a company answer after a failed stream", () => {
    const message = fallbackMessageForContext({ currentSymbol: "META" });
    expect(message).toContain("META");
    expect(message).toContain("have not filled the gap with a generic answer");
  });
});
