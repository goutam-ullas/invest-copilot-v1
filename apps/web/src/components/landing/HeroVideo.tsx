"use client";

/**
 * HeroVideo — autoplaying, muted, looping product demo (a real screen recording,
 * cropped to the app viewport). Perf + a11y aware:
 *  - SSR / pre-mount renders the poster <img> only → fast LCP, no video bytes
 *    until the client decides to play.
 *  - prefers-reduced-motion → stays on the static poster (never autoplays).
 *  - otherwise swaps in <video autoplay muted loop playsinline> after mount.
 */

import React, { useEffect, useState } from "react";

const ALT =
  "Dawo in action — a research run: verdict, valuation with simulated outcomes, sell-side consensus, and a feed of ranked opportunities.";

export function HeroVideo({ src, poster }: { src: string; poster: string }) {
  const [play, setPlay] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setPlay(!mq.matches);
    update();
    mq.addEventListener?.("change", update);
    return () => mq.removeEventListener?.("change", update);
  }, []);

  if (!play) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={poster} alt={ALT} style={{ width: "100%", height: "auto", display: "block" }} />;
  }

  return (
    <video
      autoPlay
      muted
      loop
      playsInline
      preload="auto"
      poster={poster}
      aria-label={ALT}
      style={{ width: "100%", height: "auto", display: "block" }}
    >
      <source src={src} type="video/mp4" />
    </video>
  );
}
