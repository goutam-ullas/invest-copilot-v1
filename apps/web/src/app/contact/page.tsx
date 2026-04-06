"use client";

import { useState, FormEvent } from "react";
import { submitContact } from "@/lib/client";

export default function ContactPage() {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSending(true);
    setResult(null);
    try {
      const res = await submitContact({ name, email, message });
      if (res.ok) {
        setResult({ ok: true, text: "Message sent! We'll get back to you soon." });
        setName("");
        setEmail("");
        setMessage("");
      } else {
        setResult({ ok: false, text: res.error || "Something went wrong. Please try again." });
      }
    } catch {
      setResult({ ok: false, text: "Failed to send. Please try again later." });
    } finally {
      setSending(false);
    }
  }

  return (
    <main className="legalPage">
      <nav className="legalNav">
        <a href="/" className="legalNavBrand">Dawo</a>
        <div className="legalNavLinks">
          <a href="/#sample" className="legalNavLink">Sample</a>
          <a href="/#pricing" className="legalNavLink">Pricing</a>
          <a href="/login" className="legalNavLink">Sign in</a>
          <a href="/login" className="legalNavCta">Get started</a>
        </div>
      </nav>

      <h1 className="legalTitle">Contact Us</h1>
      <p style={{ color: "var(--muted)", marginBottom: "2rem", maxWidth: 520 }}>
        Have a question, feedback, or just want to say hi? Fill out the form below
        and we'll get back to you as soon as we can.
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

      <form onSubmit={handleSubmit} style={{ maxWidth: 520, display: "flex", flexDirection: "column", gap: "1rem" }}>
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
          Message <span style={{ color: "#dc3c3c" }}>*</span>
          <textarea
            required
            rows={5}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            placeholder="How can we help?"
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
            background: "var(--accent, #3388CC)",
            color: "#fff",
            fontWeight: 600,
            fontSize: "0.95rem",
            cursor: sending ? "not-allowed" : "pointer",
            opacity: sending ? 0.6 : 1,
            alignSelf: "flex-start",
          }}
        >
          {sending ? "Sending..." : "Send Message"}
        </button>
      </form>

      <p style={{ marginTop: "2rem", fontSize: "0.82rem", color: "var(--muted)" }}>
        You can also email us directly at{" "}
        <a href="mailto:contact@example.com" style={{ color: "var(--accent)" }}>contact@example.com</a>
      </p>
    </main>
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
  background: "var(--bg-elevated, #1a1a1a)",
  color: "var(--fg, #e0e0e0)",
  fontSize: "0.9rem",
  fontFamily: "inherit",
  outline: "none",
};
