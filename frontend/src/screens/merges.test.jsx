import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import App from '../App.jsx'
import { SessionProvider } from '../session/SessionContext.jsx'
import * as tokens from '../api/tokens.js'
import { ME, createMockFetch, jsonResponse } from '../api/mock.js'

const item = (over) => ({
  id: 1, table: 'shipments', row_key: 'shipment_id=84120', before: null, proposed: '203', live: null,
  note: 'from the manifest', member: { id: 2, email: 'dhruv@northwind.co' }, state: 'open',
  raised_at: '2026-11-24T10:00:00+00:00', column: 'units', pk_column: 'shipment_id', pk_value: '84120',
  connection_id: 1, connection_name: 'northwind_dw', reason: null, decided_at: null, ...over,
})

function open(merges, overrides = {}, me = ME) {
  const fetchImpl = createMockFetch({
    chunks: 11,
    overrides: { 'GET /api/merges': () => jsonResponse(merges), 'GET /api/auth/me': () => jsonResponse(me), ...overrides },
  })
  vi.stubGlobal('fetch', fetchImpl)
  tokens.write({ access_token: 'mock-access-token', refresh_token: 'mock-refresh-token' })
  render(
    <MemoryRouter initialEntries={['/merges']} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <SessionProvider>
        <App />
      </SessionProvider>
    </MemoryRouter>,
  )
  return fetchImpl
}

const resolves = (f) => f.calls.filter((c) => /\/api\/merges\/\d+\/resolve$/.test(c.path))

afterEach(() => {
  vi.unstubAllGlobals()
  tokens.clear()
})

describe('Merge requests (§7.4, §10.5, demo steps 18 and 20)', () => {
  it('approves an open request', async () => {
    const fetchImpl = open([item()], {
      'POST /api/merges/1/resolve': () => jsonResponse({ state: 'merged', live_value: null }),
    })
    const merge = await screen.findByTestId('merge')
    expect(within(merge).getByTestId('values').textContent).toBe('WasemptyProposed203Is nowempty')
    await userEvent.click(within(merge).getByRole('button', { name: 'Approve' }))
    await screen.findByText(/Merged: the value is in the real table/)
    expect(resolves(fetchImpl)[0].body).toEqual({ decision: 'approve' })
  })

  it('a row that moved goes stale on approval: 409, the live value, nothing written', async () => {
    open([item()], {
      'POST /api/merges/1/resolve': () =>
        jsonResponse({ error: { code: 'stale', message: 'This row changed.', live_value: '210' } }, 409),
    })
    await userEvent.click(within(await screen.findByTestId('merge')).getByRole('button', { name: 'Approve' }))
    expect((await screen.findByRole('status')).textContent).toMatch(/Stale: the row moved, so nothing was written\. It now holds 210/)
  })

  it('a stale request shows was, proposed and is now; Apply anyway sends the value shown (D16)', async () => {
    const fetchImpl = open([item({ id: 4, state: 'stale', before: '100', proposed: '203', live: '210' })], {
      'POST /api/merges/4/resolve': () => jsonResponse({ state: 'merged', live_value: null }),
    })
    const merge = await screen.findByTestId('merge')
    expect(merge.dataset.state).toBe('stale')
    expect(within(merge).getByTestId('values').textContent).toBe('Was100Proposed203Is now210')
    expect(within(merge).queryByRole('button', { name: 'Approve' })).toBeNull()
    await userEvent.click(within(merge).getByRole('button', { name: 'Apply anyway' }))
    await screen.findByText(/Merged/)
    expect(resolves(fetchImpl)[0].body).toEqual({ decision: 'apply_anyway', live_value: '210' })
  })

  it('rejects with the reason the member is told', async () => {
    const fetchImpl = open([item()], {
      'POST /api/merges/1/resolve': () => jsonResponse({ state: 'rejected', live_value: null }),
    })
    const merge = await screen.findByTestId('merge')
    await userEvent.type(within(merge).getByLabelText('Reason for rejecting shipment_id=84120'), 'the manifest says 198')
    await userEvent.click(within(merge).getByRole('button', { name: 'Reject' }))
    await screen.findByText(/Rejected\. The member is told why/)
    expect(resolves(fetchImpl)[0].body).toEqual({ decision: 'reject', reason: 'the manifest says 198' })
  })

  it('a member sees their own requests and why one was rejected, with no buttons', async () => {
    open(
      [item({ state: 'rejected', reason: 'the manifest says 198', decided_at: '2026-11-24T12:00:00+00:00' })],
      {},
      { ...ME, person: { ...ME.person, id: 2, email: 'dhruv@northwind.co', product_role: 'member' } },
    )
    const decided = await screen.findByTestId('decided')
    expect(within(decided).getByText('Rejected because: the manifest says 198')).toBeTruthy()
    expect(within(decided).queryAllByRole('button')).toHaveLength(0)
    expect(screen.getByText('Nothing waiting.')).toBeTruthy()
  })
})
