"use client";

import { useEffect, useRef } from "react";
import { AuthProvider, useAuth } from "@/providers/AuthProvider";
import { useRouter } from "next/navigation";
import { requestTaxCostMapFocus, TAX_COST_MAP_HASH } from "@/lib/taxCostFocus";
import { parseHash, SYMBOL_HASH_PREFIX } from "@/lib/hashRoute";

/**
 * /demo route — starts a demo session and redirects to the app.
 * This exists so "Try demo" can be a real <a href="/demo"> link
 * that works with right-click → open in new tab and no-JS fallback.
 */
/** The demo portfolio is seeded and fixed; the default entry is portfolio-first. */
const DEMO_LANDING_SYMBOL = "NVDA";

function DemoLoader() {
  const { startDemoSession } = useAuth();
  const router = useRouter();
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    startDemoSession().then((ok) => {
      if (ok) {
        // Default demo entry is portfolio-first: the product starts from what
        // the sample portfolio owns, then drills into the ticker read because
        // it matters to that portfolio. The only exception is the landing
        // page's live driver table, where a visitor explicitly typed values
        // and clicked "record it in the demo"; preserve that intent and carry
        // those values into the NVDA read.
        let route = "/#portfolio";
        try {
          const requestedHash = window.location.hash.replace(/^#/, "").trim();
          const normalizedHash =
            requestedHash === "opportunities" || requestedHash === "research"
              ? "research/stocks"
              : requestedHash;
          const parsedHash = normalizedHash ? parseHash(normalizedHash) : null;
          if (normalizedHash === TAX_COST_MAP_HASH) {
            requestTaxCostMapFocus();
            sessionStorage.setItem("dawo_demo_landed_on_portfolio", "1");
            sessionStorage.removeItem("dawo_demo_landed_on_read");
            route = `/#${TAX_COST_MAP_HASH}`;
          } else if (normalizedHash.startsWith(SYMBOL_HASH_PREFIX)) {
            sessionStorage.setItem("dawo_demo_landed_on_read", "1");
            sessionStorage.removeItem("dawo_demo_landed_on_portfolio");
            route = `/#${normalizedHash}`;
          } else if (normalizedHash && (parsedHash?.screen || parsedHash?.compare)) {
            if (parsedHash.screen === "portfolio" || parsedHash.screen === "strategy") {
              sessionStorage.setItem("dawo_demo_landed_on_portfolio", "1");
            } else {
              sessionStorage.removeItem("dawo_demo_landed_on_portfolio");
            }
            sessionStorage.removeItem("dawo_demo_landed_on_read");
            route = `/#${normalizedHash}`;
          } else if (sessionStorage.getItem("dawo_demo_you")) {
            sessionStorage.setItem("dawo_demo_landed_on_read", "1");
            route = `/#symbol/${DEMO_LANDING_SYMBOL}`;
          } else {
            sessionStorage.setItem("dawo_demo_landed_on_portfolio", "1");
            sessionStorage.removeItem("dawo_demo_landed_on_read");
          }
        } catch { /* ignore */ }
        router.replace(route);
      } else {
        router.replace("/login");
      }
    });
  }, [startDemoSession, router]);

  return (
    <div style={{
      background: "var(--bg, #0e1117)",
      minHeight: "100vh",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      color: "var(--fg, #e2e8f0)",
      fontFamily: "system-ui, -apple-system, sans-serif",
    }}>
      <div style={{ textAlign: "center" }}>
        <div style={{ fontWeight: 700, fontSize: "1.2rem", color: "var(--text, var(--fg, #20201e))", marginBottom: 12 }}>Dawo</div>
        <div style={{ color: "var(--muted, #8899a6)", fontSize: "0.95rem" }}>Loading demo portfolio…</div>
      </div>
    </div>
  );
}

export default function DemoPage() {
  return (
    <AuthProvider skipRedirect>
      <DemoLoader />
    </AuthProvider>
  );
}
