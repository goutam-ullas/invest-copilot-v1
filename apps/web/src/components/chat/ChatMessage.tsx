"use client";

import type { ChatMessage as ChatMessageType } from "@/lib/chat-types";
import { useChat } from "@/providers/ChatProvider";

const STOP_WORDS = new Set(["a", "an", "the", "at", "me", "my", "it", "is", "on", "to", "do", "in", "up", "if", "or", "so", "no", "of", "for"]);

function detectArtifact(text: string): { type: string; symbol?: string; label: string } | null {
  const lower = text.toLowerCase();
  // Deep link: stock research (user can't easily reach this from tab bar)
  const tickerMatch = lower.match(/(?:analy[sz]e|research|look at|tell me about)\s+([a-z]{1,5})\b/i);
  if (tickerMatch && !STOP_WORDS.has(tickerMatch[1].toLowerCase())) {
    const sym = tickerMatch[1].toUpperCase();
    return { type: "stock_research", symbol: sym, label: `${sym} Research` };
  }
  // Deep link: goal setting
  if (lower.includes("goal") || lower.includes("objective") || lower.includes("target return")) {
    return { type: "goal", label: "Set Goal" };
  }
  // Deep link: portfolio review (deeper than the summary tab)
  if (lower.includes("review") || lower.includes("rebalance") || lower.includes("check my holdings") || lower.includes("what's wrong")) {
    return { type: "portfolio_review", label: "Portfolio Review" };
  }
  // Deep link: contribution / new money
  if (lower.includes("contribute") || lower.includes("new money") || lower.includes("add funds") || lower.includes("invest more") || lower.includes("deploy cash")) {
    return { type: "contribution", label: "New Money" };
  }
  // Removed: portfolio_summary, daily_brief, broker_connect — these are
  // top-level tabs the user can already reach with one click
  return null;
}

export function ChatMessage({ msg }: { msg: ChatMessageType }) {
  const { setArtifact, artifact } = useChat();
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
              {msg.content.split("\n").map((line, i) => (
                <p key={i}>{line || "\u00A0"}</p>
              ))}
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
