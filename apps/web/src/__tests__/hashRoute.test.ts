import { describe, it, expect } from 'vitest'
import {
  parseHash,
  screenFromHash,
  symbolFromHash,
  buildSymbolHash,
  SYMBOL_HASH_PREFIX,
} from '@/lib/hashRoute'

describe('parseHash', () => {
  it('defaults empty hashes to portfolio screen', () => {
    expect(parseHash('')).toEqual({ screen: 'portfolio', symbol: null })
    expect(parseHash('#')).toEqual({ screen: 'portfolio', symbol: null })
    expect(parseHash('portfolio')).toMatchObject({ screen: 'portfolio', symbol: null })
  })

  it('signals unknown non-empty hashes as unroutable (screen+symbol both null)', () => {
    // Phase 7.32 — previously `#garbage` or `#cite-3-ADBE` silently
    // mapped to portfolio, which closed the symbol overlay every time
    // a user clicked a footnote number. Now the router signals
    // "unroutable" so AppLayout's hashchange listener can no-op and
    // let in-page anchors (browser scroll-to-id) behave naturally.
    expect(parseHash('#garbage')).toEqual({ screen: null, symbol: null })
    expect(parseHash('cite-3-ADBE')).toEqual({ screen: null, symbol: null })
    expect(parseHash('#cite-3-ADBE')).toEqual({ screen: null, symbol: null })
    expect(parseHash('#thesis')).toEqual({ screen: null, symbol: null })
  })

  it('aliases legacy #analysis + #research to their new homes, recognises opportunities', () => {
    // 2026-05-19 — Portfolio + Analysis merged; #analysis aliases to portfolio.
    expect(parseHash('analysis')).toMatchObject({ screen: 'portfolio', symbol: null })
    expect(parseHash('#analysis')).toMatchObject({ screen: 'portfolio', symbol: null })
    // 2026-05-31 — Research retired; #research + #research/<sub> alias to opportunities.
    expect(parseHash('research')).toMatchObject({ screen: 'opportunities', symbol: null })
    expect(parseHash('#research')).toMatchObject({ screen: 'opportunities', symbol: null })
    expect(parseHash('#research/macro')).toMatchObject({ screen: 'opportunities' })
    expect(parseHash('#research/macro')).toMatchObject({ screen: 'opportunities', researchTab: 'macro' })
    expect(parseHash('#research/watchlist')).toMatchObject({ screen: 'opportunities' })
    expect(parseHash('#research/stocks')).toMatchObject({ screen: 'opportunities', researchTab: 'stocks' })
    expect(parseHash('#research/themes')).toMatchObject({ screen: 'opportunities', researchTab: 'themes' })
    expect(parseHash('#research/saved')).toMatchObject({ screen: 'opportunities', researchTab: 'saved' })
    expect(parseHash('#watch')).toMatchObject({ screen: 'strategy', researchTab: null })
    expect(parseHash('#decisions/monitor')).toMatchObject({ screen: 'strategy', researchTab: null })
    expect(parseHash('#research/sectors')).toMatchObject({ screen: 'opportunities', researchTab: 'sectors' })
    expect(parseHash('#research/ipo')).toMatchObject({ screen: 'opportunities', researchTab: 'ipo' })
    expect(parseHash('opportunities')).toMatchObject({ screen: 'opportunities', symbol: null })
    expect(parseHash('#markets')).toMatchObject({ screen: 'opportunities', researchTab: 'macro' })
  })

  it('maps plan/strategy hashes to the current Plan screen', () => {
    expect(parseHash('review')).toMatchObject({ screen: 'strategy', symbol: null })
    expect(parseHash('#review')).toMatchObject({ screen: 'strategy', symbol: null })
    expect(parseHash('strategy')).toMatchObject({ screen: 'strategy', symbol: null })
    expect(parseHash('#strategy')).toMatchObject({ screen: 'strategy', symbol: null })
    expect(parseHash('#plan')).toMatchObject({ screen: 'strategy', symbol: null })
    expect(parseHash('#tax-cost-map')).toMatchObject({ screen: 'strategy', symbol: null })
    expect(parseHash('#deploy')).toMatchObject({ screen: 'strategy', symbol: null })
  })

  it('extracts a ticker from #symbol/AAPL and uppercases it', () => {
    expect(parseHash('symbol/AAPL')).toEqual({ screen: null, symbol: 'AAPL' })
    expect(parseHash('#symbol/aapl')).toEqual({ screen: null, symbol: 'AAPL' })
    expect(parseHash('symbol/msft')).toEqual({ screen: null, symbol: 'MSFT' })
  })

  it('returns null symbol for a blank ticker path', () => {
    expect(parseHash('symbol/')).toEqual({ screen: null, symbol: null })
    expect(parseHash('symbol/  ')).toEqual({ screen: null, symbol: null })
  })

  it('accepts a trailing tab segment without breaking symbol extraction', () => {
    // Compound form used by useHashTab inside the symbol-detail page so
    // tab switches don't clobber the symbol context. The tab itself is
    // consumed by useHashTab; parseHash just needs to keep returning the
    // symbol so AppLayout doesn't unmount the detail screen.
    expect(parseHash('#symbol/NVDA/valuation')).toEqual({ screen: null, symbol: 'NVDA' })
    expect(parseHash('#symbol/aapl/thesis')).toEqual({ screen: null, symbol: 'AAPL' })
    expect(parseHash('#symbol/MSFT/catalysts')).toEqual({ screen: null, symbol: 'MSFT' })
  })

  it('symbol hashes never carry a screen (so screen state is preserved)', () => {
    // This is the invariant that lets AppLayout remember the prior screen —
    // when the user opens a symbol, we don't clobber `screen`; we only set
    // `selectedSymbol`. The back button then consults the prior screen state.
    const { screen, symbol } = parseHash('symbol/TSLA')
    expect(screen).toBeNull()
    expect(symbol).toBe('TSLA')
  })
})

describe('screenFromHash', () => {
  it('returns portfolio for symbol hashes (so the underlying screen has a default)', () => {
    expect(screenFromHash('symbol/AAPL')).toBe('portfolio')
  })

  it('passes through known screen hashes', () => {
    expect(screenFromHash('analysis')).toBe('portfolio')  // legacy alias
    expect(screenFromHash('research')).toBe('opportunities')  // 2026-05-31 alias
    expect(screenFromHash('opportunities')).toBe('opportunities')
    expect(screenFromHash('markets')).toBe('opportunities')
    expect(screenFromHash('portfolio')).toBe('portfolio')
    expect(screenFromHash('deploy')).toBe('strategy')
  })

  it('unroutable hashes still fall back to portfolio via the ?? default', () => {
    // Phase 7.32 — `parseHash` now returns `{screen:null}` for unknown
    // hashes, but the public `screenFromHash` helper keeps its older
    // portfolio fallback so existing screen-selection callers are
    // unaffected by the router change.
    expect(screenFromHash('#cite-3-ADBE')).toBe('portfolio')
    expect(screenFromHash('#garbage')).toBe('portfolio')
  })
})

describe('symbolFromHash', () => {
  it('returns the ticker for symbol hashes, else null', () => {
    expect(symbolFromHash('symbol/NVDA')).toBe('NVDA')
    expect(symbolFromHash('analysis')).toBeNull()
    expect(symbolFromHash('')).toBeNull()
  })
})

describe('buildSymbolHash', () => {
  it('builds the canonical symbol hash (uppercased, prefixed, no #)', () => {
    expect(buildSymbolHash('aapl')).toBe(`${SYMBOL_HASH_PREFIX}AAPL`)
    expect(buildSymbolHash('MSFT')).toBe(`${SYMBOL_HASH_PREFIX}MSFT`)
    expect(buildSymbolHash(' tsla ')).toBe(`${SYMBOL_HASH_PREFIX}TSLA`)
  })

  it('round-trips through parseHash', () => {
    const hash = buildSymbolHash('googl')
    expect(parseHash(hash)).toEqual({ screen: null, symbol: 'GOOGL' })
  })
})
