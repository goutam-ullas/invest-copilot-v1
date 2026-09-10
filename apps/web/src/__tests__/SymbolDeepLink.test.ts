/** /symbol/<TICKER> is the shareable link to a read; it lands on the hash route. */
import { describe, it, expect, vi } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

vi.mock("next/navigation", () => ({ redirect: vi.fn() }));

describe("symbol deep link", () => {
  it("upper-cases and sanitises the ticker into the hash route", async () => {
    const { symbolHash } = await import("@/app/symbol/[ticker]/page");
    expect(symbolHash("nvda")).toBe("/#symbol/NVDA");
    expect(symbolHash("brk.b")).toBe("/#symbol/BRK.B");
    expect(symbolHash("../evil<script>")).toBe("/#symbol/EVILSCRIPT");
    expect(symbolHash("")).toBe("/");
  });

  it("the page redirects with next/navigation", async () => {
    const nav = await import("next/navigation");
    const mod = await import("@/app/symbol/[ticker]/page");
    await mod.default({ params: Promise.resolve({ ticker: "msft" }) });
    expect(nav.redirect).toHaveBeenCalledWith("/#symbol/MSFT");
  });

  it("the privacy policy no longer names a connector the site does not use", () => {
    const src = readFileSync(join(__dirname, "..", "app", "privacy", "page.tsx"), "utf8");
    expect(src).not.toMatch(/Plaid|Schwab OAuth/);
    expect(src).toContain("BROKER_CONNECT_SENTENCE");
  });
});
