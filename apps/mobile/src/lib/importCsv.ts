/**
 * Portfolio CSV import (mobile) — multipart upload to /portfolio/import-csv.
 *
 * @dawo/core's request() is JSON-only, and React Native FormData files use a
 * {uri,name,type} shape (not a web File), so this is a dedicated path that
 * reuses the adapter's base URL + Supabase token. Phase: mobile parity v2.
 */
import { getAdapter } from "@dawo/core";

export type ImportResult = {
  ok: boolean;
  imported?: number;
  skipped?: string[];
  errors?: string[];
  warnings?: string[];
  error?: string;
};

export async function importPortfolioCsv(
  file: { uri: string; name?: string | null; mimeType?: string | null },
): Promise<ImportResult> {
  const adapter = getAdapter();
  const token = await adapter.getAuthToken();
  const form = new FormData();
  // RN FormData file descriptor — typed loosely because it isn't a web Blob.
  form.append("file", {
    uri: file.uri,
    name: file.name || "portfolio.csv",
    type: file.mimeType || "text/csv",
  } as unknown as Blob);
  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;
  try {
    // Let fetch set the multipart boundary — do NOT set Content-Type manually.
    const res = await fetch(`${adapter.getBaseUrl()}/portfolio/import-csv`, {
      method: "POST",
      headers,
      body: form,
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) return { ok: false, error: (json as ImportResult)?.error || `Import failed (${res.status})` };
    return json as ImportResult;
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Upload failed" };
  }
}
