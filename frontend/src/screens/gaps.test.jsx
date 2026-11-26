import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import App from '../App.jsx'
import { SessionProvider } from '../session/SessionContext.jsx'
import * as tokens from '../api/tokens.js'
import { CONNECTIONS, ME, STREAMS, createMockFetch, jsonResponse, sse, streamResponse } from '../api/mock.js'

const MEMBER = { ...ME, person: { ...ME.person, id: 2, email: 'dhruv@northwind.co', product_role: 'member' } }

function schema(readOnly = false) {
  return jsonResponse({
    tables: [{ name: 'shipments', columns: [], is_public: true, editable: !readOnly, primary_key: 'shipment_id',
      read_only: readOnly, not_editable_because: readOnly ? 'read_only' : null }],
  })
}

/** Ask about week 12 and get the step 5 incomplete answer (D10 gap 1). */
async function openGaps(overrides = {}) {
  const fetchImpl = createMockFetch({
    chunks: 64,
    overrides: {
      'POST /api/ask': () => streamResponse(sse(STREAMS.gapsStep5)),
      'GET /api/schema/1': () => schema(),
      ...overrides,
    },
  })
  vi.stubGlobal('fetch', fetchImpl)
  tokens.write({ access_token: 'mock-access-token', refresh_token: 'mock-refresh-token' })
  render(
    <MemoryRouter initialEntries={['/ask']} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <SessionProvider>
        <App />
      </SessionProvider>
    </MemoryRouter>,
  )
  await screen.findAllByTestId('probe')
  await userEvent.type(screen.getByLabelText('Your question'), 'How many units shipped in week 12 of 2025?{Enter}')
  return { fetchImpl, gaps: await screen.findByTestId('gaps') }
}

const asks = (f) => f.calls.filter((c) => c.path === '/api/ask')
const corrections = (f) => f.calls.filter((c) => c.path === '/api/rows/correct')

async function fill(gaps, key, value, note) {
  await userEvent.type(within(gaps).getByLabelText(`Value for shipment_id ${key}`), value)
  await userEvent.type(within(gaps).getByLabelText(`Note for shipment_id ${key}`), note)
}

afterEach(() => {
  vi.unstubAllGlobals()
  tokens.clear()
})

describe('Filling gaps from an answer (§7, demo steps 15, 16, 19)', () => {
  it('marks the rows left out, with the member\'s own pending value in purple', async () => {
    const { gaps } = await openGaps()
    expect(within(gaps).getByText('3 rows')).toBeTruthy()
    expect(within(gaps).getByTestId('pending-cell').textContent).toMatch(/203includes your pending value/)
    expect(within(gaps).getAllByTestId('fill')).toHaveLength(2)
  })

  it('an owner\'s value writes at once, the answer is asked again, and a moved cell refuses Undo (test 136)', async () => {
    const { fetchImpl, gaps } = await openGaps({
      'POST /api/rows/correct': () =>
        jsonResponse({ row: { shipment_id: 84117, units: 120 }, mode: 'applied', edit_id: 41, recalculated: true }),
      'POST /api/rows/undo': () =>
        jsonResponse({ error: { code: 'moved', message: 'this cell has changed since the correction.', live_value: '150' } }, 409),
    })
    const save = within(gaps).getAllByRole('button', { name: 'Save to the table' })[0]
    expect(save.disabled).toBe(true)
    await fill(gaps, 84117, '120', 'manifest says 120')
    expect(save.disabled).toBe(false)
    await userEvent.click(save)

    expect((await screen.findByTestId('correction')).textContent).toMatch(/Saved units = 120 for shipment_id 84117/)
    expect(corrections(fetchImpl)[0].body).toEqual({
      connection_id: 1, table: 'shipments', pk_column: 'shipment_id', pk_value: 84117,
      column: 'units', value: '120', note: 'manifest says 120',
    })
    expect(asks(fetchImpl)).toHaveLength(2) // recalculated by asking again (D10)

    await userEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect((await screen.findByRole('alert')).textContent).toMatch(/It now holds 150/)
  })

  it('a member\'s value is pending and waits for the owner', async () => {
    const { gaps } = await openGaps({
      'GET /api/auth/me': () => jsonResponse(MEMBER),
      'POST /api/rows/correct': () =>
        jsonResponse({ row: { shipment_id: 84117, units: '120' }, mode: 'pending', merge_id: 9, recalculated: true }),
    })
    await fill(gaps, 84117, '120', 'from the manifest')
    await userEvent.click(within(gaps).getAllByRole('button', { name: 'Propose this value' })[0])
    expect((await screen.findByTestId('correction')).textContent).toMatch(/pending, waiting for the owner/)
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull()
  })

  it('an external database marks the gaps but cannot fill them (C4, test 134)', async () => {
    const { gaps } = await openGaps({
      'GET /api/connections': () => jsonResponse([{ ...CONNECTIONS[0], origin: 'external', editable: false }]),
    })
    expect(within(gaps).getByTestId('external-strip')).toBeTruthy()
    expect(within(gaps).queryAllByTestId('fill')).toHaveLength(0)
  })

  it('a table the owner marked read-only cannot be filled (C3)', async () => {
    const { gaps } = await openGaps({ 'GET /api/schema/1': () => schema(true) })
    await within(gaps).findByTestId('read-only-strip')
    expect(within(gaps).queryAllByTestId('fill')).toHaveLength(0)
  })
})
