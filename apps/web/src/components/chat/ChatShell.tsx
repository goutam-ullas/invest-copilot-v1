"use client";

import { useEffect, useRef } from "react";
import { useChat } from "@/providers/ChatProvider";
import { ChatMessage } from "./ChatMessage";
import { ChatInput } from "./ChatInput";
import { EmptyState } from "./EmptyState";

export function ChatShell() {
  const { messages, toggleChatDrawer } = useChat();
  const bottomRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  return (
    <div className="chatPanel">
      <div className="chatDrawerHeader">
        <span className="chatDrawerTitle">Chat with the Analyst</span>
        <button className="chatDrawerCloseBtn" onClick={toggleChatDrawer} aria-label="Collapse chat">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="9 18 15 12 9 6" />
            <line x1="4" y1="6" x2="4" y2="18" />
          </svg>
        </button>
      </div>
      {messages.length === 0 ? (
        <EmptyState
          screen="portfolio"
          holdings={[]}
          hasPortfolio={false}
          onSend={(msg) => {/* ChatShell is legacy; no-op */}}
          onUpload={() => {}}
        />
      ) : (
        <div className="chatMessages">
          {messages
            .filter((m): m is Extract<typeof m, { type: "user" | "assistant" }> => m.type === "user" || m.type === "assistant")
            .map((m) => (
              <ChatMessage key={m.id} msg={{ id: m.id, role: m.type, content: m.content, timestamp: m.ts, streaming: m.type === "assistant" ? m.streaming : undefined }} />
            ))}
          <div ref={bottomRef} />
        </div>
      )}
      <ChatInput />
    </div>
  );
}
