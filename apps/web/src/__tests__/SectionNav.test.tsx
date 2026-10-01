/**
 * The one section nav, shared by Portfolio, Decisions and Research.
 *
 * Three tabs grew three separate versions of the same control. This renders
 * the shared contextual toolbar for real, because all three screens that use
 * it sit behind auth and the only other way to check it was to read the JSX
 * and hope.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SectionNav } from "@/components/nav/SectionNav";

const ITEMS = [
  { key: "a", label: "Performance", hint: "How the portfolio has behaved" },
  { key: "b", label: "Health", hint: "What needs attention now" },
  { key: "c", label: "Breakdown", hint: "Where the exposure comes from" },
];

describe("SectionNav", () => {
  it("puts the tab's name to the left of its sections", () => {
    render(<SectionNav title="Portfolio" items={ITEMS} active="a" onSelect={() => {}} />);
    expect(screen.getByText("Portfolio")).toBeInTheDocument();
    for (const item of ITEMS) expect(screen.getByText(item.label)).toBeInTheDocument();
  });

  it("shows the active section purpose instead of numbering unrelated modes", () => {
    const { container } = render(
      <SectionNav title="Portfolio" items={ITEMS} active="b" onSelect={() => {}} />,
    );
    expect(screen.getByText("What needs attention now")).toBeInTheDocument();
    expect(container.querySelector(".sectionNavNum")).toBeNull();
    expect(container.querySelector(".sectionNavDot")).toBeNull();
  });

  it("marks exactly one item current", () => {
    const { container } = render(
      <SectionNav title="Portfolio" items={ITEMS} active="b" onSelect={() => {}} />,
    );
    const active = container.querySelectorAll(".sectionNavItemActive");
    expect(active).toHaveLength(1);
    expect(active[0].textContent).toContain("Health");
    expect(screen.getByRole("button", { name: /Health/ })).toHaveAttribute("aria-current", "page");
  });

  it("can reveal the active item in its horizontal rail", () => {
    const { readFileSync } = require("node:fs") as typeof import("node:fs");
    const { join } = require("node:path") as typeof import("node:path");
    const source = readFileSync(join(process.cwd(), "src/components/nav/SectionNav.tsx"), "utf8");
    expect(source).toContain("itemsRef");
    expect(source).toContain("scrollTo({ left:");
    expect(source).toContain("'[aria-current=\"page\"]'");
  });

  it("selects on click", async () => {
    const onSelect = vi.fn();
    render(<SectionNav title="Portfolio" items={ITEMS} active="a" onSelect={onSelect} />);
    await userEvent.click(screen.getByRole("button", { name: /Breakdown/ }));
    expect(onSelect).toHaveBeenCalledWith("c");
  });

  it("does not select a gated item, and says why", async () => {
    /* The one behaviour Plan needs and the other two must not have: a path to a
       target nobody has chosen is not a screen anyone can render. */
    const onSelect = vi.fn();
    render(
      <SectionNav
        title="Decisions"
        active="a"
        onSelect={onSelect}
        notice="Build and freeze a mix before the path can be priced."
        items={[
          { key: "a", label: "Build" },
          { key: "b", label: "Getting there", disabled: true, hint: "Choose a target first" },
        ]}
      />,
    );
    const gated = screen.getByRole("button", { name: /Getting there/ });
    expect(gated).toBeDisabled();
    expect(gated).toHaveAttribute("title", "Choose a target first");
    expect(screen.getByText("Build and freeze a mix before the path can be priced.")).toBeInTheDocument();
    await userEvent.click(gated);
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("renders every item reachable when nothing is gated", () => {
    render(<SectionNav title="Research" items={ITEMS} active="a" onSelect={() => {}} />);
    for (const item of ITEMS) {
      expect(screen.getByRole("button", { name: new RegExp(item.label) })).not.toBeDisabled();
    }
  });

  it("is never given a hardcoded title by the screens that use it", () => {
    /* The bug this pins: the rail read "Strategy" from VIEW_TITLES while the
       nav inside the page read a different string literal, so one tab had
       two names on screen at once. VIEW_TITLES exists precisely to stop that,
       and hardcoding one of them put it straight back. */
    const { readFileSync } = require("node:fs") as typeof import("node:fs");
    const { join } = require("node:path") as typeof import("node:path");
    const screens = [
      ["plan", "StageRail.tsx"],
      ["screens", "PortfolioScreen.tsx"],
      ["screens", "OpportunitiesScreen.tsx"],
    ] as const;
    for (const [dir, file] of screens) {
      const src = readFileSync(join(__dirname, "..", "components", dir, file), "utf8");
      const titles = [...src.matchAll(/<SectionNav[\s\S]{0,400}?title=\{?([^\n]+)/g)]
        .map((m) => m[1].trim());
      expect(titles.length, `no SectionNav found in ${file}`).toBeGreaterThan(0);
      for (const t of titles) {
        expect(t, `${file} hardcodes a SectionNav title: ${t}`).toMatch(/VIEW_TITLES/);
      }
    }
  });

  it("labels itself for screen readers by the tab it belongs to", () => {
    render(<SectionNav title="Research" items={ITEMS} active="a" onSelect={() => {}} />);
    expect(screen.getByRole("navigation", { name: "Research sections" })).toBeInTheDocument();
  });

  it("uses one flat navigation surface instead of a tinted capsule", () => {
    const { readFileSync } = require("node:fs") as typeof import("node:fs");
    const { join } = require("node:path") as typeof import("node:path");
    const css = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");

    expect(css).toMatch(/\.sectionNavItems\s*\{[\s\S]*?background: transparent;/);
    expect(css).toMatch(/\.sectionNavItemActive\s*\{[\s\S]*?background: transparent;[\s\S]*?box-shadow: none;/);
    expect(css).toContain(".sectionNavItemActive::after { background: var(--text); }");
  });

  it("keeps shared sticky menus on the same canvas as their pages", () => {
    const { readFileSync } = require("node:fs") as typeof import("node:fs");
    const { join } = require("node:path") as typeof import("node:path");
    const css = readFileSync(join(__dirname, "..", "app", "app.css"), "utf8");

    expect(css).toMatch(/\[data-rd="1"\] \.tabStickyHeader,[\s\S]*?background: var\(--workspace-canvas\) !important;/);
  });

  it("keeps every tab title and its section menu on one compact row", () => {
    const { readFileSync } = require("node:fs") as typeof import("node:fs");
    const { join } = require("node:path") as typeof import("node:path");
    const css = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");

    expect(css).toMatch(/\.sectionNav\s*\{[\s\S]*?grid-template-columns: max-content minmax\(0, 1fr\);/);
    expect(css).toMatch(/\.sectionNavContext\s*\{[\s\S]*?display: contents;/);
    expect(css).toMatch(/\.sectionNavTitle\s*\{[\s\S]*?grid-column: 1;[\s\S]*?grid-row: 1;/);
    expect(css).toMatch(/\.sectionNavItems\s*\{[\s\S]*?justify-self: start;/);
    expect(css).toMatch(/\.sectionNavActiveHint\s*\{[\s\S]*?grid-column: 1 \/ -1;/);
    expect(css).toMatch(/\.sectionNavNotice\s*\{[\s\S]*?grid-column: 1 \/ -1;/);
  });
});
