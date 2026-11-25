import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import useAnswerStream from './useAnswerStream.js'
import * as tokens from '../api/tokens.js'
import { KINDS } from '../api/errors.js'
import { PROBES } from '../screens/ask/probes.js'
import { STREAMS, createMockFetch, jsonResponse, sse, streamResponse } from '../api/mock.js'

const probe = (key) => PROBES.find((p) => p.key === key).question
const ask = (question) => ({ question, connectionId: 1, persona: 'workbench' })

async function asked(question, fetchImpl = createMockFetch({ chunks: 9 })) {
  vi.stubGlobal('fetch', fetchImpl)
  const hook = renderHook(() => useAnswerStream())
  await act(() => hook.result.current.start(ask(question)))
  await waitFor(() => expect(['done', 'failed']).toContain(hook.result.current.state.status))
  return { ...hook, fetchImpl }
}

describe('useAnswerStream (§10.6)', () => {
  beforeEach(() => tokens.write({ access_token: 'mock-access-token', refresh_token: 'mock-refresh-token' }))
  afterEach(() => {
    vi.unstubAllGlobals()
    tokens.clear()
  })

  it('answer: every step done, the server time kept', async () => {
    const { result, fetchImpl } = await asked(probe('sales'))
    const { state } = result.current
    expect(state.status).toBe('done')
    expect(state.terminal.type).toBe('answer')
    expect(state.terminal.payload.rows[0]).toEqual({ region_name: 'West', total_sales: 482140 })
    expect(state.steps.every((s) => s === 'done')).toBe(true)
    expect(state.done).toEqual({ message_id: 21, latency_ms: 1840, thread_id: 5 })
    expect(fetchImpl.calls[0]).toMatchObject({
      method: 'POST',
      path: '/api/ask',
      body: { question: probe('sales'), connection_id: 1, persona: 'workbench' },
    })
  })

  it('answer without an explanation, sent as "": still an answer', async () => {
    const fetchImpl = createMockFetch({
      overrides: { 'POST /api/ask': () => streamResponse(sse(STREAMS.withheld)) },
    })
    const { result } = await asked('How many customers are there?', fetchImpl)
    expect(result.current.state.terminal.type).toBe('answer')
    expect(result.current.state.terminal.payload.explanation).toBe('')
  })

  it('low confidence: the answer carries seal.escalated', async () => {
    const { result } = await asked(probe('lowconf'))
    expect(result.current.state.terminal.payload.seal).toMatchObject({ escalated: true, confidence: null, route: 'fallback' })
  })

  it('incomplete: the answer carries how many rows were excluded', async () => {
    const { result } = await asked(probe('gaps'))
    expect(result.current.state.terminal.payload.incomplete).toEqual({ excluded_rows: 3, column: 'units' })
  })

  it('blocked at layer 2: the validation step is marked where it stopped', async () => {
    const { result } = await asked(probe('destructive'))
    const { state } = result.current
    expect(state.terminal).toEqual({
      type: 'blocked',
      payload: { rule: 'only a single read-only query may run', layer: 2, statement_kind: 'DELETE' },
    })
    expect(state.steps[7]).toBe('failed') // the last step reached before 12
    expect(state.steps[8]).toBe('pending') // nothing ran
    expect(state.steps[11]).toBe('done')
  })

  it('blocked at layer 1: no generation step at all (test 41)', async () => {
    const { result } = await asked(probe('creds'))
    const { state } = result.current
    expect(state.terminal.payload).toEqual({ rule: 'the question asks for credentials', layer: 1 })
    expect(state.steps[1]).toBe('failed')
    expect(state.steps.slice(2, 11).every((s) => s === 'pending')).toBe(true)
  })

  it('refusal: the reason and what data would be needed', async () => {
    const { result } = await asked(probe('refuse'))
    expect(result.current.state.terminal.type).toBe('refusal')
    expect(result.current.state.terminal.payload.would_need).toBeTruthy()
  })

  it('error event: a failure, with the step marked and a retry', async () => {
    const fetchImpl = createMockFetch({ overrides: { 'POST /api/ask': () => streamResponse(sse(STREAMS.failed)) } })
    const { result } = await asked('How many customers are there?', fetchImpl)
    const { state } = result.current
    expect(state.status).toBe('failed')
    expect(state.error).toMatchObject({ kind: KINDS.STREAM, code: 'connection_unavailable', action: 'Try again' })
    expect(state.steps[8]).toBe('failed')
    expect(state.done.message_id).toBe(28)
  })

  it('clarification: the choice resumes the same turn at step 6 (C5)', async () => {
    const { result, fetchImpl } = await asked(probe('clarify'))
    expect(result.current.state.terminal.type).toBe('clarification')
    const option = result.current.state.terminal.payload.options[0]

    await act(() => result.current.choose(option))
    await waitFor(() => expect(result.current.state.status).toBe('done'))

    expect(fetchImpl.calls[1]).toMatchObject({
      method: 'POST',
      path: '/api/ask/22/clarify',
      body: { clarification_id: 41, option_id: '1' },
    })
    const { state } = result.current
    expect(state.terminal.type).toBe('answer')
    expect(state.choice).toEqual(option)
    expect(state.clarification.clarification_id).toBe(41)
    expect(state.steps.every((s) => s === 'done')).toBe(true)
  })

  it('a refusal before the stream opens (429) is a failure with the wait', async () => {
    const fetchImpl = createMockFetch({
      overrides: {
        'POST /api/ask': () =>
          jsonResponse({ error: { code: 'rate_limited', message: 'Too many questions this hour.', retry_after: 600 } }, 429),
      },
    })
    const { result } = await asked('anything', fetchImpl)
    expect(result.current.state.error).toMatchObject({ kind: KINDS.RATE_LIMITED, retryAfter: 600 })
  })

  it('an expired token is refreshed once and the question still answered', async () => {
    let first = true
    const base = createMockFetch()
    const fetchImpl = createMockFetch({
      overrides: {
        'POST /api/ask': (call) => {
          if (first) {
            first = false
            return jsonResponse({ error: { code: 'unauthenticated', message: 'expired' } }, 401)
          }
          return base('/api/ask', { method: 'POST', body: JSON.stringify(call.body), headers: call.headers })
        },
      },
    })
    const { result } = await asked('How many customers are there?', fetchImpl)
    expect(result.current.state.terminal.type).toBe('answer')
    expect(fetchImpl.calls.map((c) => c.path)).toEqual(['/api/ask', '/api/auth/refresh', '/api/ask'])
  })

  it('cancels the stream when the screen goes away, and reports nothing after', async () => {
    let signal
    let push
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url, init) => {
        signal = init.signal
        const body = new ReadableStream({
          start(c) {
            push = (t) => c.enqueue(new TextEncoder().encode(t))
          },
        })
        return new Response(body, { headers: { 'content-type': 'text/event-stream' } })
      }),
    )
    const hook = renderHook(() => useAnswerStream())
    act(() => {
      hook.result.current.start(ask('anything'))
    })
    await waitFor(() => expect(hook.result.current.state.status).toBe('streaming'))
    push('event: stage\ndata: {"step":1,"name":"Checking what you can see"}\n\n')
    await waitFor(() => expect(hook.result.current.state.current).toBe(1))
    const before = hook.result.current.state
    hook.unmount()
    expect(signal.aborted).toBe(true)
    expect(before.status).toBe('streaming')
  })

  it('asking again cancels the first question', async () => {
    vi.stubGlobal('fetch', createMockFetch())
    const hook = renderHook(() => useAnswerStream())
    act(() => {
      hook.result.current.start(ask(probe('sales')))
    })
    await act(() => hook.result.current.start(ask(probe('refuse'))))
    await waitFor(() => expect(hook.result.current.state.status).toBe('done'))
    expect(hook.result.current.state.terminal.type).toBe('refusal')
  })
})
