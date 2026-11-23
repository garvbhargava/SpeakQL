/**
 * The one place a request leaves this application.
 *
 * Everything above it calls `api.something()`. Nothing above it knows about
 * headers, tokens, retries or status codes.
 *
 * Three behaviours are worth naming, because they would otherwise be
 * reimplemented per screen:
 *
 * 1. **The 401 refresh is attempted once, silently** (§10.7). If it works the
 *    original request is replayed and no screen learns it happened. If it
 *    fails the session is cleared and a SESSION_EXPIRED error is thrown.
 *    The refresh returns only a new access token (§10.1); the refresh token
 *    the person already holds is kept.
 *
 * 2. **Every request is bounded** until the server answers. A fetch with no
 *    timeout is a hang with good manners. The answer stream is bounded the
 *    same way until it opens; after that, its reader owns the timing.
 *
 * 3. **The answer stream is opened here too** (`openStream`), so it gets the
 *    same headers, the same refresh and the same error envelope as every
 *    other request, and returns the open Response for the stream reader.
 */

import * as errors from './errors.js'
import * as tokens from './tokens.js'

// Where the API lives: http://localhost:8000 while developing, empty (the
// same origin) on Full-Stack. Step 4a, item 3.
const BASE = (import.meta.env?.VITE_API_BASE ?? '').replace(/\/$/, '')

// Longer than the backend's own 10-second statement timeout, so a query that
// the server stops reports the server's message rather than ours.
const DEFAULT_TIMEOUT_MS = 30_000

let refreshing = null // one refresh in flight at a time, shared by all callers
let onSessionLost = () => {}

/** The session provider registers here so a dead session reaches it once. */
export function whenSessionLost(handler) {
  onSessionLost = handler
}

export async function request(method, path, options = {}) {
  const response = await authorised(method, path, options)
  return unwrap(response)
}

/**
 * POST and return the open Response of an SSE stream (§10.6). Anything
 * decided before the stream opens (a malformed body, no session, no grant,
 * a rate limit) comes back as a plain HTTP error and is thrown here as an
 * ApiError, exactly like any other request.
 */
export async function openStream(path, body, { signal } = {}) {
  const response = await authorised('POST', path, { body, signal, accept: 'text/event-stream' })
  if (!response.ok) throw errors.fromResponse(response, await readJson(response))
  if (!response.body) throw errors.streamBroken('the response had no body')
  return response
}

async function authorised(method, path, { body, auth = true, timeout, signal, accept, retryOn401 = true } = {}) {
  const response = await send(method, path, { body, auth, timeout, signal, accept })

  if (response.status === 401 && auth && retryOn401) {
    const renewed = await refresh()
    const replay = renewed ? await send(method, path, { body, auth, timeout, signal, accept }) : null
    // Refreshed once; a second 401 means the session really is over.
    if (replay && replay.status !== 401) return replay
    tokens.clear()
    onSessionLost()
    throw errors.fromResponse(replay ?? response, null)
  }
  return response
}

async function send(method, path, { body, auth, timeout = DEFAULT_TIMEOUT_MS, signal, accept }) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)

  // A caller that can cancel (the Ask screen, when the person leaves or asks
  // again) passes its own signal; both must be able to stop the request.
  if (signal) {
    if (signal.aborted) controller.abort()
    else signal.addEventListener('abort', () => controller.abort(), { once: true })
  }

  const headers = { Accept: accept ?? 'application/json' }
  const multipart = typeof FormData !== 'undefined' && body instanceof FormData
  if (body !== undefined && !multipart) headers['Content-Type'] = 'application/json'
  if (auth) {
    const session = tokens.read()
    if (session?.access_token) headers.Authorization = `Bearer ${session.access_token}`
  }

  try {
    return await fetch(BASE + path, {
      method,
      headers,
      body: body === undefined ? undefined : multipart ? body : JSON.stringify(body),
      signal: controller.signal,
    })
  } catch (cause) {
    throw errors.fromTransport(cause)
  } finally {
    // Cleared once the server has answered: a stream's body is read after
    // this, under the caller's signal only.
    clearTimeout(timer)
  }
}

async function readJson(response) {
  const type = response.headers.get('content-type') || ''
  if (!type.includes('application/json')) return null
  try {
    return await response.json()
  } catch {
    return null
  }
}

async function unwrap(response) {
  if (response.status === 204) return null
  const body = await readJson(response)
  if (!response.ok) throw errors.fromResponse(response, body)
  return body
}

/** One refresh at a time. Five screens hitting a dead token must not queue
 *  five refreshes, each invalidating the last. */
function refresh() {
  if (refreshing) return refreshing

  const session = tokens.read()
  if (!session?.refresh_token) return Promise.resolve(false)

  const attempt = (async () => {
    try {
      const response = await send('POST', '/api/auth/refresh', {
        body: { refresh_token: session.refresh_token },
        auth: false,
        timeout: 10_000,
      })
      if (!response.ok) return false
      const renewed = await response.json() // {access_token} (§10.1)
      if (!renewed?.access_token) return false
      tokens.write({ ...session, access_token: renewed.access_token })
      return true
    } catch {
      return false
    }
  })()

  // Every caller already waiting holds this promise and sees its answer; a
  // request that arrives after it settles starts a fresh refresh rather than
  // reusing a stale result.
  refreshing = attempt
  attempt.then(() => {
    if (refreshing === attempt) refreshing = null
  })
  return attempt
}

export const get = (path, options) => request('GET', path, options)
export const post = (path, body, options) => request('POST', path, { ...options, body })
export const del = (path, options) => request('DELETE', path, options)
