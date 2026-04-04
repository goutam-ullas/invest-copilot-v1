"use client";

import React, { useRef, useEffect, useState, useCallback } from "react";
import { useChat } from "@/providers/ChatProvider";
import { portfolioImportCsv } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";
import type { UnifiedMessage } from "@/lib/chat-types";
import type { Screen } from "@/components/layout/AppLayout";

const CSV_TEMPLATE = "symbol,qty,avg_cost\nAAPL,10,180.50\nMSFT,5,340.00\nNVDA,8,780.25\n";

function downloadTemplate() {
  const blob = new Blob([CSV_TEMPLATE], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = "dawo_portfolio_template.csv"; a.click();
  URL.revokeObjectURL(url);
}

type Props = {
  screen: Screen;
  onOpenResearch: (symbol: string) => void;
  onNavigate: (s: Screen) => void;
  onClose: () => void;
  initialShowSessions?: boolean;
};

const PLACEHOLDERS: Record<Screen, string> = {
  portfolio: "Ask about your portfolio...",
  analysis: "Ask about what to do next...",
  research: "Ask about any stock or ETF...",
};

type QuickAction = {
  label: string;
  message?: string;
  action?: "upload";
};

const QUICK_ACTIONS: Record<Screen, QuickAction[]> = {
  portfolio: [
    { label: "Full portfolio review", message: "Give me a comprehensive portfolio review. Start with the single most important thing about my portfolio right now. Then give me a ranked list of 5 specific actions with exact tickers and target weights. Use actual numbers from my holdings." },
    { label: "Biggest risk?", message: "What is the single biggest risk in my portfolio right now? Be specific with numbers." },
    { label: "What if tech crashes?", message: "Run a stress test — what happens to my portfolio if tech stocks drop 30%? Show me the worst-hit positions." },
    { label: "Missing sectors?", message: "What sectors am I missing and what would quality stocks in those sectors do for my diversification?" },
    { label: "Upload CSV", action: "upload" },
  ],
  analysis: [
    { label: "Full portfolio review", message: "Give me a comprehensive portfolio review. Start with the single most important thing about my portfolio right now. Then give me a ranked list of 5 specific actions with exact tickers and target weights. Use actual numbers from my holdings." },
    { label: "Simulate rebalance", message: "What if I trimmed my top 2 holdings to 15% each and spread the proceeds across my smaller positions? Show me before and after." },
    { label: "Find new stocks", message: "Screen for quality dividend stocks in my missing sectors — consumer staples, healthcare, financials." },
    { label: "Stress test all", message: "Run all stress test scenarios on my portfolio — market crash, tech crash, rate spike, recession. What's my worst case?" },
    { label: "Monte Carlo", message: "Run a Monte Carlo simulation — what's the range of outcomes for my portfolio over the next 6 months?" },
  ],
  research: [
    { label: "Compare top holdings", message: "Compare my top 3 holdings head to head — valuation, quality, momentum. Which is the strongest and which is the weakest?" },
    { label: "Quality red flags?", message: "Run forensic checks on all my holdings. Are there any earnings manipulation or quality flags I should know about?" },
    { label: "Best opportunity?", message: "Which stock in my portfolio has the most upside potential based on valuation and consensus estimates?" },
    { label: "Weakest positions", message: "Which positions in my portfolio are the weakest and why? Give me a ranked list of candidates to exit." },
  ],
};

const TOOL_LABELS: Record<string, string> = {
  concentration_analysis: "Concentration Analysis",
  peer_comparison: "Peer Comparison",
  forensic_check: "Forensic Check",
  factor_attribution: "Factor Attribution",
  stress_test: "Stress Test",
  estimate_momentum: "Momentum Estimate",
  valuation_deep_dive: "Valuation Deep Dive",
  portfolio_summary: "Portfolio Summary",
  monte_carlo_simulation: "Monte Carlo Simulation",
  position_sizing: "Position Sizing",
  natural_language_screen: "Stock Screen",
  earnings_prediction: "Earnings Prediction",
  portfolio_what_if: "Portfolio What-If",
  historical_scenario_replay: "Historical Replay",
  create_finding: "Creating Finding",
  propose_change: "Proposing Change",
  conclude_investigation: "Concluding Investigation",
};
function toolLabel(raw: string): string {
  return TOOL_LABELS[raw] || raw.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
}

/** Parse **bold** markdown into <strong> elements */
function parseBold(text: string): React.ReactNode {
  const parts = text.split(/(\*\*.*?\*\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    return part;
  });
}

export function CopilotPanel({ screen, onOpenResearch, onNavigate, onClose, initialShowSessions }: Props) {
  const {
    messages, streaming, thinking, thinkingSlow, thinkingText, streamError,
    sendMessage, stopStreaming, retryLastMessage, setArtifact,
    sessions, currentSessionId, newSession, switchSession, deleteSession,
  } = useChat();
  const [thinkingCollapsed, setThinkingCollapsed] = useState(true);
  const [expandedTools, setExpandedTools] = useState<Set<string>>(new Set());
  const [showSessions, setShowSessions] = useState(!!initialShowSessions);
  useEffect(() => { if (initialShowSessions) setShowSessions(true); }, [initialShowSessions]);
  const [input, setInput] = useState("");
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleFile = useCallback(async (file: File) => {
    if (!file.name.toLowerCase().endsWith(".csv")) {
      sendMessage("That file isn't a CSV. Please upload a .csv portfolio file (columns: symbol, qty, and optionally avg_cost).");
      return;
    }
    setUploading(true);
    try {
      const result = await portfolioImportCsv(file) as any;
      if (result?.ok) {
        let msg = `I've uploaded my portfolio (${file.name}) — ${result.imported ?? result.rows_upserted ?? 0} positions imported.`;
        if (result.warnings?.length) msg += ` Warnings: ${result.warnings.join(", ")}.`;
        if (result.errors?.length) msg += ` Some rows skipped: ${result.errors.join(", ")}.`;
        sendMessage(msg + " Show me a summary.");
        setArtifact({ type: "portfolio_summary" });
      } else {
        const detail = result?.error || "Unknown format issue";
        sendMessage(`Upload failed: ${detail}. Your CSV needs columns: symbol, qty (and optionally avg_cost).`);
      }
    } catch {
      sendMessage(`Upload failed for ${file.name}. Please check your CSV has columns: symbol, qty (and optionally avg_cost).`);
    } finally {
      setUploading(false);
    }
  }, [sendMessage, setArtifact]);

  // Drag-and-drop handlers
  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault(); e.stopPropagation(); setDragging(true);
  }, []);
  const handleDragLeave = useCallback((e: React.DragEvent) => {
    e.preventDefault(); e.stopPropagation(); setDragging(false);
  }, []);
  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault(); e.stopPropagation(); setDragging(false);
    const f = e.dataTransfer.files?.[0];
    if (f) handleFile(f);
  }, [handleFile]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleSend = () => {
    const text = input.trim();
    if (!text || streaming) return;
    setInput("");

    const lower = text.toLowerCase();
    const STOP_WORDS = new Set(["a","an","the","at","me","my","it","is","on","to","do","in","up","if","or","so","no","of","for"]);
    const tickerMatch = lower.match(/(?:analy[sz]e|research|look at|tell me about)\s+([a-z]{1,5})\b/i);
    if (tickerMatch && !STOP_WORDS.has(tickerMatch[1])) {
      onOpenResearch(tickerMatch[1].toUpperCase());
    } else if (lower.includes("insight") || lower.includes("analysis") || lower.includes("what did dawo find") || lower.includes("what should i do") || lower.includes("strategy") || lower.includes("my holdings") || lower.includes("my positions") || lower.includes("my portfolio") || lower.includes("review")) {
      onNavigate("portfolio");
    }

    sendMessage(text);
    trackEvent("chat_message_sent");
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleQuickAction = (a: QuickAction) => {
    if (a.action === "upload") {
      fileInputRef.current?.click();
      return;
    }
    if (a.message) {
      setInput("");
      sendMessage(a.message);
    }
  };

  return (
    <div className="copilotPanel">
      {/* ── Header ──────────────────────────────────────────── */}
      <div className="copilotHeader">
        <span className="copilotTitle">Ask Dawo</span>
        <div className="copilotHeaderActions">
          <button
            className="copilotIconBtn"
            onClick={() => { newSession(); setShowSessions(false); }}
            aria-label="New chat"
            title="New chat"
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
          </button>
          <button
            className="copilotIconBtn"
            onClick={() => setShowSessions((p) => !p)}
            aria-label={showSessions ? "Back to chat" : "All conversations"}
            title={showSessions ? "Back to chat" : "All conversations"}
          >
            {/* Chat bubbles — all conversations */}
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><line x1="9" y1="10" x2="15" y2="10"/></svg>
          </button>
          <button className="copilotIconBtn" onClick={onClose} aria-label="Minimize" title="Minimize">
            {/* Left-pointing chevron to collapse */}
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polyline points="15 18 9 12 15 6"/></svg>
          </button>
        </div>
      </div>

      {/* ── All Conversations (full panel when shown) ─────── */}
      {showSessions ? (
        <div className="copilotSessionsFull">
          <div className="copilotSessionsHeader">All Conversations</div>
          <div className="copilotSessionsList">
            {sessions.map((s) => (
              <div
                key={s.id}
                className={`copilotSession ${s.id === currentSessionId ? "copilotSessionActive" : ""}`}
                onClick={() => { switchSession(s.id); setShowSessions(false); }}
              >
                <span className="copilotSessionTitle">{s.title || "New conversation"}</span>
                <button
                  className="copilotSessionDelete"
                  onClick={(e) => { e.stopPropagation(); deleteSession(s.id); }}
                  aria-label="Delete"
                >
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
                </button>
              </div>
            ))}
            {sessions.length === 0 && (
              <div style={{ padding: "16px", fontSize: "0.82rem", color: "var(--muted)" }}>No conversations yet. Start asking Dawo anything.</div>
            )}
          </div>
          <button className="copilotNewConvBtn" onClick={() => { newSession(); setShowSessions(false); }}>+ New conversation</button>
        </div>
      ) : (
      <>
      {/* ── Messages (flex: 1, scrollable) ──────────────────── */}
      <div className="copilotMessages" onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} style={{ position: "relative" }}>
        {dragging && (
          <div className="copilotDropOverlay">
            <div className="copilotDropOverlayInner">Drop CSV here</div>
          </div>
        )}
        {messages.length === 0 && (
          <div className="copilotEmpty">
            Ask Dawo anything about your portfolio, strategy, or any stock.
            <div className="copilotEmptyHint">
              Have a portfolio CSV? Drag it here or{" "}
              <button className="copilotTemplateLink" onClick={downloadTemplate}>download template</button>
            </div>
          </div>
        )}
        {messages.map((m: UnifiedMessage) => {
          if (m.type === "user") return (
            <div key={m.id} className="chatMsg user"><div className="chatMsgBubble">{m.content}</div></div>
          );
          if (m.type === "assistant") return (
            <div key={m.id} className="chatMsg assistant">
              {m.content.split("\n").map((line, i) => {
                const trimmed = line.trim();
                if (!trimmed) return null; // skip empty lines
                // Headings
                if (trimmed.startsWith("### ")) return <p key={i} className="chatHeading3">{parseBold(trimmed.slice(4))}</p>;
                if (trimmed.startsWith("## ")) return <p key={i} className="chatHeading2">{parseBold(trimmed.slice(3))}</p>;
                // Bullets
                if (trimmed.startsWith("- ") || trimmed.startsWith("• ")) return <p key={i} className="chatBullet">{parseBold(trimmed.slice(2))}</p>;
                // Regular paragraph
                return <p key={i}>{parseBold(trimmed)}</p>;
              })}
              {m.streaming && <span className="streamCursor" />}
            </div>
          );
          if (m.type === "tool_start") return (
            <div key={m.id} className="chatToolEvent chatToolRunning">
              <span className="chatToolIcon">⚙</span>
              <span>Running <strong>{toolLabel((m as any).tool)}</strong>...</span>
            </div>
          );
          if (m.type === "tool_complete") {
            const toolId = (m as any).toolId || m.id;
            const isExpanded = expandedTools.has(toolId);
            const toolResult = (m as any).result;
            return (
              <div key={m.id} className="chatToolEvent chatToolDone">
                <div className="chatToolHeader">
                  <span className="chatToolIcon">✓</span>
                  <span><strong>{toolLabel((m as any).tool)}</strong> — {(m as any).summary}</span>
                  <button className="chatToolViewBtn" onClick={() => setExpandedTools(prev => {
                    const next = new Set(prev);
                    if (next.has(toolId)) next.delete(toolId); else next.add(toolId);
                    return next;
                  })}>{isExpanded ? "Hide ▾" : "View ▸"}</button>
                </div>
                {isExpanded && toolResult && (
                  <pre className="chatToolResultPre">{typeof toolResult === "string" ? toolResult : JSON.stringify(toolResult, null, 2)}</pre>
                )}
              </div>
            );
          }
          if (m.type === "tool_error") return (
            <div key={m.id} className="chatToolEvent chatToolError">
              <span className="chatToolIcon">✗</span>
              <span><strong>{toolLabel((m as any).tool)}</strong> — {(m as any).error}</span>
            </div>
          );
          if (m.type === "suggestions") return (
            <div key={m.id} className="copilotChips" style={{ padding: "4px 0" }}>
              {(m as any).items.map((s: string, i: number) => (
                <button key={i} className="copilotChip" onClick={() => { sendMessage(s); }} disabled={streaming}>{s}</button>
              ))}
            </div>
          );
          if (m.type === "system") return (
            <div key={m.id} className="chatMsg assistant" style={{ fontSize: "0.78rem", color: "var(--accent)" }}>
              {m.content}
            </div>
          );
          return null;
        })}
        {/* Extended thinking — shown when Claude shares its reasoning */}
        {thinkingText && (
          <div className={`copilotThinkingBlock ${!streaming && thinkingCollapsed ? "collapsed" : ""}`} onClick={() => !streaming && setThinkingCollapsed((p) => !p)}>
            <div className="copilotThinkingHeader">
              <span className="copilotThinkingDot" />
              {streaming ? "Reasoning..." : (thinkingCollapsed ? "Reasoning (click to expand)" : "Reasoning (click to collapse)")}
            </div>
            {(streaming || !thinkingCollapsed) && (
              <div className="copilotThinkingText">{thinkingText}</div>
            )}
          </div>
        )}
        {/* Thinking indicator — shown after user sends, before first token */}
        {thinking && !thinkingText && (
          <div className="copilotThinking">
            <span className="thinkingDot" />
            <span className="thinkingDot" />
            <span className="thinkingDot" />
            <span className="thinkingLabel">
              {thinkingSlow ? "Analyzing your portfolio..." : "Thinking..."}
            </span>
          </div>
        )}
        {/* Error with retry */}
        {streamError && !streaming && !thinking && (
          <div className="copilotStreamError">
            <span>{streamError}</span>
            <button className="copilotRetryBtn" onClick={retryLastMessage}>
              Retry
            </button>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {/* ── Quick Actions (between messages and input) ───────── */}
      <div className="copilotChips">
        {QUICK_ACTIONS[screen]?.map((a) => (
          <button
            key={a.label}
            className="copilotChip"
            onClick={() => handleQuickAction(a)}
            disabled={streaming || (uploading && a.action === "upload")}
          >
            {uploading && a.action === "upload" ? "Uploading..." : a.label}
          </button>
        ))}
      </div>

      {/* Hidden file input */}
      <input
        ref={fileInputRef}
        type="file"
        accept=".csv"
        style={{ display: "none" }}
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) handleFile(f);
          e.target.value = "";
        }}
      />

      {/* ── Input at BOTTOM ─────────────────────────────────── */}
      <div className="copilotInputArea copilotInputBottom">
        <button
          className="copilotAttachBtn"
          onClick={() => fileInputRef.current?.click()}
          aria-label="Attach file"
          title="Attach CSV"
          disabled={uploading}
        >
          {/* Paperclip icon */}
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.19 9.19a2 2 0 01-2.83-2.83l8.49-8.49"/></svg>
        </button>
        <textarea
          ref={inputRef}
          className="copilotInput"
          placeholder={PLACEHOLDERS[screen]}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          rows={1}
        />
        <button
          className="copilotSendBtn copilotSendIcon"
          onClick={streaming ? stopStreaming : handleSend}
          disabled={!streaming && !input.trim()}
          aria-label={streaming ? "Stop" : "Send"}
          title={streaming ? "Stop generating" : "Send message"}
        >
          {streaming ? (
            /* Stop icon (square) */
            <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="1"/></svg>
          ) : (
            /* Send arrow icon — upward arrow */
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 19V5"/><path d="M5 12l7-7 7 7"/></svg>
          )}
        </button>
      </div>
      <p style={{ margin: "4px 12px 0", fontSize: "10px", lineHeight: "1.3", color: "var(--text-tertiary, #666)", textAlign: "center" }}>
        Portfolio data is shared with AI providers (Anthropic, OpenAI) to power analysis. Your data is not used for model training.
      </p>
      </>
      )}
    </div>
  );
}
