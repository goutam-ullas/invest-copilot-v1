export const DEMO_HANDOFF_KEY = "dawo_demo_handoff_v1";

export type DemoHandoff = {
  source: string;
  surface: string;
  createdAt: string;
};

export function captureDemoHandoff(source: string): DemoHandoff | null {
  if (typeof window === "undefined") return null;
  const handoff: DemoHandoff = {
    source,
    surface: window.location.hash.replace(/^#/, "") || "portfolio",
    createdAt: new Date().toISOString(),
  };
  try {
    window.localStorage.setItem(DEMO_HANDOFF_KEY, JSON.stringify(handoff));
    return handoff;
  } catch {
    return null;
  }
}

export function readDemoHandoff(storage?: Pick<Storage, "getItem">): DemoHandoff | null {
  if (!storage && typeof window === "undefined") return null;
  try {
    const raw = (storage || window.localStorage).getItem(DEMO_HANDOFF_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<DemoHandoff>;
    if (!parsed.createdAt || !parsed.source) return null;
    const age = Date.now() - new Date(parsed.createdAt).getTime();
    if (!Number.isFinite(age) || age > 7 * 24 * 60 * 60 * 1000) return null;
    return {
      source: String(parsed.source),
      surface: String(parsed.surface || "portfolio"),
      createdAt: String(parsed.createdAt),
    };
  } catch {
    return null;
  }
}

export function clearDemoHandoff(storage?: Pick<Storage, "removeItem">): void {
  if (!storage && typeof window === "undefined") return;
  try {
    (storage || window.localStorage).removeItem(DEMO_HANDOFF_KEY);
  } catch {}
}
