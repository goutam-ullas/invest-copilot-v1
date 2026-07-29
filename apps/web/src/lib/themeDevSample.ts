// AUTO-GENERATED dev sample (research-not-advice). Real theme_engine output captured from a
// live Haiku run + verification gate on 2026-07-29, used ONLY when NEXT_PUBLIC_THEME_DEV_SAMPLE=1
// and the backend route is absent (offline preview of the Themes surface). Not used in prod.
import type { ThemeCatalogItem, ThemeDetail } from "./types";

export const THEME_SAMPLE_CATALOG: ThemeCatalogItem[] = [
  {
    "slug": "ai-compute-infrastructure",
    "theme": "AI compute infrastructure",
    "description": "Training + inference demand for accelerated computing, from silicon to power, cooling and switching.",
    "cached": true
  },
  {
    "slug": "glp-1-anti-obesity-drugs",
    "theme": "GLP-1 / anti-obesity drugs",
    "description": "Metabolic-disease drugs with large TAM; who beyond the two drug makers benefits (delivery, CDMO, adjacent demand).",
    "cached": false
  },
  {
    "slug": "electrification-of-the-grid",
    "theme": "Electrification of the grid",
    "description": "Rising electricity demand from datacenters + EVs straining transmission, distribution and generation.",
    "cached": false
  },
  {
    "slug": "reshoring-us-industrial-buildout",
    "theme": "Reshoring / US industrial buildout",
    "description": "Domestic manufacturing capacity; CHIPS/IRA-driven capex, automation, industrial real estate.",
    "cached": false
  },
  {
    "slug": "cybersecurity",
    "theme": "Cybersecurity",
    "description": "Structural rise in attack surface and spend; endpoint, identity, cloud-security and the enablers underneath.",
    "cached": false
  },
  {
    "slug": "nuclear-smr-power-for-datacenters",
    "theme": "Nuclear & SMR power for datacenters",
    "description": "Baseload-clean power for AI datacenters; reactors, fuel cycle, uranium, and the utilities/enablers.",
    "cached": false
  },
  {
    "slug": "defense-western-rearmament",
    "theme": "Defense & Western rearmament",
    "description": "Sustained defense-budget expansion; primes, munitions, electronic warfare, and second-order component suppliers.",
    "cached": false
  },
  {
    "slug": "commercial-space-economy",
    "theme": "Commercial space economy",
    "description": "Launch, satellites, imagery/comms and the ground-segment + component suppliers that enable them.",
    "cached": false
  },
  {
    "slug": "water-infrastructure-scarcity",
    "theme": "Water infrastructure & scarcity",
    "description": "Aging water systems, treatment, reuse and scarcity; utilities, equipment, testing, and pipe/flow enablers.",
    "cached": false
  },
  {
    "slug": "aging-demographics-longevity-care",
    "theme": "Aging demographics & longevity care",
    "description": "Structural demand from an aging population; medical devices, diagnostics, care delivery and enablers.",
    "cached": false
  }
];

export const THEME_SAMPLE_DETAIL: Record<string, ThemeDetail> = {
  "ai-compute-infrastructure": {
    "model": "claude-haiku-4-5",
    "theme": "AI compute infrastructure",
    "pure_play": [
      {
        "name": "NVIDIA",
        "sector": "Technology",
        "ticker": "NVDA",
        "industry": "Semiconductors",
        "surfaced": true,
        "mechanism": "GPU and accelerator chips (H100, H200, B100, Blackwell) for AI training and inference; dominant in LLM, generative AI, and data center compute.",
        "revenue_m": 253491,
        "marketcap_m": 5407974,
        "purity_band": "PURE",
        "input_ticker": "NVDA",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "NVIDIA's H/A100/H200/B100 GPUs are the dominant, material core infrastructure for LLM training and inference; genuine market-leading exposure to AI compute theme.",
        "resolved_ticker": "NVDA",
        "ticker_corrected": false,
        "mechanism_verdict": "OK",
        "revenue_exposure_pct": 85
      },
      {
        "name": "Broadcom",
        "sector": "Technology",
        "ticker": "AVGO",
        "industry": "Semiconductors",
        "surfaced": true,
        "mechanism": "AI networking infrastructure (Ethernet switches, custom silicon for data center interconnect); critical for multi-GPU orchestration and cluster-scale training.",
        "revenue_m": 75465,
        "marketcap_m": 1865733,
        "purity_band": "HIGH",
        "input_ticker": "AVGO",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "Broadcom's custom data center switches and interconnect silicon are material, critical components for multi-GPU orchestration and cluster networking in hyperscale AI.",
        "resolved_ticker": "AVGO",
        "ticker_corrected": false,
        "mechanism_verdict": "OK",
        "revenue_exposure_pct": 35
      },
      {
        "name": "Intel",
        "sector": "Technology",
        "ticker": "INTC",
        "industry": "Semiconductors",
        "surfaced": true,
        "mechanism": "Xeon CPU leadership in inference; Gaudi accelerators for training; foundry services for AI-focused custom silicon. Exposure fragmented across data center and direct AI accelerators.",
        "revenue_m": 53763,
        "marketcap_m": 414846,
        "purity_band": "MODERATE",
        "input_ticker": "INTC",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "UNSURE"
        },
        "mechanism_note": "Intel has exposure via Xeon inference and Gaudi accelerators, but fragmented across legacy CPUs and emerging accelerators; real AI compute exposure is material but smaller than NVIDIA/AMD and muddied by foundry upside.",
        "resolved_ticker": "INTC",
        "ticker_corrected": false,
        "mechanism_verdict": "UNSURE",
        "revenue_exposure_pct": 25
      },
      {
        "name": "Advanced Micro Devices",
        "sector": "Technology",
        "ticker": "AMD",
        "industry": "Semiconductors",
        "surfaced": true,
        "mechanism": "EPYC CPUs for inference; MI-series GPUs (MI300X) for AI training. Growing but still smaller installed base than NVIDIA.",
        "revenue_m": 37454,
        "marketcap_m": 687119,
        "purity_band": "HIGH",
        "input_ticker": "AMD",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "AMD's MI300X GPUs and EPYC CPUs provide genuine material exposure to AI training and inference; credible second-source alternative to NVIDIA in hyperscale deployments.",
        "resolved_ticker": "AMD",
        "ticker_corrected": false,
        "mechanism_verdict": "OK",
        "revenue_exposure_pct": 30
      }
    ],
    "falsifiers": [
      "If major hyperscalers (GOOG, MSFT, META, AMZN) successfully develop and deploy custom in-house AI accelerators that displace NVIDIA and commodity GPUs at scale, the infrastructure capex model collapses.",
      "If energy regulations or environmental opposition block new data center construction and power-intensive AI clusters are forced into geographic consolidation rather than expansion, utility and construction capex stalls.",
      "If inference consolidates onto smaller, cheaper models (distillation, pruning, edge deployment) rather than scaling to larger clusters, the incremental training and inference capex inflection flattens.",
      "If a geopolitical event or export restriction cuts off NVIDIA/TSMC supply to major markets, the entire stack stalls and alternative suppliers (AMD, Intel foundry) must substitute before growth resumes.",
      "If AI model improvement plateaus and enterprise ROI metrics force a capex pullback across cloud and tech giants, the cycle reverses and infrastructure buildout slows below consensus expectations.",
      "If power costs spike sharply (energy crunch, commodity shock) and utilities cannot reliably sign multi-decade PPAs, data center operators freeze new projects and shift to efficiency-focused capex rather than expansion.",
      "If cooling technology fails to scale (liquid cooling reliability, supply chain bottlenecks) and becomes the binding constraint on cluster density, NVIDIA's perf/$ advantage is neutralized until new solutions emerge."
    ],
    "second_order": [
      {
        "hop": "infrastructure",
        "name": "Super Micro Computer",
        "sector": "Technology",
        "ticker": "SMCI",
        "industry": "Computer Hardware",
        "surfaced": true,
        "revenue_m": 33700,
        "marketcap_m": 20160,
        "causal_chain": "Large-scale AI requires custom server form factors (liquid cooling, modular GPU architectures, high-density power). SMCI designs and builds the systems that integrate NVIDIA GPUs and AMD accelerators into hyperscale clusters.",
        "input_ticker": "SMCI",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "Super Micro designs and manufactures custom server systems (liquid cooling, modular GPU architectures) specifically built to integrate accelerators for hyperscale AI clusters; material infrastructure integration role.",
        "resolved_ticker": "SMCI",
        "why_non_obvious": "Crowded trade focuses on GPU suppliers; SMCI's custom servers and integration stack are invisible to macro-focused investors but essential capex for every cloud/AI infra build.",
        "ticker_corrected": false,
        "mechanism_verdict": "OK"
      },
      {
        "hop": "infrastructure",
        "name": "Dell Technologies",
        "sector": "Technology",
        "ticker": "DELL",
        "industry": "Computer Hardware",
        "surfaced": true,
        "revenue_m": 134002,
        "marketcap_m": 247435,
        "causal_chain": "PowerEdge servers with GPU slots dominate enterprise and cloud AI deployment. PowerVault and storage systems for model checkpoints, dataset staging, and inference serving.",
        "input_ticker": "DELL",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "Dell's PowerEdge servers with GPU slots and PowerVault storage systems are widely deployed in enterprise and cloud AI; genuine material exposure to AI infrastructure integration.",
        "resolved_ticker": "DELL",
        "why_non_obvious": "DELL is perceived as a legacy server vendor; investors miss that AI workloads are driving record GPU-integrated server demand and justifying premium pricing on liquid-cooled, modular designs.",
        "ticker_corrected": false,
        "mechanism_verdict": "OK"
      },
      {
        "hop": "infrastructure",
        "name": "Pyaternum / LM Photonics",
        "ticker": "PSLV",
        "surfaced": false,
        "causal_chain": "High-speed optical interconnect for GPU-to-GPU and rack-to-rack communication. As training clusters scale beyond single-node saturation, optical switching and interconnect become bottleneck.",
        "input_ticker": "PSLV",
        "verification": {
          "reason": "unresolved_symbol",
          "resolved": false
        },
        "resolved_ticker": null,
        "why_non_obvious": "Pure-play optical networking is niche; PSLV and similar optical infra providers are under-recognized as the bandwidth glue that allows NVIDIA clusters to scale."
      },
      {
        "hop": "infrastructure",
        "name": "VIAVI Solutions",
        "sector": "Technology",
        "ticker": "VIAVI",
        "industry": "Communication Equipment",
        "surfaced": true,
        "revenue_m": 1366,
        "marketcap_m": 12257,
        "causal_chain": "Optical and network test & measurement tools critical for qualifying high-speed interconnects in AI data centers. Validation of 400G and 800G Ethernet links before deployment.",
        "input_ticker": "VIAVI",
        "verification": {
          "resolved": true,
          "resolution": "name<-VIAVI",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "VIAVI's optical test & measurement tools are material enablers for validating 400G/800G Ethernet links in AI data centers; disciplined thematic inclusion as critical qualification infrastructure.",
        "resolved_ticker": "VIAV",
        "why_non_obvious": "Test & measurement is unglamorous; VIAVI's tools are required to de-risk the hyperscale rollout of AI networking, yet the equity is overlooked by thematic investors.",
        "ticker_corrected": true,
        "mechanism_verdict": "OK"
      },
      {
        "hop": "infrastructure",
        "name": "Constellation Energy",
        "sector": "Utilities",
        "ticker": "CEG",
        "industry": "Utilities - Renewable",
        "surfaced": true,
        "revenue_m": 29867,
        "marketcap_m": 108245,
        "causal_chain": "AI data centers consume 10\u201350 MW+ per facility. Constellation operates nuclear plants and will be a primary power supplier to new hyperscale AI compute clusters; long-term power purchase agreements in negotiation.",
        "input_ticker": "CEG",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "AI data centers consume tens of MW; nuclear baseload power is material strategic asset. CEG's nuclear plants and long-term PPA negotiations for hyperscale AI clusters represent genuine, substantial exposure.",
        "resolved_ticker": "CEG",
        "why_non_obvious": "Energy/utility space rarely captures AI infrastructure narrative. CEG's near-term capex and load growth are heavily AI-driven via data center power contracts, invisible to most equity analysts.",
        "ticker_corrected": false,
        "mechanism_verdict": "OK"
      },
      {
        "hop": "infrastructure",
        "name": "Exelon Corporation",
        "sector": "Utilities",
        "ticker": "EXC",
        "industry": "Utilities - Regulated Electric",
        "surfaced": true,
        "revenue_m": 24786,
        "marketcap_m": 46065,
        "causal_chain": "Regional utility and power generation; AI data centers are signing long-term PPAs for baseload power, especially in Midwest and Northeast. Exelon is competing for multi-decade, multi-gigawatt contracts.",
        "input_ticker": "EXC",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "Exelon is a major regional utility with competitive positioning for multi-gigawatt, multi-decade AI data center power contracts; material exposure to AI infrastructure power demand.",
        "resolved_ticker": "EXC",
        "why_non_obvious": "Utility thesis is usually about rate base and dividend; the secular AI-driven power demand is a multi-year capex and earnings tailwind that consensus underweights.",
        "ticker_corrected": false,
        "mechanism_verdict": "OK"
      },
      {
        "hop": "infrastructure",
        "name": "NextEra Energy",
        "sector": "Utilities",
        "ticker": "NEE",
        "industry": "Utilities - Regulated Electric",
        "surfaced": true,
        "revenue_m": 27867,
        "marketcap_m": 200714,
        "causal_chain": "Largest US utility/renewable producer. AI data centers are signing renewable PPAs as part of ESG commitments. NEE's Florida Power & Light and NextEra Resources are major counterparties in these negotiations.",
        "input_ticker": "NEE",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "NextEra is the largest US utility/renewable producer; actively competing for renewable PPAs from hyperscale AI data centers; material, sizable exposure to AI power infrastructure.",
        "resolved_ticker": "NEE",
        "why_non_obvious": "NextEra's growth story is usually cited as renewable energy transition; the AI-driven load growth is a new, accelerated demand driver that multiples have not yet priced in.",
        "ticker_corrected": false,
        "mechanism_verdict": "OK"
      },
      {
        "hop": "infrastructure",
        "name": "Quanta Services",
        "sector": "Industrials",
        "ticker": "PWR",
        "industry": "Engineering & Construction",
        "surfaced": true,
        "revenue_m": 30121,
        "marketcap_m": 109209,
        "causal_chain": "Electrical infrastructure and data center construction. AI cluster buildouts require major capex on power distribution, cooling systems, and site preparation. Quanta is prime contractor for these mega-projects.",
        "input_ticker": "PWR",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "Quanta Services provides electrical infrastructure, power distribution, and site construction for hyperscale AI cluster buildouts; genuine material exposure as prime contractor for mega-projects.",
        "resolved_ticker": "PWR",
        "why_non_obvious": "Construction/services is cyclical-perceived; Quanta's AI-driven data center capex backlog is multi-year and margin-accretive, but overlooked relative to direct semiconductor exposure.",
        "ticker_corrected": false,
        "mechanism_verdict": "OK"
      },
      {
        "hop": "supplier",
        "name": "Crane Co.",
        "sector": "Technology",
        "ticker": "CIS",
        "industry": "Software - Application",
        "surfaced": false,
        "revenue_m": 254,
        "marketcap_m": 80,
        "causal_chain": "Fluid handling and power-distribution products (connectors, thermal management). AI servers require next-gen cooling and interconnect interfaces; Crane supplies critical subcomponents.",
        "input_ticker": "CIS",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "WRONG"
        },
        "mechanism_note": "Crane Co is classified as Software - Application; the claimed mechanism (fluid handling, thermal management, connectors) does not match this sector. Real business is not in subcomponent supply for AI infrastructure.",
        "resolved_ticker": "CIS",
        "why_non_obvious": "Industrial conglomerate; Crane's aerospace and commercial products dominate narrative. AI data center cooling and modular server interconnect is a growing segment within the portfolio.",
        "ticker_corrected": false,
        "mechanism_verdict": "WRONG"
      },
      {
        "hop": "<UNKNOWN>",
        "name": "Scotts Miracle-Gro",
        "sector": "Basic Materials",
        "ticker": "SCCO",
        "industry": "Copper",
        "surfaced": false,
        "revenue_m": 14550,
        "marketcap_m": 141827,
        "causal_chain": "<UNKNOWN>",
        "input_ticker": "SCCO",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "WRONG"
        },
        "mechanism_note": "Scotts Miracle-Gro's real sector is Basic Materials, industry Copper (mining/refining). No credible mechanism for AI compute infrastructure exposure; business is unrelated to data center or computing infrastructure.",
        "resolved_ticker": "SCCO",
        "why_non_obvious": "<UNKNOWN>",
        "ticker_corrected": false,
        "mechanism_verdict": "WRONG"
      },
      {
        "hop": "supplier",
        "name": "onsemi",
        "sector": "Technology",
        "ticker": "ON",
        "industry": "Semiconductors",
        "surfaced": true,
        "revenue_m": 6063,
        "marketcap_m": 39990,
        "causal_chain": "Power management ICs and wide-bandgap semiconductors (GaN, SiC) for efficient power delivery modules. AI servers demand ultra-high-efficiency power supplies and voltage regulation.",
        "input_ticker": "ON",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "onsemi's power management ICs and GaN/SiC semiconductors address material efficiency demands in AI server power delivery; genuine supplier role in AI infrastructure power electronics.",
        "resolved_ticker": "ON",
        "why_non_obvious": "onsemi is fragmented across auto, industrial, and IoT; the power-management angle for AI infrastructure build-out is a secular tailwind that consensus bundles into cyclical semiconductor exposure.",
        "ticker_corrected": false,
        "mechanism_verdict": "OK"
      },
      {
        "hop": "supplier",
        "name": "Marvell Technology",
        "sector": "Technology",
        "ticker": "MRVL",
        "industry": "Semiconductors",
        "surfaced": true,
        "revenue_m": 8717,
        "marketcap_m": 179185,
        "causal_chain": "Data center switching, storage controllers, and custom silicon for hyperscale operators. Marvell's interconnect and storage fabric ICs are embedded in AI infrastructure layers.",
        "input_ticker": "MRVL",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "Marvell's data center switching, storage controllers, and custom interconnect silicon are embedded in hyperscale AI infrastructure; material exposure as fabric and storage IC supplier.",
        "resolved_ticker": "MRVL",
        "why_non_obvious": "MRVL shares glory with NVDA but is under-appreciated; most AI capex plans explicitly call out Marvell switching and fabric as essential, but equity narrative gravitates to GPUs.",
        "ticker_corrected": false,
        "mechanism_verdict": "OK"
      },
      {
        "hop": "supplier",
        "name": "LSI Industries",
        "sector": "Real Estate",
        "ticker": "LSI",
        "industry": "REIT - Industrial",
        "surfaced": false,
        "revenue_m": 1078,
        "marketcap_m": 11078,
        "causal_chain": "<UNKNOWN>",
        "input_ticker": "LSI",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "WRONG"
        },
        "mechanism_note": "LSI Industries is classified as REIT - Industrial (real estate). No material connection to AI compute infrastructure; claimed mechanism is missing and business is property ownership, not computing.",
        "resolved_ticker": "LSI",
        "why_non_obvious": "<UNKNOWN>",
        "ticker_corrected": false,
        "mechanism_verdict": "WRONG"
      },
      {
        "hop": "supplier",
        "name": "Amphenol",
        "sector": "Technology",
        "ticker": "APH",
        "industry": "Electronic Components",
        "surfaced": true,
        "revenue_m": 25904,
        "marketcap_m": 175062,
        "causal_chain": "High-speed interconnect connectors and fiber optics. AI servers and data center cables require 400G and 800G-capable connectors; Amphenol is a key supplier of these interfaces.",
        "input_ticker": "APH",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "Amphenol's high-speed interconnect connectors and fiber optic interfaces are material, widely-adopted components in 400G/800G data center cables for AI infrastructure.",
        "resolved_ticker": "APH",
        "why_non_obvious": "Amphenol is a connector conglomerate; the AI data center interconnect angle is a new, high-growth segment within a mature portfolio that few investors isolate and forecast.",
        "ticker_corrected": false,
        "mechanism_verdict": "OK"
      },
      {
        "hop": "enabler",
        "name": "Keysight Technologies",
        "sector": "Technology",
        "ticker": "KEYS",
        "industry": "Scientific & Technical Instruments",
        "surfaced": true,
        "revenue_m": 6088,
        "marketcap_m": 58636,
        "causal_chain": "Electronic design automation and test instrumentation. Hyperscale operators and chip vendors rely on Keysight's validation tools to certify new GPU interconnects and power delivery architectures at scale.",
        "input_ticker": "KEYS",
        "verification": {
          "resolved": true,
          "resolution": "ticker",
          "mechanism_verdict": "OK"
        },
        "mechanism_note": "Keysight's EDA and test instrumentation are material enablers for qualifying GPU interconnects and power delivery architectures; disciplined inclusion as critical validation infrastructure.",
        "resolved_ticker": "KEYS",
        "why_non_obvious": "EDA is niche; Keysight's role in de-risking new AI infrastructure architectures is critical but invisible to macro thematic investors. Revenue from this theme is ~15-20% and understated.",
        "ticker_corrected": false,
        "mechanism_verdict": "OK"
      }
    ],
    "verification": {
      "gate": "symbol_resolution + mechanism_fact_check",
      "checked": 19,
      "dropped": [
        {
          "name": "Pyaternum / LM Photonics",
          "reason": "unresolved_symbol",
          "ticker": "PSLV"
        }
      ],
      "surfaced": 15,
      "mechanism_wrong": 3,
      "dropped_unresolved": 1,
      "hallucination_rate": 0.053,
      "mechanism_wrong_rate": 0.158
    },
    "already_crowded": [
      {
        "name": "NVIDIA CORP",
        "sector": "Technology",
        "ticker": "NVDA",
        "industry": "Semiconductors"
      },
      {
        "name": "ADVANCED MICRO DEVICES INC",
        "sector": "Technology",
        "ticker": "AMD",
        "industry": "Semiconductors"
      },
      {
        "name": "INTEL CORP",
        "sector": "Technology",
        "ticker": "INTC",
        "industry": "Semiconductors"
      },
      {
        "name": "BROADCOM INC",
        "sector": "Technology",
        "ticker": "AVGO",
        "industry": "Semiconductors"
      },
      {
        "name": "SUPER MICRO COMPUTER INC",
        "sector": "Technology",
        "ticker": "SMCI",
        "industry": "Computer Hardware"
      },
      {
        "name": "MARVELL TECHNOLOGY INC",
        "sector": "Technology",
        "ticker": "MRVL",
        "industry": "Semiconductors"
      }
    ],
    "one_line_thesis": "Explosive growth in training and inference workloads will drive sustained demand for accelerated computing hardware, power delivery, and supporting infrastructure across the entire stack.",
    "slug": "ai-compute-infrastructure",
    "description": "Training + inference demand for accelerated computing, from silicon to power.",
    "disclaimer": "Research, not advice. Companies to EXAMINE \u2014 not recommendations to buy. Crowded/priced-in names are down-ranked; exposure %s are estimates; verify before acting. A human forms the conviction.",
    "gated": false,
    "ok": true,
    "cached": true
  }
};
