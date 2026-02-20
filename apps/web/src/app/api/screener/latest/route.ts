import { NextResponse } from "next/server";
import { forwardJson, getProxyConfig } from "@/app/api/_proxy";

export async function GET(req: Request) {
  try {
    const { baseUrl, apiKey } = getProxyConfig();
    const url = new URL(req.url);
    const limit = url.searchParams.get("limit") || "50";
    return forwardJson(`${baseUrl}/engines/screener/latest?limit=${limit}`, apiKey, "GET");
  } catch (err: any) {
    return NextResponse.json(
      { error: "screener_proxy_unavailable", detail: String(err?.message || err) },
      { status: 503 }
    );
  }
}
