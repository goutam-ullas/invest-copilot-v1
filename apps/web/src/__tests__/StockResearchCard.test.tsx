import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { StockResearchCardV2 } from '@/components/research/StockResearchCardV2'

// Mock AuthProvider
vi.mock('@/providers/AuthProvider', () => ({
  useAuth: () => ({ planTier: 'pro', isDemoSession: false }),
}))

// Mock useFormat
vi.mock('@/lib/useFormat', () => ({
  useFormat: () => ({
    fmtC: (v: number) => `$${v.toFixed(2)}`,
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

// Build a realistic mock research response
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
      valuation_rank: 78,
      target_base: 210,
      target_low: 180,
      target_high: 240,
      bull_cases: [{ title: 'Services growth', body: 'Expanding margins from services.' }],
      bear_cases: [{ title: 'China risk', body: 'Geopolitical exposure.' }],
      risks: ['Regulatory risk', 'Competition'],
      catalysts: ['iPhone launch', 'AI integration'],
      scorecard: { valuation: 75, quality: 80, momentum: 70, consensus: 85, risk: 60 },
      signals: {
        growth: 'Strong growth',
        margins: 'Declining margins',
        leverage: 'Healthy balance sheet',
      },
    },
    narrative: {
      summary: 'Apple is well-positioned.',
      thesis: 'Strong ecosystem.',
      risks: 'Regulatory concerns.',
      quotes: [],
      catalysts: ['iPhone launch'],
      red_flags: [],
      bull_cases: [{ title: 'Services', body: 'Expanding.' }],
      bear_cases: [{ title: 'China', body: 'Risk.' }],
    },
    signals: { growth: 'Strong growth', margins: 'Declining margins' },
    facts: { pe_ratio: 28.5, market_cap: 3e12, sector: 'Technology' },
    price_snapshot: { close: 195.5, price: 195.5, change_1d: 1.2, change_pct_1d: 0.62, high_52w: 210, low_52w: 150 },
    target_range: { low: 180, base: 210, high: 240 },
    upside_pct: 7.4,
    why_now: 'Ahead of iPhone launch.',
    scenarios: null,
    monitoring: null,
    scorecard: { valuation: 75, quality: 80, momentum: 70, consensus: 85, risk: 60 },
    forensic: null,
    valuation: null,
    debate: null,
    ...overrides,
  }
}

// Mock all API calls
const mockAnalystResearch = vi.fn()
const mockStockForensic = vi.fn()
const mockStockCatalysts = vi.fn()
const mockFetchEtfReference = vi.fn()
const mockFilingSentiment = vi.fn()
const mockStockInsider = vi.fn()
const mockStockForwardModel = vi.fn()
const mockFetchPriceSnapshot = vi.fn()
const mockEtfAnalysis = vi.fn()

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
}))

describe('StockResearchCardV2', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    // Default: all API calls return null/empty
    mockAnalystResearch.mockResolvedValue(null)
    mockStockForensic.mockResolvedValue(null)
    mockStockCatalysts.mockResolvedValue([])
    mockFetchEtfReference.mockResolvedValue(null)
    mockFilingSentiment.mockResolvedValue(null)
    mockStockInsider.mockResolvedValue(null)
    mockStockForwardModel.mockResolvedValue(null)
    mockFetchPriceSnapshot.mockResolvedValue(null)
    mockEtfAnalysis.mockResolvedValue(null)
  })

  it('shows loading state initially', () => {
    render(<StockResearchCardV2 symbol="AAPL" />)
    expect(screen.getByTestId('loading')).toBeInTheDocument()
  })

  it('renders BUY badge for POSITIVE view', async () => {
    mockAnalystResearch.mockResolvedValue(makeMockResearch())
    render(<StockResearchCardV2 symbol="AAPL" />)
    await waitFor(() => {
      expect(screen.getByText('BUY')).toBeInTheDocument()
    })
  })

  it('renders SELL badge for NEGATIVE view', async () => {
    const data = makeMockResearch()
    data.research.view = 'NEGATIVE'
    mockAnalystResearch.mockResolvedValue(data)
    render(<StockResearchCardV2 symbol="AAPL" />)
    await waitFor(() => {
      expect(screen.getByText('SELL')).toBeInTheDocument()
    })
  })

  it('renders NEUTRAL badge for NEUTRAL view', async () => {
    const data = makeMockResearch()
    data.research.view = 'NEUTRAL'
    mockAnalystResearch.mockResolvedValue(data)
    render(<StockResearchCardV2 symbol="AAPL" />)
    await waitFor(() => {
      expect(screen.getByText('NEUTRAL')).toBeInTheDocument()
    })
  })

  it('shows conviction percentage and Very High label for score 85', async () => {
    mockAnalystResearch.mockResolvedValue(makeMockResearch())
    render(<StockResearchCardV2 symbol="AAPL" />)
    await waitFor(() => {
      expect(screen.getByText('85%')).toBeInTheDocument()
      expect(screen.getByText('Very High')).toBeInTheDocument()
    })
  })

  it('shows Low conviction label for score 30', async () => {
    const data = makeMockResearch()
    data.research.conviction = 30
    mockAnalystResearch.mockResolvedValue(data)
    render(<StockResearchCardV2 symbol="AAPL" />)
    await waitFor(() => {
      expect(screen.getByText('30%')).toBeInTheDocument()
      expect(screen.getByText('Low')).toBeInTheDocument()
    })
  })

  it('renders symbol somewhere in the card', async () => {
    mockAnalystResearch.mockResolvedValue(makeMockResearch())
    const { container } = render(<StockResearchCardV2 symbol="AAPL" />)
    await waitFor(() => {
      expect(container.textContent).toContain('AAPL')
    })
  })

  it('calls analystResearch with the given symbol', () => {
    render(<StockResearchCardV2 symbol="MSFT" />)
    expect(mockAnalystResearch).toHaveBeenCalledWith('MSFT')
  })
})
