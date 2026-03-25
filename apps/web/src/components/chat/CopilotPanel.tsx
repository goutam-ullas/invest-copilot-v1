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
  portfolio: "Ask about your portfolio...",
  strategy: "Ask about what to do next...",
  research: "Ask about any stock or ETF...",
};

const QUICK_ACTIONS: Record<Screen, { label: string; message: string }[]> = {
  portfolio: [
    { label: "Biggest risk?", message: "Which holding is my biggest risk and why?" },
    { label: "What if tech crashes?", message: "What would happen to my portfolio if tech stocks drop 30%?" },
    { label: "Missing sectors?", message: "What sectors am I missing and does it matter?" },
  ],
  strategy: [
    { label: "What changed?", message: "What changed in my portfolio since yesterday?" },
    { label: "Where to invest?", message: "Where should I put new money right now?" },
    { label: "Rebalance?", message: "Should I rebalance my portfolio? What trades do you recommend?" },
  ],
  research: [
    { label: "Compare holdings", message: "Compare my top 3 holdings — which is strongest?" },
    { label: "Best opportunity?", message: "Which stock in my portfolio has the most upside?" },
    { label: "Any red flags?", message: "Are there any forensic or quality red flags in my holdings?" },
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
    } else if (lower.includes("insight") || lower.includes("analysis") || lower.includes("what did dawo find") || lower.includes("what should i do") || lower.includes("strategy") || lower.includes("my holdings") || lower.includes("my positions") || lower.includes("my portfolio") || lower.includes("review")) {
      onNavigate("portfolio");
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
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
          </button>
          <button className="copilotIconBtn" onClick={onClose} aria-label="Close" title="Close">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
          </button>
        </div>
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
