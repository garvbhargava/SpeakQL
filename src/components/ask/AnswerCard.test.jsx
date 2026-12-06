import { describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import AnswerCard, { sealOf } from './AnswerCard.jsx'
import { SealFacts } from './Ladder.jsx'
import Chart from './Chart.jsx'
import { STREAMS } from '../../api/mock.js'
import { explanationOf, outcomeOf } from '../../screens/ask/answer.js'
import { findSql } from '../../test/noSql.js'

/** The terminal event and `done` of a mock stream. */
function ended(name) {
  const events = STREAMS[name]
  const [type, payload] = events.find(([e]) => !['stage', 'done'].includes(e))
  const done = events.find(([e]) => e === 'done')[1]
  return { terminal: { type, payload }, done }
}

function card(name, persona = 'workbench', props = {}) {
  const { terminal, done } = ended(name)
  // The seal now sits under the pipeline in the rail (Garv, 27 Nov 2026);
  // drawn beside the card here so each outcome is still checked with its seal.
  const view = render(
    <>
      <AnswerCard terminal={terminal} done={done} persona={persona} {...props} />
      <SealFacts {...sealOf(terminal, done, persona)} />
    </>,
  )
  return { ...view, terminal, done, text: () => view.container.textContent }
}

const OUTCOMES = [
  ['sales', 'answer'],
  ['lowconf', 'lowconf'],
  ['gaps', 'incomplete'],
  ['destructive', 'blocked'],
  ['clarify', 'clarification'],
  ['refuse', 'refusal'],
]

describe('AnswerCard: the six outcomes of §4.4', () => {
  it.each(OUTCOMES)('"%s" renders as %s, with its seal and no SQL, in both modes', (name, outcome) => {
    for (const persona of ['workbench', 'readout']) {
      const { container, unmount } = card(name, persona)
      expect(container.querySelector('[data-outcome]').dataset.outcome).toBe(outcome)
      expect(screen.getByTestId('seal')).toBeTruthy()
      expect(findSql(container.textContent)).toEqual([])
      unmount()
    }
  })

  it('answer, Workbench: the number, a chart, the explanation and the confidence (A2, test 128)', () => {
    const { text } = card('sales')
    expect(screen.getByTestId('headline').textContent).toBe('2 rows')
    expect(screen.getByTestId('chart').dataset.chart).toBe('bar')
    expect(screen.getByTestId('chart').querySelectorAll('rect')).toHaveLength(2)
    expect(screen.getByTestId('explanation').textContent).toContain('West had the highest sales')
    expect(text()).toMatch(/Confidence\s*0\.91/)
    expect(text()).toContain('1.8 s') // done.latency_ms (A3)
    expect(text()).toContain('482,140') // on the chart's bars
    expect(text()).toContain('355,200')
  })

  it('renders no rows table and no "Show the rows" link, in either mode', () => {
    for (const name of ['sales', 'gaps', 'crossorg']) {
      for (const persona of ['workbench', 'readout']) {
        const { container, unmount } = card(name, persona)
        expect(screen.queryByTestId('rows')).toBeNull()
        expect(screen.queryByRole('button', { name: /show the rows|hide the rows/i })).toBeNull()
        expect(container.textContent).not.toContain('The rows behind this answer')
        unmount()
      }
    }
  })

  it('answer, Readout: no chart and no confidence (A2, tests 63, 127)', () => {
    const { text } = card('sales', 'readout')
    expect(screen.queryByTestId('chart')).toBeNull()
    expect(text()).not.toMatch(/confidence/i)
    expect(text()).toContain('Chart withheld · data shown in full')
    expect(screen.getByTestId('explanation')).toBeTruthy()
  })

  it('switching mode brings the chart and the confidence back without asking again (test 65)', () => {
    const { terminal, done } = ended('sales')
    const { rerender, container } = render(<AnswerCard terminal={terminal} done={done} persona="readout" />)
    expect(screen.queryByTestId('chart')).toBeNull()
    rerender(<AnswerCard terminal={terminal} done={done} persona="workbench" />)
    expect(screen.getByTestId('chart')).toBeTruthy()
    expect(container.textContent).not.toMatch(/confidence/i) // the confidence lives in the rail's seal
    expect(sealOf(terminal, done, 'workbench').showConfidence).toBe(true)
    expect(sealOf(terminal, done, 'readout').showConfidence).toBe(false)
  })

  it('low confidence: the amber strip and "confidence n/a", exactly when seal.escalated (A4, test 44)', () => {
    const { text, unmount } = card('lowconf')
    expect(screen.getByTestId('low-confidence')).toBeTruthy()
    expect(text()).toMatch(/Confidence\s*n\/a/)
    expect(text()).toContain('fallback')
    expect(screen.getByTestId('seal').dataset.tone).toBe('caution')
    unmount()

    // The same answer with escalated false: no strip.
    const { terminal, done } = ended('lowconf')
    const calm = { ...terminal, payload: { ...terminal.payload, seal: { ...terminal.payload.seal, escalated: false } } }
    render(<AnswerCard terminal={calm} done={done} persona="workbench" />)
    expect(screen.queryByTestId('low-confidence')).toBeNull()
  })

  it('marks the low-confidence number "Written by Gemma", and only that one', () => {
    const { unmount } = card('lowconf')
    expect(screen.getByTestId('assumption-chip').textContent).toBe('Written by Gemma')
    unmount()
    card('sales')
    expect(screen.queryByTestId('assumption-chip')).toBeNull()
  })

  it('says layer 3 would have refused a write too, and only for a write', () => {
    const { unmount } = card('destructive')
    expect(screen.getByTestId('layer-3-note').textContent).toContain('speakql_ro holds no DELETE privilege')
    unmount()
    card('creds')
    expect(screen.queryByTestId('layer-3-note')).toBeNull()
  })

  it('asks "Was this right?" under a refusal, as under an answer', () => {
    card('refuse')
    expect(screen.getByText('Was this right?')).toBeTruthy()
  })

  it('never shows the amber strip on a confident answer', () => {
    card('sales')
    expect(screen.queryByTestId('low-confidence')).toBeNull()
  })

  it('incomplete: the number marked short, and how many rows were excluded (test 45)', () => {
    const { text } = card('gaps')
    expect(screen.getByTestId('headline').textContent).toBe('1,083')
    expect(text()).not.toContain('short —') // no side note by the number (Garv, 27 Nov 2026)
    expect(screen.getByTestId('incomplete').textContent).toContain('units')
    expect(screen.getByTestId('seal').dataset.tone).toBe('incomplete')
  })

  it('blocked at layer 2: the rule, "DELETE refused", layer 2 marked, no statement (test 40)', () => {
    const { text } = card('destructive')
    expect(text()).toContain('only a single read-only query may run')
    expect(screen.getByTestId('statement-kind').textContent).toBe('DELETE refused')
    const layer = screen.getByTestId('layers').querySelector('[data-layer="2"]')
    expect(layer.dataset.state).toBe('caught')
    expect(screen.getByTestId('layers').querySelector('[data-layer="1"]').dataset.state).toBe('passed')
  })

  it('blocked at layer 1: layer 1 marked, no kind of statement, nothing generated (test 41)', () => {
    const { text } = card('creds')
    expect(screen.queryByTestId('statement-kind')).toBeNull()
    expect(screen.getByTestId('layers').querySelector('[data-layer="1"]').dataset.state).toBe('caught')
    expect(text()).toContain('before anything was generated')
  })

  it('clarification: the readings, no number, and the choice goes back to the stream', async () => {
    const onChoose = vi.fn()
    card('clarify', 'workbench', { onChoose })
    expect(screen.queryByTestId('headline')).toBeNull()
    const options = within(screen.getByTestId('options')).getAllByRole('button')
    expect(options.map((b) => b.textContent)).toEqual([
      expect.stringContaining('Highest revenue'),
      expect.stringContaining('Fastest growth'),
      expect.stringContaining('Best margin'),
    ])
    await userEvent.click(options[1])
    expect(onChoose).toHaveBeenCalledWith(expect.objectContaining({ id: '2', label: 'Fastest growth' }))
  })

  it('refusal: the reason and what data would be needed', () => {
    card('refuse')
    expect(screen.getByTestId('reason').textContent).toContain('churn cannot be computed')
    expect(screen.getByTestId('would-need').textContent).toContain('started and stopped buying')
  })

  it('another company: nothing comes back, and nothing confirms it exists (test 42)', () => {
    const { text } = card('crossorg')
    expect(screen.getByTestId('headline').textContent).toBe('0 rows')
    expect(text()).not.toMatch(/Harbor/)
  })

  it('renders nothing for an explanation withheld as "" or left out', () => {
    for (const name of ['withheld', 'unexplained']) {
      const { unmount, container } = card(name)
      expect(screen.queryByTestId('explanation')).toBeNull()
      expect(container.querySelectorAll('p')).toHaveLength(0)
      expect(screen.getByTestId('headline').textContent).toBe('12')
      unmount()
    }
  })
})

describe('display of real answers (step f)', () => {
  it('leaves a year column ungrouped on the chart', () => {
    const rows = [
      { year: 2025, quarter: 4, target_amount: 482140 },
      { year: 2026, quarter: 1, target_amount: 355200 },
    ]
    render(<Chart chart={{ chart: 'bar', label_column: 'year', value_column: 'target_amount', reason: '' }} rows={rows} />)
    expect(screen.getByTestId('chart').textContent).toContain('2025')
    expect(screen.getByTestId('chart').textContent).not.toContain('2,025')
  })

  it('draws a line only with two points or more', () => {
    const chart = { chart: 'line', label_column: 'month', value_column: 'total_amount', reason: 'a date and a number' }
    const { unmount } = render(<Chart chart={chart} rows={[{ month: '2025-06-01T00:00:00+00:00', total_amount: 691965.72 }]} />)
    expect(screen.queryByTestId('chart')).toBeNull()
    unmount()
    render(
      <Chart
        chart={chart}
        rows={[
          { month: '2025-05-01T00:00:00+00:00', total_amount: 600000.5 },
          { month: '2025-06-01T00:00:00+00:00', total_amount: 691965.72 },
        ]}
      />,
    )
    const svg = screen.getByTestId('chart')
    expect(svg.dataset.chart).toBe('line')
    expect(svg.textContent).toContain('2025-05-01') // the axis reads the date alone
    expect(svg.textContent).toContain('691,965.72')
  })
})

describe('reading an answer', () => {
  it('treats "", whitespace, null and absent as no explanation', () => {
    expect(explanationOf({ explanation: '' })).toBeNull()
    expect(explanationOf({ explanation: '   ' })).toBeNull()
    expect(explanationOf({ explanation: null })).toBeNull()
    expect(explanationOf({})).toBeNull()
    expect(explanationOf({ explanation: 'West led.' })).toBe('West led.')
  })

  it('names the outcome from the event alone', () => {
    expect(outcomeOf(ended('lowconf').terminal)).toBe('lowconf')
    expect(outcomeOf(ended('gaps').terminal)).toBe('incomplete')
    expect(outcomeOf(ended('failed').terminal)).toBe('error')
  })
})
