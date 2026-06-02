"use client";

import { useCallback, useRef, useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import { portfolioImportCsv } from "@/lib/client";

// Lay-user discoverability (2026-06-02): the chips now span the full range —
// portfolio review, a true per-stock deep dive, sector value, and the market
// backdrop — so a novice sees what kinds of deep questions are possible, not
// just portfolio housekeeping.
const SUGGESTIONS = [
  { label: "What needs attention in my portfolio?", action: "msg" as const },
  { label: "Give me a deep dive on NVDA", action: "msg" as const },
  { label: "Are semiconductors cheap right now?", action: "msg" as const },
  { label: "What's the market regime telling us?", action: "msg" as const },
  { label: "How diversified am I really?", action: "msg" as const },
  { label: "Upload my portfolio", action: "upload" as const },
];

export function EmptyState() {
  const { sendMessage, setArtifact } = useChat();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);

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

  const handleClick = useCallback((s: typeof SUGGESTIONS[number]) => {
    if (s.action === "upload") {
      fileInputRef.current?.click();
    } else {
      sendMessage(s.label);
    }
  }, [sendMessage]);

  return (
    <div className="chatEmpty">
      <div className="chatEmptyTitle">Talk to Dawo</div>
      <div className="chatEmptySub">
        Dawo knows your portfolio and analyzes thousands of stocks, sectors, and
        the market. Ask for a deep dive on any holding or idea — or get the big picture.
      </div>
      <div className="chatSuggestions">
        {SUGGESTIONS.map((s) => (
          <button
            key={s.label}
            className="chatSuggestion"
            onClick={() => handleClick(s)}
            disabled={uploading && s.action === "upload"}
          >
            {uploading && s.action === "upload" ? "Uploading..." : s.label}
          </button>
        ))}
      </div>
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
    </div>
  );
}
