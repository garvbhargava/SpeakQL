/**
 * The failure states of Frontend Specification §13, as one type.
 *
 * The distinction this file exists to keep: a **refusal** is the system
 * working correctly and declining. It arrives as an event in the answer
 * stream (blocked, refusal, clarification) and gets a seal band. A
 * **failure** is the system not working. It arrives as an HTTP error with
 * the §10.7 envelope, or as the stream's `error` event, and gets a retry
 * strip. Showing them the same way trains people to ignore the refusals,
 * which are the ones carrying real information.
 *
 * The envelope (§10.7, with the two fields step 3 added for step 9's spec
 * update): {error: {code, message, rule?, layer?, retry_after?, live_value?}}.
 */

export class ApiError extends Error {
  /**
   * @param {object} init
   * @param {string} init.kind        one of KINDS below
   * @param {string} init.message     what the person reads
   * @param {string} [init.action]    the ONE action offered. Never two.
   * @param {number} [init.status]
   * @param {string} [init.code]      the server's stable snake_case code
   * @param {number} [init.retryAfter] seconds
   * @param {string} [init.rule]
   * @param {number} [init.layer]
   * @param {boolean} [init.hasLiveValue]
   * @param {*} [init.liveValue]      a 409's cell as it is now; may be null
   */
  constructor({ kind, message, action, status, code, retryAfter, rule, layer, hasLiveValue, liveValue }) {
    super(message)
    this.name = 'ApiError'
    this.kind = kind
    this.action = action ?? null
    this.status = status ?? null
    this.code = code ?? null
    this.retryAfter = retryAfter ?? null
    this.rule = rule ?? null
    this.layer = layer ?? null
    this.hasLiveValue = Boolean(hasLiveValue)
    this.liveValue = hasLiveValue ? liveValue : undefined
  }
}

export const KINDS = {
  OFFLINE: 'offline',
  TIMEOUT: 'timeout',
  RATE_LIMITED: 'rate_limited',
  SESSION_EXPIRED: 'session_expired',
  UNAVAILABLE: 'unavailable',
  SERVER: 'server',
  CONFLICT: 'conflict', // 409: the row moved; carries the live value
  REFUSED: 'refused', // any other 4xx: bad input, no grant, wrong code
  STREAM: 'stream', // the answer stream ended in an `error` event, or broke
}

/** Build the ApiError for a response the server did send. */
export function fromResponse(response, body) {
  const envelope = body && typeof body === 'object' && body.error ? body.error : null
  const message = envelope?.message || `The server returned ${response.status}.`
  const code = envelope?.code ?? null
  const retryAfter = envelope?.retry_after ?? seconds(response.headers.get('retry-after'))
  const common = {
    status: response.status,
    code,
    rule: envelope?.rule,
    layer: envelope?.layer,
  }

  if (response.status === 401)
    return new ApiError({
      ...common,
      kind: KINDS.SESSION_EXPIRED,
      message: 'Your session ended.',
      action: 'Sign in again',
    })

  if (response.status === 429)
    // No retry button: there is nothing to retry yet.
    return new ApiError({ ...common, kind: KINDS.RATE_LIMITED, message, retryAfter })

  if (response.status === 409)
    return new ApiError({
      ...common,
      kind: KINDS.CONFLICT,
      message,
      hasLiveValue: Boolean(envelope && 'live_value' in envelope),
      liveValue: envelope?.live_value,
    })

  if (response.status === 503)
    return new ApiError({ ...common, kind: KINDS.UNAVAILABLE, message, action: 'Try again', retryAfter })

  if (response.status >= 500)
    return new ApiError({
      ...common,
      kind: KINDS.SERVER,
      message: 'Something broke on our side, and it was logged.',
      action: 'Try again',
    })

  return new ApiError({ ...common, kind: KINDS.REFUSED, message })
}

/** The stream's own `error` event (§10.6): {code, message, retryable}. */
export function fromStreamEvent(payload) {
  return new ApiError({
    kind: KINDS.STREAM,
    code: payload.code,
    message: payload.message,
    action: payload.retryable ? 'Try again' : null,
  })
}

/** A stream that broke its own rules: no `done`, two outcomes, a malformed
 *  event. Stated, never guessed around. */
export function streamBroken(detail) {
  return new ApiError({
    kind: KINDS.STREAM,
    code: 'stream_broken',
    message: `The answer stream broke off: ${detail}.`,
    action: 'Try again',
  })
}

/** Build the ApiError for a request that never reached a server. */
export function fromTransport(cause) {
  if (typeof navigator !== 'undefined' && navigator.onLine === false)
    return new ApiError({
      kind: KINDS.OFFLINE,
      message: 'You are offline. Your question is saved.',
      action: 'Retry when back',
    })

  if (cause && cause.name === 'AbortError')
    return new ApiError({
      kind: KINDS.TIMEOUT,
      message: 'That request took too long and was stopped.',
      action: 'Try again',
    })

  return new ApiError({
    kind: KINDS.OFFLINE,
    message: 'The server could not be reached.',
    action: 'Try again',
  })
}

/** Retry-After is either a count of seconds or an HTTP date. */
function seconds(header) {
  if (!header) return null
  const n = Number(header)
  if (Number.isFinite(n)) return Math.max(0, Math.round(n))
  const when = Date.parse(header)
  if (Number.isNaN(when)) return null
  return Math.max(0, Math.round((when - Date.now()) / 1000))
}
