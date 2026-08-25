/**
 * ErrorNote must always produce a string.
 *
 * The bug this guards, found when a local backend was down: the message was
 * resolved as `detail?.detail?.detail || detail?.detail || ...`, and every
 * engine in the transition flow returns structured failures shaped
 * `{ok: false, error, detail}`. So `detail.detail` resolved to an object,
 * React threw "Objects are not valid as a React child", and one backend error
 * took down the whole lab behind a generic boundary — hiding the very message
 * the backend had written to explain itself.
 */
import { describe, expect, it } from "vitest";
import { errorMessage as resolve } from "@/components/plan/shared";

describe("ErrorNote message resolution", () => {

  it("always returns a string", () => {
    const inputs = [
      undefined, null, "plain string", new Error("boom"),
      { detail: "flat detail" },
      { detail: { detail: "nested detail" } },
      { detail: { ok: false, error: "no_lots", detail: "Import your transactions." } },
      { detail: { ok: false, error: "nothing_classifiable" } },
      { message: "fetch failed" },
      { detail: { weird: { deeply: "nested" } } },
      { detail: [1, 2, 3] },
    ];
    for (const input of inputs) {
      const out = resolve(input);
      expect(typeof out, `not a string for ${JSON.stringify(input)}`).toBe("string");
      expect(out).not.toContain("[object Object]");
      expect(out.length).toBeGreaterThan(0);
    }
  });

  it("prefers the backend's own explanation over a generic fallback", () => {
    expect(resolve({ detail: { ok: false, error: "no_lots", detail: "Import your transactions." } }))
      .toBe("Import your transactions.");
    expect(resolve({ detail: { ok: false, error: "nothing_classifiable" } }))
      .toBe("nothing_classifiable");
  });

  it("falls back rather than rendering a structure it cannot read", () => {
    expect(resolve({ detail: { weird: { deeply: "nested" } } })).toBe("Something went wrong.");
  });
});
