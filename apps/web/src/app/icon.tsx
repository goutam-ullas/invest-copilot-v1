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
          position: "relative",
        }}
      >
        {/* White border */}
        <div
          style={{
            position: "absolute",
            inset: 1,
            border: "1.5px solid white",
            display: "flex",
          }}
        />
        <span
          style={{
            fontSize: 11,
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
