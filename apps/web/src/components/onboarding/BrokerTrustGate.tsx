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
import { BROKER_CONNECTOR, TRUST_GATE } from "@/lib/trust";

/** Once per person, not per session: a returning user connecting a second
 *  account has read it. Keyed by a short hash of the email so the address
 *  itself is not written into storage; a demo session (no email) is keyed
 *  per browser. */
function ackKey(who: string | null | undefined): string {
  const s = (who || "").trim().toLowerCase();
  let h = 5381;
  for (let i = 0; i < s.length; i++) h = ((h * 33) ^ s.charCodeAt(i)) >>> 0;
  return `dawo_broker_trust_ack:${s ? h.toString(36) : "anon"}`;
}

export function brokerTrustAcknowledged(who?: string | null): boolean {
  try { return localStorage.getItem(ackKey(who)) === "1"; } catch { return false; }
}

function acknowledge(who?: string | null) {
  try { localStorage.setItem(ackKey(who), "1"); } catch { /* ignore */ }
}

export function BrokerTrustGate({ open, onContinue, onClose, who }: { open: boolean; onContinue: () => void; onClose: () => void; who?: string | null }) {
  const continueRef = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (!open) return;
    continueRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  const go = useCallback(() => { acknowledge(who); onContinue(); }, [onContinue, who]);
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
          <h2 id="broker-trust-title" style={{ fontSize: "1.2rem", fontWeight: 700, margin: 0, lineHeight: 1.3 }}>Dawo reads your accounts. It can never touch them.</h2>
        </div>
        <div><div style={h}>What it can never do</div><ul style={ul}>{TRUST_GATE.never.map((t) => <li key={t}>{t}</li>)}</ul></div>
        <div><div style={h}>Where your data goes</div><p style={{ ...ul, paddingLeft: 0, listStyle: "none" }}>{TRUST_GATE.where}</p></div>
        <div><div style={h}>Taking it back</div><p style={{ ...ul, paddingLeft: 0 }}>{TRUST_GATE.leave}</p></div>
        <div>
          <div style={h}>You can start lighter</div>
          <p style={{ ...ul, paddingLeft: 0 }}>
            Manual positions, CSV uploads and screenshots work before broker access. Connect {BROKER_CONNECTOR} only when you want Dawo to keep the portfolio current for watches and tax-cost maps.
          </p>
        </div>
        <p style={{ margin: 0, fontSize: "0.8rem", color: "var(--muted)" }}>
          Positions, balances and transactions arrive through {BROKER_CONNECTOR}, read-only. The detail is in the <a href="/privacy" target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent-text)" }}>privacy policy</a>. Research, not advice; nothing is executed and nothing is recommended, here or through any assistant you connect to Dawo.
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
export function connectWithTrust(connect: () => void, openGate: () => void, who?: string | null) {
  if (brokerTrustAcknowledged(who)) connect(); else openGate();
}
