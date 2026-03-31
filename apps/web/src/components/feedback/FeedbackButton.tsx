"use client";

import { useState, useRef, useEffect } from "react";
import { sendFeedback } from "@/lib/client";

const CATEGORIES = [
  { value: "bug", label: "Bug" },
  { value: "feature", label: "Feature Request" },
  { value: "praise", label: "Love It" },
  { value: "general", label: "Other" },
];

export function FeedbackButton() {
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState("general");
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  // Close on outside click
  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  const handleSubmit = async () => {
    if (!message.trim()) return;
    setSending(true);
    try {
      const page = typeof window !== "undefined" ? window.location.hash || "/" : "";
      await sendFeedback({ category, message, page });
      setSent(true);
      setMessage("");
      setTimeout(() => {
        setSent(false);
        setOpen(false);
      }, 2000);
    } catch {
      // Fail silently — feedback is non-critical
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="feedbackContainer" ref={ref}>
      {open && (
        <div className="feedbackPopover">
          <div className="feedbackHeader">
            <span>Send Feedback</span>
            <button className="feedbackCloseBtn" onClick={() => setOpen(false)}>&times;</button>
          </div>
          {sent ? (
            <div className="feedbackSent">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="var(--tone-good)" strokeWidth="2"><path d="M20 6L9 17l-5-5" /></svg>
              <span>Thanks for your feedback!</span>
            </div>
          ) : (
            <>
              <div className="feedbackCategories">
                {CATEGORIES.map((c) => (
                  <button
                    key={c.value}
                    className={`feedbackCatBtn ${category === c.value ? "feedbackCatActive" : ""}`}
                    onClick={() => setCategory(c.value)}
                  >
                    {c.label}
                  </button>
                ))}
              </div>
              <textarea
                className="feedbackTextarea"
                placeholder="Tell us what you think..."
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                rows={4}
                maxLength={2000}
                autoFocus
              />
              <button
                className="feedbackSubmitBtn"
                onClick={handleSubmit}
                disabled={sending || !message.trim()}
              >
                {sending ? "Sending..." : "Send"}
              </button>
            </>
          )}
        </div>
      )}
      <button
        className="feedbackFab"
        onClick={() => { setOpen((p) => !p); setSent(false); }}
        title="Send feedback"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
          <path d="M8 10h.01" /><path d="M12 10h.01" /><path d="M16 10h.01" />
        </svg>
      </button>
    </div>
  );
}
