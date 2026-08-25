"use client";

/**
 * /diagnose — Door A, open to anyone.
 *
 * The largest group of arrivals already hold things and want to know what
 * they are actually exposed to. The Portfolio tab answers that far better,
 * and needs a broker connection or a CSV first — so it cannot be the first
 * thing a stranger meets.
 *
 * Like /lab, this is deliberately not the app shell: no rail, no copilot, no
 * auth probe. Nothing on this page needs a session, and mounting the
 * authenticated bundle to prove it would be self-defeating.
 */

import React from "react";
import Link from "next/link";
import { SketchDiagnosis } from "@/components/diagnose/SketchDiagnosis";

export default function DiagnosePage() {
  const [capturing, setCapturing] = React.useState<string | null>(null);

  return (
    <div style={{ minHeight: "100vh", background: "var(--bg)", color: "var(--text)" }}>
      <header
        style={{
          display: "flex", alignItems: "center", justifyContent: "space-between",
          gap: 16, padding: "14px 22px", borderBottom: "1px solid var(--border)",
          position: "sticky", top: 0, background: "var(--bg)", zIndex: 10,
        }}
      >
        <Link href="/" style={{ fontWeight: 700, fontSize: "0.95rem", color: "var(--text)", textDecoration: "none" }}>
          Dawo
        </Link>
        <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
          <Link href="/lab" style={{ fontSize: "0.82rem", color: "var(--text-2)", textDecoration: "none" }}>
            Open the lab
          </Link>
          <Link href="/login" style={{ fontSize: "0.82rem", color: "var(--text-2)", textDecoration: "none" }}>
            Sign in
          </Link>
        </div>
      </header>

      <main style={{ maxWidth: 720, margin: "0 auto", padding: "36px 22px 90px" }}>
        <div style={{ marginBottom: 26, display: "grid", gap: 9 }}>
          <h1 style={{ fontSize: "1.55rem", fontWeight: 650, margin: 0, letterSpacing: "-0.01em" }}>
            What are you actually holding?
          </h1>
          <p style={{ margin: 0, fontSize: "0.9rem", lineHeight: 1.65, color: "var(--text-2)", maxWidth: "56ch" }}>
            Type your biggest few positions and roughly what share each is. You do
            not need to be precise and you do not need to connect anything —
            concentration, sector and geography show up from a sketch. It takes
            about twenty seconds.
          </p>
        </div>

        <SketchDiagnosis onCapture={(symbol) => setCapturing(symbol)} />

        {capturing && (
          <div
            style={{
              marginTop: 24, padding: "18px 20px", borderRadius: 10,
              border: "1px solid var(--accent-border)", background: "var(--accent-bg)",
              display: "grid", gap: 10,
            }}
          >
            <div style={{ fontSize: "0.92rem", fontWeight: 600 }}>
              Answering it is the part that lasts
            </div>
            <p style={{ margin: 0, fontSize: "0.84rem", lineHeight: 1.65, color: "var(--text-2)", maxWidth: "56ch" }}>
              Write down what you think about {capturing} and what would change your
              mind. A free account keeps it, and tells you when the thing you named
              actually happens — which is the difference between having an opinion
              and having a record.
            </p>
            <Link
              href="/signup"
              style={{
                justifySelf: "start", padding: "9px 16px", borderRadius: 7,
                background: "var(--accent)", color: "#fff", fontSize: "0.85rem",
                fontWeight: 600, textDecoration: "none",
              }}
            >
              Create a free account →
            </Link>
          </div>
        )}
      </main>
    </div>
  );
}
