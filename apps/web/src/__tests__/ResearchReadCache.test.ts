import { describe, expect, it } from "vitest";
import { cacheResearchRead, readCachedResearchRead } from "@/lib/researchReadCache";

function memoryStorage() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
  };
}

describe("research read cache", () => {
  it("keeps the last sourced read available during a transient failure", () => {
    const storage = memoryStorage();
    const read = { ok: true, symbol: "META", drivers: {} } as any;
    cacheResearchRead("meta", "us", read, storage);
    expect(readCachedResearchRead("META", "us", storage)).toMatchObject({ data: read });
  });

  it("does not return stale reads as current fallback evidence", () => {
    const storage = memoryStorage();
    storage.setItem("dawo_research_read_v1:us:META", JSON.stringify({
      data: { ok: true, symbol: "META" },
      savedAt: new Date(Date.now() - 8 * 24 * 60 * 60 * 1000).toISOString(),
    }));
    expect(readCachedResearchRead("META", "us", storage)).toBeNull();
  });
});
