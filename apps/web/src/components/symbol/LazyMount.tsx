"use client";

/**
 * LazyMount — defers rendering of a heavy section body until it nears the
 * viewport. In the single flowing brief all sections are in one scroll, so
 * without this the below-the-fold tabs (Quality, Catalysts) would mount — and
 * fire their lazy data fetches — on open. Mounts once, then stays mounted.
 * The data-rail-section wrapper must live OUTSIDE this (so the spy + rail
 * always see the anchor); only the body is deferred.
 */

import React, { useEffect, useRef, useState } from "react";

export function LazyMount({
  children,
  minHeight = 280,
  rootMargin = "600px",
}: {
  children: React.ReactNode;
  minHeight?: number;
  rootMargin?: string;
}) {
  const [shown, setShown] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (shown) return;
    const el = ref.current;
    if (!el) return;
    if (typeof IntersectionObserver === "undefined") {
      setShown(true);
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setShown(true);
          io.disconnect();
        }
      },
      { rootMargin },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [shown, rootMargin]);

  return (
    <div ref={ref} style={shown ? undefined : { minHeight }}>
      {shown ? children : null}
    </div>
  );
}
