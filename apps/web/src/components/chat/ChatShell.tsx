"use client";

import { useEffect, useRef } from "react";
import { useChat } from "@/providers/ChatProvider";
import { ChatMessage } from "./ChatMessage";
import { ChatInput } from "./ChatInput";
import { EmptyState } from "./EmptyState";

export function ChatShell() {
  const { messages } = useChat();
  const bottomRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  return (
    <div className="chatPanel">
      {messages.length === 0 ? (
        <EmptyState />
      ) : (
        <div className="chatMessages">
          {messages.map((msg) => (
            <ChatMessage key={msg.id} msg={msg} />
          ))}
          <div ref={bottomRef} />
        </div>
      )}
      <ChatInput />
    </div>
  );
}
