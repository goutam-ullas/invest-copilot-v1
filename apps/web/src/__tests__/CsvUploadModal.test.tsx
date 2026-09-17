import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import CsvUploadModal from '@/app/portfolio/CsvUploadModal'

describe('CsvUploadModal', () => {
  const defaultProps = {
    busy: false,
    onUpload: vi.fn().mockResolvedValue(undefined),
    onClose: vi.fn(),
    planTier: 'pro',
    accounts: ['primary'],
  }

  it('renders modal with title', () => {
    render(<CsvUploadModal {...defaultProps} />)
    expect(screen.getByText('Import portfolio')).toBeInTheDocument()
  })

  it('shows holdings and transactions tabs', () => {
    render(<CsvUploadModal {...defaultProps} />)
    expect(screen.getByText('Holdings')).toBeInTheDocument()
    expect(screen.getByText('Transactions')).toBeInTheDocument()
  })

  it('shows import mode selector inside advanced options', () => {
    render(<CsvUploadModal {...defaultProps} />)
    expect(screen.queryByText('Merge')).not.toBeInTheDocument()
    fireEvent.click(screen.getByText('Advanced options ▾'))
    expect(screen.getByText('Merge')).toBeInTheDocument()
    expect(screen.getByText('Replace')).toBeInTheDocument()
    expect(screen.getByText('Append')).toBeInTheDocument()
  })

  it('shows primary portfolio targeting for starter users', () => {
    render(<CsvUploadModal {...defaultProps} planTier="starter" />)
    fireEvent.click(screen.getByText('Advanced options ▾'))
    expect(screen.getByText('My Portfolio')).toBeInTheDocument()
  })

  it('shows account picker choices for advisor tier', () => {
    render(<CsvUploadModal {...defaultProps} planTier="advisor" accounts={['primary', 'client-a']} />)
    expect(screen.getByText('My Portfolio (primary)')).toBeInTheDocument()
    expect(screen.getByText('client-a')).toBeInTheDocument()
    expect(screen.getByText('+ Create new account')).toBeInTheDocument()
  })

  it('calls onClose when close button clicked', () => {
    const onClose = vi.fn()
    render(<CsvUploadModal {...defaultProps} onClose={onClose} />)
    const closeBtn = screen.getByLabelText('Close')
    fireEvent.click(closeBtn)
    expect(onClose).toHaveBeenCalled()
  })

  it('switches between file and paste modes', () => {
    render(<CsvUploadModal {...defaultProps} />)
    const pasteBtn = screen.getByText('Paste holdings')
    fireEvent.click(pasteBtn)
    const textarea = document.querySelector('textarea')
    expect(textarea).not.toBeNull()
  })

  it('shows template download button inside format details', () => {
    render(<CsvUploadModal {...defaultProps} />)
    fireEvent.click(screen.getByText('Show format details ▾'))
    expect(screen.getByText('↓ Download template CSV')).toBeInTheDocument()
  })

  it('switches to transactions tab', () => {
    render(<CsvUploadModal {...defaultProps} />)
    fireEvent.click(screen.getByText('Transactions'))
    expect(screen.getByText(/trade history/i)).toBeInTheDocument()
    expect(screen.getByText('Paste CSV')).toBeInTheDocument()
  })
})
