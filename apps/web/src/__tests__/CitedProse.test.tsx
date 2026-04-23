import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import React from "react";

import { CitedProse, type Citation } from "@/components/symbol/thesis/CitedProse";

const SYM = "NVDA";
const CITS: Citation[] = [
  {
    id: 1,
    kind: "filing_bull",
    label: "Technology Risk — Data-center moat",
    source_line: "10-K Item 7 MD&A · Accession 0001045810-25-000001",
    source_url: "https://www.sec.gov/nvda-10k",
  },
  {
    id: 2,
    kind: "earnings_call",
    label: "Q3 2025 earnings call",
    source_line: "Q3 2025 call transcript, 2025-11-07",
    source_url: null,
  },
  {
    id: 3,
    kind: "sell_side_consensus",
    label: "Sell-side consensus · 17 analysts · 2026-04-15",
    source_line: "17 analysts, median $155, as of 2026-04-15 via FMP",
    source_url: null,
  },
];

describe("CitedProse — inline [^N] markers", () => {
  it("renders a single [^1] as a superscript anchor to #cite-1-NVDA", () => {
    render(
      <CitedProse
        prose="The moat is durable[^1] based on filings."
        citations={CITS}
        symbol={SYM}
      />,
    );
    const link = screen.getByRole("link", { name: "1" });
    expect(link).toHaveAttribute("href", "#cite-1-NVDA");
    // tooltip exposes the citation label
    expect(link).toHaveAttribute("title", expect.stringContaining("Technology Risk"));
  });

  it("renders [^1,^2] as two adjacent superscripts with a comma separator", () => {
    render(
      <CitedProse
        prose="Management confirmed the plan[^1,^2]."
        citations={CITS}
        symbol={SYM}
      />,
    );
    // Limit to anchors that target the in-page bibliography (hash links).
    // Bibliography pills can carry external URLs and would pollute count.
    const anchors = screen
      .getAllByRole("link")
      .filter((a) => a.getAttribute("href")?.startsWith("#cite-"));
    expect(anchors).toHaveLength(2);
    expect(anchors[0]).toHaveAttribute("href", "#cite-1-NVDA");
    expect(anchors[1]).toHaveAttribute("href", "#cite-2-NVDA");
  });

  it("renders a bibliography ONLY for cited ids (orphans dropped)", () => {
    render(
      <CitedProse
        prose="Only cite one[^2]."
        citations={CITS}
        symbol={SYM}
      />,
    );
    // Citation 2 appears in bibliography
    expect(screen.getByText(/Q3 2025 earnings call/)).toBeInTheDocument();
    // Citation 1 (tech risk) NOT cited inline — shouldn't show up
    expect(screen.queryByText(/Technology Risk/)).toBeNull();
  });

  it("degrades gracefully when [^99] points to a non-existent citation", () => {
    render(
      <CitedProse
        prose="This claim is fabricated[^99]."
        citations={CITS}
        symbol={SYM}
      />,
    );
    // No anchor rendered
    expect(screen.queryByRole("link")).toBeNull();
    // Marker text stripped
    expect(screen.queryByText(/\[\^99\]/)).toBeNull();
  });

  it("renders plain prose when citations array is empty (legacy rows)", () => {
    render(
      <CitedProse
        prose="Old row has no citation data attached."
        citations={[]}
        symbol={SYM}
      />,
    );
    expect(screen.getByText(/Old row has no citation data/)).toBeInTheDocument();
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("scopes anchor hashes by symbol to avoid cross-tab collisions", () => {
    const { rerender } = render(
      <CitedProse prose="A[^1]" citations={CITS} symbol="NVDA" />,
    );
    const nvdaAnchor = screen
      .getAllByRole("link")
      .find((a) => a.getAttribute("href")?.startsWith("#cite-"));
    expect(nvdaAnchor).toHaveAttribute("href", "#cite-1-NVDA");
    rerender(<CitedProse prose="B[^1]" citations={CITS} symbol="AAPL" />);
    const aaplAnchor = screen
      .getAllByRole("link")
      .find((a) => a.getAttribute("href")?.startsWith("#cite-"));
    expect(aaplAnchor).toHaveAttribute("href", "#cite-1-AAPL");
  });

  it("bibliography renders CitationPill as clickable when source_url present", () => {
    render(
      <CitedProse
        prose="A[^1]"
        citations={CITS}
        symbol={SYM}
      />,
    );
    // Phase 7.34/Bug 3c — kindLabel maps `filing_bull` → "SEC filing"
    // (was raw "filing bull" enum text). Test follows the rename.
    const edgarLink = screen.getByRole("link", { name: /sec filing/i });
    expect(edgarLink).toHaveAttribute("href", "https://www.sec.gov/nvda-10k");
    expect(edgarLink).toHaveAttribute("target", "_blank");
  });

  describe("Phase 7.32 — anchor click stays on page", () => {
    it("superscript click scrolls the bibliography entry into view", () => {
      render(
        <CitedProse prose="Claim[^1]." citations={CITS} symbol={SYM} />,
      );
      const bibEntry = document.getElementById("cite-1-NVDA");
      expect(bibEntry).not.toBeNull();
      const scrollSpy = vi.fn();
      (bibEntry as HTMLElement).scrollIntoView = scrollSpy;

      const link = screen.getByRole("link", { name: "1" });
      fireEvent.click(link);
      expect(scrollSpy).toHaveBeenCalledOnce();
    });

    it("click updates window.location.hash via pushState (no hashchange event)", () => {
      render(
        <CitedProse prose="Claim[^2]." citations={CITS} symbol={SYM} />,
      );
      // Mock scrollIntoView so the click handler doesn't error in jsdom.
      const bib = document.getElementById("cite-2-NVDA");
      if (bib) (bib as HTMLElement).scrollIntoView = vi.fn();

      // Any hashchange firing here would signal the app-router would
      // mis-route the user back to portfolio.
      const hashChangeSpy = vi.fn();
      window.addEventListener("hashchange", hashChangeSpy);

      const link = screen.getByRole("link", { name: "2" });
      fireEvent.click(link);

      expect(window.location.hash).toBe("#cite-2-NVDA");
      expect(hashChangeSpy).not.toHaveBeenCalled();
      window.removeEventListener("hashchange", hashChangeSpy);
    });

    it("preventDefault blocks native hash navigation on primary click", () => {
      render(
        <CitedProse prose="Claim[^1]." citations={CITS} symbol={SYM} />,
      );
      const bib = document.getElementById("cite-1-NVDA");
      if (bib) (bib as HTMLElement).scrollIntoView = vi.fn();

      const link = screen.getByRole("link", { name: "1" });
      const ev = new MouseEvent("click", { bubbles: true, cancelable: true });
      link.dispatchEvent(ev);
      expect(ev.defaultPrevented).toBe(true);
    });

    it("modified clicks (meta/ctrl) fall through to native behaviour", () => {
      render(
        <CitedProse prose="Claim[^1]." citations={CITS} symbol={SYM} />,
      );
      const bib = document.getElementById("cite-1-NVDA");
      if (bib) (bib as HTMLElement).scrollIntoView = vi.fn();

      const link = screen.getByRole("link", { name: "1" });
      // metaKey simulates cmd-click — browser opens in new tab; handler
      // must not call preventDefault so the browser default runs.
      const ev = new MouseEvent("click", {
        bubbles: true,
        cancelable: true,
        metaKey: true,
      });
      link.dispatchEvent(ev);
      expect(ev.defaultPrevented).toBe(false);
    });
  });

  it("bibliography shows non-url citations without a link", () => {
    render(
      <CitedProse
        prose="A[^3]"
        citations={CITS}
        symbol={SYM}
      />,
    );
    // Consensus citation has source_url null — no external <a> for it.
    // Hash-anchor links target the bibliography, but no provider pill
    // link exists (it renders as a read-only span).
    const externalLinks = screen
      .getAllByRole("link")
      .filter((a) => !a.getAttribute("href")?.startsWith("#"));
    expect(externalLinks).toHaveLength(0);
    // The entry label surfaces "17 analysts" somewhere in the bibliography
    expect(
      screen.getAllByText(/17 analysts/).length,
    ).toBeGreaterThan(0);
  });
});
