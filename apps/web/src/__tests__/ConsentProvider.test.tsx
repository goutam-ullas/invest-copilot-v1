import React from "react";
import { renderToString } from "react-dom/server";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ConsentProvider } from "@/providers/ConsentProvider";

function storage(): Storage {
  const values = new Map<string, string>();
  return {
    get length() { return values.size; },
    clear: () => values.clear(),
    key: (index: number) => [...values.keys()][index] ?? null,
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, String(value)); },
    removeItem: (key: string) => { values.delete(key); },
  } as Storage;
}

describe("ConsentProvider", () => {
  beforeEach(() => {
    Object.defineProperty(globalThis, "localStorage", {
      value: storage(),
      configurable: true,
      writable: true,
    });
    vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockReturnValue({
      timeZone: "Europe/Amsterdam",
    } as Intl.ResolvedDateTimeFormatOptions);
  });

  it("does not server-render a banner before its buttons are interactive", () => {
    const html = renderToString(<ConsentProvider><main>Landing</main></ConsentProvider>);

    expect(html).toContain("Landing");
    expect(html).not.toContain("Cookie preferences");
  });

  it("shows the hydrated banner and dismisses it with Essential only", async () => {
    render(<ConsentProvider><main>Landing</main></ConsentProvider>);

    const banner = await screen.findByRole("dialog", { name: "Cookie preferences" });
    fireEvent.click(screen.getByRole("button", { name: "Essential only" }));

    await waitFor(() => expect(banner).not.toBeInTheDocument());
    expect(localStorage.getItem("dawo_consent_v1")).toBe("denied");
  });
});
