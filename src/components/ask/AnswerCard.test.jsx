import { describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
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

/** The rows behind an answer are closed by default; open them. */
function showRows() {
  fireEvent.click(screen.getByRole('button', { name: /^Show the rows/ }))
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

  it('answer, Workbench: the number, a chart, the explanation, the confidence and every row (A2, test 128)', () => {
    const { text } = card('sales')
    expect(screen.getByTestId('headline').textContent).toBe('2 rows')
    expect(screen.getByTestId('chart').dataset.chart).toBe('bar')
    expect(screen.getByTestId('chart').querySelectorAll('rect')).toHaveLength(2)
    expect(screen.getByTestId('explanation').textContent).toContain('West had the highest sales')
    expect(text()).toMatch(/Confidence\s*0\.91/)
    expect(text()).toContain('1.8 s') // done.latency_ms (A3)
    showRows()
    const rows = within(screen.getByTestId('rows')).getAllByRole('row')
    expect(rows).toHaveLength(3) // the header and both rows
    expect(text()).toContain('482,140')
    expect(text()).toContain('355,200')
  })

  it('hides the rows by default, and shows them after "Show the rows"', () => {
    card('sales')
    expect(screen.queryByTestId('rows')).toBeNull()
    const toggle = screen.getByRole('button', { name: 'Show the rows (2 rows)' })
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(toggle)
    expect(within(screen.getByTestId('rows')).getAllByRole('row')).toHaveLength(3)
    expect(toggle.textContent).toBe('Hide the rows')
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    fireEvent.click(toggle)
    expect(screen.queryByTestId('rows')).toBeNull()
  })

  it('answer, Readout: no chart and no confidence, not one row fewer (A2, tests 63, 127)', () => {
    const { text } = card('sales', 'readout')
    expect(screen.queryByTestId('chart')).toBeNull()
    expect(text()).not.toMatch(/confidence/i)
    expect(text()).toContain('Chart withheld · data shown in full')
    showRows()
    expect(within(screen.getByTestId('rows')).getAllByRole('row')).toHaveLength(3)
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

  it('marks the low-confidence number "Assumption made", and only that one (mockup)', () => {
    const { unmount } = card('lowconf')
    expect(screen.getByTestId('assumption-chip').textContent).toBe('Assumption made')
    unmount()
    card('sales')
    expect(screen.queryByTestId('assumption-chip')).toBeNull()
  })

  it('right-aligns the heading of a column of numbers (mockup)', () => {
    card('sales')
    showRows()
    const heads = within(screen.getByTestId('rows')).getAllByRole('columnheader')
    expect(heads[0].className).toContain('text-left') // region_name
    expect(heads[1].className).toContain('text-right') // total_sales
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
    showRows()
    expect(text()).toContain('No rows came back.')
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
  const answerWith = (rows, extra = {}) => ({
    terminal: {
      type: 'answer',
      payload: {
        headline: rows.length === 1 ? 'no value' : `${rows.length} rows`,
        rows,
        truncated: false,
        explanation: '',
        seal: {
          route: 'local', confidence: 0.99, escalated: false, latency_ms: 2100,
          row_count: rows.length, used_pending: false, truncated: false,
        },
        ...extra,
      },
    },
    done: { message_id: 30, latency_ms: 2100, thread_id: 5 },
  })

  it('shows an empty total as a muted dash, not a gap to fill', () => {
    const { terminal, done } = answerWith([{ total_amount: null }])
    render(<AnswerCard terminal={terminal} done={done} persona="workbench" />)
    showRows()
    expect(screen.queryByTestId('gap')).toBeNull()
    expect(screen.getByTestId('empty').textContent).toBe('—')
  })

  it('marks a gap only in the column an incomplete answer is short of', () => {
    const { terminal, done } = answerWith(
      [
        { shipment_id: 84117, carrier: null, units: null },
        { shipment_id: 84119, carrier: 'Redline', units: 241 },
      ],
      { incomplete: { excluded_rows: 1, column: 'shipments.units' } },
    )
    render(<AnswerCard terminal={terminal} done={done} persona="workbench" />)
    showRows()
    expect(screen.getAllByTestId('gap')).toHaveLength(1) // units, row 84117
    expect(screen.getAllByTestId('empty')).toHaveLength(1) // carrier, row 84117
  })

  it('shows numbers and dates for reading, from the data as sent', () => {
    const { terminal, done } = answerWith([
      { month: '2025-06-01T00:00:00+00:00', total_amount: 691965.72, orders: 1083 },
      { month: '2025-04-01T00:00:00+00:00', total_amount: 188.5, orders: 12 },
    ])
    render(<AnswerCard terminal={terminal} done={done} persona="readout" />)
    showRows()
    const cells = within(screen.getByTestId('rows')).getAllByRole('cell').map((c) => c.textContent)
    expect(cells).toEqual(['2025-06-01', '691,965.72', '1,083', '2025-04-01', '188.50', '12'])
    expect(terminal.payload.rows[1].total_amount).toBe(188.5) // the data is unchanged
  })

  it('leaves a year column ungrouped in the table and on the chart', () => {
    const rows = [
      { year: 2025, quarter: 4, target_amount: 482140 },
      { year: 2026, quarter: 1, target_amount: 355200 },
    ]
    const { terminal, done } = answerWith(rows)
    render(<AnswerCard terminal={terminal} done={done} persona="readout" />)
    showRows()
    const cells = within(screen.getByTestId('rows')).getAllByRole('cell').map((c) => c.textContent)
    expect(cells).toEqual(['2025', '4', '482,140', '2026', '1', '355,200'])
    cleanup()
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
