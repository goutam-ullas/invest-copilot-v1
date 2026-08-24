import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { ScenarioBar } from '@/components/opportunities/ScenarioBar'

describe('ScenarioBar — Phase 7.23l three-scenario probability + dollar bar', () => {
  it('renders probability percentages + dollar targets when both inputs present', () => {
    render(
      <ScenarioBar
        probabilities={{ bull: 0.3, base: 0.5, bear: 0.2 }}
        prices={{ bull: 120, base: 100, bear: 80 }}
      />
    )
    // Probability labels (rounded to whole percent)
    expect(screen.getByText('Bull 30%')).toBeInTheDocument()
    expect(screen.getByText('Base 50%')).toBeInTheDocument()
    expect(screen.getByText('Bear 20%')).toBeInTheDocument()
    // Dollar targets
    expect(screen.getByText('$120')).toBeInTheDocument()
    expect(screen.getByText('$100')).toBeInTheDocument()
    expect(screen.getByText('$80')).toBeInTheDocument()
  })

  it('returns null when probabilities missing (suppress bar rather than fake)', () => {
    const { container } = render(
      <ScenarioBar
        probabilities={null}
        prices={{ bull: 120, base: 100, bear: 80 }}
      />
    )
    expect(container.firstChild).toBeNull()
  })

  it('returns null when prices missing', () => {
    const { container } = render(
      <ScenarioBar
        probabilities={{ bull: 0.3, base: 0.5, bear: 0.2 }}
        prices={null}
      />
    )
    expect(container.firstChild).toBeNull()
  })

  it('returns null when probabilities dict is partial (missing bear)', () => {
    const { container } = render(
      <ScenarioBar
        // @ts-expect-error — intentionally invalid shape
        probabilities={{ bull: 0.5, base: 0.5 }}
        prices={{ bull: 120, base: 100, bear: 80 }}
      />
    )
    expect(container.firstChild).toBeNull()
  })

  it('returns null when probabilities do not sum to ~1 (bad data guard)', () => {
    const { container } = render(
      <ScenarioBar
        probabilities={{ bull: 0.3, base: 0.3, bear: 0.3 }}  // sum = 0.9
        prices={{ bull: 120, base: 100, bear: 80 }}
      />
    )
    expect(container.firstChild).toBeNull()
  })

  it('regression pin — Phase 7.23l fix for "Bull 1 vs 99 Bear" bug', () => {
    // The old card did Math.round(probability_bull) on a 0.5 fraction,
    // rendering "Bull 1% | 99% Bear" on every card. New component takes
    // fractions + multiplies by 100 explicitly. Confirm with a 0.5 value
    // that we see 50%, not 1% or 0%.
    render(
      <ScenarioBar
        probabilities={{ bull: 0.5, base: 0.3, bear: 0.2 }}
        prices={{ bull: 150, base: 100, bear: 60 }}
      />
    )
    expect(screen.getByText('Bull 50%')).toBeInTheDocument()
    expect(screen.queryByText('Bull 1%')).not.toBeInTheDocument()
  })

  it('compact mode hides dollar row but keeps probability row', () => {
    render(
      <ScenarioBar
        probabilities={{ bull: 0.3, base: 0.5, bear: 0.2 }}
        prices={{ bull: 120, base: 100, bear: 80 }}
        compact
      />
    )
    expect(screen.getByText('Bull 30%')).toBeInTheDocument()
    // Dollar labels suppressed in compact
    expect(screen.queryByText('$120')).not.toBeInTheDocument()
    expect(screen.queryByText('$80')).not.toBeInTheDocument()
  })

  it('handles edge case: sub-$10 price gets 2 decimals (e.g., penny stocks)', () => {
    render(
      <ScenarioBar
        probabilities={{ bull: 0.3, base: 0.5, bear: 0.2 }}
        prices={{ bull: 9.5, base: 5.25, bear: 2.0 }}
      />
    )
    expect(screen.getByText('$9.50')).toBeInTheDocument()
    expect(screen.getByText('$5.25')).toBeInTheDocument()
    expect(screen.getByText('$2.00')).toBeInTheDocument()
  })
})
