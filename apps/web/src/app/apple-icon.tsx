import { ImageResponse } from "next/og";

export const runtime = "edge";
export const size = { width: 180, height: 180 };
export const contentType = "image/png";

export default function AppleIcon() {
  return new ImageResponse(
    (
      <div
        style={{
          width: 180,
          height: 180,
          background: "black",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          position: "relative",
        }}
      >
        {/* White border */}
        <div
          style={{
            position: "absolute",
            inset: 4,
            border: "3.5px solid white",
            display: "flex",
          }}
        />
        <span
          style={{
            fontSize: 52,
            fontWeight: 700,
            color: "white",
            lineHeight: 1,
          }}
        >
          Dawo
        </span>
      </div>
    ),
    { ...size },
  );
}
