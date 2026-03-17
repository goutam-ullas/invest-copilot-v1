"use client";

import { useChat } from "@/providers/ChatProvider";

const SUGGESTIONS = [
  "Analyze AAPL for me",
  "What should I buy this week?",
  "Upload my portfolio",
  "Show my daily brief",
];

export function EmptyState() {
  const { sendMessage } = useChat();

  return (
    <div className="chatEmpty">
      <div className="chatEmptyTitle">Welcome to Onyx</div>
      <div className="chatEmptySub">
        I'm Alex, your equity research analyst. Ask me about any stock,
        upload your portfolio, or get your daily investment brief.
      </div>
      <div className="chatSuggestions">
        {SUGGESTIONS.map((s) => (
          <button
            key={s}
            className="chatSuggestion"
            onClick={() => sendMessage(s)}
          >
            {s}
          </button>
        ))}
      </div>
    </div>
  );
}
