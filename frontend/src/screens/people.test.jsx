import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import App from '../App.jsx'
import { SessionProvider } from '../session/SessionContext.jsx'
import * as tokens from '../api/tokens.js'
import { PERSON, createMockFetch, jsonResponse } from '../api/mock.js'

const DHRUV = { id: 2, email: 'dhruv@northwind.co', product_role: 'member', state: 'active' }
const KRITANT = { id: 3, email: 'kritant@northwind.co', product_role: 'member', state: 'pending' }

/** The step 5 API as the People screen reads it (§10.2). */
function org() {
  let readOnly = false
  return {
    'GET /api/org/people': () =>
      jsonResponse([
        { person: PERSON, product_role: 'owner', state: 'active', grants: [] },
        {
          person: DHRUV,
          product_role: 'member',
          state: 'active',
          grants: [{ id: 11, person_id: 2, connection_id: 1, connection_name: 'northwind_dw', db_role: 'viewer' }],
        },
        { person: KRITANT, product_role: 'member', state: 'pending', grants: [] },
      ]),
    'GET /api/org/access': () =>
      jsonResponse({
        people: [PERSON, DHRUV, KRITANT],
        connections: [{ id: 1, name: 'northwind_dw' }],
        grid: [['analyst'], ['viewer'], [null]],
      }),
    'POST /api/org/invitations': ({ body }) =>
      jsonResponse({ invitation: { id: 5, email: body.email, grants: body.grants }, expires_at: '2026-12-02T09:00:00+00:00' }),
    'POST /api/org/people/3/approve': () => jsonResponse({ person: { ...KRITANT, state: 'active' } }),
    'POST /api/org/grants': ({ body }) =>
      jsonResponse({ grant: { id: 12, ...body, connection_name: 'northwind_dw' } }),
    'DELETE /api/org/grants/11': () => jsonResponse(null, 204),
    'GET /api/schema/1': () =>
      jsonResponse({
        tables: [
          { name: 'shipments', columns: [], is_public: true, editable: !readOnly, primary_key: 'shipment_id',
            read_only: readOnly, not_editable_because: readOnly ? 'read_only' : null },
          { name: 'notes', columns: [], is_public: true, editable: false, primary_key: null,
            read_only: false, not_editable_because: 'no_primary_key' },
        ],
      }),
    'POST /api/org/tables/readonly': ({ body }) => {
      readOnly = body.read_only
      return jsonResponse({ table: body.table, editable: !readOnly })
    },
  }
}

function open() {
  const fetchImpl = createMockFetch({ overrides: org(), chunks: 11 })
  vi.stubGlobal('fetch', fetchImpl)
  tokens.write({ access_token: 'mock-access-token', refresh_token: 'mock-refresh-token' })
  render(
    <MemoryRouter initialEntries={['/people']} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <SessionProvider>
        <App />
      </SessionProvider>
    </MemoryRouter>,
  )
  return fetchImpl
}

const sent = (fetchImpl, method, path) => fetchImpl.calls.filter((c) => c.method === method && c.path === path)

afterEach(() => {
  vi.unstubAllGlobals()
  tokens.clear()
})

describe('People and access (§3, §10.2, demo step 6)', () => {
  it('shows each person\'s role on each database, the owner on every one', async () => {
    open()
    const grid = await screen.findByTestId('access-grid')
    expect(within(grid).getByText('every database')).toBeTruthy()
    expect(screen.getByLabelText('dhruv@northwind.co on northwind_dw').value).toBe('viewer')
  })

  it('approves a pending signup', async () => {
    const fetchImpl = open()
    const pending = await screen.findByTestId('pending')
    await userEvent.click(within(pending).getByRole('button', { name: 'Approve' }))
    await screen.findByText('Approved kritant@northwind.co.')
    expect(sent(fetchImpl, 'POST', '/api/org/people/3/approve')).toHaveLength(1)
  })

  it('changing a role revokes the old grant by its id and grants the new one', async () => {
    const fetchImpl = open()
    await userEvent.selectOptions(await screen.findByLabelText('dhruv@northwind.co on northwind_dw'), 'analyst')
    await screen.findByText('Granted analyst.')
    expect(sent(fetchImpl, 'DELETE', '/api/org/grants/11')).toHaveLength(1)
    expect(sent(fetchImpl, 'POST', '/api/org/grants')[0].body).toEqual({ person_id: 2, connection_id: 1, db_role: 'analyst' })
  })

  it('sends an invitation with the grants chosen for it', async () => {
    const fetchImpl = open()
    await screen.findByTestId('access-grid')
    await userEvent.type(screen.getByLabelText('Email'), 'new@northwind.co')
    await userEvent.selectOptions(screen.getByLabelText('Invite to northwind_dw'), 'viewer')
    await userEvent.click(screen.getByRole('button', { name: 'Send the invitation' }))
    await screen.findByText(/Invitation sent to new@northwind.co/)
    expect(sent(fetchImpl, 'POST', '/api/org/invitations')[0].body).toEqual({
      email: 'new@northwind.co',
      grants: [{ connection_id: 1, db_role: 'viewer' }],
    })
  })

  it('marks a table read-only and opens it again; a table with no key has no switch (test 135)', async () => {
    const fetchImpl = open()
    const tables = await screen.findByTestId('tables')
    await waitFor(() => expect(within(tables).getByText('shipments')).toBeTruthy())
    expect(within(tables).getByText(/no primary key/)).toBeTruthy()
    expect(within(tables).getAllByRole('button')).toHaveLength(1)

    await userEvent.click(within(tables).getByRole('button', { name: 'Mark read-only' }))
    await within(tables).findByRole('button', { name: 'Open for corrections' })
    expect(sent(fetchImpl, 'POST', '/api/org/tables/readonly')[0].body).toEqual({
      connection_id: 1,
      table: 'shipments',
      read_only: true,
    })
  })
})
