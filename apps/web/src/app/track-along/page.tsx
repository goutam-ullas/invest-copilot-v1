"use client";

/**
 * /track-along — the standalone (public-URL) Track-Along replication page.
 *
 * The body is the shared <TrackAlongDashboard/> so this page and the in-app Track-Along view render the
 * exact same thing. This page adds only the marketing chrome (nav + header) and mounts AuthProvider so a
 * signed-in Pro user gets real data here too. In-app, AppLayout renders the same TrackAlongDashboard.
 *
 * Positions + reasoning, not performance. Research, not advice; Dawo never trades or moves money. The
 * server gates each endpoint with require_plan("pro"); the dashboard renders a locked preview on 403.
 */

import React from "react";
import { AuthProvider } from "@/providers/AuthProvider";
import { TrackAlongDashboard } from "@/components/track-along/TrackAlongDashboard";
import { MobileMenuToggle } from "@/components/landing/LandingInteractive";

export default function TrackAlongPage() {
  return (
    <AuthProvider skipRedirect>
      <div className="landing">
        <nav className="landingNav">
          <a href="/" className="landingBrand">Dawo</a>
          <div className="landingNavLinks">
            <a href="/methodology" className="landingNavLink">Methodology</a>
            <a href="/login" className="landingNavLink">Sign in</a>
            <a href="/demo" className="landingNavCta">See it live</a>
          </div>
          <MobileMenuToggle />
        </nav>
        <main style={{ maxWidth: 1000, margin: "0 auto", padding: "40px 24px 80px", color: "var(--text)" }}>
          <header style={{ marginBottom: 24 }}>
            <h1 style={{ fontSize: "2rem", fontWeight: 800, margin: 0 }}>Track-Along</h1>
            <p style={{ marginTop: 8, fontSize: "0.92rem", color: "var(--muted)", lineHeight: 1.55 }}>
              The systematic paper book: current pod weights, each monthly rebalance with the reasoning, and a retail
              ETF-proxy with its fidelity disclosed.
            </p>
          </header>
          <TrackAlongDashboard />
        </main>
      </div>
    </AuthProvider>
  );
}
