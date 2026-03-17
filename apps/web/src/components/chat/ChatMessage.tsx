"use client";

import type { ChatMessage as ChatMessageType } from "@/lib/chat-types";

export function ChatMessage({ msg }: { msg: ChatMessageType }) {
  return (
    <div className={`chatMsg ${msg.role}`}>
      {msg.role === "assistant" ? (
        <div>
          {msg.content.split("\n").map((line, i) => (
            <p key={i}>{line || "\u00A0"}</p>
          ))}
          {msg.streaming && <span className="streamCursor" />}
        </div>
      ) : (
        msg.content
      )}
    </div>
  );
}
