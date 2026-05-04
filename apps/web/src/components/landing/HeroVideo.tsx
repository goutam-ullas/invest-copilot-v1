"use client";

/**
 * HeroVideo — landing-hero intro video player.
 *
 * Auto-plays muted (browser autoplay policy). User can toggle audio on
 * via a single button. Loops by default. Falls back to the poster image
 * if the video file is missing or fails to load.
 *
 * Wiring (post-recording, see plan file):
 *   1. Drop the rendered MP4 into apps/web/public/intro.mp4
 *   2. Drop a 1920×1080 still frame into apps/web/public/intro-poster.jpg
 *   3. In LandingPage.tsx replace `<DemoCycler stocks={DEMO_STOCKS} />`
 *      with `<HeroVideo />`
 */

import { useEffect, useRef, useState } from "react";

type Props = {
  /** Path under /public — defaults to /intro.mp4 */
  src?: string;
  /** Path under /public — defaults to /intro-poster.jpg */
  poster?: string;
  /** Optional href the user lands on if they click through. Default null = no overlay link. */
  ctaHref?: string;
};

export function HeroVideo({
  src = "/intro.mp4",
  poster = "/intro-poster.jpg",
  ctaHref,
}: Props) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [muted, setMuted] = useState(true);
  const [failed, setFailed] = useState(false);

  // Fire load → if the source 404s or codec rejects, drop to the poster.
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    const onError = () => setFailed(true);
    v.addEventListener("error", onError);
    return () => v.removeEventListener("error", onError);
  }, []);

  const toggleSound = () => {
    const v = videoRef.current;
    if (!v) return;
    const next = !muted;
    v.muted = next;
    if (!next) v.play().catch(() => {});
    setMuted(next);
  };

  if (failed) {
    return (
      <div
        className="heroVideoFallback"
        role="img"
        aria-label="Dawo product preview"
        style={{
          width: "100%",
          aspectRatio: "16 / 9",
          background: `var(--surface) center/cover no-repeat url(${poster})`,
          borderRadius: 14,
          border: "1px solid var(--border)",
        }}
      />
    );
  }

  const video = (
    <video
      ref={videoRef}
      className="heroVideoPlayer"
      src={src}
      poster={poster}
      autoPlay
      loop
      muted
      playsInline
      preload="metadata"
      style={{
        width: "100%",
        height: "auto",
        display: "block",
        borderRadius: 14,
        border: "1px solid var(--border)",
      }}
    />
  );

  return (
    <div className="heroVideoFrame" style={{ position: "relative" }}>
      {ctaHref ? (
        <a href={ctaHref} aria-label="Try Dawo free">
          {video}
        </a>
      ) : (
        video
      )}
      <button
        onClick={toggleSound}
        aria-label={muted ? "Turn sound on" : "Turn sound off"}
        className="heroVideoSoundBtn"
        style={{
          position: "absolute",
          bottom: 12,
          right: 12,
          padding: "6px 12px",
          background: "rgba(0,0,0,0.55)",
          color: "#fff",
          border: "1px solid rgba(255,255,255,0.18)",
          borderRadius: 999,
          fontSize: "0.78rem",
          fontWeight: 500,
          cursor: "pointer",
          backdropFilter: "blur(6px)",
        }}
      >
        {muted ? (
          <span aria-hidden>🔇 Sound on</span>
        ) : (
          <span aria-hidden>🔊 Mute</span>
        )}
      </button>
    </div>
  );
}
