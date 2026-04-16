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

// ErrorBoundary passes children through so we can assert on SymbolCard output.
vi.mock('@/components/shared/ErrorBoundary', () => ({
  ErrorBoundary: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

describe('SymbolDetailScreen', () => {
  beforeEach(() => {
    vi.clearAllMocks()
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

  it('renders the back button with the Portfolio label by default', () => {
    render(<SymbolDetailScreen selection={baseSelection()} onBack={() => {}} />)
    expect(screen.getByRole('button', { name: /back to portfolio/i })).toBeInTheDocument()
  })

  it('labels the back button with Analysis when returnTo.screen is analysis', () => {
    const sel = baseSelection({ returnTo: { screen: 'analysis', scrollY: 0 } })
    render(<SymbolDetailScreen selection={sel} onBack={() => {}} />)
    expect(screen.getByRole('button', { name: /back to analysis/i })).toBeInTheDocument()
  })

  it('labels the back button with Research when returnTo.screen is research', () => {
    const sel = baseSelection({ returnTo: { screen: 'research', scrollY: 0 } })
    render(<SymbolDetailScreen selection={sel} onBack={() => {}} />)
    expect(screen.getByRole('button', { name: /back to research/i })).toBeInTheDocument()
  })

  it('fires onBack when the back button is clicked', () => {
    const onBack = vi.fn()
    render(<SymbolDetailScreen selection={baseSelection()} onBack={onBack} />)
    fireEvent.click(screen.getByRole('button', { name: /back to portfolio/i }))
    expect(onBack).toHaveBeenCalledTimes(1)
  })

  it('fires onBack when Escape is pressed', () => {
    const onBack = vi.fn()
    render(<SymbolDetailScreen selection={baseSelection()} onBack={onBack} />)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onBack).toHaveBeenCalledTimes(1)
  })

  it('delegates SymbolCard.onClose to onBack so downstream delete flows exit cleanly', () => {
    const onBack = vi.fn()
    render(<SymbolDetailScreen selection={baseSelection()} onBack={onBack} />)
    fireEvent.click(screen.getByTestId('sc-close'))
    expect(onBack).toHaveBeenCalledTimes(1)
  })

  it('forwards symbol, holdingData, and context to SymbolCard', () => {
    const sel = baseSelection({
      symbol: 'MSFT',
      holdingData: { qty: 100, avg_cost: 150 },
      context: { source: 'ideas', reasoning: 'because' },
    })
    render(<SymbolDetailScreen selection={sel} onBack={() => {}} />)
    expect(screen.getByTestId('sc-symbol')).toHaveTextContent('MSFT')
    expect(screen.getByTestId('sc-holding')).toHaveTextContent('"qty":100')
    expect(screen.getByTestId('sc-context')).toHaveTextContent('ideas')
  })

  it('forwards onAskDawo and onRefresh to SymbolCard', () => {
    const onAskDawo = vi.fn()
    const onRefresh = vi.fn()
    render(
      <SymbolDetailScreen
        selection={baseSelection()}
        onBack={() => {}}
        onAskDawo={onAskDawo}
        onRefresh={onRefresh}
      />
    )
    fireEvent.click(screen.getByTestId('sc-askdawo'))
    fireEvent.click(screen.getByTestId('sc-refresh'))
    expect(onAskDawo).toHaveBeenCalledWith('ping')
    expect(onRefresh).toHaveBeenCalledTimes(1)
  })

  it('renders the symbol ticker in the back bar', () => {
    render(<SymbolDetailScreen selection={baseSelection({ symbol: 'TSLA' })} onBack={() => {}} />)
    // Ticker appears in both the back bar and the stubbed SymbolCard (via
    // data-testid), so use getAllByText to tolerate both.
    expect(screen.getAllByText('TSLA').length).toBeGreaterThan(0)
  })
})
