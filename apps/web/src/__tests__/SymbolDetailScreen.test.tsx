import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { SymbolDetailScreen } from '@/components/symbol/SymbolDetailScreen'

// Stub SymbolCard — we don't want to pull in the entire research stack
// (API client, charts, AuthProvider, useFormat, etc.) just to verify the
// back-bar behaviour and prop plumbing.
vi.mock('@/components/symbol/SymbolCard', () => ({
  SymbolCard: ({ symbol, holdingData, context, onClose, onAskDawo, onRefresh }: any) => (
    <div data-testid="symbol-card">
      <span data-testid="sc-symbol">{symbol}</span>
      <span data-testid="sc-holding">{holdingData ? JSON.stringify(holdingData) : 'no-holding'}</span>
      <span data-testid="sc-context">{context ? JSON.stringify(context) : 'no-context'}</span>
      <button onClick={onClose} data-testid="sc-close">close</button>
      <button onClick={() => onAskDawo?.('ping')} data-testid="sc-askdawo">ask</button>
      <button onClick={() => onRefresh?.()} data-testid="sc-refresh">refresh</button>
    </div>
  ),
}))

vi.mock('@/components/symbol/SymbolPage', () => ({
  SymbolPage: ({ symbol, holdingData, context, onClose, onAskDawo, onRefresh, onCompare, onDecisionAction }: any) => (
    <div data-testid="symbol-page">
      <span data-testid="sp-symbol">{symbol}</span>
      <span data-testid="sp-holding">{holdingData ? JSON.stringify(holdingData) : 'no-holding'}</span>
      <span data-testid="sp-context">{context ? JSON.stringify(context) : 'no-context'}</span>
      <button onClick={onClose} data-testid="sp-close">close</button>
      <button onClick={() => onAskDawo?.('ping')} data-testid="sp-askdawo">ask</button>
      <button onClick={() => onRefresh?.()} data-testid="sp-refresh">refresh</button>
      <button onClick={() => onCompare?.(['AAPL', 'MSFT'])} data-testid="sp-compare">compare</button>
      <button onClick={() => onDecisionAction?.({ symbol, action: 'trim', held: true })} data-testid="sp-decision">decision</button>
    </div>
  ),
}))

// ErrorBoundary passes children through so we can assert on SymbolCard output.
vi.mock('@/components/shared/ErrorBoundary', () => ({
  ErrorBoundary: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

describe('SymbolDetailScreen', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.history.replaceState({}, '', '/')
  })

  function baseSelection(overrides: Partial<any> = {}) {
    return {
      symbol: 'AAPL',
      holdingData: null,
      context: null,
      returnTo: { screen: 'portfolio' as const, scrollY: 0 },
      ...overrides,
    }
  }

  it('renders SymbolPage by default', () => {
    render(<SymbolDetailScreen selection={baseSelection()} onBack={() => {}} />)
    expect(screen.getByTestId('symbol-page')).toBeInTheDocument()
  })

  it('renders legacy SymbolCard when ?legacy=1 is present', () => {
    window.history.replaceState({}, '', '/?legacy=1')
    const sel = baseSelection()
    render(<SymbolDetailScreen selection={sel} onBack={() => {}} />)
    expect(screen.getByTestId('symbol-card')).toBeInTheDocument()
  })

  it('fires onBack when Escape is pressed', () => {
    const onBack = vi.fn()
    render(<SymbolDetailScreen selection={baseSelection()} onBack={onBack} />)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onBack).toHaveBeenCalledTimes(1)
  })

  it('delegates SymbolPage.onClose to onBack so downstream delete flows exit cleanly', () => {
    const onBack = vi.fn()
    render(<SymbolDetailScreen selection={baseSelection()} onBack={onBack} />)
    fireEvent.click(screen.getByTestId('sp-close'))
    expect(onBack).toHaveBeenCalledTimes(1)
  })

  it('forwards symbol, holdingData, and context to SymbolPage', () => {
    const sel = baseSelection({
      symbol: 'MSFT',
      holdingData: { qty: 100, avg_cost: 150 },
      context: { source: 'ideas', reasoning: 'because' },
    })
    render(<SymbolDetailScreen selection={sel} onBack={() => {}} />)
    expect(screen.getByTestId('sp-symbol')).toHaveTextContent('MSFT')
    expect(screen.getByTestId('sp-holding')).toHaveTextContent('"qty":100')
    expect(screen.getByTestId('sp-context')).toHaveTextContent('ideas')
  })

  it('forwards onAskDawo, onRefresh, and onCompare to SymbolPage', () => {
    const onAskDawo = vi.fn()
    const onRefresh = vi.fn()
    const onCompare = vi.fn()
    const onDecisionAction = vi.fn()
    render(
      <SymbolDetailScreen
        selection={baseSelection()}
        onBack={() => {}}
        onAskDawo={onAskDawo}
        onRefresh={onRefresh}
        onCompare={onCompare}
        onDecisionAction={onDecisionAction}
      />
    )
    fireEvent.click(screen.getByTestId('sp-askdawo'))
    fireEvent.click(screen.getByTestId('sp-refresh'))
    fireEvent.click(screen.getByTestId('sp-compare'))
    fireEvent.click(screen.getByTestId('sp-decision'))
    expect(onAskDawo).toHaveBeenCalledWith('ping')
    expect(onRefresh).toHaveBeenCalledTimes(1)
    expect(onCompare).toHaveBeenCalledWith(['AAPL', 'MSFT'])
    expect(onDecisionAction).toHaveBeenCalledWith(expect.objectContaining({ symbol: 'AAPL', action: 'trim' }))
  })

  it('renders the symbol ticker', () => {
    render(<SymbolDetailScreen selection={baseSelection({ symbol: 'TSLA' })} onBack={() => {}} />)
    expect(screen.getAllByText('TSLA').length).toBeGreaterThan(0)
  })
})
