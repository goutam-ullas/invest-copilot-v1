"use client";

/** Fetches the symbol's valuation so the handles have something to start from,
 *  and renders nothing when there is none — a slider with no model behind it
 *  is a control that lies about being connected to something. */

import { useEffect, useState } from "react";
import { getSymbolValuation, type SymbolValuation } from "@/lib/client";
import { AssumptionHandles } from "./AssumptionHandles";

export function AssumptionHandlesForSymbol({ symbol }: { symbol: string }) {
  const [v, setV] = useState<SymbolValuation | null>(null);
  useEffect(() => {
    let live = true;
    getSymbolValuation(symbol).then((d) => live && setV(d));
    return () => { live = false; };
  }, [symbol]);
  if (!v?.ok) return null;
  return <AssumptionHandles symbol={symbol} valuation={v} />;
}

export default AssumptionHandlesForSymbol;
