import { supabase } from "./supabase";

export async function apiFetch(path: string, init: RequestInit = {}) {
  const session = (await supabase.auth.getSession()).data.session;
  if (!session) throw new Error("Not logged in");

  const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL}${path}`, {
    ...init,
    headers: {
      ...(init.headers || {}),
      Authorization: `Bearer ${session.access_token}`,
    },
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(text);
  }
  return res.json();
}
