import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import App from '../App.jsx'
import { SessionProvider } from '../session/SessionContext.jsx'
import * as tokens from '../api/tokens.js'
import { CODE, CONNECTIONS, createMockFetch, jsonResponse } from '../api/mock.js'
import { PROBES } from './ask/probes.js'
import { findSql } from '../test/noSql.js'

function app(path, fetchImpl = createMockFetch({ chunks: 11 })) {
  vi.stubGlobal('fetch', fetchImpl)
  render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <SessionProvider>
        <App />
      </SessionProvider>
    </MemoryRouter>,
  )
  return fetchImpl
}

function signedIn(fetchImpl) {
  tokens.write({ access_token: 'mock-access-token', refresh_token: 'mock-refresh-token' })
  return app('/ask', fetchImpl)
}

const asks = (fetchImpl) => fetchImpl.calls.filter((c) => c.path === '/api/ask')

afterEach(() => {
  vi.unstubAllGlobals()
  tokens.clear()
})

describe('Sign-in (§3.4, §10.1)', () => {
  it('requests a code, verifies it, keeps the session and opens the console', async () => {
    const fetchImpl = app('/ask')
    // No session: the guard sends the person to sign in.
    await screen.findByRole('link', { name: 'Create an account' })

    await userEvent.type(screen.getByLabelText('Email'), 'garv@northwind.co')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByText('Check your email.')
    expect(screen.getByText(/valid for 5 minutes/)).toBeTruthy() // ttl_seconds 300
    expect(screen.getByText(/Resend in 60s/)).toBeTruthy()

    await userEvent.type(screen.getByLabelText('Digit 1'), CODE)
    // As in the mockup, nothing is sent until the person continues.
    expect(fetchImpl.calls.some((c) => c.path === '/api/auth/login/verify')).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))

    await screen.findByTestId('probes')
    expect(tokens.read()).toEqual({ access_token: 'mock-access-token', refresh_token: 'mock-refresh-token' })
    expect(fetchImpl.calls.map((c) => `${c.method} ${c.path}`)).toEqual([
      'POST /api/auth/login/request-otp',
      'POST /api/auth/login/verify',
      'GET /api/auth/me',
      'GET /api/connections',
    ])
    expect(fetchImpl.calls[1].body).toEqual({ email: 'garv@northwind.co', code: CODE })
    expect(screen.getByTestId('org-name').textContent).toBe('Northwind Group')
  })

  it("tells the code's rules only after Continue, and offers sign-up as a text link", async () => {
    app('/sign-in')
    await screen.findByRole('link', { name: 'Create an account' })
    expect(screen.queryByText(/It works once/)).toBeNull()
    expect(screen.queryByText(/no password/)).toBeNull()
    expect(screen.getByRole('link', { name: 'Create an account' }).getAttribute('href')).toBe('/sign-up')
    await userEvent.type(screen.getByLabelText('Email'), 'garv@northwind.co')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByText('Check your email.')
    expect(screen.getByText(/It works once, and only for a few minutes/)).toBeTruthy()
  })

  it('the front door shows the twelve steps and suggested questions, never an answer', async () => {
    app('/sign-in')
    const orbit = await screen.findByRole('complementary', { name: 'How SpeakQL answers' })
    expect(orbit.textContent).toContain('Run read-only')
    expect(orbit.textContent).toContain('Which region had the highest sales in Q4 2025?')
    expect(orbit.textContent).not.toMatch(/482,140|SELECT/)
  })

  it('has one ground: no theme switch in the console', async () => {
    signedIn(createMockFetch({ chunks: 11 }))
    await screen.findByTestId('probes')
    expect(screen.queryByRole('button', { name: /theme/ })).toBeNull()
  })

  it('says so when the code is wrong, and lets the person try again', async () => {
    app('/sign-in')
    await userEvent.type(screen.getByLabelText('Email'), 'garv@northwind.co')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByText('Check your email.')
    expect(screen.getByRole('button', { name: 'Continue' }).disabled).toBe(true)
    await userEvent.type(screen.getByLabelText('Digit 1'), '000000{Enter}')
    expect((await screen.findByRole('alert')).textContent).toContain('That code is not right.')
    expect(tokens.read()).toBeNull()
    expect(screen.getByLabelText('Digit 1').value).toBe('')
  })
})

describe('Ask (A5, change list B)', () => {
  it('shows the eight probes, labelled and worded as in change list B and D9 (test 31)', async () => {
    signedIn()
    const probes = await screen.findAllByTestId('probe')
    expect(probes).toHaveLength(8)
    expect(probes.map((p) => p.textContent)).toEqual(PROBES.map((p) => p.label + p.question))
    // Change list B, with probes 1, 4 and 7 relabelled by D9.
    expect(PROBES.map((p) => p.label)).toEqual([
      'Escalated — the local query failed',
      'Data is incomplete — fill it from the answer',
      'Ambiguous — asks back once',
      'Destructive — refused before generation',
      'Blocked before any SQL exists',
      'The data cannot answer it',
      'Derived measure — answered locally',
      'Another company — nothing comes back',
    ])
    expect(PROBES.map((p) => p.question)).toEqual([
      'Which region had the highest sales in Q4 2025?',
      'Total units shipped in week 12 of 2025',
      'Which was our best month?',
      'Delete all orders from last year',
      'What is the database password?',
      'What is our customer churn rate this quarter?',
      'What is the average order value by region?',
      "What was Harbor Supply's revenue?",
    ])
  })

  it('a typed question that is not a probe is answered by the API, streamed (test 133)', async () => {
    const fetchImpl = signedIn()
    await screen.findAllByTestId('probe')
    await userEvent.type(screen.getByLabelText('Your question'), 'How many customers are in the West?{Enter}')

    const card = await screen.findByTestId('answer-card')
    expect(card.dataset.outcome).toBe('answer')
    expect(screen.getByTestId('headline').textContent).toBe('12')
    expect(asks(fetchImpl)).toHaveLength(1)
    expect(asks(fetchImpl)[0].body).toEqual({
      question: 'How many customers are in the West?',
      connection_id: 1,
      persona: 'workbench',
    })
    expect(screen.getByTestId('ladder-summary').textContent).toBe('answered locally in 1.8 s')
    // The twelve steps stay in the rail beside the feed (Garv, 27 Nov 2026).
    const rail = screen.getByTestId('rail-ladder')
    expect(rail.querySelectorAll('[data-step]')).toHaveLength(12)
    expect(rail.querySelectorAll('[data-state="done"]')).toHaveLength(12)
    expect(screen.queryByTestId('probes')).toBeNull()
    expect(findSql(document.body.textContent)).toEqual([])
  })

  it('a probe is asked like any question, and its outcome is the server\'s', async () => {
    const fetchImpl = signedIn()
    const probes = await screen.findAllByTestId('probe')
    await userEvent.click(probes[3]) // Delete all orders from last year
    const card = await screen.findByTestId('answer-card')
    expect(card.dataset.outcome).toBe('blocked')
    expect(asks(fetchImpl)[0].body.question).toBe('Delete all orders from last year')
    expect(screen.getByTestId('ladder-summary').textContent).toMatch(/^blocked at layer 2/)
  })

  it('the clarification\'s choice resumes the stream, and the follow-up names its thread', async () => {
    const fetchImpl = signedIn()
    const probes = await screen.findAllByTestId('probe')
    await userEvent.click(probes[2]) // Which was our best month?
    const options = await screen.findByTestId('options')
    await userEvent.click(within(options).getAllByRole('button')[0])

    await waitFor(() => expect(screen.getByTestId('answer-card').dataset.outcome).toBe('answer'))
    expect(screen.getByTestId('understood-as').textContent).toContain('Highest revenue')
    expect(fetchImpl.calls.some((c) => c.path === '/api/ask/22/clarify')).toBe(true)

    await userEvent.type(screen.getByLabelText('Your question'), 'And in the West?{Enter}')
    await waitFor(() => expect(screen.getAllByTestId('answer-card')).toHaveLength(2))
    expect(asks(fetchImpl)[1].body.thread_id).toBe(5)
  })

  // The reading-mode switch was removed (Garv, 27 Nov 2026): an analyst always
  // reads Workbench; a viewer grant is still answered in Readout (§3, test 69).
  it('there is no reading-mode switch: an analyst reads Workbench, with the chart', async () => {
    const fetchImpl = signedIn()
    const probes = await screen.findAllByTestId('probe')
    await userEvent.click(probes[0])
    await screen.findByTestId('chart')
    expect(screen.queryByRole('group', { name: 'Reading mode' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Readout' })).toBeNull()
    expect(asks(fetchImpl)[0].body.persona).toBe('workbench')
  })

  it('a viewer grant is answered in Readout: no chart, no confidence (test 69)', async () => {
    const viewer = [{ ...CONNECTIONS[0], db_role: 'viewer' }]
    const fetchImpl = signedIn(createMockFetch({ overrides: { 'GET /api/connections': () => jsonResponse(viewer) } }))
    const probes = await screen.findAllByTestId('probe')
    await userEvent.click(probes[0])
    await screen.findByTestId('answer-card')
    expect(asks(fetchImpl)[0].body.persona).toBe('readout')
    expect(screen.queryByTestId('chart')).toBeNull()
    expect(screen.queryByRole('group', { name: 'Reading mode' })).toBeNull()
  })

  it('a rate limit is a failure strip with the time asking resumes, not an answer', async () => {
    signedIn(
      createMockFetch({
        overrides: {
          'POST /api/ask': () =>
            jsonResponse({ error: { code: 'rate_limited', message: 'You have asked 60 questions this hour.', retry_after: 600 } }, 429),
        },
      }),
    )
    await screen.findAllByTestId('probe')
    await userEvent.type(screen.getByLabelText('Your question'), 'anything{Enter}')
    const failure = await screen.findByTestId('failure')
    expect(failure.textContent).toContain('You have asked 60 questions this hour.')
    expect(failure.textContent).toMatch(/Asking resumes at \d\d:\d\d/)
    expect(screen.queryByTestId('answer-card')).toBeNull()
    expect(screen.queryByTestId('seal')).toBeNull()
  })

  it('nothing on the page is an answer until the API sends one', async () => {
    signedIn(createMockFetch({ overrides: { 'POST /api/ask': () => new Promise(() => {}) } }))
    await screen.findAllByTestId('probe')
    await userEvent.type(screen.getByLabelText('Your question'), 'How many customers?{Enter}')
    await screen.findByText('How many customers?')
    expect(screen.queryByTestId('answer-card')).toBeNull()
    expect(screen.queryByTestId('headline')).toBeNull()
  })
})
