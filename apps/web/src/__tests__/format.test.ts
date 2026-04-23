import { describe, it, expect } from 'vitest'
import {
  fmtCurrency,
  fmtCurrencyCompact,
  concentrationLabel,
  sectorCount,
  kindLabel,
} from '@/lib/format'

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

describe('fmtCurrencyCompact — Phase 7.34/Bug 4', () => {
  it('renders billions with the B suffix (regression: $279022.7M)', () => {
    expect(fmtCurrencyCompact(279_022_700_000)).toBe('$279.0B')
  })

  it('renders trillions with the T suffix', () => {
    expect(fmtCurrencyCompact(12_500_000_000_000)).toBe('$12.50T')
  })

  it('renders millions with the M suffix', () => {
    expect(fmtCurrencyCompact(1_500_000)).toBe('$1.5M')
  })

  it('renders thousands with the K suffix', () => {
    expect(fmtCurrencyCompact(12_500)).toBe('$12.5K')
  })

  it('groups commas in the < $1K branch', () => {
    expect(fmtCurrencyCompact(876)).toBe('$876')
  })

  it('handles negative + non-finite without throwing', () => {
    expect(fmtCurrencyCompact(-279_022_700_000)).toBe('-$279.0B')
    expect(() => fmtCurrencyCompact(NaN)).not.toThrow()
    expect(() => fmtCurrencyCompact(Infinity)).not.toThrow()
  })
})

describe('concentrationLabel — Phase 7.35 retail-portfolio bands', () => {
  // Phase 7.35 — recalibrated 1500/2500 → 1000/2000/3000.
  it('Berkshire (HHI=1185) returns moderate/amber (was: low/good in Phase 7.34)', () => {
    // Real Berkshire: AAPL ~25%, BAC ~13%, AXP ~10%, KO ~7%, CVX ~5% =
    // top 5 ≈ 60% of capital. The user's intuition is "concentrated";
    // 1185 must NOT read as "well-diversified".
    expect(concentrationLabel(1185)).toEqual({ label: 'moderate', tone: 'amber' })
  })

  it('hhi=950 returns low/good (truly diversified portfolio, ~25+ even-ish positions)', () => {
    expect(concentrationLabel(950)).toEqual({ label: 'low', tone: 'good' })
  })

  it('hhi=2200 returns high/red (equal-weight 5 stocks ~ 2000)', () => {
    expect(concentrationLabel(2200)).toEqual({ label: 'high', tone: 'red' })
  })

  it('hhi=3500 returns very high/red (one ~50% holding)', () => {
    expect(concentrationLabel(3500)).toEqual({ label: 'very high', tone: 'red' })
  })

  it('boundary 1000 enters moderate', () => {
    expect(concentrationLabel(1000).label).toBe('moderate')
    expect(concentrationLabel(999).label).toBe('low')
  })

  it('boundary 2000 enters high', () => {
    expect(concentrationLabel(2000).label).toBe('high')
    expect(concentrationLabel(1999).label).toBe('moderate')
  })

  it('boundary 3000 enters very high', () => {
    expect(concentrationLabel(3000).label).toBe('very high')
    expect(concentrationLabel(2999).label).toBe('high')
  })

  it('handles null / 0 / non-finite gracefully', () => {
    expect(concentrationLabel(null).label).toBe('—')
    expect(concentrationLabel(0).label).toBe('—')
    expect(concentrationLabel(NaN).label).toBe('—')
  })
})

describe('sectorCount — Phase 7.34/Bug 2', () => {
  it('uses 11 - missing.length when missing_sectors is provided', () => {
    const res = sectorCount({
      sector_weights: [
        { sector: 'Technology', weight: 30 },
        { sector: 'Unknown', weight: 5 },
      ],
      missing_sectors: ['Industrials', 'Real Estate', 'Utilities', 'Basic Materials'],
    })
    expect(res).toEqual({ present: 7, total: 11, missing: ['Industrials', 'Real Estate', 'Utilities', 'Basic Materials'] })
  })

  it('filters Unknown out of missing list defensively', () => {
    const res = sectorCount({
      sector_weights: [],
      missing_sectors: ['Real Estate', 'Unknown', 'Utilities'],
    })
    expect(res.missing).toEqual(['Real Estate', 'Utilities'])
    expect(res.present).toBe(9)
  })

  it('falls back to filtered array length when missing_sectors absent (legacy rows)', () => {
    const res = sectorCount({
      sector_weights: [
        { sector: 'Technology', weight: 30 },
        { sector: 'Healthcare', weight: 20 },
        { sector: 'Unknown', weight: 5 },
      ],
      missing_sectors: null,
    })
    expect(res.present).toBe(2) // Unknown excluded
    expect(res.total).toBe(11)
  })

  it('handles null xray', () => {
    expect(sectorCount(null)).toEqual({ present: 0, total: 11, missing: [] })
  })
})

describe('kindLabel — Phase 7.34/Bug 3c', () => {
  it('maps internal enums to public labels', () => {
    expect(kindLabel('filing_bull')).toBe('SEC filing')
    expect(kindLabel('filing_bear')).toBe('SEC filing')
    expect(kindLabel('earnings_call')).toBe('Earnings call')
    expect(kindLabel('sell_side_consensus')).toBe('Analyst consensus')
    expect(kindLabel('segment_filing')).toBe('10-K segment data')
    expect(kindLabel('scenario_base')).toBe('Internal scenario')
    expect(kindLabel('scenario_bull')).toBe('Internal scenario')
    expect(kindLabel('scenario_bear')).toBe('Internal scenario')
  })

  it('falls back to "Source" rather than leaking unknown enums', () => {
    expect(kindLabel('whatever_new_kind')).toBe('Source')
    expect(kindLabel(null)).toBe('Source')
    expect(kindLabel('')).toBe('Source')
  })
})
