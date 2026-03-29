"use client";

import { useRef, useEffect, useState, useCallback } from "react";
import { useChat } from "@/providers/ChatProvider";
import { ChatMessage } from "./ChatMessage";
import { portfolioImportCsv } from "@/lib/client";
import type { Screen } from "@/components/layout/AppLayout";

type Props = {
  screen: Screen;
  onOpenResearch: (symbol: string) => void;
  onNavigate: (s: Screen) => void;
  onClose: () => void;
};

const PLACEHOLDERS: Record<Screen, string> = {
  portfolio: "Ask about your portfolio...",
  strategy: "Ask about what to do next...",
  research: "Ask about any stock or ETF...",
};

type QuickAction = {
  label: string;
  message?: string;
  action?: "upload";
};

const QUICK_ACTIONS: Record<Screen, QuickAction[]> = {
  portfolio: [
    { label: "Biggest risk?", message: "Which holding is my biggest risk and why?" },
    { label: "What if tech crashes?", message: "What would happen to my portfolio if tech stocks drop 30%?" },
    { label: "Missing sectors?", message: "What sectors am I missing and does it matter?" },
    { label: "Review holdings", message: "Review my portfolio — what needs attention?" },
    { label: "Daily brief", message: "Show me today's brief" },
    { label: "Upload CSV", action: "upload" },
  ],
  strategy: [
    { label: "Where to invest?", message: "Where should I invest new money right now?" },
    { label: "Rebalance?", message: "Should I rebalance my portfolio? What trades do you recommend?" },
    { label: "What changed?", message: "What changed in my portfolio since yesterday?" },
    { label: "Set a goal", message: "Help me set an investment goal for retirement" },
    { label: "Pending actions", message: "What actions are pending in my portfolio?" },
    { label: "Connect broker", message: "Connect my brokerage account via Plaid" },
  ],
  research: [
    { label: "Compare holdings", message: "Compare my top 3 holdings — which is strongest?" },
    { label: "Best opportunity?", message: "Which stock in my portfolio has the most upside?" },
    { label: "Any red flags?", message: "Are there any forensic or quality red flags in my holdings?" },
    { label: "Analyze NVDA", message: "Analyze NVDA — give me the full research" },
    { label: "Earnings this week", message: "What earnings are coming up this week for my holdings?" },
    { label: "Top ideas today", message: "Show me today's brief with top stock ideas" },
  ],
};

export function CopilotPanel({ screen, onOpenResearch, onNavigate, onClose }: Props) {
  const {
    messages, streaming, thinking, thinkingSlow, streamError,
    sendMessage, stopStreaming, retryLastMessage, setArtifact,
    sessions, currentSessionId, newSession, switchSession, deleteSession,
  } = useChat();
  const [showSessions, setShowSessions] = useState(false);
  const [input, setInput] = useState("");
  const [uploading, setUploading] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleFile = useCallback(async (file: File) => {
    if (!file.name.toLowerCase().endsWith(".csv")) {
      sendMessage("I tried to upload a file but it wasn't a CSV. Please upload a .csv portfolio file.");
      return;
    }
    setUploading(true);
    try {
      const result = await portfolioImportCsv(file);
      if ((result as any)?.ok) {
        sendMessage(`I've uploaded my portfolio (${file.name}). Show me a summary.`);
        setArtifact({ type: "portfolio_summary" });
      } else {
        sendMessage(`Portfolio upload failed for ${file.name}. Can you help me fix the format?`);
      }
    } catch {
      sendMessage(`Portfolio upload failed for ${file.name}. Can you help me troubleshoot?`);
    } finally {
      setUploading(false);
    }
  }, [sendMessage, setArtifact]);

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
            aria-label={showSessions ? "Hide history" : "Chat history"}
            title={showSessions ? "Hide history" : "Chat history"}
          >
            {/* Clock / history icon */}
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
          </button>
          <button className="copilotIconBtn" onClick={onClose} aria-label="Minimize" title="Minimize">
            {/* Chevron-right / minimize icon */}
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polyline points="9 18 15 12 9 6"/></svg>
          </button>
        </div>
      </div>

      {/* ── Session list ────────────────────────────────────── */}
      {showSessions && (
        <div className="copilotSessions">
          {sessions.map((s) => (
            <div
              key={s.id}
              className={`copilotSession ${s.id === currentSessionId ? "copilotSessionActive" : ""}`}
              onClick={() => { switchSession(s.id); setShowSessions(false); }}
            >
              <span className="copilotSessionTitle">{s.title || "Chat"}</span>
              <button
                className="copilotSessionDelete"
                onClick={(e) => { e.stopPropagation(); deleteSession(s.id); }}
                aria-label="Delete"
              >
                ×
              </button>
            </div>
          ))}
          {sessions.length === 0 && (
            <div style={{ padding: "8px 12px", fontSize: "0.78rem", color: "var(--muted)" }}>No conversations yet</div>
          )}
        </div>
      )}

      {/* ── Messages (flex: 1, scrollable) ──────────────────── */}
      <div className="copilotMessages">
        {messages.length === 0 && (
          <div className="copilotEmpty">
            Ask Dawo anything about your portfolio, strategy, or any stock.
          </div>
        )}
        {messages.map((m) => (
          <ChatMessage key={m.id} msg={m} />
        ))}
        {/* Thinking indicator — shown after user sends, before first token */}
        {thinking && (
          <div className="copilotThinking">
            <span className="thinkingDot" />
            <span className="thinkingDot" />
            <span className="thinkingDot" />
            <span className="thinkingLabel">
              {thinkingSlow ? "Taking longer than expected..." : "Thinking..."}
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
            /* Send arrow icon */
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
          )}
        </button>
      </div>
    </div>
  );
}
