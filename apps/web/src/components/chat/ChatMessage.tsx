"use client";

import type { ChatMessage as ChatMessageType } from "@/lib/chat-types";
import { useChat } from "@/providers/ChatProvider";
import { useAuth } from "@/providers/AuthProvider";
import { wrapGlossaryTerms } from "./GlossaryHint";

const STOP_WORDS = new Set(["a", "an", "the", "at", "me", "my", "it", "is", "on", "to", "do", "in", "up", "if", "or", "so", "no", "of", "for"]);

function detectArtifact(text: string): { type: string; symbol?: string; label: string } | null {
  const lower = text.toLowerCase();
  const tickerMatch = lower.match(/(?:analy[sz]e|research|look at|tell me about)\s+([a-z]{1,5})\b/i);
  if (tickerMatch && !STOP_WORDS.has(tickerMatch[1].toLowerCase())) {
    const sym = tickerMatch[1].toUpperCase();
    return { type: "stock_research", symbol: sym, label: `${sym} Research` };
  }
  if (lower.includes("goal") || lower.includes("objective") || lower.includes("target return")) {
    return { type: "goal", label: "Set Goal" };
  }
  if (lower.includes("review") || lower.includes("rebalance") || lower.includes("check my holdings") || lower.includes("what's wrong")) {
    return { type: "portfolio_review", label: "Portfolio Review" };
  }
  if (lower.includes("contribute") || lower.includes("new money") || lower.includes("add funds") || lower.includes("invest more") || lower.includes("deploy cash")) {
    return { type: "contribution", label: "New Money" };
  }
  return null;
}

/**
 * Parse markdown-style tables from text.
 * Detects lines with | separators and renders as HTML table.
 */
function parseContent(text: string, gloss?: GlossCtx): React.ReactNode[] {
  const lines = text.split("\n");
  const result: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Detect markdown table: line starts with | and has multiple |
    if (line.trim().startsWith("|") && line.split("|").length >= 3) {
      const tableLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        tableLines.push(lines[i]);
        i++;
      }
      result.push(renderTable(tableLines, result.length));
      continue;
    }

    // Bold text: **text** → <strong>
    // Inline code: `text` → <code>
    if (line.trim()) {
      result.push(
        <p key={result.length}>
          {renderInlineFormatting(line, gloss)}
        </p>
      );
    } else {
      result.push(<p key={result.length}>{"\u00A0"}</p>);
    }
    i++;
  }

  return result;
}

// Phase 7.25/A1 — Markdown link renderer. The chat transcript already
// renders **bold** + `code` + tables. Without link parsing, every
// Markdown link the advisor LLM emits (filing_evidence tool output,
// web-search URLs, SEC citations) shows as literal "[label](url)"
// text. Adding link support here lights up every existing citation
// path end-to-end with no backend change.
//
// Supported forms:
//   [text](https://example.com)
//   [text](https://example.com "tooltip title")
// The regex also allows a link label to contain a trailing **bold**
// or `code` span, which the inner formatter handles recursively.
const MARKDOWN_LINK_RE =
  /\[([^\]\n]+?)\]\((https?:\/\/[^\s)]+?)(?:\s+"([^"\n]*)")?\)/;

// 2026-05-15 — auto-linkify bare URLs that aren't already inside a
// markdown-link parentheses. Catches sell-side / SEC / news URLs the
// LLM emits raw (which is most of them — only filing_evidence tool
// output wraps them in markdown syntax). The negative lookbehind
// `(?<!\]\()` skips URLs that begin the (url) half of [label](url).
// Trailing sentence punctuation (".,;:!?)") is excluded from the URL
// in the rendering pass below so "see https://x.com/y." doesn't
// swallow the period.
const BARE_URL_RE = /(?<!\]\()https?:\/\/[^\s<>"'`)\]]+/;

function renderLinkContent(inner: string, baseKey: string): React.ReactNode {
  // Recursive-but-shallow: let **bold** + `code` render inside the
  // label so "[**NVDA 10-K**](edgar)" looks right. Tables are excluded
  // by construction (tables live on their own lines).
  const child = renderInlineFormatting(inner);
  return <span key={`${baseKey}-inner`}>{child}</span>;
}

type GlossCtx = { seen: Set<string>; enabled: boolean };

function renderInlineFormatting(text: string, gloss?: GlossCtx): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  // Plain-text slices (between links/bold/code) are the ONLY place glossary
  // terms get auto-linked — never inside links, code, or table cells.
  const pushText = (s: string) => {
    if (gloss?.enabled) parts.push(...wrapGlossaryTerms(s, gloss));
    else parts.push(s);
  };
  // Combined regex — order matters: markdown links first so "**label**"
  // inside a link's label doesn't get pre-consumed by the bold branch;
  // bare URLs are tried only AFTER markdown-link matching so a URL
  // already inside [label](url) isn't double-matched.
  const regex = new RegExp(
    MARKDOWN_LINK_RE.source +
      "|(\\*\\*[^*]+\\*\\*|`[^`]+`)" +
      "|(" + BARE_URL_RE.source + ")",
    "g",
  );
  let lastIndex = 0;
  let match;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      pushText(text.slice(lastIndex, match.index));
    }
    // Groups: 1=link text, 2=link url, 3=link title, 4=bold-or-code, 5=bare-url
    if (match[2]) {
      const label = match[1] || match[2];
      const url = match[2];
      const title = match[3] || undefined;
      const key = `l${match.index}`;
      parts.push(
        <a
          key={key}
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          title={title}
          className="chatInlineLink"
        >
          {renderLinkContent(label, key)}
          <span aria-hidden="true" style={{ marginLeft: 2, opacity: 0.7 }}>
            ↗
          </span>
        </a>,
      );
    } else if (match[5]) {
      // Bare URL — peel off trailing sentence punctuation so it isn't
      // swallowed into the anchor href.
      const raw = match[5];
      const trailMatch = raw.match(/[.,;:!?)\]]+$/);
      const url = trailMatch ? raw.slice(0, -trailMatch[0].length) : raw;
      const trail = trailMatch ? trailMatch[0] : "";
      const key = `u${match.index}`;
      parts.push(
        <a
          key={key}
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          className="chatInlineLink"
        >
          {url}
          <span aria-hidden="true" style={{ marginLeft: 2, opacity: 0.7 }}>↗</span>
        </a>,
      );
      if (trail) parts.push(<span key={`${key}-t`}>{trail}</span>);
    } else {
      const m = match[4] || match[0];
      if (m.startsWith("**") && m.endsWith("**")) {
        parts.push(<strong key={`b${match.index}`}>{m.slice(2, -2)}</strong>);
      } else if (m.startsWith("`") && m.endsWith("`")) {
        parts.push(
          <code key={`c${match.index}`} className="chatInlineCode">
            {m.slice(1, -1)}
          </code>,
        );
      }
    }
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < text.length) {
    pushText(text.slice(lastIndex));
  }

  return parts.length > 0 ? parts : [text];
}

function renderTable(tableLines: string[], keyBase: number): React.ReactNode {
  // Parse header, separator, and body rows
  const rows = tableLines
    .filter(l => !l.trim().match(/^\|[\s-:|]+\|$/))  // skip separator row (|---|---|)
    .map(l =>
      l.split("|")
        .slice(1, -1)  // remove empty first/last from leading/trailing |
        .map(cell => cell.trim())
    );

  if (rows.length === 0) return null;

  const header = rows[0];
  const body = rows.slice(1);

  return (
    <div key={keyBase} className="chatTable">
      <table>
        <thead>
          <tr>
            {header.map((h, i) => (
              <th key={i}>{renderInlineFormatting(h)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {body.map((row, ri) => (
            <tr key={ri}>
              {row.map((cell, ci) => {
                // Color-code positive/negative numbers
                const isPositive = /^\+?\d/.test(cell) && cell.includes("%") && !cell.startsWith("-");
                const isNegative = cell.startsWith("-") && cell.includes("%");
                // Numeric cells (currency / % / bare numbers) adopt the redesign
                // tabular face via .rd-num (no-op flag-off → byte-identical).
                const isNumeric = /^[-+$]?[\d.,]+\s*%?$|^\$[\d.,]+/.test(cell.trim());
                return (
                  <td key={ci} className={`${isPositive ? "positive" : isNegative ? "negative" : ""}${isNumeric ? " rd-num" : ""}`.trim()}>
                    {renderInlineFormatting(cell)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ChatMessage({ msg }: { msg: ChatMessageType }) {
  const { setArtifact } = useChat();
  const { planTier } = useAuth();
  const isAdvisor = planTier === "advisor";
  const rawArtifact = msg.role === "user" ? detectArtifact(msg.content) : null;
  // Path C extension (2026-05-18) — the "contribution" artifact opens a
  // new-money allocator that emits specific suggested_vehicle picks per
  // dollar amount. That reads as personalized recommendation, so it's
  // Advisor-tier only. Silent absence elsewhere; the chat prose still
  // describes the math.
  const detectedArtifact =
    rawArtifact && rawArtifact.type === "contribution" && !isAdvisor
      ? null
      : rawArtifact;

  return (
    <div className={`chatMsg ${msg.role}`}>
      {msg.role === "assistant" ? (
        <div>
          {msg.streaming && !msg.content ? (
            <div className="thinkingIndicator">
              <span className="thinkingDot" />
              <span className="thinkingDot" />
              <span className="thinkingDot" />
              <span className="thinkingLabel">Dawo is thinking...</span>
            </div>
          ) : (
            <>
              {/* Glossary auto-linking: only on COMPLETED messages (not while
                  streaming), first-occurrence-per-message via the shared seen set. */}
              {parseContent(msg.content, { seen: new Set<string>(), enabled: !msg.streaming })}
              {msg.streaming && <span className="streamCursor" />}
              {/* Path C extension (2026-05-18) — per-message research
                  disclaimer pinned below every assistant bubble. Shown
                  once streaming completes so it doesn't flicker. */}
              {!msg.streaming && msg.content && (
                <div
                  style={{
                    marginTop: 8,
                    paddingTop: 6,
                    borderTop: "1px solid var(--border)",
                    fontSize: "0.66rem",
                    color: "var(--muted)",
                    opacity: 0.7,
                    letterSpacing: "0.01em",
                  }}
                >
                  Research output · not personalized investment advice.
                </div>
              )}
            </>
          )}
        </div>
      ) : (
        <div>
          {msg.content}
          {detectedArtifact && (
            <button
              className="artifactPill"
              onClick={() =>
                setArtifact(
                  detectedArtifact.type === "stock_research"
                    ? { type: "stock_research", symbol: detectedArtifact.symbol! }
                    : { type: detectedArtifact.type as any }
                )
              }
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                <rect x="3" y="3" width="18" height="18" rx="2" />
                <line x1="9" y1="3" x2="9" y2="21" />
              </svg>
              {detectedArtifact.label}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
