import { getProxyConfig } from "@/app/api/_proxy";

export const runtime = "edge";

export async function POST(req: Request) {
  const { baseUrl, apiKey } = getProxyConfig();

  const target = `${baseUrl}/advisor/stream`;

  const headers = new Headers();
  headers.set("X-API-Key", apiKey);
  headers.set("Accept", "text/event-stream");
  headers.set("Content-Type", "application/json");

  // Forward auth header from client
  const auth = req.headers.get("authorization") || req.headers.get("Authorization");
  if (auth) headers.set("Authorization", auth);

  // Forward the JSON body (message + history)
  const body = await req.text();

  const upstream = await fetch(target, {
    method: "POST",
    headers,
    body,
    cache: "no-store",
  });

  if (!upstream.ok || !upstream.body) {
    return new Response(
      `data: ${JSON.stringify({ token: "Unable to connect to advisor. Please try again.", done: true })}\n\n`,
      {
        status: 200,
        headers: {
          "Content-Type": "text/event-stream",
          "Cache-Control": "no-cache",
          Connection: "keep-alive",
        },
      }
    );
  }

  // Stream the SSE response directly — do NOT buffer
  return new Response(upstream.body, {
    status: 200,
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    },
  });
}
