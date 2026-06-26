"use client";

/**
 * ScrollHint — wraps a horizontally-scrollable strip (a section nav, a chip row)
 * and fades the edges so it's obvious more content sits offscreen. The mobile
 * review found several navs (the Brief AreaNav, the Portfolio sub-nav) where
 * destinations scrolled off the right with NO affordance — users couldn't tell
 * "Company"/"Sources"/"Risk"/"Findings" existed. This is the shared fix.
 *
 * The fade on a side shows only when that side is actually scrollable (left when
 * scrolled right, right when more remains), driven by scroll + ResizeObserver.
 * Pure presentation, pointer-events:none — never intercepts taps. Tokens only.
 */

import React, { useCallback, useEffect, useRef, useState } from "react";

export function ScrollHint({
  children,
  className,
  style,
  /** The surface the strip sits on, so the fade blends in. Default = page bg. */
  fadeColor = "var(--bg)",
  /** Fade width in px. */
  width = 28,
}: {
  children: React.ReactNode;
  className?: string;
  style?: React.CSSProperties;
  fadeColor?: string;
  width?: number;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [edges, setEdges] = useState({ left: false, right: false });

  const update = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const left = el.scrollLeft > 2;
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 2;
    setEdges((e) => (e.left === left && e.right === right ? e : { left, right }));
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    update();
    el.addEventListener("scroll", update, { passive: true });
    const ro =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(update) : null;
    ro?.observe(el);
    window.addEventListener("resize", update);
    return () => {
      el.removeEventListener("scroll", update);
      ro?.disconnect();
      window.removeEventListener("resize", update);
    };
  }, [update]);

  const fade = (side: "left" | "right", show: boolean) => (
    <div
      aria-hidden
      style={{
        position: "absolute",
        top: 0,
        bottom: 0,
        [side]: 0,
        width,
        pointerEvents: "none",
        background: `linear-gradient(to ${side === "left" ? "right" : "left"}, ${fadeColor}, transparent)`,
        opacity: show ? 1 : 0,
        transition: "opacity 140ms ease",
        zIndex: 3,
      }}
    />
  );

  return (
    <div style={{ position: "relative", minWidth: 0 }}>
      <div
        ref={ref}
        className={className}
        style={{ overflowX: "auto", scrollbarWidth: "none", ...style }}
      >
        {children}
      </div>
      {fade("left", edges.left)}
      {fade("right", edges.right)}
    </div>
  );
}
