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
        }}
      >
        <span
          style={{
            fontSize: 130,
            fontWeight: 800,
            color: "white",
            lineHeight: 1,
            fontFamily: "Inter, sans-serif",
          }}
        >
          D
        </span>
      </div>
    ),
    { ...size },
  );
}
