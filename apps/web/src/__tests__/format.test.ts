import { describe, it, expect } from 'vitest'
import { fmtCurrency } from '@/lib/format'

describe('fmtCurrency', () => {
  it('formats with default 2-digit precision', () => {
    expect(fmtCurrency(1234.5, 'USD', 'en-US')).toBe('$1,234.50')
  })

  it('respects maximumFractionDigits > 2', () => {
    expect(fmtCurrency(1.23456, 'USD', 'en-US', { maximumFractionDigits: 4 })).toBe('$1.2346')
  })

  it('REGRESSION: does not throw when maximumFractionDigits=0 is passed alone', () => {
    // Prior bug: min defaults to 2, max=0 ⇒ RangeError: maximumFractionDigits value is out of range.
    // This was the production crash on every held-symbol click (PositionBlock → Market Value).
    expect(() => fmtCurrency(1234, 'USD', 'en-US', { maximumFractionDigits: 0 })).not.toThrow()
    expect(fmtCurrency(1234, 'USD', 'en-US', { maximumFractionDigits: 0 })).toBe('$1,234')
  })

  it('REGRESSION: clamps min to max when caller passes min > max', () => {
    expect(() =>
      fmtCurrency(1, 'USD', 'en-US', { maximumFractionDigits: 0, minimumFractionDigits: 5 })
    ).not.toThrow()
  })

  it('clamps maximumFractionDigits into the [0, 20] Intl-spec range', () => {
    expect(() => fmtCurrency(1, 'USD', 'en-US', { maximumFractionDigits: 50 })).not.toThrow()
    expect(() => fmtCurrency(1, 'USD', 'en-US', { maximumFractionDigits: -1 })).not.toThrow()
  })

  it('handles non-finite values without throwing', () => {
    expect(() => fmtCurrency(NaN, 'USD', 'en-US')).not.toThrow()
    expect(() => fmtCurrency(Infinity, 'USD', 'en-US')).not.toThrow()
  })
})
