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
    expect(screen.getByText('Import from CSV')).toBeInTheDocument()
  })

  it('shows holdings and transactions tabs', () => {
    render(<CsvUploadModal {...defaultProps} />)
    expect(screen.getByText('Holdings')).toBeInTheDocument()
    expect(screen.getByText('Transaction History')).toBeInTheDocument()
  })

  it('shows import mode selector with Merge, Replace, Append', () => {
    render(<CsvUploadModal {...defaultProps} />)
    expect(screen.getByText('Merge')).toBeInTheDocument()
    expect(screen.getByText('Replace')).toBeInTheDocument()
    expect(screen.getByText('Append')).toBeInTheDocument()
  })

  it('hides advisor-only modes for non-advisor tier', () => {
    render(<CsvUploadModal {...defaultProps} planTier="pro" />)
    expect(screen.queryByText('New account')).not.toBeInTheDocument()
    expect(screen.queryByText('Existing account')).not.toBeInTheDocument()
  })

  it('shows advisor-only modes for advisor tier', () => {
    render(<CsvUploadModal {...defaultProps} planTier="advisor" />)
    expect(screen.getByText('New account')).toBeInTheDocument()
    expect(screen.getByText('Existing account')).toBeInTheDocument()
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
    // Look for paste mode button
    const pasteBtn = screen.getByText('Paste CSV')
    fireEvent.click(pasteBtn)
    // Should show a textarea for pasting
    const textarea = document.querySelector('textarea')
    expect(textarea).not.toBeNull()
  })

  it('shows template download button', () => {
    render(<CsvUploadModal {...defaultProps} />)
    expect(screen.getByText(/template/i)).toBeInTheDocument()
  })

  it('switches to transactions tab', () => {
    render(<CsvUploadModal {...defaultProps} />)
    fireEvent.click(screen.getByText('Transaction History'))
    // Should still show the import area
    expect(screen.getByText(/template/i)).toBeInTheDocument()
  })
})
