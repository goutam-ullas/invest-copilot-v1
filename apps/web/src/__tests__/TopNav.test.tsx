import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { TopNav } from '@/components/layout/TopNav'

// Mock AuthProvider
vi.mock('@/providers/AuthProvider', () => ({
  useAuth: () => ({ email: 'contact@example.com', planTier: 'pro', ready: true }),
}))

// Mock supabase
vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { signOut: vi.fn() } },
}))

describe('TopNav', () => {
  const defaultProps = {
    screen: 'portfolio' as const,
    onNavigate: vi.fn(),
    copilotOpen: false,
    onToggleCopilot: vi.fn(),
    onImportCsv: vi.fn(),
    onConnectBroker: vi.fn(),
    onSetGoal: vi.fn(),
  }

  it('renders the Dawo logo', () => {
    render(<TopNav {...defaultProps} />)
    expect(screen.getByText('Dawo')).toBeInTheDocument()
  })

  it('renders all three nav items', () => {
    render(<TopNav {...defaultProps} />)
    expect(screen.getByText('Portfolio')).toBeInTheDocument()
    expect(screen.getByText('Opportunities')).toBeInTheDocument()
    expect(screen.getByText('Research')).toBeInTheDocument()
  })

  it('shows PRO badge for pro tier', () => {
    render(<TopNav {...defaultProps} />)
    expect(screen.getByText('PRO')).toBeInTheDocument()
  })

  it('navigates on logo click', () => {
    const onNavigate = vi.fn()
    render(<TopNav {...defaultProps} onNavigate={onNavigate} />)
    fireEvent.click(screen.getByText('Dawo'))
    expect(onNavigate).toHaveBeenCalledWith('portfolio')
  })

  it('navigates to opportunities on click', () => {
    const onNavigate = vi.fn()
    render(<TopNav {...defaultProps} onNavigate={onNavigate} />)
    fireEvent.click(screen.getByText('Opportunities'))
    expect(onNavigate).toHaveBeenCalledWith('opportunities')
  })

  it('navigates to research on click', () => {
    const onNavigate = vi.fn()
    render(<TopNav {...defaultProps} onNavigate={onNavigate} />)
    fireEvent.click(screen.getByText('Research'))
    expect(onNavigate).toHaveBeenCalledWith('research')
  })

  it('shows action buttons when handlers provided', () => {
    render(<TopNav {...defaultProps} />)
    expect(screen.getByText('Import')).toBeInTheDocument()
    expect(screen.getByText('Connect')).toBeInTheDocument()
    expect(screen.getByText('Goal')).toBeInTheDocument()
  })

  it('hides action buttons when handlers not provided', () => {
    render(
      <TopNav
        screen="portfolio"
        onNavigate={vi.fn()}
        copilotOpen={false}
        onToggleCopilot={vi.fn()}
      />
    )
    expect(screen.queryByText('Import')).not.toBeInTheDocument()
    expect(screen.queryByText('Connect')).not.toBeInTheDocument()
    expect(screen.queryByText('Goal')).not.toBeInTheDocument()
  })

  it('calls onImportCsv when Import clicked', () => {
    const onImportCsv = vi.fn()
    render(<TopNav {...defaultProps} onImportCsv={onImportCsv} />)
    fireEvent.click(screen.getByText('Import'))
    expect(onImportCsv).toHaveBeenCalledOnce()
  })
})
