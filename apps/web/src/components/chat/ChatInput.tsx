"use client";

import { useRef, useState, useCallback, type KeyboardEvent, type DragEvent } from "react";
import { useChat } from "@/providers/ChatProvider";
import { portfolioImportCsv } from "@/lib/client";

type QuickAction = {
  label: string;
  msg?: string;
  artifact?: { type: string; symbol?: string };
};

type QuickActionExtra = QuickAction & { navigate?: string };
const QUICK_ACTIONS: QuickActionExtra[] = [
  { label: "Review portfolio", artifact: { type: "portfolio_review" } },
  { label: "Where to invest?", artifact: { type: "contribution" } },
  // 2026-05-18 — chip now navigates to the canonical Updates feed.
  { label: "Today's updates", navigate: "updates" },
  { label: "Tax overview", artifact: { type: "tax_summary" } },
];

export function ChatInput() {
  const { sendMessage, streaming, stopStreaming, setArtifact, messages } = useChat();
  const [text, setText] = useState("");
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleSend = useCallback(() => {
    if (!text.trim() || streaming) return;
    sendMessage(text);
    setText("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  }, [text, streaming, sendMessage]);

  const handleKeyDown = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        handleSend();
      }
    },
    [handleSend]
  );

  const handleInput = useCallback(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 200) + "px";
  }, []);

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

  const onDrop = useCallback((e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files[0];
    if (file) handleFile(file);
  }, [handleFile]);

  const onFileChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) handleFile(file);
    e.target.value = "";
  }, [handleFile]);

  const showQuickActions = !streaming;

  return (
    <div className="chatInputWrap">
      {showQuickActions && (
        <div className="quickActions">
          {QUICK_ACTIONS.map((a) => (
            <button
              key={a.label}
              className="quickActionBtn"
              onClick={() => {
                if (a.navigate) {
                  try { window.location.hash = a.navigate; } catch { /* noop */ }
                } else if (a.artifact) {
                  setArtifact(a.artifact as any);
                } else if (a.msg) {
                  sendMessage(a.msg);
                }
              }}
            >
              {a.label}
            </button>
          ))}
          <button className="quickActionBtn" onClick={() => fileInputRef.current?.click()}>
            Upload portfolio CSV
          </button>
        </div>
      )}
      <div
        className="chatInputInner"
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        style={dragging ? { outline: "2px dashed var(--text-2)", outlineOffset: 4 } : undefined}
      >
        {uploading && (
          <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginBottom: 8 }}>Uploading portfolio...</div>
        )}
        <textarea
          ref={textareaRef}
          className="chatInputField"
          placeholder={dragging ? "Drop your CSV here..." : "Ask the Analyst anything about your portfolio..."}
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            handleInput();
          }}
          onKeyDown={handleKeyDown}
          rows={1}
        />
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv"
          style={{ display: "none" }}
          onChange={onFileChange}
        />
        <div className="chatInputActions">
          <button className="chatAttachBtn" onClick={() => fileInputRef.current?.click()} aria-label="Upload file">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48" />
            </svg>
          </button>
          {streaming ? (
            <button className="chatSendBtn" onClick={stopStreaming} aria-label="Stop">
              <svg width="14" height="14" viewBox="0 0 14 14" fill="currentColor">
                <rect x="2" y="2" width="10" height="10" rx="1" />
              </svg>
            </button>
          ) : (
            <button className="chatSendBtn" onClick={handleSend} disabled={!text.trim()} aria-label="Send">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <path d="M22 2L11 13" />
                <path d="M22 2L15 22L11 13L2 9L22 2Z" />
              </svg>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
