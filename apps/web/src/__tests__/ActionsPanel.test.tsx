import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { ActionsPanel } from '@/components/actions/ActionsPanel'

// Mock ChatProvider
const mockSendMessage = vi.fn()
vi.mock('@/providers/ChatProvider', () => ({
  useChat: () => ({ streaming: false, sendMessage: mockSendMessage }),
}))

vi.mock('@/providers/AuthProvider', () => ({
  useAuth: () => ({ planTier: 'pro' }),
}))

describe('ActionsPanel', () => {
  const defaultProps = {
    positions: [] as any[],
    totalValue: 0,
    attentionItems: [] as any[],
    missingSectors: [] as string[],
    collapsed: false,
    onToggle: vi.fn(),
    dataLoaded: true,
  }

  beforeEach(() => {
    mockSendMessage.mockClear()
  })

  it('renders collapsed state with expand button', () => {
    const onToggle = vi.fn()
    render(<ActionsPanel {...defaultProps} collapsed={true} onToggle={onToggle} />)
    const buttons = document.querySelectorAll('.actionsCollapsedBtn')
    expect(buttons.length).toBeGreaterThanOrEqual(1)
    fireEvent.click(buttons[0])
    expect(onToggle).toHaveBeenCalled()
  })

  it('renders expanded state with Research Paths title', () => {
    render(<ActionsPanel {...defaultProps} />)
    expect(screen.getByText('Research Paths')).toBeInTheDocument()
  })

  it('shows current section tabs', () => {
    render(<ActionsPanel {...defaultProps} />)
    const tabs = Array.from(document.querySelectorAll('.actionsTabBtn')).map((el) => el.textContent)
    expect(tabs).toEqual(['Examine', 'Plan'])
  })

  it('shows upload prompt when no positions and data loaded', () => {
    render(<ActionsPanel {...defaultProps} positions={[]} dataLoaded={true} />)
    expect(screen.getByText('Upload a portfolio to get portfolio-specific research.')).toBeInTheDocument()
  })

  it('shows loading message when data not loaded', () => {
    render(<ActionsPanel {...defaultProps} dataLoaded={false} />)
    expect(screen.getByText('Loading research notes...')).toBeInTheDocument()
  })

  it('renders attention items as cards', () => {
    const items = [
      { severity: 'high', type: 'concentration', title: 'AAPL is 30% of your portfolio', explanation: 'High concentration risk', symbol: 'AAPL' },
    ]
    render(<ActionsPanel {...defaultProps} attentionItems={items} />)
    expect(screen.getByText('AAPL is 30% of your portfolio')).toBeInTheDocument()
    expect(screen.getByText('High concentration risk')).toBeInTheDocument()
  })

  it('switches to the Plan tab', () => {
    render(<ActionsPanel {...defaultProps} />)
    const tabBtn = document.querySelector('.actionsTabBtn:nth-child(2)')
    expect(tabBtn).not.toBeNull()
    fireEvent.click(tabBtn!)
    expect(screen.getByText("No tested paths in your notes yet. Add a path from an item when you're ready.")).toBeInTheDocument()
  })

  it('does not render the retired Simulate and Screen tabs', () => {
    render(<ActionsPanel {...defaultProps} />)
    const tabs = Array.from(document.querySelectorAll('.actionsTabBtn')).map((el) => el.textContent)
    expect(tabs).not.toContain('Simulate')
    expect(tabs).not.toContain('Screen')
  })

  it('sends message when Explore button clicked on attention item', () => {
    const items = [
      { severity: 'medium', type: 'concentration', title: 'TSLA is 18%', explanation: 'Watch it', symbol: 'TSLA' },
    ]
    render(<ActionsPanel {...defaultProps} attentionItems={items} />)
    fireEvent.click(screen.getByText('Explore'))
    expect(mockSendMessage).toHaveBeenCalledWith('Tell me more about TSLA is 18%')
  })

  it('calls onToggle when close button clicked', () => {
    const onToggle = vi.fn()
    render(<ActionsPanel {...defaultProps} onToggle={onToggle} />)
    const closeBtn = document.querySelector('.actionsPanelClose')
    expect(closeBtn).not.toBeNull()
    fireEvent.click(closeBtn!)
    expect(onToggle).toHaveBeenCalled()
  })

  it('shows empty plan message', () => {
    render(<ActionsPanel {...defaultProps} />)
    fireEvent.click(screen.getByText('Plan'))
    expect(screen.getByText("No tested paths in your notes yet. Add a path from an item when you're ready.")).toBeInTheDocument()
  })

  it('derives concentration flags from positions when no attention items', () => {
    const positions = [
      { symbol: 'AAPL', mkt_value: 25000 },
      { symbol: 'MSFT', mkt_value: 5000 },
    ]
    render(<ActionsPanel {...defaultProps} positions={positions} totalValue={30000} attentionItems={[]} />)
    // AAPL is 83% — should generate a high concentration flag
    expect(screen.getByText(/AAPL is 83% of your portfolio/)).toBeInTheDocument()
  })
})
