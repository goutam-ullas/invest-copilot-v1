import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import React from "react";

// Phase 7.25/A1 — ChatMessage renders Markdown [text](url) links,
// in addition to **bold**, `code`, and tables. Without this, the
// filing_evidence tool's citations (and any future web-search URLs)
// would show as literal brackets.

// Mock the chat provider so we can render the component in isolation.
vi.mock("@/providers/ChatProvider", () => ({
  useChat: () => ({ setArtifact: vi.fn() }),
}));

import { ChatMessage } from "@/components/chat/ChatMessage";

type Msg = {
  id: string;
  role: "user" | "assistant";
  content: string;
  ts: number;
  streaming?: boolean;
};

function makeMsg(content: string): Msg {
  return { id: "1", role: "assistant", content, ts: Date.now() };
}

describe("ChatMessage — Markdown link rendering", () => {
  it("renders [label](url) as a clickable anchor opening in a new tab", () => {
    render(<ChatMessage msg={makeMsg("See [10-K](https://sec.gov/abc) for details.") as any} />);
    const link = screen.getByRole("link", { name: /10-K/ });
    expect(link).toHaveAttribute("href", "https://sec.gov/abc");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("supports a tooltip title via [label](url \"title\") form", () => {
    render(
      <ChatMessage
        msg={makeMsg('Risk from [Item 1A](https://sec.gov/abc "10-K Item 1A Risk Factors").') as any}
      />,
    );
    const link = screen.getByRole("link", { name: /Item 1A/ });
    expect(link).toHaveAttribute("title", "10-K Item 1A Risk Factors");
  });

  it("renders **bold** inside a link label", () => {
    render(
      <ChatMessage msg={makeMsg("Source: [**NVDA 10-K**](https://sec.gov/nvda)") as any} />,
    );
    const link = screen.getByRole("link");
    expect(link.querySelector("strong")?.textContent).toBe("NVDA 10-K");
  });

  it("renders multiple links in the same line independently", () => {
    render(
      <ChatMessage
        msg={makeMsg("Compare [10-K](https://sec.gov/a) and [10-Q](https://sec.gov/b).") as any}
      />,
    );
    const links = screen.getAllByRole("link");
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAttribute("href", "https://sec.gov/a");
    expect(links[1]).toHaveAttribute("href", "https://sec.gov/b");
  });

  it("leaves malformed [label]( unclosed strings as plain text", () => {
    render(<ChatMessage msg={makeMsg("Broken [label]( no closing") as any} />);
    // No <a> should be emitted; the literal text survives.
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText(/Broken \[label\]/)).toBeInTheDocument();
  });

  it("renders plain **bold** and `code` alongside links without interference", () => {
    render(
      <ChatMessage
        msg={
          makeMsg(
            "**Bold** word, `inline code`, and a [link](https://example.com).",
          ) as any
        }
      />,
    );
    expect(screen.getByText("Bold").tagName).toBe("STRONG");
    expect(screen.getByText("inline code").tagName).toBe("CODE");
    expect(screen.getByRole("link")).toHaveAttribute("href", "https://example.com");
  });

  it("ignores non-http protocols (javascript:, data:) for safety", () => {
    render(
      <ChatMessage
        msg={makeMsg("[bad](javascript:alert(1)) normal text") as any}
      />,
    );
    // The label regex requires `https?://` so javascript: URLs fall
    // through as literal text — can't be exploited via the link renderer.
    expect(screen.queryByRole("link")).toBeNull();
  });
});
