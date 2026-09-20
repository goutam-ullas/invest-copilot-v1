"use client";

/**
 * HealthBeaconBanner — pings /health every 60s and surfaces a top banner
 * if the API is unreachable for ≥2 consecutive checks. Lets beta testers
 * self-diagnose "is it me or the server?" without filing a vague
 * 'failed to fetch' report.
 *
 * Design notes:
 * - First failure is NOT shown (could be a single transient blip);
 *   we wait for the second consecutive failure before alerting.
 * - On recovery the banner auto-dismisses.
 * - Pause polling when the tab is hidden (saves cycles, avoids
 *   spurious failures when the browser throttles background timers).
 * - Bypass fetchWithTimeout's retry logic with a direct fetch + short
 *   timeout — we want to know the TRUE health, not a retried health.
 */

import { useEffect, useRef, useState } from "react";

const HEALTH_INTERVAL_MS = 60_000;
const HEALTH_TIMEOUT_MS = 8_000;

function healthUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL;
  if (configured) return `${configured.replace(/\/+$/, "")}/health`;
  return "/api/health";
}

async function pingHealth(): Promise<boolean> {
  if (typeof window === "undefined") return true;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS);
  try {
    const res = await fetch(healthUrl(), { method: "GET", signal: controller.signal, cache: "no-store" });
    return res.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timeout);
  }
}

export function HealthBeaconBanner() {
  const [unreachable, setUnreachable] = useState(false);
  const [consecutiveFails, setConsecutiveFails] = useState(0);
  const lastApiOkRef = useRef(0);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let fails = 0;
    const onApiOk = () => {
      lastApiOkRef.current = Date.now();
      if (fails > 0) {
        fails = 0;
        setConsecutiveFails(0);
        setUnreachable(false);
      }
    };
    window.addEventListener("dawo:api-ok", onApiOk);

    async function tick() {
      if (cancelled) return;
      if (typeof document !== "undefined" && document.hidden) {
        // Tab hidden — defer
        timer = setTimeout(tick, HEALTH_INTERVAL_MS);
        return;
      }
      const ok = await pingHealth();
      if (cancelled) return;
      const coreApiRecentlyWorked = Date.now() - lastApiOkRef.current < HEALTH_INTERVAL_MS * 2;
      if (ok || coreApiRecentlyWorked) {
        if (fails > 0) {
          fails = 0;
          setConsecutiveFails(0);
          setUnreachable(false);
        }
      } else {
        fails += 1;
        setConsecutiveFails(fails);
        if (fails >= 2) setUnreachable(true);
      }
      timer = setTimeout(tick, HEALTH_INTERVAL_MS);
    }

    // Defer first ping by a moment so we don't race the initial app load.
    timer = setTimeout(tick, 5000);
    return () => {
      cancelled = true;
      window.removeEventListener("dawo:api-ok", onApiOk);
      if (timer) clearTimeout(timer);
    };
  }, []);

  if (!unreachable) return null;

  return (
    <div
      role="alert"
      aria-live="assertive"
      style={{
        position: "fixed",
        top: 0,
        left: 0,
        right: 0,
        zIndex: 10001,
        padding: "8px 16px",
        background:
          "linear-gradient(rgba(239,68,68,0.15), rgba(239,68,68,0.15)), var(--card, #15171a)",
        backgroundColor: "var(--card, #15171a)",
        borderBottom: "1px solid rgba(239,68,68,0.5)",
        color: "var(--text)",
        fontSize: "0.78rem",
        fontWeight: 500,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        gap: 10,
      }}
    >
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="rgb(239,68,68)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        <circle cx="12" cy="12" r="10" />
        <line x1="12" y1="8" x2="12" y2="12" />
        <line x1="12" y1="16" x2="12.01" y2="16" />
      </svg>
      <span>
        We can&apos;t reach the Dawo server right now ({consecutiveFails} consecutive health checks failed).
        It&apos;s us, not you — please refresh in a moment.
      </span>
      <button
        onClick={() => window.location.reload()}
        style={{
          marginLeft: 8,
          background: "var(--bg-inset)",
          border: "1px solid var(--border)",
          borderRadius: 6,
          color: "var(--text)",
          padding: "3px 10px",
          fontSize: "0.72rem",
          fontWeight: 600,
          cursor: "pointer",
        }}
      >
        Refresh
      </button>
    </div>
  );
}
