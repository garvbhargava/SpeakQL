import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import App from '../App.jsx'
import { SessionProvider } from '../session/SessionContext.jsx'
import * as tokens from '../api/tokens.js'
import { CODE, INVITE_TOKEN, SIGNUP, createMockFetch } from '../api/mock.js'

function app(path) {
  const fetchImpl = createMockFetch({ chunks: 11 })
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

const said = (fetchImpl, path) => fetchImpl.calls.filter((c) => c.path === path)

async function giveEmail(address) {
  await userEvent.type(await screen.findByLabelText('Email'), address)
  await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
}

async function giveCode() {
  await screen.findByText('Check your email.')
  await userEvent.type(screen.getByLabelText('Digit 1'), CODE)
  await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
}

afterEach(() => {
  vi.unstubAllGlobals()
  tokens.clear()
})

describe('Sign-up (§3.4, §10.1; demo steps 1 and 7)', () => {
  it('a new company domain: the one question, then owner (demo step 1)', async () => {
    const fetchImpl = app('/sign-up')
    await screen.findByText('Create your account.')
    await giveEmail(SIGNUP.newOwner)

    // The question, asked once, before the code is spent.
    await screen.findByText('trellisfoods.io')
    await userEvent.click(screen.getByRole('button', { name: /I am setting SpeakQL up for my company/ }))
    expect(screen.getByText(/creates the organisation and makes you its owner/)).toBeTruthy()
    await giveCode()

    await screen.findByTestId('org-name')
    expect(screen.getByTestId('org-name').textContent).toBe('Trellisfoods')
    expect(said(fetchImpl, '/api/auth/signup')[0].body).toEqual({ email: SIGNUP.newOwner })
    expect(said(fetchImpl, '/api/auth/verify')[0].body).toEqual({
      email: SIGNUP.newOwner,
      code: CODE,
      role_choice: 'setting_up',
    })
    expect(tokens.read()).toEqual({ access_token: 'mock-access-token', refresh_token: 'mock-refresh-token' })
  })

  it('"I was invited by a colleague" on a new domain is a dead end, stated, and nothing is sent', async () => {
    const fetchImpl = app('/sign-up')
    await giveEmail(SIGNUP.newOwner)
    await userEvent.click(await screen.findByRole('button', { name: /I was invited by a colleague/ }))
    expect(screen.getByText('A dead end, by construction.')).toBeTruthy()
    expect(said(fetchImpl, '/api/auth/verify')).toHaveLength(0)
    await userEvent.click(screen.getByRole('button', { name: 'Back to the question' }))
    expect(screen.getByRole('button', { name: /I am setting SpeakQL up/ })).toBeTruthy()
  })

  it('a registered domain: no question, a member who waits for approval (demo step 7)', async () => {
    const fetchImpl = app('/sign-up')
    await giveEmail(SIGNUP.joiner)
    await screen.findByText('Check your email.')
    expect(screen.queryByText(/is here yet/)).toBeNull()
    expect(screen.getByText(/asks to join Northwind Group as a member\. Its owner approves you/)).toBeTruthy()
    await giveCode()

    const waiting = await screen.findByTestId('waiting')
    expect(waiting.textContent).toContain('Waiting for Northwind Group to let you in.')
    expect(said(fetchImpl, '/api/auth/verify')[0].body).toEqual({ email: SIGNUP.joiner, code: CODE })
    // A pending account may read /me and nothing else, so nothing else is asked.
    expect(said(fetchImpl, '/api/connections')).toHaveLength(0)

    await userEvent.click(screen.getByRole('button', { name: 'Check again' }))
    await screen.findByText('Still waiting. Nothing has changed yet.')
    expect(said(fetchImpl, '/api/auth/me').length).toBeGreaterThan(1)

    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    await screen.findByText('Ask your warehouse a question in plain English.')
  })

  it('a personal address: a workspace of its own, said before the code', async () => {
    app('/sign-up')
    await giveEmail(SIGNUP.personal)
    await screen.findByText(/is a personal address, so it gets a workspace of its own/)
    await giveCode()
    expect((await screen.findByTestId('org-name')).textContent).toBe('priya@gmail.com')
  })

  it('an invitation link: the token fixes everything, and the grants are named (/join)', async () => {
    const fetchImpl = app(`/join?token=${INVITE_TOKEN}`)
    await screen.findByText('Accept your invitation.')
    await giveEmail(SIGNUP.invited)
    await screen.findByText(
      /joins Northwind Group as a member, with access to 2 databases \(analyst on 1, viewer on 1\)/,
    )
    await giveCode()
    await screen.findByTestId('org-name')
    expect(said(fetchImpl, '/api/auth/signup')[0].body).toEqual({ email: SIGNUP.invited, invite_token: INVITE_TOKEN })
    expect(said(fetchImpl, '/api/auth/verify')[0].body).toEqual({ email: SIGNUP.invited, code: CODE })
  })

  it('an invitation link with no token says so', async () => {
    app('/join')
    expect(await screen.findByText('This link has no invitation in it.')).toBeTruthy()
  })

  it('an address that already has an account is sent to sign in', async () => {
    app('/sign-up')
    await giveEmail(SIGNUP.existing)
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('this address already has an account; sign in instead')
    await userEvent.click(within(alert).getByRole('link', { name: 'Sign in' }))
    await screen.findByText('Ask your warehouse a question in plain English.')
  })

  it('sign-in and sign-up point at each other', async () => {
    app('/sign-in')
    await userEvent.click(await screen.findByRole('link', { name: 'Create an account' }))
    await screen.findByText('Create your account.')
    await userEvent.click(screen.getAllByRole('link', { name: 'Sign in' })[0])
    await waitFor(() => expect(screen.getByText('Ask your warehouse a question in plain English.')).toBeTruthy())
  })
})
