"use client";

import { useEffect, useState, useMemo, useRef, useCallback } from "react";
import {
  portfolioMetrics, portfolioEnrichedHoldings, portfolioPositions,
  portfolioRiskAnalytics, portfolioFactorExposure,
  portfolioXray, portfolioImportCsv, portfolioPerformance,
  clearApiCache, ideasToday, opportunities,
} from "@/lib/client";
import type { EnrichedHolding, UnifiedOpportunity } from "@/lib/types";
import { PerformanceChart } from "@/components/portfolio/PerformanceChart";
import { MetricTile } from "@/components/shared/MetricTile";
import { SectorDonut, AssetClassDonut, GeographyDonut, FactorRadar } from "@/components/portfolio/AllocationCharts";
import { Disclaimer } from "@/components/shared/Disclaimer";
import { LoadingState } from "@/components/shared/LoadingState";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import AccountCreateModal from "@/components/portfolio/AccountCreateModal";
import AccountCards, { type AccountSummary } from "@/components/portfolio/AccountCards";
import { useAuth } from "@/providers/AuthProvider";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onOpenHoldingDetail?: (symbol: string, holdingData?: any) => void;
  onUploadCSV?: () => void;
};

type SortKey = "weight" | "pnl" | "dayChange" | "value" | "symbol" | "qty";
type SortDir = "asc" | "desc";
type SectionId = "overview" | "health" | "allocation" | "opportunities" | "holdings";
type HoldingsView = "all" | "day";

const SECTIONS: { id: SectionId; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "health", label: "Health" },
  { id: "allocation", label: "Allocation" },
  { id: "opportunities", label: "Opportunities" },
  { id: "holdings", label: "Holdings" },
];

export function PortfolioScreen({ onOpenResearch, onOpenHoldingDetail, onUploadCSV }: Props) {
  const { planTier } = useAuth();
  const [metrics, setMetrics] = useState<any>(null);
  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [risk, setRisk] = useState<any>(null);
  const [factors, setFactors] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [perfData, setPerfData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [metricsReady, setMetricsReady] = useState(false);
  const [sortKey, setSortKey] = useState<SortKey>("weight");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [searchQuery, setSearchQuery] = useState("");
  const [activeSection, setActiveSection] = useState<SectionId>("overview");
  const [holdingsView, setHoldingsView] = useState<HoldingsView>("all");

  // Add position form + CSV import + account filter
  const [showAddForm, setShowAddForm] = useState(false);
  const [showCsvImport, setShowCsvImport] = useState(false);
  const [accounts, setAccounts] = useState<string[]>([]);
  const [accountTypeMap, setAccountTypeMap] = useState<Record<string, string>>({});
  const [accountNameMap, setAccountNameMap] = useState<Record<string, string>>({});
  const [selectedAccount, _setSelectedAccount] = useState<string | null>(null);
  const setSelectedAccount = useCallback((acct: string | null) => {
    _setSelectedAccount(acct);
    // Share with Dawo chat so advisor has account context
    if (typeof window !== "undefined") {
      if (acct) localStorage.setItem("dawo_selected_account", acct);
      else localStorage.removeItem("dawo_selected_account");
    }
  }, []);
  const [editingAccountType, setEditingAccountType] = useState(false);
  const [showAccountCreate, setShowAccountCreate] = useState(false);
  const [accountSummaries, setAccountSummaries] = useState<AccountSummary[]>([]);
  const isPro = planTier === "pro" || planTier === "investor" || planTier === "advisor";
  const [addSymbol, setAddSymbol] = useState("");
  const [addQty, setAddQty] = useState("");
  const [addCost, setAddCost] = useState("");
  // Inline edit/delete state
  const [editingSymbol, setEditingSymbol] = useState<string | null>(null);
  const [editQty, setEditQty] = useState("");
  const [editCost, setEditCost] = useState("");
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [dataWarming, setDataWarming] = useState(false);
  const [ideas, setIdeas] = useState<UnifiedOpportunity[]>([]);
  const [oppsMeta, setOppsMeta] = useState<{ deep_analyzed_count?: number; universe_count?: number }>({});
  const [addingSaving, setAddingSaving] = useState(false);
  // Bulk edit state
  const [bulkEditMode, setBulkEditMode] = useState(false);
  const [bulkEdits, setBulkEdits] = useState<Record<string, { qty: string; avgCost: string }>>({});
  const [bulkSaving, setBulkSaving] = useState(false);
  // Toast notification
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Section refs for scroll-to and IntersectionObserver
  const overviewRef = useRef<HTMLElement>(null);
  const healthRef = useRef<HTMLElement>(null);
  const allocationRef = useRef<HTMLElement>(null);
  const opportunitiesRef = useRef<HTMLElement>(null);
  const holdingsRef = useRef<HTMLElement>(null);
  const stickyHeaderRef = useRef<HTMLDivElement>(null);
  // Scroll to section on tab click — find the scrollable .contentZone ancestor
  const scrollToSection = (id: SectionId) => {
    if (id === "overview") {
      // Overview = scroll to top of content zone
      const scrollParent = stickyHeaderRef.current?.closest(".contentZone") as HTMLElement | null;
      if (scrollParent) scrollParent.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    const refMap: Record<SectionId, React.RefObject<HTMLElement | null>> = {
      overview: overviewRef, health: healthRef,
      allocation: allocationRef, opportunities: opportunitiesRef, holdings: holdingsRef,
    };
    const el = refMap[id].current;
    if (!el) return;
    const scrollParent = el.closest(".contentZone") as HTMLElement | null;
    if (scrollParent) {
      const headerHeight = stickyHeaderRef.current?.getBoundingClientRect().height || 110;
      const elRect = el.getBoundingClientRect();
      const parentRect = scrollParent.getBoundingClientRect();
      scrollParent.scrollTo({
        top: scrollParent.scrollTop + (elRect.top - parentRect.top) - headerHeight,
        behavior: "smooth",
      });
    } else {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  // IntersectionObserver to track active section
  useEffect(() => {
    const refs = [overviewRef, healthRef, allocationRef, opportunitiesRef, holdingsRef];
    const ids: SectionId[] = ["overview", "health", "allocation", "opportunities", "holdings"];
    const root = overviewRef.current?.closest(".contentZone") as Element | null;
    if (!root) return;
    const handleScroll = () => {
      const scrollTop = root.scrollTop;
      const offset = 160; // account for sticky header + tabs
      let active: SectionId = "overview";
      for (let i = refs.length - 1; i >= 0; i--) {
        const el = refs[i].current;
        if (el && el.offsetTop - offset <= scrollTop) {
          active = ids[i];
          break;
        }
      }
      setActiveSection(active);
    };
    root.addEventListener("scroll", handleScroll, { passive: true });
    handleScroll();
    return () => root.removeEventListener("scroll", handleScroll);
  }, [loading]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    const acct = selectedAccount || undefined;
    (async () => {
      try {
        // Fetch accounts list (non-blocking, only on first load)
        if (!selectedAccount) {
          import("@/lib/client").then(({ portfolioAccounts }) =>
            portfolioAccounts().then(r => {
              const raw = r?.accounts || [];
              if (!cancelled) {
                setAccounts(raw.map((a: any) => typeof a === "string" ? a : a.account_id).filter(Boolean));
                const typeMap: Record<string, string> = {};
                const nameMap: Record<string, string> = {};
                for (const a of raw) {
                  if (a && typeof a === "object" && a.account_id) {
                    typeMap[a.account_id] = a.account_type || "taxable";
                    if (a.client_name) nameMap[a.account_id] = a.client_name;
                  }
                }
                setAccountTypeMap(typeMap);
                setAccountNameMap(nameMap);
                // Store full account summaries for AccountCards
                const summaries: AccountSummary[] = raw
                  .filter((a: any) => a && typeof a === "object" && a.account_id)
                  .map((a: any) => ({
                    account_id: a.account_id,
                    client_name: a.client_name,
                    account_type: a.account_type || "taxable",
                    tax_classification: a.tax_classification,
                  }));
                setAccountSummaries(summaries);
              }
            }).catch(() => {})
          );
        }

        // Non-blocking: load opportunities for the full Opportunities tab
        opportunities(12).then(d => {
          if (cancelled) return;
          if (d?.opportunities) setIdeas(d.opportunities as UnifiedOpportunity[]);
          if (d?.meta) setOppsMeta(d.meta);
        }).catch(() => {});

        const results = await Promise.allSettled([
          portfolioMetrics(undefined, acct),
          portfolioEnrichedHoldings(acct),
          portfolioPositions(acct),
          portfolioRiskAnalytics(acct).catch(() => null),
          portfolioFactorExposure(acct).catch(() => null),
          portfolioXray(acct).catch(() => null),
          portfolioPerformance("year").catch(() => null),
        ]);
        if (cancelled) return;
        if (results[0].status === "fulfilled") { setMetrics(results[0].value); setMetricsReady(true); }

        // Merge enriched holdings with positions day_change data
        let enriched: EnrichedHolding[] = [];
        if (results[1].status === "fulfilled") {
          enriched = results[1].value?.holdings || results[1].value || [];
        }
        if (results[2].status === "fulfilled") {
          const posItems = results[2].value?.items || [];
          const posMap = new Map<string, any>();
          for (const p of posItems) {
            if (p.symbol) posMap.set(p.symbol.toUpperCase(), p);
          }
          for (const h of enriched) {
            const pos = posMap.get(h.symbol?.toUpperCase());
            if (pos) {
              h.day_change_pct = pos.day_change_pct ?? null;
              h.price = pos.price ?? h.mkt_price ?? null;
            }
          }
        }
        setHoldings(enriched);

        if (results[3].status === "fulfilled" && results[3].value) setRisk(results[3].value);
        if (results[4].status === "fulfilled" && results[4].value) setFactors(results[4].value);
        if (results[6].status === "fulfilled" && results[6].value) setPerfData(results[6].value);

        // Determine if we need background retries (data warming or missing data)
        const needsWarmup = results[5].status === "fulfilled" && (results[5].value as any)?.data_warming;
        const factorsMissing = !(results[4].status === "fulfilled" && (results[4].value as any)?.tilts_json);
        const perfMissing = !(results[6].status === "fulfilled" && results[6].value);

        if (results[5].status === "fulfilled" && results[5].value) {
          setXray(results[5].value?.xray || results[5].value);
        }

        // Also check if critical xray fields are still empty
        const xrayVal: any = results[5].status === "fulfilled" ? (results[5].value?.xray || results[5].value) : null;
        const xrayIncomplete = !xrayVal?.valuation?.pe && !xrayVal?.quality?.roe && !xrayVal?.income?.div_yield;

        // Exponential backoff retries: 3s, 8s, 18s, 30s — up to 4 attempts
        const needsRetry = needsWarmup || factorsMissing || perfMissing || xrayIncomplete;
        if (needsRetry) setDataWarming(true);

        if (needsRetry && !cancelled) {
          const retryDelays = [3000, 8000, 18000, 30000];
          let attempt = 0;
          const doRetry = () => {
            if (cancelled || attempt >= retryDelays.length) {
              if (!cancelled) setDataWarming(false);
              return;
            }
            setTimeout(() => {
              if (cancelled) return;
              Promise.allSettled([
                portfolioMetrics(undefined, acct),
                portfolioEnrichedHoldings(acct),
                portfolioXray(acct).catch(() => null),
                portfolioRiskAnalytics(acct).catch(() => null),
                portfolioFactorExposure(acct).catch(() => null),
                portfolioPerformance("year").catch(() => null),
              ]).then(retry => {
                if (cancelled) return;
                if (retry[0].status === "fulfilled") { setMetrics(retry[0].value); setMetricsReady(true); }
                if (retry[1].status === "fulfilled") {
                  const h = retry[1].value?.holdings || [];
                  if (h.length > 0) setHoldings(h);
                }
                if (retry[2].status === "fulfilled" && retry[2].value) setXray(retry[2].value?.xray || retry[2].value);
                if (retry[3].status === "fulfilled" && retry[3].value) setRisk(retry[3].value);
                if (retry[4].status === "fulfilled" && retry[4].value) setFactors(retry[4].value);
                if (retry[5].status === "fulfilled" && retry[5].value) setPerfData(retry[5].value);

                // Check if still warming or data incomplete
                const stillWarming = (retry[2].status === "fulfilled" && (retry[2].value as any)?.data_warming);
                const retryXray = retry[2].status === "fulfilled" ? ((retry[2].value as any)?.xray || retry[2].value) : null;
                const stillXrayIncomplete = !retryXray?.valuation?.pe && !retryXray?.quality?.roe && !retryXray?.income?.div_yield;
                const stillMissingFactors = !(retry[4].status === "fulfilled" && (retry[4].value as any)?.tilts_json);
                const stillMissingPerf = !(retry[5].status === "fulfilled" && retry[5].value);
                if (stillWarming || stillXrayIncomplete || stillMissingFactors || stillMissingPerf) {
                  attempt++;
                  doRetry();
                } else {
                  setDataWarming(false);
                }
              });
            }, retryDelays[attempt]);
          };
          doRetry();
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [selectedAccount]);

  // Lightweight re-fetch after add/edit/delete — avoids full page reload
  const refreshHoldings = useCallback(async () => {
    const acct = selectedAccount || undefined;
    try {
      const results = await Promise.allSettled([
        portfolioMetrics(undefined, acct),
        portfolioEnrichedHoldings(acct),
        portfolioPositions(acct),
        portfolioXray(acct).catch(() => null),
      ]);
      if (results[0].status === "fulfilled") { setMetrics(results[0].value); setMetricsReady(true); }
      let enriched: EnrichedHolding[] = [];
      if (results[1].status === "fulfilled") {
        enriched = results[1].value?.holdings || results[1].value || [];
      }
      if (results[2].status === "fulfilled") {
        const posItems = results[2].value?.items || [];
        const posMap = new Map<string, any>();
        for (const p of posItems) { if (p.symbol) posMap.set(p.symbol.toUpperCase(), p); }
        for (const h of enriched) {
          const pos = posMap.get(h.symbol?.toUpperCase());
          if (pos) { h.day_change_pct = pos.day_change_pct ?? null; h.price = pos.price ?? h.mkt_price ?? null; }
        }
      }
      setHoldings(enriched);
      if (results[3].status === "fulfilled" && results[3].value) setXray(results[3].value?.xray || results[3].value);
    } catch { /* fail silently — data will refresh on next load */ }
  }, [selectedAccount]);

  // Toast notification helper
  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToastMsg(null), 3000);
  }, []);

  // Computed values
  const totalValue = metrics?.total_value || metrics?.totalValue || 0;
  const totalPnl = holdings.reduce((s, h) => s + (h.unrealized_pnl || 0), 0);
  const dayChange = holdings.reduce((s, h) => {
    const price = h.price || h.mkt_price || 0;
    const pct = h.day_change_pct || 0;
    const prevPrice = pct !== 0 ? price / (1 + pct / 100) : price;
    const qty = h.qty || 0;
    return s + (price - prevPrice) * qty;
  }, 0);
  const dayChangePct = totalValue > 0 ? (dayChange / (totalValue - dayChange)) * 100 : 0;

  const concentration = xray?.concentration || {};
  const missingSectors = xray?.missing_sectors || [];
  const factorTilts = factors?.tilts_json || factors || {};
  // Cascading beta lookup: performance metrics → factor tilts → risk analytics → xray → fallback null
  let betaRaw: any = perfData?.metrics?.beta;
  if (!betaRaw) { betaRaw = factorTilts?.beta; if (betaRaw && typeof betaRaw === "object") betaRaw = betaRaw.portfolio ?? betaRaw.tilt ?? betaRaw.value; }
  if (!betaRaw && risk?.portfolio_beta) betaRaw = risk.portfolio_beta;
  if (!betaRaw && xray?.risk_profile?.beta) betaRaw = xray.risk_profile.beta;
  const beta = betaRaw && !isNaN(Number(betaRaw)) ? Number(betaRaw) : null;

  // Sort + filter
  const handleSort = (key: SortKey) => {
    if (key === sortKey) setSortDir(sortDir === "desc" ? "asc" : "desc");
    else { setSortKey(key); setSortDir("desc"); }
  };

  const filtered = useMemo(() => {
    if (!searchQuery.trim()) return holdings;
    const q = searchQuery.toLowerCase();
    return holdings.filter(h =>
      h.symbol?.toLowerCase().includes(q) ||
      h.sector?.toLowerCase().includes(q) ||
      h.industry?.toLowerCase().includes(q)
    );
  }, [holdings, searchQuery]);

  const sorted = useMemo(() => {
    const mult = sortDir === "desc" ? -1 : 1;
    return [...filtered].sort((a, b) => {
      let av = 0, bv = 0;
      switch (sortKey) {
        case "symbol": return mult * (a.symbol || "").localeCompare(b.symbol || "");
        case "weight": av = a.current_weight || 0; bv = b.current_weight || 0; break;
        case "pnl": av = a.unrealized_pnl || 0; bv = b.unrealized_pnl || 0; break;
        case "dayChange": av = a.day_change_pct || 0; bv = b.day_change_pct || 0; break;
        case "value": av = a.mkt_value || 0; bv = b.mkt_value || 0; break;
        case "qty": av = a.qty || 0; bv = b.qty || 0; break;
      }
      return (av - bv) * mult;
    });
  }, [filtered, sortKey, sortDir]);

  // Sector breakdown for donut — prefer xray look-through sectors over holdings-level
  const sectorEntries = useMemo(() => {
    const xraySectors = xray?.sector_weights || [];
    // Use xray sector_weights (look-through decomposed) if available and not all Unknown
    if (xraySectors.length > 0 && !xraySectors.every((s: any) => s.sector === "Unknown")) {
      return xraySectors
        .filter((s: any) => s.sector && s.sector !== "Unknown")
        .sort((a: any, b: any) => (b.weight || 0) - (a.weight || 0))
        .map((s: any) => ({ sector: s.sector, weight: (s.weight || 0) / 100 }));
    }
    // Fallback: compute from enriched holdings
    const sectors: Record<string, number> = {};
    for (const h of holdings) {
      const s = h.sector || "Unknown";
      if (s === "Unknown") continue;
      sectors[s] = (sectors[s] || 0) + ((h.current_weight || 0) / 100);
    }
    return Object.entries(sectors)
      .sort((a, b) => b[1] - a[1])
      .map(([sector, weight]) => ({ sector, weight }));
  }, [holdings, xray]);

  const onHoldingClick = (h: EnrichedHolding) => {
    if (onOpenHoldingDetail) onOpenHoldingDetail(h.symbol, h);
    else onOpenResearch(h.symbol);
  };

  const handleAddPosition = async () => {
    if (!addSymbol.trim() || !addQty) return;
    if (!/^[A-Z0-9.]{1,12}$/i.test(addSymbol.trim())) { showToast("Invalid symbol format"); return; }
    setAddingSaving(true);
    try {
      const { addPosition } = await import("@/lib/client");
      await addPosition(addSymbol.trim(), parseFloat(addQty), parseFloat(addCost) || 0);
      const sym = addSymbol.trim();
      setShowAddForm(false);
      setAddSymbol("");
      setAddQty("");
      setAddCost("");
      showToast(`Added ${sym}`);
      await refreshHoldings();
    } catch (e: any) { showToast(`Failed to add: ${e?.message || "Unknown error"}`); }
    finally { setAddingSaving(false); }
  };

  const handleExport = async () => {
    try {
      const { exportPortfolioCsv } = await import("@/lib/client");
      await exportPortfolioCsv();
    } catch { alert("Failed to export"); }
  };

  const handleInlineEdit = (h: EnrichedHolding) => {
    setEditingSymbol(h.symbol);
    setEditQty(String(h.qty || 0));
    setEditCost(String(h.avg_cost || 0));
    setConfirmDelete(null);
  };

  const handleInlineSave = async () => {
    if (!editingSymbol) return;
    try {
      const { updatePosition } = await import("@/lib/client");
      await updatePosition(editingSymbol, {
        qty: parseFloat(editQty) || 0,
        avg_cost: parseFloat(editCost) || 0,
      });
      const sym = editingSymbol;
      setEditingSymbol(null);
      showToast(`Updated ${sym}`);
      await refreshHoldings();
    } catch (e: any) { showToast(`Failed to update: ${e?.message || "Unknown error"}`); }
  };

  const handleInlineDelete = async (symbol: string) => {
    try {
      const { deletePosition } = await import("@/lib/client");
      await deletePosition(symbol);
      setConfirmDelete(null);
      showToast(`Removed ${symbol}`);
      await refreshHoldings();
    } catch (e: any) { showToast(`Failed to remove: ${e?.message || "Unknown error"}`); }
  };

  // Bulk edit handlers
  const enterBulkEdit = () => {
    const edits: Record<string, { qty: string; avgCost: string }> = {};
    for (const h of holdings) {
      edits[h.symbol] = { qty: String(h.qty || 0), avgCost: String(h.avg_cost || 0) };
    }
    setBulkEdits(edits);
    setBulkEditMode(true);
    setEditingSymbol(null);
    setConfirmDelete(null);
  };

  const handleBulkSave = async () => {
    setBulkSaving(true);
    try {
      const { updatePosition } = await import("@/lib/client");
      const changed = Object.entries(bulkEdits).filter(([sym, edit]) => {
        const h = holdings.find(x => x.symbol === sym);
        return h && (String(h.qty || 0) !== edit.qty || String(h.avg_cost || 0) !== edit.avgCost);
      });
      if (changed.length === 0) { showToast("No changes to save"); setBulkEditMode(false); setBulkEdits({}); return; }
      const results = await Promise.allSettled(
        changed.map(([sym, edit]) =>
          updatePosition(sym, { qty: parseFloat(edit.qty) || 0, avg_cost: parseFloat(edit.avgCost) || 0 })
        )
      );
      const succeeded = results.filter(r => r.status === "fulfilled").length;
      const failed = results.filter(r => r.status === "rejected").length;
      showToast(`Updated ${succeeded} position${succeeded !== 1 ? "s" : ""}${failed ? `, ${failed} failed` : ""}`);
      setBulkEditMode(false);
      setBulkEdits({});
      await refreshHoldings();
    } catch (e: any) { showToast(`Bulk save failed: ${e?.message || "Unknown error"}`); }
    finally { setBulkSaving(false); }
  };

  if (loading && (!metricsReady || !xray)) return <LoadingState message="Loading portfolio data..." variant="screen" showProgress />;

  const sortIndicator = (key: SortKey) => {
    if (sortKey !== key) return "";
    return sortDir === "desc" ? " ▾" : " ▴";
  };

  // Analytical label helper — regulatory-safe framing
  const getVerdict = (h: EnrichedHolding) => {
    const action = h.analyst_action || "";
    const view = h.analyst_view_raw || "";
    // Use centralized labels
    const { analyticalLabel } = require("@/lib/labels");
    return analyticalLabel(action, view);
  };

  const verdictClass = (v: string) => {
    const { analyticalClass } = require("@/lib/labels");
    return analyticalClass(v);
  };

  // Health scorecard data — prefer look-through (ETF-decomposed) over position-level
  const lookThrough = (concentration as any).look_through || {};
  const hhi = lookThrough.effective_hhi || concentration.hhi || 0;
  const hhiDataAvailable = !!(lookThrough.effective_hhi || concentration.hhi);
  const hhiStatus = !hhiDataAvailable ? "caution" as const : hhi < 1000 ? "good" as const : hhi < 2000 ? "caution" as const : "concern" as const;
  const ltTop = lookThrough.effective_top_holdings;
  const maxSingle = ltTop?.length
    ? { symbol: ltTop[0].symbol, weight: ltTop[0].weight_pct }
    : concentration.max_single;
  const maxSingleStr = typeof maxSingle === "object" && maxSingle
    ? `${maxSingle.symbol} at ${maxSingle.weight > 1 ? maxSingle.weight.toFixed(1) : (maxSingle.weight * 100).toFixed(1)}%`
    : "";

  const missCount = missingSectors.length;
  const missStatus = missCount <= 1 ? "good" as const : missCount <= 3 ? "caution" as const : "concern" as const;

  const portfolioPe = xray?.valuation?.pe;
  const benchmarkPe = xray?.benchmarks?.pe_fwd || 21.5;
  const peStatus = portfolioPe
    ? (Math.abs(portfolioPe - benchmarkPe) / benchmarkPe < 0.2 ? "good" as const : "caution" as const)
    : "caution" as const;

  const betaNum = beta ? Number(beta) : null;
  const betaStatus = betaNum
    ? (betaNum >= 0.8 && betaNum <= 1.3 ? "good" as const : betaNum > 2 ? "concern" as const : "caution" as const)
    : "caution" as const;

  // Quality fallback chain: ROE → EBITDA margin → quality_score
  const roeRaw = xray?.quality?.roe;
  const roe = roeRaw && roeRaw > 1 ? roeRaw : null;
  const ebitdaMargin = xray?.quality?.ebitda_margin || null;
  const qualityScore = xray?.style?.quality_score || null;

  const qualityValue = roe && ebitdaMargin && ebitdaMargin > 0
    ? `ROE: ${roe.toFixed(1)}%\nMargin: ${ebitdaMargin.toFixed(1)}%`
    : roe
      ? `ROE: ${roe.toFixed(1)}%`
      : ebitdaMargin
        ? `Margin: ${ebitdaMargin.toFixed(0)}%`
        : qualityScore
          ? `Score: ${qualityScore.toFixed(0)}/100`
          : "—";
  const qualityStatus = roe
    ? (roe > 15 ? "good" as const : roe > 10 ? "caution" as const : "concern" as const)
    : ebitdaMargin
      ? (ebitdaMargin > 20 ? "good" as const : ebitdaMargin > 15 ? "caution" as const : "concern" as const)
      : qualityScore
        ? (qualityScore > 60 ? "good" as const : qualityScore > 40 ? "caution" as const : "concern" as const)
        : "caution" as const;
  const qualityStatusLabel = roe
    ? (roe > 20 ? "Excellent" : roe > 15 ? "Strong" : roe > 10 ? "Moderate" : "Weak")
    : ebitdaMargin
      ? (ebitdaMargin > 25 ? "Excellent" : ebitdaMargin > 20 ? "Strong" : ebitdaMargin > 15 ? "Moderate" : "Thin")
      : qualityScore
        ? (qualityScore > 70 ? "Strong" : qualityScore > 50 ? "Moderate" : "Weak")
        : "No data";

  // Geography — compute international % from xray data
  const geoWeights: { country: string; weight_pct: number }[] = (() => {
    const raw = xray?.geography_weights;
    if (!raw) return [];
    if (Array.isArray(raw)) return raw.filter((g: any) => (g.weight_pct || g.weight || 0) > 0).map((g: any) => ({ country: g.country || g.geography || "Unknown", weight_pct: g.weight_pct || g.weight || 0 }));
    return Object.entries(raw).filter(([, v]) => (v as number) > 0).map(([k, v]) => ({ country: k, weight_pct: v as number }));
  })();
  const intlPct = geoWeights
    .filter((g) => g.country.toLowerCase() !== "united states" && g.country.toLowerCase() !== "us")
    .reduce((s, g) => s + g.weight_pct, 0);
  const hasGeoData = geoWeights.length > 0;
  const geoStatus = !hasGeoData ? "caution" as const : intlPct >= 15 ? "good" as const : intlPct >= 5 ? "caution" as const : "concern" as const;

  // Risk fallback: use xray risk_profile when VaR unavailable
  // Backend returns vol_1y/drawdown_1y as decimals (e.g. 0.42 = 42%)
  const xrayVolRaw = xray?.risk_profile?.vol_1y;
  const xrayDDRaw = xray?.risk_profile?.drawdown_1y;
  const xrayVol = xrayVolRaw ? xrayVolRaw * 100 : null;
  const xrayDD = xrayDDRaw ? xrayDDRaw * 100 : null;

  // Top sector for concentration card — use xray sector_weights directly
  const topSectorFromXray = (xray?.sector_weights || [])
    .filter((s: any) => s.sector && s.sector !== "Unknown")
    .sort((a: any, b: any) => (b.weight || 0) - (a.weight || 0))[0] || null;
  const topSector = topSectorFromXray
    ? { sector: topSectorFromXray.sector, weight: (topSectorFromXray.weight || 0) / 100 }
    : sectorEntries.length > 0 ? sectorEntries[0] : null;
  const topSectorPct = topSectorFromXray
    ? topSectorFromXray.weight.toFixed(1)
    : topSector ? (topSector.weight * 100).toFixed(1) : null;

  const var95 = risk?.portfolio_var_95 || 0;
  const varStatus = var95 < 0.03 ? "good" as const : var95 < 0.05 ? "caution" as const : "concern" as const;

  // ── Empty state for new users with no holdings ────────────────────────
  if (!loading && holdings.length === 0) {
    return (
      <div className="portfolioScreen">
        <div className="portfolioEmptyState">
          <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 12V7H5a2 2 0 0 1 0-4h14v4" /><path d="M3 5v14a2 2 0 0 0 2 2h16v-5" /><path d="M18 12a2 2 0 0 0 0 4h4v-4Z" />
          </svg>
          <h2 className="portfolioEmptyTitle">No holdings yet</h2>
          <p className="portfolioEmptyDesc">
            Import your portfolio to unlock research, analysis, and AI-powered recommendations.
          </p>
          <div className="portfolioEmptyActions">
            <button className="portfolioEmptyBtn portfolioEmptyBtnPrimary" onClick={() => setShowCsvImport(true)}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
              Upload CSV
            </button>
            <button className="portfolioEmptyBtn portfolioEmptyBtnSecondary" onClick={() => {
              // Trigger broker connect via hash navigation
              window.location.hash = "connect";
            }}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
              Connect Broker
            </button>
          </div>
        </div>
        {showCsvImport && (
          <CsvUploadModal
            busy={false}
            onUpload={async (file: File, mode?: string, accountId?: string | null) => {
              await portfolioImportCsv(file, accountId ?? undefined, mode);
              setShowCsvImport(false);
              clearApiCache();
              window.dispatchEvent(new Event("portfolio-imported"));
            }}
            onClose={() => setShowCsvImport(false)}
          />
        )}
      </div>
    );
  }

  const renderHoldingRow = (h: EnrichedHolding) => {
            const price = h.price || h.mkt_price || 0;
            const dayPct = h.day_change_pct;
            const hasDayChange = dayPct != null;
            const dayDollar = price && hasDayChange ? price - price / (1 + (dayPct || 0) / 100) : 0;
            const pnl = h.unrealized_pnl || 0;
            const pnlPct = h.unrealized_pnl_pct || 0;
            const weight = h.current_weight || 0;
            const verdict = getVerdict(h);
            const assetClass = h.asset_class || "";
            const isNonEquity = assetClass && assetClass !== "Equities" && assetClass !== "equity";
            const isEditing = editingSymbol === h.symbol;
            const isBulk = bulkEditMode;

            // ── Bulk edit row ──
            if (isBulk) {
              return (
                <div key={h.symbol} className="htRow htBulkEditRow">
                  <div className="htCellSymbol">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </div>
                  <div className="htCellPrice">
                    <span className="htPrice">${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  </div>
                  <div className="htCellQty">
                    <input className="htEditInputInline" type="number"
                      value={bulkEdits[h.symbol]?.qty ?? ""}
                      onChange={e => setBulkEdits(prev => ({ ...prev, [h.symbol]: { ...prev[h.symbol], qty: e.target.value } }))}
                      placeholder="Shares" />
                  </div>
                  <div className="htCellNum">
                    <input className="htEditInputInline" type="number" step="0.01"
                      value={bulkEdits[h.symbol]?.avgCost ?? ""}
                      onChange={e => setBulkEdits(prev => ({ ...prev, [h.symbol]: { ...prev[h.symbol], avgCost: e.target.value } }))}
                      placeholder="Avg cost" />
                  </div>
                  <div className="htCellNum">
                    <span className="htWeight">{weight.toFixed(1)}%</span>
                  </div>
                  <div className="htCellVerdict" />
                  <div className="htCellActions" />
                </div>
              );
            }

            // ── Single inline edit row ──
            if (isEditing) {
              return (
                <div key={h.symbol} className="htRow htEditFullRow">
                  <div className="htCellSymbol">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </div>
                  <div className="htCellPrice">
                    <span className="htPrice">${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  </div>
                  <div className="htCellQty">
                    <input className="htEditInputInline" type="number" value={editQty}
                      onChange={e => setEditQty(e.target.value)} placeholder="Shares"
                      autoFocus />
                  </div>
                  <div className="htCellNum">
                    <input className="htEditInputInline" type="number" step="0.01" value={editCost}
                      onChange={e => setEditCost(e.target.value)} placeholder="Avg cost" />
                  </div>
                  <div className="htCellNum">
                    <span className="htWeight">{weight.toFixed(1)}%</span>
                  </div>
                  <div className="htCellVerdict" />
                  <div className="htCellActions" onClick={e => e.stopPropagation()}>
                    <div className="htActionBtns" style={{ opacity: 1 }}>
                      <button className="htEditSave" onClick={handleInlineSave}>Save</button>
                      <button className="htEditCancel" onClick={() => setEditingSymbol(null)}>Cancel</button>
                    </div>
                  </div>
                </div>
              );
            }

            // ── Normal row ──
            return (
              <div key={h.symbol} className="htRow" onClick={() => onHoldingClick(h)}>
                <div className="htCellSymbol">
                  <span className="htSymbol">{h.symbol}</span>
                  <span className="htSector">
                    {h.sector || ""}
                    {isNonEquity && <span className="htAssetClassPill">{assetClass}</span>}
                    {h.forensic_flag && " · \u26A0"}
                  </span>
                </div>

                <div className="htCellPrice">
                  <span className="htPrice">${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  <span className={`htDayChange ${hasDayChange ? ((dayPct || 0) >= 0 ? "positive" : "negative") : ""}`}>
                    {hasDayChange ? `${(dayPct || 0) >= 0 ? "+" : ""}${(dayPct || 0).toFixed(2)}%` : "\u2014"}
                  </span>
                  {h.avg_cost ? <span className="htAvgCost">Avg ${h.avg_cost.toFixed(2)}</span> : null}
                </div>

                <div className="htCellQty">
                  <span className="htQtyValue">{(h.qty || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}</span>
                </div>

                <div className="htCellNum">
                  <span className="htValue">${(h.mkt_value || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                  {h.avg_cost && h.qty ? <span className="htCostBasis">Cost ${(h.avg_cost * h.qty).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span> : null}
                </div>

                <div className="htCellNum">
                  {holdingsView === "day" ? (
                    <>
                      <span className={`htPnl ${dayDollar >= 0 ? "positive" : "negative"}`}>
                        {dayDollar >= 0 ? "+$" : "-$"}{Math.abs(dayDollar * (h.qty || 0)).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                      </span>
                      <span className={`htPnlPct ${(dayPct || 0) >= 0 ? "positive" : "negative"}`}>
                        {hasDayChange ? `${(dayPct || 0) >= 0 ? "+" : ""}${(dayPct || 0).toFixed(2)}%` : "\u2014"}
                      </span>
                    </>
                  ) : (
                    <>
                      <span className={`htPnl ${pnl >= 0 ? "positive" : "negative"}`}>
                        {pnl >= 0 ? "+$" : "-$"}{Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                      </span>
                      <span className={`htPnlPct ${pnlPct >= 0 ? "positive" : "negative"}`}>
                        {pnlPct >= 0 ? "+" : ""}{pnlPct.toFixed(1)}%
                      </span>
                    </>
                  )}
                </div>

                <div className="htCellNum">
                  <span className="htWeight">{weight.toFixed(1)}%</span>
                </div>

                <div className="htCellVerdict">
                  {verdict ? (
                    <span className={`holdingsVerdict ${verdictClass(verdict)}`}>{verdict}</span>
                  ) : (
                    <span className="holdingsVerdict verdictPending">Pending</span>
                  )}
                  {h.conviction != null && h.conviction > 0 && (
                    <span className="htConviction">{h.conviction}%</span>
                  )}
                </div>

                {/* Inline actions */}
                <div className="htCellActions" onClick={e => e.stopPropagation()}>
                  {confirmDelete === h.symbol ? (
                    <div className="htConfirmDelete">
                      <span className="htConfirmLabel">Remove?</span>
                      <button className="htConfirmYes" onClick={() => handleInlineDelete(h.symbol)}>Yes</button>
                      <button className="htConfirmNo" onClick={() => setConfirmDelete(null)}>No</button>
                    </div>
                  ) : (
                    <div className="htActionBtns">
                      <button className="htActionBtn htEditBtn" title="Edit position" onClick={() => handleInlineEdit(h)}>
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>
                      </button>
                      <button className="htActionBtn htRemoveBtn" title="Remove position" onClick={() => setConfirmDelete(h.symbol)}>
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>
                      </button>
                    </div>
                  )}
                </div>
              </div>
            );
  };

  return (
    <div className="portfolioScreen">
      {/* ══════════════════════════════════════════
          STICKY HEADER: Summary + Section Tabs
          ══════════════════════════════════════════ */}
      <div className="portfolioStickyHeader" ref={stickyHeaderRef}>
        <div className="portfolioTabRow">
          <nav className="portfolioSectionTabs">
            {SECTIONS.map((s) => (
              <button
                key={s.id}
                className={`portfolioSectionTab ${activeSection === s.id ? "portfolioSectionTabActive" : ""}`}
                onClick={() => scrollToSection(s.id)}
              >
                {s.label}
              </button>
            ))}
          </nav>
          {/* Account filter: cards when multi-account or Pro, dropdown fallback for small screens */}
          {(accounts.length > 1 || isPro) && (
            <select
              className="accountFilter accountFilterMobile"
              value={selectedAccount || ""}
              onChange={e => {
                if (e.target.value === "__add__") {
                  setShowAccountCreate(true);
                } else {
                  setSelectedAccount(e.target.value || null);
                }
              }}
            >
              <option value="">All accounts</option>
              {accounts.map(a => (
                <option key={a} value={a}>{a === "primary" ? "Primary" : (accountNameMap[a] || a)}</option>
              ))}
              {isPro && <option value="__add__">＋ Add Account</option>}
            </select>
          )}
          {/* Account type badge — clickable to change */}
          {(() => {
            const acctKey = selectedAccount || accounts[0] || "primary";
            const acctType = accountTypeMap[acctKey] || "taxable";
            const LABELS: Record<string, string> = {
              taxable: "Taxable", traditional_ira: "Trad. IRA", roth_ira: "Roth IRA",
              "401k": "401(k)", "403b": "403(b)", hsa: "HSA", "529": "529",
              trust: "Trust", joint: "Joint", custodial: "Custodial",
              isa: "ISA", sipp: "SIPP", lisa: "Lifetime ISA", gia: "GIA", pea: "PEA",
              tax_deferred_intl: "Tax-Deferred", tax_free_intl: "Tax-Free",
              other: "Other",
            };
            // Badge color by tax classification
            const TAX_FREE_TYPES = new Set(["roth_ira", "hsa", "529", "isa", "lisa", "tax_free_intl"]);
            const TAX_DEFERRED_TYPES = new Set(["traditional_ira", "401k", "403b", "sipp", "tax_deferred_intl"]);
            const badgeColor = TAX_FREE_TYPES.has(acctType) ? "#22c55e" : TAX_DEFERRED_TYPES.has(acctType) ? "#eab308" : "var(--muted)";
            const badgeBg = TAX_FREE_TYPES.has(acctType) ? "rgba(34,197,94,0.08)" : TAX_DEFERRED_TYPES.has(acctType) ? "rgba(234,179,8,0.08)" : "rgba(var(--overlay-rgb),0.04)";
            const badgeBorder = TAX_FREE_TYPES.has(acctType) ? "rgba(34,197,94,0.25)" : TAX_DEFERRED_TYPES.has(acctType) ? "rgba(234,179,8,0.25)" : "var(--border-soft)";
            return editingAccountType ? (
              <select
                className="accountFilter"
                value={acctType}
                onChange={async (e) => {
                  const val = e.target.value;
                  try {
                    const { setAccountType: setAcctType } = await import("@/lib/client");
                    await setAcctType(acctKey, val);
                    setAccountTypeMap(prev => ({ ...prev, [acctKey]: val }));
                  } catch {}
                  setEditingAccountType(false);
                }}
                onBlur={() => setEditingAccountType(false)}
                autoFocus
                style={{ fontSize: "0.75rem" }}
              >
                <optgroup label="US Accounts">
                  <option value="taxable">Taxable</option>
                  <option value="traditional_ira">Trad. IRA</option>
                  <option value="roth_ira">Roth IRA</option>
                  <option value="401k">401(k)</option>
                  <option value="403b">403(b)</option>
                  <option value="hsa">HSA</option>
                  <option value="529">529</option>
                </optgroup>
                <optgroup label="UK Accounts">
                  <option value="isa">ISA</option>
                  <option value="sipp">SIPP</option>
                  <option value="lisa">Lifetime ISA</option>
                  <option value="gia">GIA</option>
                </optgroup>
                <optgroup label="EU Accounts">
                  <option value="pea">PEA</option>
                </optgroup>
                <optgroup label="Other">
                  <option value="trust">Trust</option>
                  <option value="joint">Joint</option>
                  <option value="custodial">Custodial</option>
                  <option value="tax_deferred_intl">Tax-Deferred</option>
                  <option value="tax_free_intl">Tax-Free</option>
                  <option value="other">Other</option>
                </optgroup>
              </select>
            ) : (
              <button
                onClick={() => setEditingAccountType(true)}
                title="Change account type"
                style={{
                  fontSize: "0.72rem", fontWeight: 600, padding: "3px 10px",
                  borderRadius: 12, border: `1px solid ${badgeBorder}`,
                  background: badgeBg, color: badgeColor,
                  cursor: "pointer", whiteSpace: "nowrap",
                }}
              >
                {LABELS[acctType] || acctType}
              </button>
            );
          })()}
        </div>
      </div>

      {/* ── Account Cards ── */}
      {(accounts.length > 1 || isPro) && (
        <div className="accountCardsDesktop" style={{ padding: "0 0 4px" }}>
          <AccountCards
            accounts={accountSummaries}
            selectedAccount={selectedAccount}
            onSelect={setSelectedAccount}
            onAdd={() => setShowAccountCreate(true)}
            isPro={isPro}
            aggregateValue={metrics?.total_value}
            aggregateHoldings={holdings.length}
          />
        </div>
      )}

      {/* Data warming banner — below sticky header so it's never overlapped */}
      {dataWarming && (
        <div className="dataWarmingBanner">
          <span className="dataWarmingSpinner" />
          Setting up your portfolio data… Some metrics may take a moment to appear.
        </div>
      )}

      {/* ══════════════════════════════════════════
          SECTION 2: PERFORMANCE CHART (Overview)
          ══════════════════════════════════════════ */}
      <section ref={overviewRef}>
        <PerformanceChart onUploadCSV={onUploadCSV} />
      </section>

      {/* ══════════════════════════════════════════
          SECTION 3: PORTFOLIO HEALTH SCORECARD
          ══════════════════════════════════════════ */}
      <section className="strategySection" ref={healthRef}>
        <h2 className="strategySectionTitle">Portfolio Health</h2>
        <div className="healthScorecard">
          <MetricTile
            label="Effective Concentration"
            value={hhi ? `HHI: ${hhi.toLocaleString()}` : "—"}
            status={hhiStatus}
            statusLabel={!hhiDataAvailable ? "Pending" : hhi > 2500 ? "Very concentrated" : hhi > 1500 ? "Concentrated" : hhi > 1000 ? "Moderate" : "Well diversified"}
            benchmark={`S&P 500: ~50`}
            explanation={maxSingleStr
              ? `Top underlying holding: ${maxSingleStr}.${ltTop?.length ? ` Top 5: ${ltTop.slice(0, 5).map((t: any) => `${t.symbol} ${t.weight_pct.toFixed(1)}%`).join(", ")}.` : ` Top 5 hold ${(concentration.top_5_weight || 0).toFixed(1)}%.`}${topSectorPct && Number(topSectorPct) > 40 ? ` ${topSector!.sector} is ${topSectorPct}% of portfolio.` : ""}${ltTop ? " Look-through: ETFs decomposed into underlying constituents." : ""}`
              : "Concentration data not yet available."}
            detail={`This is look-through HHI — ETFs are decomposed into their underlying holdings to measure true concentration. Below 1,000 = well diversified. Above 2,500 = very concentrated. Your effective HHI: ${hhi.toLocaleString()} vs S&P 500: ~50.`}
          />
          <MetricTile
            label="Sector coverage"
            value={`${11 - missCount}/11 sectors`}
            status={missStatus}
            statusLabel={missCount === 0 ? "Full coverage" : `Missing ${missCount}`}
            explanation={missCount > 0
              ? `No exposure to: ${missingSectors.slice(0, 4).join(", ")}${missCount > 4 ? ` +${missCount - 4} more` : ""}. Sector diversification reduces impact when one industry faces headwinds.`
              : "You have exposure across all major sectors — good diversification."}
          />
          <MetricTile
            label="Valuation"
            value={portfolioPe ? `P/E: ${portfolioPe.toFixed(1)}` : "—"}
            status={peStatus}
            statusLabel={portfolioPe ? (portfolioPe > benchmarkPe * 1.2 ? "Premium" : portfolioPe < benchmarkPe * 0.8 ? "Discount" : "Fair") : "No data"}
            benchmark={`S&P 500: ${benchmarkPe}`}
            explanation={portfolioPe
              ? `Your portfolio's average P/E is ${portfolioPe.toFixed(1)} vs S&P 500 at ${benchmarkPe}. ${portfolioPe > benchmarkPe ? "You're paying a premium for growth." : "Trading at a discount to the market."}`
              : "Valuation data not yet available for your holdings."}
          />
          <MetricTile
            label="Beta"
            value={betaNum ? `${betaNum.toFixed(2)}×` : "—"}
            status={betaStatus}
            statusLabel={betaNum ? (betaNum > 1.5 ? "High volatility" : betaNum > 1.1 ? "Above market" : betaNum >= 0.9 ? "Market-like" : "Defensive") : "No data"}
            benchmark="Market: 1.00×"
            explanation={betaNum
              ? `${betaNum.toFixed(2)}× market sensitivity. If S&P drops 10%, expect ~${(betaNum * 10).toFixed(0)}% drop. ${betaNum > 1.5 ? "Consider if this matches your risk tolerance." : ""}`
              : "Beta measures how much your portfolio moves relative to the market."}
          />
          <MetricTile
            label="Quality"
            value={qualityValue}
            status={qualityStatus}
            statusLabel={qualityStatusLabel}
            benchmark={roe ? "Strong: >15% ROE" : ebitdaMargin ? "Strong: >20% margin" : qualityScore ? "Strong: >60/100" : "—"}
            explanation={roe
              ? `Weighted avg return on equity: ${roe.toFixed(1)}%. Measures how efficiently your holdings generate profits from shareholders' capital.`
              : ebitdaMargin
                ? `Weighted avg EBITDA margin: ${ebitdaMargin.toFixed(0)}%. Measures operational profitability before interest, taxes, depreciation.`
                : qualityScore
                  ? `Composite quality score: ${qualityScore.toFixed(0)}/100. Combines profitability, stability, and balance sheet strength.`
                  : "Quality metrics not yet available."}
          />
          <MetricTile
            label="Risk"
            value={var95
              ? `VaR: ${(var95 * 100).toFixed(1)}%`
              : xrayVol
                ? `Vol: ${xrayVol.toFixed(0)}%`
                : "—"}
            status={var95
              ? varStatus
              : xrayVol
                ? (xrayVol > 30 ? "concern" as const : xrayVol > 20 ? "caution" as const : "good" as const)
                : "caution" as const}
            statusLabel={var95
              ? (var95 > 0.05 ? "Elevated" : var95 > 0.03 ? "Moderate" : "Contained")
              : xrayVol
                ? (xrayVol > 30 ? "High volatility" : xrayVol > 20 ? "Above average" : "Moderate")
                : "Pending"}
            explanation={var95 && totalValue
              ? `On a bad day (5% chance), you could lose up to $${Math.round(var95 * totalValue).toLocaleString("en-US")}. This is your 1-day Value at Risk.`
              : xrayVol
                ? `Your portfolio's 1-year volatility is ${xrayVol.toFixed(1)}%.${xrayDD ? ` Max drawdown over the past year: ${xrayDD.toFixed(1)}%.` : ""} Higher volatility means bigger daily swings.`
                : "Risk analytics require sufficient price history."}
            detail={risk?.portfolio_cvar_95
              ? `Average loss on worst days: ${(risk.portfolio_cvar_95 * 100).toFixed(1)}%. ${risk.diversification_ratio ? `Diversification ratio: ${risk.diversification_ratio.toFixed(2)}×.` : ""}`
              : undefined}
          />
        </div>
      </section>

      {/* ══════════════════════════════════════════
          SECTION 4: ALLOCATION CHARTS
          ══════════════════════════════════════════ */}
      <section className="strategySection allocationSection" ref={allocationRef}>
        <div className="allocationGrid">
          <AssetClassDonut data={xray?.asset_class_weights || []} />
          <SectorDonut data={sectorEntries} missingSectors={xray?.missing_sectors} />
          <GeographyDonut data={geoWeights} />
          <FactorRadar tilts={factorTilts} loading={loading} />
        </div>
      </section>

      {/* ══════════════════════════════════════════
          SECTION 5: OPPORTUNITIES (channel-grouped)
          ══════════════════════════════════════════ */}
      <section className="strategySection" ref={opportunitiesRef}>
        {(() => {
          const opps = ideas.filter(i => !i.held && (i.view || "").toUpperCase() === "POSITIVE");
          if (opps.length === 0 && !loading) return (
            <div style={{ textAlign: "center", padding: "24px 0", opacity: 0.6, fontSize: "0.85rem" }}>
              {oppsMeta.deep_analyzed_count
                ? `Analyzed ${oppsMeta.deep_analyzed_count} of ${oppsMeta.universe_count || "~2,500"} stocks — no strong opportunities right now. Check back soon.`
                : "Scanning the market for opportunities..."}
            </div>
          );
          const chColor = (ch: string) =>
            ch === "high_conviction" ? "var(--tone-good, #4ade80)" : ch === "contrarian" ? "#fbbf24"
            : ch === "portfolio_fit" ? "var(--accent, #3388CC)" : "var(--muted, #999)";
          const chLabel = (ch: string) =>
            ch === "high_conviction" ? "High Conviction" : ch === "contrarian" ? "Contrarian"
            : ch === "portfolio_fit" ? "Portfolio Fit" : "Momentum";
          // Group by channel, show up to 3 per channel
          const channels = ["high_conviction", "portfolio_fit", "contrarian", "momentum"] as const;
          const grouped = channels.map(ch => ({
            ch, label: chLabel(ch), color: chColor(ch),
            items: opps.filter(o => o.channel === ch).slice(0, 3),
          })).filter(g => g.items.length > 0);
          return (
            <>
              <h2 className="strategySectionTitle" style={{ marginBottom: 12 }}>
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ marginRight: 6, verticalAlign: "-2px" }}><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>
                Opportunities
              </h2>
              {grouped.map(g => (
                <div key={g.ch} style={{ marginBottom: 16 }}>
                  <div style={{ fontSize: "0.7rem", fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", color: g.color, marginBottom: 8 }}>
                    {g.label}
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))", gap: 8 }}>
                    {g.items.map(idea => (
                      <div key={idea.symbol} className="oppTeaserCard" onClick={() => onOpenResearch(idea.symbol)} title={idea.channel_reason || idea.primary_risk || undefined}>
                        <span className="oppTeaserSym">
                          {idea.symbol}
                          {(idea as any).asset_type?.includes("etf") && (
                            <span style={{ fontSize: "0.5rem", fontWeight: 700, color: "var(--accent, #3388CC)", background: "rgba(51,136,204,0.12)", borderRadius: 3, padding: "1px 3px", marginLeft: 4, verticalAlign: "middle" }}>ETF</span>
                          )}
                        </span>
                        <span style={{ fontSize: "0.7rem", opacity: 0.7, lineHeight: 1.2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", width: "100%", display: "block" }}>
                          {idea.channel_reason || idea.sector || ""}
                        </span>
                        <span style={{ display: "flex", gap: 4, alignItems: "center" }}>
                          {idea.opportunity_score != null && <span style={{ fontSize: "0.7rem", fontWeight: 600 }}>{idea.opportunity_score}</span>}
                          {idea.upside_pct != null && <span className="oppTeaserUpside">+{(idea.upside_pct * 100).toFixed(0)}%</span>}
                          {idea.data_depth === "deep" && <span style={{ fontSize: "0.6rem" }} title="Full analyst pipeline">🔬</span>}
                        </span>
                        {idea.portfolio_tags?.length ? (
                          <span style={{ fontSize: "0.55rem", opacity: 0.6 }}>{idea.portfolio_tags.slice(0, 2).join(" · ")}</span>
                        ) : null}
                      </div>
                    ))}
                  </div>
                </div>
              ))}
              <button
                className="oppTeaserMore"
                onClick={() => {
                  sessionStorage.setItem("analysis_scroll_to", "opportunities");
                  window.location.hash = "#strategy";
                }}
                style={{ marginTop: 4 }}
              >
                See all in Analysis →
              </button>
            </>
          );
        })()}
      </section>

      {/* ══════════════════════════════════════════
          SECTION 6: HOLDINGS TABLE
          ══════════════════════════════════════════ */}
      <section className="strategySection" ref={holdingsRef}>
        <div className="holdingsTableHeader">
          <h2 className="strategySectionTitle">All Holdings</h2>
          <div className="holdingsHeaderRight">
            <div className="portfolioActionBtns">
              <button className="portfolioActionBtn" onClick={() => { setShowAddForm(p => !p); setBulkEditMode(false); }}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
                Add
              </button>
              <button className="portfolioActionBtn" onClick={() => { if (bulkEditMode) { setBulkEditMode(false); setBulkEdits({}); } else enterBulkEdit(); }}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>
                {bulkEditMode ? "Cancel Edit" : "Bulk Edit"}
              </button>
              <button className="portfolioActionBtn" onClick={() => setShowCsvImport(true)}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
                Import CSV
              </button>
              <button className="portfolioActionBtn" onClick={handleExport}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
                Export
              </button>
            </div>
            <div className="holdingsViewToggle">
              <button
                className={`holdingsViewBtn ${holdingsView === "all" ? "holdingsViewBtnActive" : ""}`}
                onClick={() => { setHoldingsView("all"); setSortKey("weight"); }}
              >All</button>
              <button
                className={`holdingsViewBtn ${holdingsView === "day" ? "holdingsViewBtnActive" : ""}`}
                onClick={() => { setHoldingsView("day"); setSortKey("dayChange"); setSortDir("desc"); }}
              >Day</button>
            </div>
            <input
              type="text"
              className="holdingsSearch"
              placeholder="Filter by symbol or sector..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>
        </div>

        {/* Inline add position form */}
        {showAddForm && (
          <div className="addPositionRow">
            <input className="addPositionInput" placeholder="Symbol" value={addSymbol} onChange={e => setAddSymbol(e.target.value.toUpperCase())} style={{ width: 80 }} />
            <input className="addPositionInput" placeholder="Shares" type="number" value={addQty} onChange={e => setAddQty(e.target.value)} />
            <input className="addPositionInput" placeholder="Avg cost" type="number" step="0.01" value={addCost} onChange={e => setAddCost(e.target.value)} />
            <button className="addPositionBtn" disabled={!addSymbol || !addQty || addingSaving} onClick={handleAddPosition}>
              {addingSaving ? "..." : "Add"}
            </button>
            <button className="hdCancelBtn" onClick={() => setShowAddForm(false)} style={{ padding: "6px 10px", fontSize: "0.75rem" }}>Cancel</button>
          </div>
        )}

        {/* Bulk edit toolbar */}
        {bulkEditMode && (
          <div className="bulkEditToolbar">
            <span>Editing {Object.keys(bulkEdits).length} positions</span>
            <button className="addPositionBtn" disabled={bulkSaving} onClick={handleBulkSave}>
              {bulkSaving ? "Saving..." : "Save All"}
            </button>
            <button className="hdCancelBtn" onClick={() => { setBulkEditMode(false); setBulkEdits({}); }} style={{ padding: "6px 10px", fontSize: "0.75rem" }}>
              Cancel
            </button>
          </div>
        )}

        {/* Desktop table */}
        <div className="htGrid">
          <div className="htHeaderRow">
            <button className="htHeaderCell htCellSymbol" onClick={() => handleSort("symbol")}>
              Symbol{sortIndicator("symbol")}
            </button>
            <button className="htHeaderCell htCellPrice" onClick={() => handleSort("dayChange")}>
              Price{sortIndicator("dayChange")}
            </button>
            <button className="htHeaderCell htCellQty" onClick={() => handleSort("qty")}>
              Qty{sortIndicator("qty")}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort("value")}>
              {bulkEditMode || editingSymbol ? "Shares" : "Value"}{!bulkEditMode && !editingSymbol ? sortIndicator("value") : ""}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort(holdingsView === "day" ? "dayChange" : "pnl")}>
              {bulkEditMode || editingSymbol ? "Avg Cost" : holdingsView === "day" ? "Day P&L" : "P&L"}{!bulkEditMode && !editingSymbol ? sortIndicator(holdingsView === "day" ? "dayChange" : "pnl") : ""}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort("weight")}>
              Weight{sortIndicator("weight")}
            </button>
            <div className="htHeaderCell htCellVerdict">Verdict</div>
            <div className="htHeaderCell htCellActions"></div>
          </div>

          {/* Grouped holdings by account in aggregate view */}
          {!selectedAccount && accounts.length > 1 ? (() => {
            const grouped = new Map<string, typeof sorted>();
            for (const h of sorted) {
              const acct = (h as any).account_id || "primary";
              if (!grouped.has(acct)) grouped.set(acct, []);
              grouped.get(acct)!.push(h);
            }
            const TAX_FREE_SET = new Set(["roth_ira", "hsa", "529", "isa", "lisa", "tax_free_intl"]);
            const TAX_DEFERRED_SET = new Set(["traditional_ira", "401k", "403b", "sipp", "tax_deferred_intl"]);
            const TYPE_LABEL: Record<string, string> = {
              taxable: "Taxable", traditional_ira: "Trad. IRA", roth_ira: "Roth IRA",
              "401k": "401(k)", "403b": "403(b)", hsa: "HSA", "529": "529",
              isa: "ISA", sipp: "SIPP", lisa: "Lifetime ISA", gia: "GIA", pea: "PEA",
              trust: "Trust", joint: "Joint", custodial: "Custodial",
              tax_deferred_intl: "Tax-Deferred", tax_free_intl: "Tax-Free", other: "Other",
            };
            return Array.from(grouped.entries()).map(([acct, items]) => {
              const acctType = accountTypeMap[acct] || "taxable";
              const acctName = acct === "primary" ? "Primary" : (accountNameMap[acct] || acct);
              const badgeColor = TAX_FREE_SET.has(acctType) ? "#22c55e" : TAX_DEFERRED_SET.has(acctType) ? "#eab308" : "var(--muted)";
              const acctTotal = items.reduce((s, h) => s + (h.mkt_value || 0), 0);
              return (
                <div key={acct}>
                  <div style={{
                    display: "flex", alignItems: "center", gap: 8,
                    padding: "8px 12px 4px", marginTop: 8,
                    borderBottom: "1px solid var(--border-soft, #333)",
                  }}>
                    <span style={{ fontWeight: 600, fontSize: "0.82rem", color: "var(--text-primary)" }}>{acctName}</span>
                    <span style={{
                      fontSize: "0.68rem", fontWeight: 500, padding: "1px 8px",
                      borderRadius: 10, border: `1px solid ${badgeColor}33`,
                      background: `${badgeColor}11`, color: badgeColor,
                    }}>
                      {TYPE_LABEL[acctType] || acctType}
                    </span>
                    <span style={{ marginLeft: "auto", fontSize: "0.8rem", fontWeight: 600, color: "var(--text-primary)" }}>
                      ${acctTotal.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                    </span>
                  </div>
                  {items.map(renderHoldingRow)}
                </div>
              );
            });
          })() : sorted.map(renderHoldingRow)}
        </div>

        {/* Mobile card layout */}
        <div className="htMobileList">
          {sorted.map((h) => {
            const price = h.price || h.mkt_price || 0;
            const dayPct = h.day_change_pct;
            const hasDayChange = dayPct != null;
            const pnl = h.unrealized_pnl || 0;
            const verdict = getVerdict(h);

            return (
              <div key={h.symbol} className="htMobileCard" onClick={() => onHoldingClick(h)}>
                <div className="htMobileTop">
                  <div className="htMobileLeft">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </div>
                  <div className="htMobileRight">
                    <span className="htPrice">${price.toFixed(2)}</span>
                    <span className={`htDayChange ${hasDayChange ? ((dayPct || 0) >= 0 ? "positive" : "negative") : ""}`}>
                      {hasDayChange ? `${(dayPct || 0) >= 0 ? "+" : ""}${(dayPct || 0).toFixed(2)}%` : "\u2014"}
                    </span>
                  </div>
                </div>
                <div className="htMobileBottom">
                  <span className="htShares">${(h.mkt_value || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })} \u00B7 {(h.qty || 0).toFixed(1)} shares</span>
                  {h.avg_cost ? <span className="htAvgCost">Avg ${h.avg_cost.toFixed(2)}</span> : null}
                  <span className={`htPnl ${pnl >= 0 ? "positive" : "negative"}`}>
                    {pnl >= 0 ? "+$" : "-$"}{Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                  </span>
                  <span className={`holdingsVerdict ${verdict ? verdictClass(verdict) : "verdictPending"}`}>
                    {verdict || "Pending"}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* CSV Import Modal */}
      {showCsvImport && (
        <CsvUploadModal
          busy={false}
          onUpload={async (file: File, mode?: string, accountId?: string | null) => {
            await portfolioImportCsv(file, accountId ?? undefined, mode);
            setShowCsvImport(false);
            showToast("CSV imported successfully");
            await refreshHoldings();
          }}
          onClose={() => setShowCsvImport(false)}
          planTier={planTier || undefined}
          accounts={accounts}
        />
      )}

      {/* Account creation modal */}
      {showAccountCreate && (
        <AccountCreateModal
          onCreated={(newId) => {
            setShowAccountCreate(false);
            setAccounts(prev => [...prev, newId]);
            setSelectedAccount(newId);
            showToast("Account created");
          }}
          onClose={() => setShowAccountCreate(false)}
        />
      )}

      {/* Toast notification */}
      {toastMsg && <div className="portfolioToast">{toastMsg}</div>}
    </div>
  );
}
