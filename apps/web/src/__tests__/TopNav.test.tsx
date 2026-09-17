import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { TopNav } from '@/components/layout/TopNav'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

// Mock AuthProvider
vi.mock('@/providers/AuthProvider', () => ({
  useAuth: () => ({ email: 'contact@example.com', planTier: 'pro', ready: true }),
}))

// Mock supabase
vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { signOut: vi.fn() } },
}))

vi.mock('@/components/notifications/RunningAnalysesBadge', () => ({
  RunningAnalysesBadge: () => null,
}))

vi.mock('@/components/notifications/NotificationBell', () => ({
  NotificationBell: () => null,
}))

vi.mock('@/components/layout/WorkspaceSwitcher', () => ({
  WorkspaceSwitcher: () => null,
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

  it('keeps product navigation out of the compact top bar', () => {
    render(<TopNav {...defaultProps} />)
    expect(screen.queryByText('Opportunities')).not.toBeInTheDocument()
    expect(screen.queryByText('Research')).not.toBeInTheDocument()
    expect(screen.queryByText('Sectors')).not.toBeInTheDocument()
    expect(screen.queryByText('IPOs')).not.toBeInTheDocument()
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

  it('does not carry the retired inline view selector', () => {
    const src = readFileSync(join(__dirname, '..', 'components', 'layout', 'TopNav.tsx'), 'utf8')
    expect(src).not.toContain('ViewSelectorInline')
    expect(src).not.toContain('VIEW_OPTIONS')
  })
})
