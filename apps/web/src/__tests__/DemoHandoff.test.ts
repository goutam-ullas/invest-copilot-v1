import { describe, expect, it } from "vitest";
import { clearDemoHandoff, DEMO_HANDOFF_KEY, readDemoHandoff } from "@/lib/demoHandoff";

function storage(initial?: string) {
  let value = initial ?? null;
  return {
    getItem: () => value,
    removeItem: () => { value = null; },
    value: () => value,
  };
}

describe("demo handoff", () => {
  it("keeps a recent handoff long enough to finish signup", () => {
    const s = storage(JSON.stringify({ source: "top_nav", surface: "strategy", createdAt: new Date().toISOString() }));
    expect(readDemoHandoff(s as any)).toMatchObject({ source: "top_nav", surface: "strategy" });
    clearDemoHandoff(s as any);
    expect(s.value()).toBeNull();
  });

  it("drops stale handoffs", () => {
    const old = new Date(Date.now() - 8 * 24 * 60 * 60 * 1000).toISOString();
    const s = storage(JSON.stringify({ source: "app_rail", surface: "portfolio", createdAt: old }));
    expect(readDemoHandoff(s as any)).toBeNull();
    expect(DEMO_HANDOFF_KEY).toContain("demo_handoff");
  });
});
