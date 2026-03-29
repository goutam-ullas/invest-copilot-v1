"use client";

export function GenericInline({ data, tool }: { data: any; tool: string }) {
  if (!data) return <div className="inlineEmpty">No data</div>;

  // Show key metrics from the result, formatted nicely
  const entries = Object.entries(data)
    .filter(([k]) => !["type", "render_type", "ok", "tool"].includes(k))
    .slice(0, 6);

  return (
    <div className="inlineGeneric">
      {entries.map(([key, val]) => (
        <div key={key} className="inlineGenericRow">
          <span className="inlineGenericKey">{key.replace(/_/g, " ")}</span>
          <span className="inlineGenericVal">
            {typeof val === "number" ? val.toLocaleString(undefined, { maximumFractionDigits: 2 })
              : typeof val === "string" ? val.slice(0, 80)
              : Array.isArray(val) ? `${val.length} items`
              : typeof val === "object" && val ? Object.keys(val).length + " fields"
              : String(val)}
          </span>
        </div>
      ))}
    </div>
  );
}
