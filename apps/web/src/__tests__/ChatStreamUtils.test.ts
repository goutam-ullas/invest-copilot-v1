import { describe, expect, it } from "vitest";
import { extractSuggestions, FIRST_RESPONSE_TIMEOUT_MS, matchesToolInvocation } from "@/lib/chatStreamUtils";

describe("chat stream reconciliation", () => {
  it("matches repeated tools by invocation id", () => {
    const first = { type: "tool_start", tool: "stress_test", toolId: "run_1" };
    const second = { type: "tool_start", tool: "stress_test", toolId: "run_2" };

    expect(matchesToolInvocation(first, "stress_test", "run_2")).toBe(false);
    expect(matchesToolInvocation(second, "stress_test", "run_2")).toBe(true);
  });

  it("limits generated next-step choices to two", () => {
    const parsed = extractSuggestions("Answer. [SUGGEST: First] [SUGGEST: Second] [SUGGEST: Third]");
    expect(parsed.cleanText).toBe("Answer.");
    expect(parsed.suggestions).toEqual(["First", "Second"]);
  });

  it("allows a cold model start before showing a fallback", () => {
    expect(FIRST_RESPONSE_TIMEOUT_MS).toBeGreaterThanOrEqual(45_000);
  });
});
