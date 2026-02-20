import { forwardJson, getProxyConfig } from "@/app/api/_proxy";
import { NextResponse } from "next/server";

export async function GET() {
  try {
    const { baseUrl, apiKey } = getProxyConfig();
    return forwardJson(`${baseUrl}/engines/screener/latest`, apiKey, "GET");
  } catch (err: any) {
    return NextResponse.json(
      { error: "screener_proxy_unavailable", detail: String(err?.message || err) },
      { status: 503 }
    );
  }
}
