import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import SealBand, { formatMs, READOUT_NOTE } from './SealBand.jsx'
import Chip from './Chip.jsx'

describe('SealBand (§3.5, v6.1 A2–A4)', () => {
  it('shows route, confidence, the server time and the row count in Workbench', () => {
    render(
      <SealBand route="local" confidence={0.9412} showConfidence latencyMs={1412} rowCount={5} />,
    )
    const seal = screen.getByTestId('seal')
    expect(seal.textContent).toContain('local')
    expect(seal.textContent).toContain('confidence 0.94')
    expect(seal.textContent).toContain('1.4 s')
    expect(seal.textContent).toContain('5 rows')
  })

  it('reads "confidence n/a" when the server sent none (a Gemma answer)', () => {
    render(<SealBand tone="caution" route="fallback" confidence={null} showConfidence />)
    expect(screen.getByTestId('seal').textContent).toContain('confidence n/a')
  })

  it('carries no confidence at all in Readout, and says what it withheld', () => {
    render(<SealBand route="local" confidence={0.94} rowCount={1} note={READOUT_NOTE} />)
    const text = screen.getByTestId('seal').textContent
    expect(text).not.toContain('confidence')
    expect(text).toContain('Chart withheld · data shown in full')
    expect(text).toContain('1 row')
  })

  it('names the outcome as the mockup does, and tints the band only where it needs attention', () => {
    const labels = {
      answer: 'Answered',
      incomplete: 'Incomplete',
      caution: 'Low confidence',
      clarify: 'Clarification needed',
      blocked: 'Blocked',
      refusal: 'Cannot answer',
    }
    const tinted = { blocked: 'bg-seal-blocked', clarify: 'bg-seal-clarify', caution: 'bg-seal-caution', incomplete: 'bg-seal-caution' }
    for (const [tone, label] of Object.entries(labels)) {
      const { unmount } = render(<SealBand tone={tone} />)
      const seal = screen.getByTestId('seal')
      expect(seal.dataset.tone).toBe(tone)
      expect(screen.getByText(label)).toBeTruthy()
      expect(seal.className).toContain(tinted[tone] ?? 'bg-sunk')
      unmount()
    }
  })

  it('formats milliseconds the way a person reads them', () => {
    expect(formatMs(89)).toBe('89 ms')
    expect(formatMs(1412)).toBe('1.4 s')
  })
})

describe('Chip (§3.5)', () => {
  it('draws a dot for a status tone and none for neutral', () => {
    const { container, rerender } = render(<Chip tone="verified">ok</Chip>)
    expect(container.querySelectorAll('[aria-hidden="true"]').length).toBe(1)
    rerender(<Chip>plain</Chip>)
    expect(container.querySelectorAll('[aria-hidden="true"]').length).toBe(0)
  })

  it('is 10px mono with a 2px radius on the panel ground (mockup .chip)', () => {
    const { container } = render(<Chip tone="blocked">x</Chip>)
    const chip = container.firstChild.className
    expect(chip).toContain('text-meta')
    expect(chip).toContain('rounded-hair')
    expect(chip).toContain('bg-panel')
    expect(chip).toContain('border-tint-blocked')
  })

  it('falls back to neutral for an unknown tone', () => {
    const { container } = render(<Chip tone="nonsense">x</Chip>)
    expect(container.firstChild.className).toContain('text-ink2')
  })
})
