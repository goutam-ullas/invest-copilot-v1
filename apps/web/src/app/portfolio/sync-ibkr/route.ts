import { NextResponse } from "next/server";

export async function POST() {
  const base = process.env.API_BASE_URL!;
  const key = process.env.API_KEY!;

  const upstream = await fetch(`${base}/sync/ibkr`, {
    method: "POST",
    headers: { "X-API-Key": key },
    cache: "no-store"
  });

  const text = await upstream.text();
  return new NextResponse(text, {
    status: upstream.status,
    headers: { "Content-Type": upstream.headers.get("content-type") || "application/json" }
  });
}
