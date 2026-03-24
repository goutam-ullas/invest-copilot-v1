"use client";

import { useRef, useEffect, useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import { ChatMessage } from "./ChatMessage";
import type { Screen } from "@/components/layout/AppLayout";

type Props = {
  screen: Screen;
  onOpenResearch: (symbol: string) => void;
  onNavigate: (s: Screen) => void;
  onClose: () => void;
};

const PLACEHOLDERS: Record<Screen, string> = {
  today: "Ask about today's alerts...",
  strategy: "Ask why Dawo recommends this...",
  holdings: "Ask about any holding...",
};

const QUICK_ACTIONS: Record<Screen, { label: string; message: string }[]> = {
  today: [
    { label: "Review my portfolio", message: "Review my portfolio" },
    { label: "What's risky?", message: "What are my biggest risks right now?" },
    { label: "Where to invest?", message: "Where should I invest new money?" },
  ],
  strategy: [
    { label: "Explain the trades", message: "Explain why you recommend these trades" },
    { label: "What if I skip?", message: "What happens if I don't rebalance?" },
    { label: "Run again", message: "Re-run the strategy analysis" },
  ],
  holdings: [
    { label: "Biggest risk?", message: "Which holding is my biggest risk?" },
    { label: "What to trim?", message: "Which positions should I trim?" },
    { label: "Sector gaps", message: "What sectors am I missing?" },
  ],
};

export function CopilotPanel({ screen, onOpenResearch, onNavigate, onClose }: Props) {
  const {
    messages, streaming, sendMessage, stopStreaming,
    sessions, currentSessionId, newSession, switchSession, deleteSession,
  } = useChat();
  const [showSessions, setShowSessions] = useState(false);
  const [input, setInput] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleSend = () => {
    const text = input.trim();
    if (!text || streaming) return;
    setInput("");

    // Detect navigation/slide-over triggers before sending
    const lower = text.toLowerCase();
    const STOP_WORDS = new Set(["a","an","the","at","me","my","it","is","on","to","do","in","up","if","or","so","no","of","for"]);
    const tickerMatch = lower.match(/(?:analy[sz]e|research|look at|tell me about)\s+([a-z]{1,5})\b/i);
    if (tickerMatch && !STOP_WORDS.has(tickerMatch[1])) {
      onOpenResearch(tickerMatch[1].toUpperCase());
    } else if (lower.includes("strategy") || lower.includes("rebalance") || lower.includes("what should i do") || lower.includes("action plan")) {
      onNavigate("strategy");
    } else if (lower.includes("my holdings") || lower.includes("my positions") || lower.includes("my portfolio")) {
      onNavigate("holdings");
    } else if (lower.includes("new money") || lower.includes("where to invest") || lower.includes("where should i invest") || lower.includes("deploy cash")) {
      // Could open contribution slide-over in future
    }

    sendMessage(text);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleQuickAction = (msg: string) => {
    setInput("");
    sendMessage(msg);
  };

  return (
    <div className="copilotPanel">
      <div className="copilotHeader">
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span className="copilotTitle">Dawo Copilot</span>
          <button
            className="copilotChip"
            onClick={() => setShowSessions((p) => !p)}
            style={{ fontSize: "0.7rem", padding: "2px 8px" }}
          >
            {showSessions ? "Hide" : "History"}
          </button>
          <button
            className="copilotChip"
            onClick={() => { newSession(); setShowSessions(false); }}
            style={{ fontSize: "0.7rem", padding: "2px 8px" }}
          >
            + New
          </button>
        </div>
        <button className="copilotClose" onClick={onClose} aria-label="Close">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
        </button>
      </div>

      {/* Session list */}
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

      {/* Input at TOP */}
      <div className="copilotInputArea">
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
          className="copilotSendBtn"
          onClick={streaming ? stopStreaming : handleSend}
          disabled={!streaming && !input.trim()}
        >
          {streaming ? "Stop" : "Send"}
        </button>
      </div>

      {/* Quick Actions */}
      <div className="copilotChips">
        {QUICK_ACTIONS[screen]?.map((a) => (
          <button
            key={a.label}
            className="copilotChip"
            onClick={() => handleQuickAction(a.message)}
            disabled={streaming}
          >
            {a.label}
          </button>
        ))}
      </div>

      {/* Messages */}
      <div className="copilotMessages">
        {messages.length === 0 && (
          <div className="copilotEmpty">
            Ask Dawo anything about your portfolio, strategy, or any stock.
          </div>
        )}
        {messages.map((m) => (
          <ChatMessage key={m.id} msg={m} />
        ))}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
