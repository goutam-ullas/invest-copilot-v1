function firstEnv(names: string[]): string {
  for (const n of names) {
    const v = String(process.env[n] || "").trim();
    if (v) return v;
  }
  return "";
}

export function getProxyConfig() {
  const base = firstEnv(["API_BASE_URL", "NEXT_PUBLIC_API_URL"]).replace(/\/+$/, "");
  const key = firstEnv(["SERVICE_API_KEY", "API_KEY"]);
  if (!base) throw new Error("Missing API base URL. Set API_BASE_URL (or NEXT_PUBLIC_API_URL).");
  if (!key) throw new Error("Missing service API key. Set SERVICE_API_KEY (or API_KEY).");
  return {
    baseUrl: base,
    apiKey: key,
  };
}

export async function forwardJson(
  url: string,
  apiKey: string,
  method: "GET" | "POST",
  body?: any,
  incomingHeaders?: Headers
) {
  const auth = incomingHeaders?.get("authorization") || incomingHeaders?.get("Authorization");
  const xUserId = incomingHeaders?.get("x-user-id") || incomingHeaders?.get("X-User-Id");
  const res = await fetch(url, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-API-Key": apiKey,
      ...(auth ? { Authorization: auth } : {}),
      ...(xUserId ? { "X-User-Id": xUserId } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });

  const text = await res.text();
  return new Response(text, {
    status: res.status,
    headers: { "Content-Type": res.headers.get("content-type") || "application/json" },
  });
}
