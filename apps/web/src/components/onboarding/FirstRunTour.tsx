"use client";

/**
 * FirstRunTour — three-stop coachmarks for first-run authenticated users.
 *
 * Hand-rolled (no library) to keep bundle size flat. Anchors target
 * `[data-tour="copilot" | "portfolio" | "holdings"]` elements rendered
 * by AppLayout / PortfolioScreen. If an anchor isn't on screen yet the
 * step is skipped silently — common on the Analysis/Research tabs where
 * the holdings table doesn't exist.
 *
 * Persistence: localStorage `dawo_tour_done_${userId}`. Permanent dismiss
 * once the user clicks "Got it" or completes all stops.
 */

import { useEffect, useMemo, useState } from "react";
import { supabase } from "@/lib/supabase";

type Step = {
  selector: string;
  title: string;
  body: string;
  placement?: "top" | "bottom" | "left" | "right";
};

const STEPS: Step[] = [
  {
    selector: '[data-tour="copilot"]',
    title: "Ask Dawo here",
    body: "Drop questions about any holding, sector, or strategy. The chat tools read your portfolio so answers are personalized.",
    placement: "right",
  },
  {
    selector: '[data-tour="portfolio"]',
    title: "Your portfolio in one place",
    body: "Health scores, sector mix, concentration alerts, and rebalancing ideas — all here. Try the sample portfolio if you don't have holdings imported yet.",
    placement: "bottom",
  },
  {
    selector: '[data-tour="holdings"]',
    title: "Click any symbol",
    body: "Opens the full research card — valuation, scenarios, news, sentiment, and consensus targets.",
    placement: "top",
  },
];

function tourKey(uid: string) {
  return `dawo_tour_done_${uid}`;
}

export function FirstRunTour({ enabled }: { enabled: boolean }) {
  const [uid, setUid] = useState<string | null>(null);
  const [stepIdx, setStepIdx] = useState(0);
  const [active, setActive] = useState(false);
  const [rect, setRect] = useState<{ top: number; left: number; width: number; height: number } | null>(null);

  useEffect(() => {
    if (!enabled) return;
    supabase.auth.getSession().then(({ data }) => {
      const userId = data?.session?.user?.id;
      if (!userId) return;
      setUid(userId);
      if (typeof window !== "undefined" && localStorage.getItem(tourKey(userId))) {
        return; // already dismissed
      }
      // Delay activation so AppLayout + child screens have rendered.
      setTimeout(() => setActive(true), 800);
    });
  }, [enabled]);

  const step = useMemo(() => (active ? STEPS[stepIdx] : null), [active, stepIdx]);

  // Recompute anchor position on step change + window resize/scroll.
  useEffect(() => {
    if (!step) return;
    const update = () => {
      const el = document.querySelector(step.selector);
      if (!el) {
        setRect(null);
        return;
      }
      const r = el.getBoundingClientRect();
      setRect({ top: r.top, left: r.left, width: r.width, height: r.height });
    };
    update();
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
    };
  }, [step]);

  // If the current anchor isn't present after a short retry, skip the step
  // silently rather than blocking the tour.
  useEffect(() => {
    if (!step) return;
    if (rect) return;
    const timer = setTimeout(() => {
      // Anchor still missing → advance.
      setStepIdx((i) => i + 1);
    }, 1200);
    return () => clearTimeout(timer);
  }, [step, rect]);

  const dismiss = () => {
    if (uid) {
      try { localStorage.setItem(tourKey(uid), "1"); } catch {}
    }
    setActive(false);
  };

  const next = () => {
    if (stepIdx >= STEPS.length - 1) {
      dismiss();
      return;
    }
    setStepIdx(stepIdx + 1);
  };

  if (!active || !step || !rect) return null;

  // Tooltip positioned via inline style. Halo sits behind the anchor.
  const placement = step.placement || "bottom";
  const haloPad = 8;
  const tipW = 320;
  const tipH = 140;
  let tipTop = 0;
  let tipLeft = 0;
  if (placement === "right") {
    tipTop = Math.max(16, rect.top + rect.height / 2 - tipH / 2);
    tipLeft = rect.left + rect.width + 12;
  } else if (placement === "left") {
    tipTop = Math.max(16, rect.top + rect.height / 2 - tipH / 2);
    tipLeft = rect.left - tipW - 12;
  } else if (placement === "top") {
    tipTop = Math.max(16, rect.top - tipH - 12);
    tipLeft = Math.max(16, rect.left + rect.width / 2 - tipW / 2);
  } else {
    tipTop = rect.top + rect.height + 12;
    tipLeft = Math.max(16, rect.left + rect.width / 2 - tipW / 2);
  }
  // Clamp horizontally + vertically so the tooltip never overflows
  // viewport. 2026-05-17 — vertical clamp added after a user report
  // that step 2 left the screen "gray until clicked": the anchor was
  // the entire portfolio screen (tall), bottom placement set tipTop
  // past viewport height, so the tip rendered off-screen.
  if (typeof window !== "undefined") {
    const maxLeft = window.innerWidth - tipW - 16;
    if (tipLeft > maxLeft) tipLeft = Math.max(16, maxLeft);
    const maxTop = window.innerHeight - tipH - 16;
    if (tipTop > maxTop) tipTop = Math.max(16, maxTop);
    if (tipTop < 16) tipTop = 16;
  }

  return (
    <div className="firstRunTour" role="dialog" aria-label="Quick tour">
      {/* Backdrop with cutout-style halo around the anchor */}
      <div className="firstRunTourBackdrop" onClick={dismiss} />
      <div
        className="firstRunTourHalo"
        style={{
          top: rect.top - haloPad,
          left: rect.left - haloPad,
          width: rect.width + haloPad * 2,
          height: rect.height + haloPad * 2,
        }}
      />
      <div className="firstRunTourTip" style={{ top: tipTop, left: tipLeft, width: tipW }}>
        <div className="firstRunTourStepLabel">Step {stepIdx + 1} of {STEPS.length}</div>
        <div className="firstRunTourTitle">{step.title}</div>
        <div className="firstRunTourBody">{step.body}</div>
        <div className="firstRunTourActions">
          <button className="firstRunTourSkip" onClick={dismiss}>Skip</button>
          <button className="firstRunTourNext" onClick={next}>
            {stepIdx >= STEPS.length - 1 ? "Got it" : "Next →"}
          </button>
        </div>
      </div>
    </div>
  );
}
