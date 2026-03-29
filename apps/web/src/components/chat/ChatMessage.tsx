"use client";

import type { ChatMessage as ChatMessageType } from "@/lib/chat-types";
import { useChat } from "@/providers/ChatProvider";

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
function parseContent(text: string): React.ReactNode[] {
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
          {renderInlineFormatting(line)}
        </p>
      );
    } else {
      result.push(<p key={result.length}>{"\u00A0"}</p>);
    }
    i++;
  }

  return result;
}

function renderInlineFormatting(text: string): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  // Split on **bold** and `code` patterns
  const regex = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let lastIndex = 0;
  let match;

  while ((match = regex.exec(text)) !== null) {
    // Text before the match
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    const m = match[0];
    if (m.startsWith("**") && m.endsWith("**")) {
      parts.push(<strong key={`b${match.index}`}>{m.slice(2, -2)}</strong>);
    } else if (m.startsWith("`") && m.endsWith("`")) {
      parts.push(<code key={`c${match.index}`} className="chatInlineCode">{m.slice(1, -1)}</code>);
    }
    lastIndex = match.index + m.length;
  }

  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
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
                return (
                  <td key={ci} className={isPositive ? "positive" : isNegative ? "negative" : ""}>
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
  const detectedArtifact = msg.role === "user" ? detectArtifact(msg.content) : null;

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
              {parseContent(msg.content)}
              {msg.streaming && <span className="streamCursor" />}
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
