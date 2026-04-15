import { describe, it, expect } from 'vitest'
import { normalizeHolding } from '@/lib/signals'

describe('normalizeHolding', () => {
  it('returns null for falsy input', () => {
    expect(normalizeHolding(null)).toBeNull()
    expect(normalizeHolding(undefined)).toBeNull()
    expect(normalizeHolding(0)).toBeNull()
    expect(normalizeHolding('')).toBeNull()
  })

  it('returns null for non-objects', () => {
    expect(normalizeHolding('AAPL')).toBeNull()
    expect(normalizeHolding(42)).toBeNull()
    expect(normalizeHolding(true)).toBeNull()
  })

  it('coerces numeric strings to numbers', () => {
    const snap = normalizeHolding({
      qty: '150',
      avg_cost: '185.5',
      mkt_value: '29300',
      unrealized_pnl: '500.25',
      weight_pct: '12.5',
    })
    expect(snap).not.toBeNull()
    expect(snap!.qty).toBe(150)
    expect(snap!.avg_cost).toBe(185.5)
    expect(snap!.mkt_value).toBe(29300)
    expect(snap!.unrealized_pnl).toBe(500.25)
    expect(snap!.weight_pct).toBe(12.5)
  })

  it('converts null, undefined, empty-string, NaN numeric fields to null', () => {
    const snap = normalizeHolding({
      qty: null,
      avg_cost: undefined,
      mkt_value: '',
      unrealized_pnl: NaN,
      weight_pct: 'not-a-number',
      day_change_pct: {},
    })
    expect(snap).not.toBeNull()
    expect(snap!.qty).toBeNull()
    expect(snap!.avg_cost).toBeNull()
    expect(snap!.mkt_value).toBeNull()
    expect(snap!.unrealized_pnl).toBeNull()
    expect(snap!.weight_pct).toBeNull()
    expect(snap!.day_change_pct).toBeNull()
  })

  it('preserves real number fields as-is', () => {
    const snap = normalizeHolding({
      qty: 100,
      avg_cost: 150.25,
      mkt_value: 15025,
      unrealized_pnl: -200,
      unrealized_pnl_pct: -1.3,
    })
    expect(snap!.qty).toBe(100)
    expect(snap!.avg_cost).toBe(150.25)
    expect(snap!.mkt_value).toBe(15025)
    expect(snap!.unrealized_pnl).toBe(-200)
    expect(snap!.unrealized_pnl_pct).toBe(-1.3)
  })

  it('falls back price from mkt_price when price is missing', () => {
    const snap = normalizeHolding({ qty: 10, mkt_price: 100 })
    expect(snap!.price).toBe(100)
    expect(snap!.mkt_price).toBe(100)
  })

  it('prefers explicit price over mkt_price', () => {
    const snap = normalizeHolding({ qty: 10, price: 99, mkt_price: 100 })
    expect(snap!.price).toBe(99)
    expect(snap!.mkt_price).toBe(100)
  })

  it('accepts current_weight as alias for weight_pct', () => {
    const snap = normalizeHolding({ qty: 10, current_weight: 25.5 })
    expect(snap!.weight_pct).toBe(25.5)
  })

  it('prefers current_weight over weight_pct when both present', () => {
    const snap = normalizeHolding({ qty: 10, current_weight: 25, weight_pct: 30 })
    expect(snap!.weight_pct).toBe(25)
  })

  it('handles missing fields by returning null for each', () => {
    const snap = normalizeHolding({ qty: 100 })
    expect(snap!.qty).toBe(100)
    expect(snap!.avg_cost).toBeNull()
    expect(snap!.mkt_value).toBeNull()
    expect(snap!.unrealized_pnl).toBeNull()
    expect(snap!.weight_pct).toBeNull()
    expect(snap!.company_name).toBeNull()
    expect(snap!.sector).toBeNull()
  })

  it('preserves string fields for company_name and sector', () => {
    const snap = normalizeHolding({
      qty: 100,
      company_name: 'Apple Inc',
      sector: 'Technology',
    })
    expect(snap!.company_name).toBe('Apple Inc')
    expect(snap!.sector).toBe('Technology')
  })

  it('nullifies non-string and empty-string company_name / sector', () => {
    const snap = normalizeHolding({
      qty: 100,
      company_name: 123,
      sector: '',
    })
    expect(snap!.company_name).toBeNull()
    expect(snap!.sector).toBeNull()
  })

  it('handles empty object', () => {
    const snap = normalizeHolding({})
    expect(snap).not.toBeNull()
    expect(snap!.qty).toBeNull()
    expect(snap!.avg_cost).toBeNull()
    expect(snap!.mkt_value).toBeNull()
  })

  it('regression: malformed string-numeric payload does not throw', () => {
    // This is the exact shape that crashed StockResearchCardV2 in prod
    expect(() =>
      normalizeHolding({
        qty: '150',
        avg_cost: '185.5',
        mkt_value: '29300',
        unrealized_pnl: '500.25',
        weight_pct: '12.5',
        day_change_pct: '0.8',
      })
    ).not.toThrow()
  })
})
