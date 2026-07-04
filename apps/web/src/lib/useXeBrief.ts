"use client";

/**
 * XE Brief flag (Phase 4, PR-4.4) — gates the Expectations-Engine hero surface
 * ("what's priced in" + expected-return decomposition + fair-value interval band
 * + trigger chips). Ship-dark: default OFF.
 *
 * Two mechanisms (mirrors the redesign flag):
 *   - build-time: NEXT_PUBLIC_XE_BRIEF === "1"
 *   - runtime dev override: localStorage `dawo_xe_brief` === "1" (so the surface
 *     can be previewed against a fixture without a rebuild). The localStorage
 *     path is a dev affordance only; prod ships with the env flag.
 *
 * The panel itself ALSO requires the row to be engine-authored
 * (checklist.engine === 'expectations_engine:v1') before it renders, so flipping
 * the flag on a non-engine row is a no-op.
 */
import { useEffect, useState } from "react";

export function isXeBriefOn(): boolean {
  if (process.env.NEXT_PUBLIC_XE_BRIEF === "1") return true;
  if (typeof window !== "undefined") {
    try {
      return window.localStorage.getItem("dawo_xe_brief") === "1";
    } catch {
      /* ignore */
    }
  }
  return false;
}

/** React hook form — reads the flag after mount so SSR markup is stable. */
export function useXeBrief(): boolean {
  const [on, setOn] = useState(false);
  useEffect(() => {
    setOn(isXeBriefOn());
  }, []);
  return on;
}
