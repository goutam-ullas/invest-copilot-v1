import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import UpgradeGate from '@/app/components/UpgradeGate'

describe('UpgradeGate', () => {
  const childText = 'Protected Content Here'
  const children = <div>{childText}</div>

  it('renders children normally when user is pro', () => {
    render(
      <UpgradeGate feature="portfolio_review" currentTier="pro">
        {children}
      </UpgradeGate>
    )
    expect(screen.getByText(childText)).toBeInTheDocument()
    // No blur overlay
    expect(screen.queryByText(/start free trial/i)).not.toBeInTheDocument()
  })

  it('shows blur overlay when user is starter', () => {
    const { container } = render(
      <UpgradeGate feature="portfolio_review" currentTier="starter">
        {children}
      </UpgradeGate>
    )
    // Children are still in the DOM (blurred preview) but behind blur
    expect(screen.getByText(childText)).toBeInTheDocument()
    // blur(4px) applied
    const blurredDiv = container.querySelector('[style*="blur"]')
    expect(blurredDiv).not.toBeNull()
  })

  it('shows CTA button with feature copy when gated', () => {
    render(
      <UpgradeGate feature="portfolio_review" currentTier="starter">
        {children}
      </UpgradeGate>
    )
    // CTA button includes the feature-specific text
    expect(screen.getByText(/See what needs attention/i)).toBeInTheDocument()
  })

  it('opens upgrade modal when CTA clicked', () => {
    render(
      <UpgradeGate feature="deep_research" currentTier="starter">
        {children}
      </UpgradeGate>
    )
    // Click the CTA button
    const cta = screen.getByText(/Unlock full research/i)
    fireEvent.click(cta)
    // Modal should now show the Pro badge and trial button
    expect(screen.getByText('Pro')).toBeInTheDocument()
    expect(screen.getByText(/Unlock Pro — free during beta/i)).toBeInTheDocument()
    expect(screen.getByText(/Upgrade to Pro/i)).toBeInTheDocument()
  })

  it('calls onTrial when trial button clicked in modal', () => {
    const onTrial = vi.fn()
    render(
      <UpgradeGate feature="deep_research" currentTier="starter" onTrial={onTrial}>
        {children}
      </UpgradeGate>
    )
    // Open modal
    fireEvent.click(screen.getByText(/Unlock full research/i))
    // Click trial button
    fireEvent.click(screen.getByText(/Unlock Pro — free during beta/i))
    expect(onTrial).toHaveBeenCalledWith('pro')
  })
})
