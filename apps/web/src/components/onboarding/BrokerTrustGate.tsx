"use client";
/**
 * BrokerTrustGate — the screen before the broker connection (2026-09-10).
 *
 * Every fact here already existed somewhere on the site: the landing page's
 * trust strip, the privacy policy, the settings page. None of it was in the
 * one place it is actually read, the moment before a person hands over
 * broker access. The gate shows what Dawo sees, what it can never do, where
 * the data goes and how to take it back, then continues to SnapTrade.
 * Acknowledged once per browser session.
 */
import React, { useCallback, useEffect, useRef } from "react";
import { BROKER_CONNECTOR, TRUST_FACTS } from "@/lib/trust";

const ACK_KEY = "dawo_broker_trust_ack";

export function brokerTrustAcknowledged(): boolean {
  try { return sessionStorage.getItem(ACK_KEY) === "1"; } catch { return false; }
}

function acknowledge() {
  try { sessionStorage.setItem(ACK_KEY, "1"); } catch { /* ignore */ }
}

export function BrokerTrustGate({ open, onContinue, onClose }: { open: boolean; onContinue: () => void; onClose: () => void }) {
  const continueRef = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (!open) return;
    continueRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  const go = useCallback(() => { acknowledge(); onContinue(); }, [onContinue]);
  if (!open) return null;
  const h: React.CSSProperties = { fontSize: "0.64rem", fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", margin: "0 0 6px" };
  const ul: React.CSSProperties = { margin: 0, paddingLeft: 18, fontSize: "0.86rem", lineHeight: 1.5, color: "var(--text-2, var(--text))", display: "grid", gap: 4 };
  return (
    <div role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}
         style={{ position: "fixed", inset: 0, background: "var(--scrim, rgba(0,0,0,0.55))", zIndex: 1000, display: "flex", alignItems: "center", justifyContent: "center", padding: 16 }}>
      <div role="dialog" aria-modal="true" aria-labelledby="broker-trust-title"
           style={{ background: "var(--card)", color: "var(--text)", border: "1px solid var(--border)", borderRadius: 14, boxShadow: "var(--elev-3)", maxWidth: 560, width: "100%", maxHeight: "90vh", overflowY: "auto", padding: "22px 24px", display: "grid", gap: 16 }}>
        <div>
          <div style={h}>Before you connect</div>
          <h2 id="broker-trust-title" style={{ fontSize: "1.2rem", fontWeight: 700, margin: 0, lineHeight: 1.3 }}>What Dawo sees, what it can never do, and where your data goes.</h2>
        </div>
        <div><div style={h}>What Dawo sees</div><ul style={ul}>{TRUST_FACTS.sees.map((t) => <li key={t}>{t}</li>)}</ul></div>
        <div><div style={h}>What it can never do</div><ul style={ul}>{TRUST_FACTS.never.map((t) => <li key={t}>{t}</li>)}</ul></div>
        <div><div style={h}>Where your data goes</div><ul style={ul}>{TRUST_FACTS.where.map((t) => <li key={t}>{t}</li>)}</ul></div>
        <div><div style={h}>Taking it back</div><ul style={ul}>{TRUST_FACTS.leave.map((t) => <li key={t}>{t}</li>)}</ul></div>
        <p style={{ margin: 0, fontSize: "0.8rem", color: "var(--muted)" }}>
          The full terms are in the <a href="/privacy" target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent-text)" }}>privacy policy</a>. Dawo is research, not advice, and executes nothing.
        </p>
        <div style={{ display: "flex", gap: 10, justifyContent: "flex-end", flexWrap: "wrap" }}>
          <button type="button" onClick={onClose} style={{ font: "inherit", padding: "8px 14px", borderRadius: 8, border: "1px solid var(--border)", background: "transparent", color: "var(--text)", cursor: "pointer" }}>Not now</button>
          <button ref={continueRef} type="button" onClick={go} style={{ font: "inherit", fontWeight: 600, padding: "8px 16px", borderRadius: 8, border: "1px solid var(--accent)", background: "var(--accent)", color: "#fff", cursor: "pointer" }}>Continue to {BROKER_CONNECTOR} →</button>
        </div>
      </div>
    </div>
  );
}

/** Runs `connect` at once if the gate was acknowledged this session, else
 *  asks the caller to open it. Keeps the three connect entry points on one rule. */
export function connectWithTrust(connect: () => void, openGate: () => void) {
  if (brokerTrustAcknowledged()) connect(); else openGate();
}
