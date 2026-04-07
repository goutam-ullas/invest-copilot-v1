import { ImageResponse } from "next/og";

export const runtime = "edge";
export const size = { width: 32, height: 32 };
export const contentType = "image/png";

export default function Icon() {
  return new ImageResponse(
    (
      <div
        style={{
          width: 32,
          height: 32,
          background: "black",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <span
          style={{
            fontSize: 24,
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
