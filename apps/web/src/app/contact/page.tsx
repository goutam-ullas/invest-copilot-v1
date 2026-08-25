"use client";

import { Suspense, useState, useEffect, FormEvent } from "react";
import { useSearchParams } from "next/navigation";
import { submitContact } from "@/lib/client";

const PRESETS: Record<string, { title: string; subtitle: string; placeholder: string; prefill: string }> = {
  waitlist: {
    title: "Join the Advisor Waitlist",
    subtitle: "Interested in the Advisor plan for managing client portfolios? Leave your details and we'll notify you as soon as it launches.",
    placeholder: "Tell us about your practice — how many clients, what tools you use today, etc.",
    prefill: "[Advisor waitlist] ",
  },
};

function ContactPageInner() {
  const searchParams = useSearchParams();
  const reason = searchParams.get("reason") || "";
  const preset = PRESETS[reason];

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (preset?.prefill) setMessage(preset.prefill);
  }, [preset?.prefill]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSending(true);
    setResult(null);
    try {
      const res = await submitContact({ name, email, message });
      if (res.ok) {
        const successText = preset
          ? "You're on the list! We'll reach out when the Advisor plan launches."
          : "Message sent! We'll get back to you soon.";
        setResult({ ok: true, text: successText });
        setName("");
        setEmail("");
        setMessage(preset?.prefill || "");
      } else {
        setResult({ ok: false, text: res.error || "Something went wrong. Please try again." });
      }
    } catch {
      setResult({ ok: false, text: "Failed to send. Please try again later." });
    } finally {
      setSending(false);
    }
  }

  const title = preset?.title || "Contact Us";
  const subtitle = preset?.subtitle || "Have a question, feedback, or just want to say hi? Fill out the form below and we'll get back to you as soon as we can.";
  const placeholder = preset?.placeholder || "How can we help?";

  return (
    <div className="authPageCentered">
      <div className="authFormPanel">
        <div className="authFormInner">
          <a href="/" className="authBackHome">← Back to home</a>
          <div className="authLogo">Dawo</div>
          <h2 className="authFormTitle">{title}</h2>
          <p style={{ color: "var(--muted)", fontSize: "0.88rem", lineHeight: 1.55, marginBottom: "1.5rem" }}>
            {subtitle}
          </p>

          {result && (
        <div
          style={{
            padding: "0.75rem 1rem",
            borderRadius: 8,
            marginBottom: "1.5rem",
            maxWidth: 520,
            background: result.ok ? "rgba(51,136,204,0.12)" : "rgba(220,60,60,0.12)",
            color: result.ok ? "var(--accent)" : "#dc3c3c",
            fontSize: "0.9rem",
          }}
        >
          {result.text}
        </div>
      )}

          <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
        <label style={labelStyle}>
          Name
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Your name (optional)"
            style={inputStyle}
          />
        </label>

        <label style={labelStyle}>
          Email <span style={{ color: "#dc3c3c" }}>*</span>
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="contact@example.com"
            style={inputStyle}
          />
        </label>

        <label style={labelStyle}>
          Message {!preset && <span style={{ color: "#dc3c3c" }}>*</span>}
          <textarea
            required={!preset}
            rows={5}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            placeholder={placeholder}
            style={{ ...inputStyle, resize: "vertical", minHeight: 100 }}
          />
        </label>

        <button
          type="submit"
          disabled={sending}
          style={{
            padding: "0.7rem 1.5rem",
            borderRadius: 8,
            border: "none",
            background: "var(--accent, #1A8FD4)",
            color: "#fff",
            fontWeight: 600,
            fontSize: "0.95rem",
            cursor: sending ? "not-allowed" : "pointer",
            opacity: sending ? 0.6 : 1,
            alignSelf: "flex-start",
          }}
        >
          {sending ? "Sending..." : preset ? "Join Waitlist" : "Send Message"}
        </button>
      </form>

          <p style={{ marginTop: "1.5rem", fontSize: "0.82rem", color: "var(--muted)" }}>
            Or email us directly at{" "}
            <a href="mailto:contact@example.com" style={{ color: "var(--accent)" }}>contact@example.com</a>
          </p>
        </div>
      </div>
    </div>
  );
}

export default function ContactPage() {
  return (
    <Suspense fallback={<div className="authPageCentered" style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>Loading…</div>}>
      <ContactPageInner />
    </Suspense>
  );
}

const labelStyle: React.CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: "0.35rem",
  fontSize: "0.88rem",
  fontWeight: 500,
  color: "var(--fg, #e0e0e0)",
};

const inputStyle: React.CSSProperties = {
  padding: "0.6rem 0.75rem",
  borderRadius: 8,
  border: "1px solid var(--border, #333)",
  background: "var(--input-bg)",
  color: "var(--text)",
  fontSize: "0.9rem",
  fontFamily: "inherit",
  outline: "none",
};
