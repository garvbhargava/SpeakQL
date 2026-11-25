import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import App from '../App.jsx'
import { SessionProvider } from '../session/SessionContext.jsx'
import * as tokens from '../api/tokens.js'
import { ME, createMockFetch, jsonResponse } from '../api/mock.js'
import { findSql } from '../test/noSql.js'

function open(path, overrides = {}) {
  const fetchImpl = createMockFetch({ overrides, chunks: 11 })
  vi.stubGlobal('fetch', fetchImpl)
  tokens.write({ access_token: 'mock-access-token', refresh_token: 'mock-refresh-token' })
  render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <SessionProvider>
        <App />
      </SessionProvider>
    </MemoryRouter>,
  )
  return fetchImpl
}

afterEach(() => {
  vi.unstubAllGlobals()
  tokens.clear()
})

const CSV = new File(['region,units\nNorth,1\nSouth,2\n'], 'Q3 Shipments.csv', { type: 'text/csv' })

/** The preview and upload as the step 5 API answers them (§8.2, D10 gaps 13-14). */
function uploads(refused = null) {
  return {
    'POST /api/datasets/preview': ({ body }) => {
      const destination = body.get('destination') ? JSON.parse(body.get('destination')) : null
      return jsonResponse({
        columns: ['region', 'units'],
        inferred_types: ['text', 'bigint'],
        suggested_name: 'q3_shipments',
        warnings: [],
        row_count: 14208,
        created_object: destination
          ? `${destination.mode === 'new' ? destination.database_name : 'northwind_dw'}.${destination.table_name}`
          : null,
        refused: destination ? refused : null,
      })
    },
    'POST /api/datasets': () =>
      jsonResponse(
        {
          dataset: { id: 7, file_name: 'Q3 Shipments.csv', connection_id: 1, table: 'q3_shipments' },
          created_object: 'northwind_dw.q3_shipments',
          rows_loaded: 14208,
          type_report: [
            { column: 'region', original: 'region', data_type: 'text', renamed: false, fell_back_to_text: false },
            { column: 'units', original: 'units', data_type: 'bigint', renamed: false, fell_back_to_text: false },
          ],
          reindexed: true,
        },
        201,
      ),
  }
}

describe('Databases (§8, demo steps 2-5)', () => {
  it('is in an owner\'s navigation and lists the databases from the API', async () => {
    open('/databases')
    const rows = await screen.findByTestId('db-rows')
    expect(within(rows).getByText('northwind_dw')).toBeTruthy()
    expect(screen.getByRole('button', { name: /Databases/ }).getAttribute('aria-current')).toBe('page')
  })

  it('is not a member\'s screen: the guard sends them to Ask', async () => {
    open('/databases', {
      'GET /api/auth/me': () =>
        jsonResponse({ ...ME, person: { ...ME.person, id: 2, product_role: 'member' } }),
    })
    await screen.findByTestId('probes')
    expect(screen.queryByRole('button', { name: /Databases/ })).toBeNull()
  })

  it('registers an external database through the four checks, and shows the ones not reached', async () => {
    const fetchImpl = open('/databases', {
      'POST /api/connections': () =>
        jsonResponse({
          connection: null,
          checks: [
            { check: 'host', passed: false, detail: 'That host resolves to a private address' },
            { check: 'tls', passed: false, detail: 'not reached' },
            { check: 'query', passed: false, detail: 'not reached' },
            { check: 'privileges', passed: false, detail: 'not reached' },
          ],
        }),
    })
    await screen.findByTestId('db-rows')
    for (const [label, value] of [['Name', 'sales'], ['Host', '10.0.4.11'], ['Database', 'sales'], ['User', 'reader'], ['Password', 'x']])
      await userEvent.type(screen.getByLabelText(label), value)
    await userEvent.click(screen.getByRole('button', { name: 'Run the checks and connect' }))

    await screen.findByText(/Nothing was stored/)
    const states = within(screen.getByTestId('checks')).getAllByRole('listitem').map((li) => li.dataset.state)
    expect(states).toEqual(['failed', 'not-reached', 'not-reached', 'not-reached'])
    expect(screen.getByText('That host resolves to a private address')).toBeTruthy()
    const sent = fetchImpl.calls.find((c) => c.path === '/api/connections' && c.method === 'POST').body
    expect(sent).toEqual({ name: 'sales', host: '10.0.4.11', port: 5432, database: 'sales', user: 'reader', password: 'x' })
  })

  it('shows the rows and the final name before anything is created, then loads and offers to ask', async () => {
    const fetchImpl = open('/databases', uploads())
    await screen.findByTestId('db-rows')
    await userEvent.upload(screen.getByLabelText('File'), CSV)

    expect((await screen.findByTestId('file-read')).textContent).toMatch(/2 columns, 14,208 rows\. Nothing has been loaded yet/)
    expect((await screen.findByTestId('will-create', {}, { timeout: 2000 })).textContent).toBe(
      'Will create q3_shipments.q3_shipments',
    )
    expect(fetchImpl.calls.some((c) => c.path === '/api/datasets')).toBe(false)

    await userEvent.click(screen.getByRole('button', { name: 'Load 14,208 rows' }))
    await screen.findByText(/askable now/)
    const sent = fetchImpl.calls.find((c) => c.path === '/api/datasets').body
    expect(JSON.parse(sent.get('destination'))).toEqual({
      mode: 'new',
      database_name: 'q3_shipments',
      table_name: 'q3_shipments',
    })

    await userEvent.click(screen.getByRole('button', { name: 'Ask about it' }))
    await screen.findByTestId('probes')
    expect(findSql(document.body.textContent)).toEqual([])
  })

  it('an existing database: the name clash is refused up front and nothing can be loaded', async () => {
    open('/databases', uploads('northwind_dw already has a table called regions that was not created by an upload'))
    await screen.findByTestId('db-rows')
    await userEvent.upload(screen.getByLabelText('File'), CSV)
    await screen.findByTestId('file-read')
    await userEvent.click(screen.getByRole('button', { name: 'A table in an existing one' }))
    await userEvent.selectOptions(screen.getByLabelText('Existing database'), '1')
    const table = screen.getByLabelText('Table')
    await userEvent.clear(table)
    await userEvent.type(table, 'regions')

    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/not created by an upload/), { timeout: 2000 })
    expect(screen.getByRole('button', { name: /^Load/ }).disabled).toBe(true)
  })
})
