import { NextResponse } from "next/server";
import { forwardJson, getProxyConfig } from "@/app/api/_proxy";

export async function POST(req: Request) {
  try {
    const { baseUrl, apiKey } = getProxyConfig();
    const body = await req.json();
    return forwardJson(`${baseUrl}/advisor/ask`, apiKey, "POST", body, new Headers(req.headers));
  } catch (err: any) {
    return NextResponse.json(
      { error: "advisor_proxy_unavailable", detail: String(err?.message || err) },
      { status: 503 }
    );
  }
}
