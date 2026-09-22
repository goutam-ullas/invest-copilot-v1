import { describe, it, expect, vi } from "vitest";
import { render } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { EmptyState } from "@/components/chat/EmptyState";

vi.mock("@/lib/client", () => ({ portfolioImportCsv: vi.fn() }));

/**
 * The copilot's opener — its title and its big cards — is meant to differ by
 * tab. `buildCards` dispatches on `screen` and ends in a generic
 * "Ask Dawo anything" fallback, so a tab with no case of its own does not
 * fail: it silently serves the default. That is what happened to Strategy,
 * which shipped as a new tab and inherited "Crash-test my portfolio" and
 * "Find new stocks" — cards the surface cannot act on.
 *
 * A fallback that is never reached in normal use is indistinguishable from a
 * missing case, which is precisely why this needs asserting rather than
 * eyeballing.
 */
const GENERIC = "Ask Dawo anything";

/** The rail: Today · Portfolio · Positions · Strategy · Ideas. */
const RAIL_SCREENS = [
  "updates", "portfolio", "positions", "strategy", "opportunities",
] as const;

const HOLDINGS = [
  { symbol: "NVDA", weight: 0.29, sector: "Technology" },
  { symbol: "META", weight: 0.23, sector: "Technology" },
];

/** What CopilotPanel actually passes much of the time: symbols, no weights. */
const UNWEIGHTED = [{ symbol: "NVDA" }, { symbol: "META" }];
const strip = (s: string) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

function headingFor(screen: string, hasPortfolio = true): string {
  const { container } = render(
    <EmptyState
      screen={screen as any}
      currentSymbol={null}
      holdings={hasPortfolio ? (HOLDINGS as any) : []}
      hasPortfolio={hasPortfolio}
      isDemoSession={false}
      onSend={() => {}}
      onUpload={() => {}}
    />,
  );
  return container.querySelector(".chatEmptyTitle")?.textContent ?? "";
}

describe("every rail tab gets its own copilot opener", () => {
  it.each(RAIL_SCREENS)("%s does not fall through to the generic default", (screen) => {
    expect(headingFor(screen)).not.toBe(GENERIC);
  });

  it.each(RAIL_SCREENS)("%s offers cards, not an empty shelf", (screen) => {
    const { container } = render(
      <EmptyState
        screen={screen as any}
        currentSymbol={null}
        holdings={HOLDINGS as any}
        hasPortfolio
        isDemoSession={false}
        onSend={() => {}}
        onUpload={() => {}}
      />,
    );
    expect(container.querySelectorAll(".chatEmptyCard").length).toBeGreaterThan(0);
  });

  it("still has the generic fallback for screens with no case", () => {
    // The default is correct for unrouted surfaces — this asserts the test
    // above is measuring something real and not a heading that never appears.
    expect(headingFor("analysis")).toBe(GENERIC);
  });

  it("keeps the Strategy opener about the lab, not the portfolio", () => {
    const { container } = render(
      <EmptyState
        screen={"strategy" as any}
        currentSymbol={null}
        holdings={HOLDINGS as any}
        hasPortfolio
        isDemoSession={false}
        onSend={() => {}}
        onUpload={() => {}}
      />,
    );
    const labels = [...container.querySelectorAll(".chatEmptyCard")]
      .map((c) => c.textContent ?? "");
    expect(labels.join(" ")).not.toMatch(/Crash-test|Find new stocks/);
    expect(labels.join(" ")).toMatch(/gold|2022|window/i);
  });

  it("names the largest holding even when weights are missing", () => {
    // The weighted path is the easy one. This is the shape that reaches the
    // component in practice, and the one that made the branch dead.
    const { container } = render(
      <EmptyState
        screen={"strategy" as any}
        currentSymbol={null}
        holdings={UNWEIGHTED as any}
        hasPortfolio
        isDemoSession={false}
        onSend={() => {}}
        onUpload={() => {}}
      />,
    );
    const labels = [...container.querySelectorAll(".chatEmptyCard")]
      .map((c) => c.textContent ?? "").join(" ");
    expect(labels).toMatch(/NVDA/);
  });

  it("makes Plan assistant cards follow the active stage", () => {
    const { container } = render(
      <EmptyState
        screen={"strategy" as any}
        currentSymbol={null}
        holdings={UNWEIGHTED as any}
        hasPortfolio
        isDemoSession={false}
        planAssistantContext={{ stage: "target", hasTarget: true }}
        onSend={() => {}}
        onUpload={() => {}}
      />,
    );
    const text = container.textContent ?? "";
    expect(text).toContain("Write the policy before the trade");
    expect(text).toContain("Add watch conditions");
    expect(text).not.toContain("Crash-test");
  });

  it("scopes Research, sectors, IPOs, and cash prompts away from discovery feeds", () => {
    const screenText = (screen: string) => {
      const { container } = render(
        <EmptyState
          screen={screen as any}
          currentSymbol={null}
          holdings={HOLDINGS as any}
          hasPortfolio
          isDemoSession={false}
          onSend={() => {}}
          onUpload={() => {}}
        />,
      );
      return container.textContent ?? "";
    };

    expect(screenText("opportunities")).toContain("Research what you already own");
    expect(screenText("opportunities")).not.toMatch(/Best opportunity|ideas feed|Fill my sector gaps|Find dividend/i);
    expect(screenText("sectors")).toContain("Sector exposure in your portfolio");
    expect(screenText("sectors")).not.toMatch(/Best sector|Sector rotation/i);
    expect(screenText("deploy")).toContain("Place cash inside the plan");
    expect(screenText("deploy")).not.toMatch(/Build me a deployment plan|Where should I lean|Quality names/i);
    expect(screenText("ipo")).toContain("IPO research for a name you bring");
    expect(screenText("ipo")).not.toMatch(/IPO calendar|coming up next|Recent IPO/i);
  });

  it("keeps visible copilot entry source scoped to holdings and plans", () => {
    const files = [
      "components/chat/CommandPalette.tsx",
      "components/chat/contextualSuggestions.ts",
      "components/chat/CopilotPanel.tsx",
      "components/chat/EmptyState.tsx",
    ];
    const source = files.map((rel) => strip(readFileSync(join(__dirname, "..", rel), "utf8"))).join("\n");
    for (const forbidden of [
      /Screen for stocks/i,
      /Find stocks/i,
      /Top opportunities/i,
      /Best opportunity/i,
      /ideas feed/i,
      /Build me a deployment plan/i,
      /Where should I deploy/i,
      /Where should I lean/i,
      /IPO calendar/i,
      /Best sector right now/i,
      /Sector rotation signals/i,
    ]) {
      expect(source, `visible copilot source matches ${forbidden}`).not.toMatch(forbidden);
    }
    expect(source).toContain("Research what you already own");
    expect(source).toContain("Do not screen for new stocks");
  });
});
