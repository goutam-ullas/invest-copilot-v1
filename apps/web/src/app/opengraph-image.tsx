import { ImageResponse } from "next/og";

export const runtime = "edge";
export const alt = "Dawo - the decision system for your biggest investments";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OGImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: 1200,
          height: 630,
          background: "black",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          fontFamily: "system-ui, sans-serif",
          position: "relative",
          overflow: "hidden",
        }}
      >
        {/* White border matching logo style.
            Longhand offsets, NOT `inset: 20`: Satori does not resolve the
            shorthand, so the div collapsed to zero size and painted its 4px
            border as an 8px white square in the middle of the card — which
            sat unnoticed in a gap until the tagline grew long enough to run
            underneath it. */}
        <div
          style={{
            position: "absolute",
            top: 20,
            right: 20,
            bottom: 20,
            left: 20,
            border: "4px solid white",
            display: "flex",
          }}
        />

        {/* Logo text */}
        <div style={{ fontSize: 80, fontWeight: 700, color: "white", letterSpacing: 0, lineHeight: 1, display: "flex" }}>
          Dawo
        </div>

        {/* Tagline */}
        <div style={{ fontSize: 28, fontWeight: 400, color: "#8B949E", marginTop: 20, display: "flex" }}>
          The decision system for your biggest investments.
        </div>

        {/* Feature pills */}
        <div style={{ display: "flex", gap: 16, marginTop: 44 }}>
          {["Clear Read", "Tax-Aware Path", "Revisit Trigger", "Sourced Research"].map((label) => (
            <div
              key={label}
              style={{
                padding: "10px 24px",
                borderRadius: 999,
                border: "1px solid rgba(255,255,255,0.2)",
                background: "rgba(255,255,255,0.05)",
                color: "#58A6FF",
                fontSize: 18,
                fontWeight: 500,
                display: "flex",
              }}
            >
              {label}
            </div>
          ))}
        </div>

        {/* Bottom URL */}
        <div style={{ position: "absolute", bottom: 36, fontSize: 18, color: "#484F58", display: "flex" }}>
          www.dawo.ai
        </div>
      </div>
    ),
    { ...size },
  );
}
