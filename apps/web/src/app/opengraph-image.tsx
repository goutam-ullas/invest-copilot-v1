import { ImageResponse } from "next/og";

export const runtime = "edge";
export const alt = "Dawo — AI Portfolio Intelligence";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OGImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: 1200,
          height: 630,
          background: "#0D1117",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          fontFamily: "system-ui, sans-serif",
          position: "relative",
          overflow: "hidden",
        }}
      >
        {/* Accent gradient glow */}
        <div
          style={{
            position: "absolute",
            top: -120,
            right: -120,
            width: 500,
            height: 500,
            borderRadius: "50%",
            background: "radial-gradient(circle, rgba(51,136,204,0.15) 0%, transparent 70%)",
          }}
        />
        <div
          style={{
            position: "absolute",
            bottom: -80,
            left: -80,
            width: 400,
            height: 400,
            borderRadius: "50%",
            background: "radial-gradient(circle, rgba(51,136,204,0.1) 0%, transparent 70%)",
          }}
        />

        {/* Logo mark */}
        <div
          style={{
            width: 80,
            height: 80,
            borderRadius: 20,
            background: "#3388CC",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            marginBottom: 32,
          }}
        >
          <span style={{ fontSize: 52, fontWeight: 800, color: "white", lineHeight: 1, marginTop: -2 }}>D</span>
        </div>

        {/* Title */}
        <div style={{ fontSize: 64, fontWeight: 800, color: "#E6EDF3", letterSpacing: "-0.02em", lineHeight: 1, display: "flex" }}>
          Dawo
        </div>

        {/* Tagline */}
        <div style={{ fontSize: 28, fontWeight: 400, color: "#8B949E", marginTop: 16, display: "flex" }}>
          AI Portfolio Intelligence
        </div>

        {/* Feature pills */}
        <div style={{ display: "flex", gap: 16, marginTop: 40 }}>
          {["Forensic Checks", "Valuation Verdicts", "Risk Analytics", "Stress Tests"].map((label) => (
            <div
              key={label}
              style={{
                padding: "10px 24px",
                borderRadius: 999,
                border: "1px solid rgba(51,136,204,0.3)",
                background: "rgba(51,136,204,0.08)",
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
        <div style={{ position: "absolute", bottom: 32, fontSize: 18, color: "#484F58", display: "flex" }}>
          www.dawo.ai
        </div>
      </div>
    ),
    { ...size },
  );
}
