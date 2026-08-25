"use client";

/**
 * /lab — the front door.
 *
 * Every computation the strategy lab performs already works without an account:
 * eighteen of the transition router's endpoints take no user at all, which
 * means a visitor can build a mix, run it through a century of history, and
 * see what it did in 1973 and 2008 and 2022 before being asked for anything.
 * Until now that surface sat behind the auth gate, so nobody ever reached it.
 *
 * This page is deliberately not the app shell. No rail, no copilot, no auth
 * probe — the whole point is that nothing here needs a session, and mounting
 * the authenticated bundle to prove it would be self-defeating.
 *
 * The account prompt lives inside `LabStage` (`anonymous`), at the moment
 * there is a mix worth keeping, and it withholds nothing to create that
 * moment.
 */

import React from "react";
import Link from "next/link";
import { LabStage } from "@/components/plan/LabStage";

export default function LabPage() {
  return (
    <div style={{ minHeight: "100vh", background: "var(--bg)", color: "var(--text)" }}>
      <header
        style={{
          display: "flex", alignItems: "center", justifyContent: "space-between",
          gap: 16, padding: "14px 22px", borderBottom: "1px solid var(--border)",
          position: "sticky", top: 0, background: "var(--bg)", zIndex: 10,
        }}
      >
        <Link
          href="/"
          style={{ fontWeight: 700, fontSize: "0.95rem", color: "var(--text)", textDecoration: "none" }}
        >
          Dawo
        </Link>
        <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
          <Link
            href="/login"
            style={{ fontSize: "0.82rem", color: "var(--text-2)", textDecoration: "none" }}
          >
            Sign in
          </Link>
          <Link
            href="/signup"
            style={{
              fontSize: "0.82rem", fontWeight: 600, color: "#fff", background: "var(--accent)",
              padding: "7px 14px", borderRadius: 7, textDecoration: "none",
            }}
          >
            Create a free account
          </Link>
        </div>
      </header>

      <main style={{ maxWidth: 1180, margin: "0 auto", padding: "28px 22px 80px" }}>
        <div style={{ marginBottom: 22, maxWidth: "62ch", display: "grid", gap: 8 }}>
          <h1 style={{ fontSize: "1.5rem", fontWeight: 650, margin: 0, letterSpacing: "-0.01em" }}>
            Build an asset mix and test it against history
          </h1>
          <p style={{ margin: 0, fontSize: "0.88rem", lineHeight: 1.65, color: "var(--text-2)" }}>
            Move the weights and watch what the mix did through the inflation of the
            1970s, 2008, and 2022 — measured over the window the data can honestly
            support, and told plainly when that window is shorter than you would like.
            No account, and nothing to fill in.
          </p>
        </div>

        <LabStage anonymous seedPoint="R10" onNext={() => { /* no next stage without an account */ }} />
      </main>
    </div>
  );
}
