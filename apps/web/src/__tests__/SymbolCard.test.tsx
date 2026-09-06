import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { SymbolCard } from '@/components/symbol/SymbolCard'

// Mock AuthProvider
vi.mock('@/providers/AuthProvider', () => ({
  useAuth: () => ({ planTier: 'pro', isDemoSession: false }),
}))

// Mock useFormat
vi.mock('@/lib/useFormat', () => ({
  useFormat: () => ({
    fmtC: (v: number, _cc?: any, opts?: any) => {
      const max = opts?.maximumFractionDigits ?? 2
      return `$${Number(v).toFixed(max)}`
    },
    fmtCC: (v: number) => `$${v.toFixed(0)}`,
  }),
}))

// Mock UpgradeGate to pass through children
vi.mock('@/app/components/UpgradeGate', () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

// Mock shared components
vi.mock('@/components/shared/InfoTooltip', () => ({
  InfoTooltip: ({ text }: { text: string }) => <span title={text}>i</span>,
}))
vi.mock('@/components/shared/LoadingState', () => ({
  LoadingState: () => <div data-testid="loading">Loading...</div>,
}))

// Mock Recharts to avoid layout warnings in jsdom
vi.mock('recharts', () => {
  const Passthrough = ({ children }: any) => <div>{children}</div>
  return {
    LineChart: Passthrough,
    Line: () => null,
    XAxis: () => null,
    YAxis: () => null,
    Tooltip: () => null,
    ResponsiveContainer: Passthrough,
  }
})
vi.mock('@/components/charts/theme', () => ({
  getTooltipStyle: () => ({}),
}))

// Build a realistic research payload
function makeMockResearch(overrides: Record<string, any> = {}) {
  return {
    research: {
      symbol: 'AAPL',
      name: 'Apple Inc',
      sector: 'Technology',
      industry: 'Consumer Electronics',
      view: 'POSITIVE',
      conviction: 85,
      thesis: 'Strong ecosystem and services growth.',
      scorecard: { valuation: 75, quality: 80, momentum: 70, consensus: 85, risk: 60 },
      checklist_json: {},
    },
    narrative: {
      thesis: 'Strong ecosystem.',
      bull_cases: [{ title: 'Services', body: 'Expanding.' }],
      bear_cases: [{ title: 'China', body: 'Risk.' }],
      quotes: [],
    },
    signals: { growth: 'Strong growth' },
    price_snapshot: { close: 195.5, price: 195.5, change_pct_1d: 0.62 },
    target_range: { base: 210 },
    upside_pct: 7.4,
    scorecard: { valuation: 75, quality: 80, momentum: 70, consensus: 85, risk: 60 },
    ...overrides,
  }
}

// Mock all API calls used by useSymbolData
const mockAnalystResearch = vi.fn()
const mockStockForensic = vi.fn()
const mockStockCatalysts = vi.fn()
const mockFetchEtfReference = vi.fn()
const mockFilingSentiment = vi.fn()
const mockStockInsider = vi.fn()
const mockStockForwardModel = vi.fn()
const mockFetchPriceSnapshot = vi.fn()
const mockEtfAnalysis = vi.fn()
const mockStockPriceHistory = vi.fn()
const mockGetTaxUnrealized = vi.fn()
const mockUpdatePosition = vi.fn()
const mockDeletePosition = vi.fn()

vi.mock('@/lib/client', () => ({
  analystResearch: (...args: any[]) => mockAnalystResearch(...args),
  stockForensic: (...args: any[]) => mockStockForensic(...args),
  stockCatalysts: (...args: any[]) => mockStockCatalysts(...args),
  fetchEtfReference: (...args: any[]) => mockFetchEtfReference(...args),
  filingSentiment: (...args: any[]) => mockFilingSentiment(...args),
  stockInsider: (...args: any[]) => mockStockInsider(...args),
  stockForwardModel: (...args: any[]) => mockStockForwardModel(...args),
  fetchPriceSnapshot: (...args: any[]) => mockFetchPriceSnapshot(...args),
  etfAnalysis: (...args: any[]) => mockEtfAnalysis(...args),
  stockPriceHistory: (...args: any[]) => mockStockPriceHistory(...args),
  getTaxUnrealized: (...args: any[]) => mockGetTaxUnrealized(...args),
  updatePosition: (...args: any[]) => mockUpdatePosition(...args),
  deletePosition: (...args: any[]) => mockDeletePosition(...args),
}))

describe('SymbolCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockAnalystResearch.mockResolvedValue(null)
    mockStockForensic.mockResolvedValue(null)
    mockStockCatalysts.mockResolvedValue([])
    mockFetchEtfReference.mockResolvedValue(null)
    mockFilingSentiment.mockResolvedValue(null)
    mockStockInsider.mockResolvedValue(null)
    mockStockForwardModel.mockResolvedValue(null)
    mockFetchPriceSnapshot.mockResolvedValue(null)
    mockEtfAnalysis.mockResolvedValue(null)
    mockStockPriceHistory.mockResolvedValue({ dates: [], price_series: [] })
    mockGetTaxUnrealized.mockResolvedValue([])
  })

  it('shows loading state initially', () => {
    render(<SymbolCard symbol="AAPL" />)
    expect(screen.getByTestId('loading')).toBeInTheDocument()
  })

  // Driver model (2026-09-06): the verdict is retired from the user path.
  // These were the BUY / SELL / Confidence assertions; they now guard the
  // retirement -- a POSITIVE or NEGATIVE view renders no badge and no band.
  it('renders NO verdict badge for a POSITIVE view (retired)', async () => {
    mockAnalystResearch.mockResolvedValue(makeMockResearch())
    render(<SymbolCard symbol="AAPL" />)
    await waitFor(() => {
      expect(screen.queryByTestId('loading')).not.toBeInTheDocument()
    })
    expect(screen.queryByText('BUY')).not.toBeInTheDocument()
    expect(screen.queryByText(/Constructive/i)).not.toBeInTheDocument()
  })

  it('renders NO verdict badge for a NEGATIVE view (retired)', async () => {
    const data = makeMockResearch()
    data.research.view = 'NEGATIVE'
    mockAnalystResearch.mockResolvedValue(data)
    render(<SymbolCard symbol="AAPL" />)
    await waitFor(() => {
      expect(screen.queryByTestId('loading')).not.toBeInTheDocument()
    })
    expect(screen.queryByText('SELL')).not.toBeInTheDocument()
    expect(screen.queryByText(/Cautious/i)).not.toBeInTheDocument()
  })

  it('renders NO conviction band (retired)', async () => {
    mockAnalystResearch.mockResolvedValue(makeMockResearch())
    render(<SymbolCard symbol="AAPL" />)
    await waitFor(() => {
      expect(screen.queryByTestId('loading')).not.toBeInTheDocument()
    })
    expect(screen.queryByText(/Confidence/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/\(Very High\)/i)).not.toBeInTheDocument()
  })

  it('renders friendly empty state when no research is available', async () => {
    mockAnalystResearch.mockResolvedValue(null)
    render(<SymbolCard symbol="UNKNOWN" />)
    await waitFor(() => {
      expect(screen.getByText(/No research available yet/i)).toBeInTheDocument()
    })
  })

  it('calls analystResearch with the given symbol', () => {
    render(<SymbolCard symbol="MSFT" />)
    expect(mockAnalystResearch).toHaveBeenCalledWith('MSFT')
  })

  it('fetches price history for everyone (not just holders)', () => {
    render(<SymbolCard symbol="AAPL" />)
    expect(mockStockPriceHistory).toHaveBeenCalledWith('AAPL')
  })

  // ── Held-mode regressions ────────────────────────────────────────────────────

  it('renders position snapshot when holdingData is a well-formed object', async () => {
    mockAnalystResearch.mockResolvedValue(makeMockResearch())
    render(
      <SymbolCard
        symbol="AAPL"
        holdingData={{
          qty: 150,
          avg_cost: 185.5,
          mkt_value: 29325,
          unrealized_pnl: 500,
          unrealized_pnl_pct: 1.75,
          weight_pct: 12.5,
        }}
      />
    )
    await waitFor(() => {
      expect(screen.getByText(/150 shares/i)).toBeInTheDocument()
      expect(screen.getByText(/12\.5% of portfolio/i)).toBeInTheDocument()
    })
  })

  it('REGRESSION: renders safely with string-valued holdingData fields (does not crash)', async () => {
    // This is the exact payload shape that crashed StockResearchCardV2 → VerdictHero
    // in production. normalizeHolding must coerce everything at the boundary.
    mockAnalystResearch.mockResolvedValue(makeMockResearch())
    expect(() => {
      render(
        <SymbolCard
          symbol="AAPL"
          holdingData={{
            qty: '150',
            avg_cost: '185.5',
            mkt_value: '29300',
            unrealized_pnl: '500.25',
            unrealized_pnl_pct: '1.75',
            weight_pct: '12.5',
          }}
        />
      )
    }).not.toThrow()
    await waitFor(() => {
      expect(screen.getByText(/150 shares/i)).toBeInTheDocument()
    })
  })

  it('REGRESSION: renders safely with null holdingData fields', async () => {
    mockAnalystResearch.mockResolvedValue(makeMockResearch())
    expect(() => {
      render(
        <SymbolCard
          symbol="AAPL"
          holdingData={{
            qty: null,
            avg_cost: null,
            mkt_value: null,
            unrealized_pnl: undefined,
            weight_pct: NaN,
          }}
        />
      )
    }).not.toThrow()
  })

  it('does NOT render position snapshot when no holdingData', async () => {
    mockAnalystResearch.mockResolvedValue(makeMockResearch())
    render(<SymbolCard symbol="AAPL" />)
    await waitFor(() => {
      expect(screen.queryByTestId('loading')).not.toBeInTheDocument()
    })
    expect(screen.queryByText(/shares/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/of portfolio/i)).not.toBeInTheDocument()
  })

  // ── Price-target cascade regressions ──────────────────────────────────────

  it('REGRESSION: renders Bull/Base/Bear tiles from sell_side_pt* when scenarios + target_range absent', async () => {
    const data = makeMockResearch({
      scenarios: null,
      target_range: null,
      upside_pct: null,
    })
    // ck (checklist_json) carries consensus price targets for many symbols
    data.research.checklist_json = {
      sell_side_pt: 215,
      sell_side_pt_low: 180,
      sell_side_pt_high: 240,
    }
    mockAnalystResearch.mockResolvedValue(data)

    render(<SymbolCard symbol="AAPL" />)
    await waitFor(() => {
      // Bull/Base/Bear labels only render in the scenarios grid
      expect(screen.getByText('Bull')).toBeInTheDocument()
      expect(screen.getByText('Base')).toBeInTheDocument()
      expect(screen.getByText('Bear')).toBeInTheDocument()
    })
    // The scenario prices appear in the grid — they may ALSO appear in the
    // Sell-Side Consensus section further down, which reads the same fields.
    // getAllByText so the test tolerates both surfaces.
    expect(screen.getAllByText('$240').length).toBeGreaterThan(0)
    expect(screen.getAllByText('$215').length).toBeGreaterThan(0)
    expect(screen.getAllByText('$180').length).toBeGreaterThan(0)
  })

  it('REGRESSION: computes upside locally when upside_pct is null but target_base+price exist', async () => {
    const data = makeMockResearch({
      upside_pct: null,
      target_range: { target_base: 210, target_low: 180, target_high: 240 },
      price_snapshot: { close: 200, price: 200, change_pct_1d: 0.5 },
    })
    mockAnalystResearch.mockResolvedValue(data)

    render(<SymbolCard symbol="AAPL" />)
    // Upside moved inline into SymbolHeader Row 2 — 2026-05-15 relabeled
    // "Upside" → "12-mo upside" so the horizon convention is explicit at
    // the header level too. Match each piece separately since they render
    // as sibling spans.
    await waitFor(() => {
      expect(screen.getByText(/Base scenario vs current/i)).toBeInTheDocument()
      expect(screen.getByText(/\+5\.0%/)).toBeInTheDocument()
      expect(screen.getByText(/\(\$210\)/)).toBeInTheDocument()
    })
  })
})
