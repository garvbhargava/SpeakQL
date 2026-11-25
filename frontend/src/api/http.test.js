import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { get, openStream, whenSessionLost } from './http.js'
import { KINDS } from './errors.js'
import * as tokens from './tokens.js'
import { jsonResponse, sse, streamResponse, STREAMS } from './mock.js'

const envelope = (code, message, extra = {}) => ({ error: { code, message, ...extra } })

describe('http.js (§10.7)', () => {
  let lost

  beforeEach(() => {
    tokens.write({ access_token: 'old', refresh_token: 'keep-me' })
    lost = vi.fn()
    whenSessionLost(lost)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    tokens.clear()
  })

  it('refreshes once on a 401, keeps the refresh token, and replays the request', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(envelope('unauthenticated', 'expired'), 401))
      .mockResolvedValueOnce(jsonResponse({ access_token: 'new' }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(get('/api/org')).resolves.toEqual({ ok: true })
    expect(fetchMock.mock.calls[1][0]).toMatch(/\/api\/auth\/refresh$/)
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ refresh_token: 'keep-me' })
    expect(fetchMock.mock.calls[2][1].headers.Authorization).toBe('Bearer new')
    expect(tokens.read()).toEqual({ access_token: 'new', refresh_token: 'keep-me' })
    expect(lost).not.toHaveBeenCalled()
  })

  it('ends the session when the refresh fails, and says so', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(envelope('unauthenticated', 'expired'), 401))
        .mockResolvedValueOnce(jsonResponse(envelope('unauthenticated', 'refresh expired'), 401)),
    )
    await expect(get('/api/org')).rejects.toMatchObject({ kind: KINDS.SESSION_EXPIRED, status: 401 })
    expect(tokens.read()).toBeNull()
    expect(lost).toHaveBeenCalledTimes(1)
  })

  it('refreshes only once: a second 401 after a good refresh ends the session', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(envelope('unauthenticated', 'expired'), 401))
      .mockResolvedValueOnce(jsonResponse({ access_token: 'new' }))
      .mockResolvedValueOnce(jsonResponse(envelope('unauthenticated', 'account gone'), 401))
    vi.stubGlobal('fetch', fetchMock)
    await expect(get('/api/org')).rejects.toMatchObject({ kind: KINDS.SESSION_EXPIRED })
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(tokens.read()).toBeNull()
    expect(lost).toHaveBeenCalledTimes(1)
  })

  it('reads the envelope: code, message and retry_after on a 429', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse(envelope('rate_limited', 'Too many questions this hour.', { retry_after: 600 }), 429)),
    )
    await expect(get('/api/org')).rejects.toMatchObject({
      kind: KINDS.RATE_LIMITED,
      code: 'rate_limited',
      message: 'Too many questions this hour.',
      retryAfter: 600,
    })
  })

  it('carries a 409 live value, even when the live value is null', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(envelope('stale', 'moved', { live_value: null }), 409)))
    const error = await get('/api/merges').catch((e) => e)
    expect(error.kind).toBe(KINDS.CONFLICT)
    expect(error.hasLiveValue).toBe(true)
    expect(error.liveValue).toBeNull()
  })

  it('names the rule and layer of a 422', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse(envelope('rejected', 'refused', { rule: 'primary key', layer: 4 }), 422)),
    )
    await expect(get('/api/rows/correct')).rejects.toMatchObject({ kind: KINDS.REFUSED, rule: 'primary key', layer: 4 })
  })

  it('reports an unreachable server as offline, not as a crash', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(get('/api/org')).rejects.toMatchObject({ kind: KINDS.OFFLINE })
  })

  it('opens a stream, and throws the envelope when the server refuses before it opens', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(streamResponse(sse(STREAMS.plain))))
    const response = await openStream('/api/ask', { question: 'q', connection_id: 1, persona: 'workbench' })
    expect(response.ok).toBe(true)

    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(jsonResponse(envelope('forbidden', 'No grant on that database.'), 403)))
    await expect(openStream('/api/ask', {})).rejects.toMatchObject({
      kind: KINDS.REFUSED,
      status: 403,
      message: 'No grant on that database.',
    })
  })
})
