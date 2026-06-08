"use client";

import React, { useRef, useState } from "react";

/**
 * Wrap any chart to add a "↓ PNG" export affordance (top-right). Captures the
 * wrapped DOM node via html-to-image (lazy-loaded, so it adds nothing to the
 * initial bundle). Theme-aware background (reads --card). Reusable across all
 * charts — wrap and pass a filename.
 */
export function ExportableChart({
  filename,
  label = "PNG",
  children,
}: {
  filename: string;
  label?: string;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [busy, setBusy] = useState(false);

  const onExport = async () => {
    if (!ref.current || busy) return;
    setBusy(true);
    try {
      const { toPng } = await import("html-to-image");
      const bg = getComputedStyle(document.documentElement).getPropertyValue("--card").trim() || "#ffffff";
      const dataUrl = await toPng(ref.current, { backgroundColor: bg, pixelRatio: 2, cacheBust: true });
      const a = document.createElement("a");
      a.href = dataUrl;
      a.download = filename.endsWith(".png") ? filename : `${filename}.png`;
      a.click();
    } catch {
      /* export failed — silent */
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ position: "relative" }}>
      <button
        type="button"
        onClick={onExport}
        disabled={busy}
        title="Download this chart as a PNG image"
        style={{
          position: "absolute", top: 4, right: 4, zIndex: 2,
          fontSize: "0.6rem", fontWeight: 600, color: "var(--muted)",
          background: "var(--card2, var(--card))", border: "1px solid var(--border)",
          borderRadius: 5, padding: "2px 7px", cursor: busy ? "default" : "pointer",
          opacity: busy ? 0.5 : 0.85, fontFamily: "inherit",
        }}
      >
        {busy ? "…" : `↓ ${label}`}
      </button>
      <div ref={ref}>{children}</div>
    </div>
  );
}
