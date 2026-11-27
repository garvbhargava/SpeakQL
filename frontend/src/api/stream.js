/**
 * The reader for the answer stream (§10.6): one `stage` event per pipeline
 * step reached, then exactly one terminal event (answer, clarification,
 * blocked, refusal or error), then `done`, always last.
 *
 * EventSource cannot send a POST, so the stream is read from fetch's
 * ReadableStream (step 4a, item 3). This file does two jobs, kept apart:
 *
 *   parseSSE    bytes → {event, data} frames. A frame, a line, even one UTF-8
 *               character can be split across network chunks; nothing here
 *               assumes otherwise.
 *   readAnswer  frames → the §10.6 protocol. Every payload is checked
 *               against contract.js; a stream that breaks the rules (two
 *               outcomes, no `done`, a malformed event) is reported as
 *               broken, never guessed around.
 */

import { STREAM_EVENTS, TERMINAL_EVENTS, check } from './contract.js'
import { ApiError, KINDS, streamBroken } from './errors.js'

// How long the stream may go silent before the reader gives up. Between two
// stage events the slowest step is the generator through Gemma; this is a
// client-side bound on a hung connection, not a measured figure.
export const IDLE_TIMEOUT_MS = 60_000

/**
 * Parse Server-Sent Events from a byte stream.
 * @param {ReadableStream<Uint8Array>} body
 * @param {(frame: {event: string, data: string}) => void} onFrame
 */
export async function parseSSE(body, onFrame, { signal, idleMs = IDLE_TIMEOUT_MS } = {}) {
  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let timedOut = false
  let timer = null

  const cancel = () => reader.cancel().catch(() => {})
  const arm = () => {
    clearTimeout(timer)
    timer = setTimeout(() => {
      timedOut = true
      cancel()
    }, idleMs)
  }
  const onAbort = () => cancel()
  signal?.addEventListener('abort', onAbort, { once: true })

  try {
    arm()
    for (;;) {
      const { value, done } = await reader.read()
      if (signal?.aborted) throw abortError()
      if (timedOut) throw idleError()
      if (done) break
      arm()
      buffer += decoder.decode(value, { stream: true })
      buffer = dispatch(buffer, onFrame, false)
    }
    buffer += decoder.decode()
    dispatch(buffer, onFrame, true)
  } catch (cause) {
    cancel() // whatever went wrong, the connection is not left open
    if (signal?.aborted) throw abortError()
    if (timedOut) throw idleError()
    if (cause instanceof ApiError) throw cause
    throw streamBroken('the connection was lost')
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', onAbort)
  }
}

/** Dispatch every complete frame in `buffer`; return what is left over. */
function dispatch(buffer, onFrame, final) {
  // CRLF, LF and CR all end a line (the SSE rule). A CR at the very end may
  // be the first half of a CRLF still in the next chunk, so it waits.
  let text = buffer
  let held = ''
  if (!final && text.endsWith('\r')) {
    held = '\r'
    text = text.slice(0, -1)
  }
  text = text.replace(/\r\n?/g, '\n')

  const blocks = text.split('\n\n')
  // The last piece is incomplete unless the stream has ended; an event with
  // no blank line after it at the very end is discarded, as SSE says.
  const rest = blocks.pop()
  for (const block of blocks) {
    const frame = parseBlock(block)
    if (frame) onFrame(frame)
  }
  return final ? '' : rest + held
}

function parseBlock(block) {
  let event = 'message'
  const data = []
  for (const line of block.split('\n')) {
    if (line === '' || line.startsWith(':')) continue // a comment or keep-alive
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    let value = colon === -1 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') event = value
    else if (field === 'data') data.push(value)
  }
  if (!data.length) return null
  return { event, data: data.join('\n') }
}

/**
 * Read one answer stream to its end, enforcing §10.6.
 *
 * @param {Response} response  the open response from api.ask.stream / clarify
 * @param {object} handlers
 * @param {(stage: {step:number, name:string}) => void} [handlers.onStage]
 * @param {(type: string, payload: object) => void} [handlers.onTerminal]
 * @returns {Promise<{terminal: {type: string, payload: object}, done: object}>}
 */
export async function readAnswer(response, { onStage, onTerminal } = {}, options = {}) {
  let terminal = null
  let done = null

  await parseSSE(
    response.body,
    ({ event, data }) => {
      if (done) throw streamBroken(`an event arrived after done (${event})`)

      const shape = STREAM_EVENTS[event]
      if (!shape) throw streamBroken(`an unknown event "${event}"`)

      let payload
      try {
        payload = JSON.parse(data)
      } catch {
        throw streamBroken(`the ${event} event was not valid JSON`)
      }
      const problems = check(shape, payload, event)
      if (problems.length) throw streamBroken(`the ${event} event was not in the expected format (${problems[0]})`)

      if (event === 'stage') {
        if (terminal) throw streamBroken('a stage arrived after the outcome')
        onStage?.(payload)
      } else if (TERMINAL_EVENTS.includes(event)) {
        if (terminal) throw streamBroken(`a second outcome (${event} after ${terminal.type})`)
        terminal = { type: event, payload }
        onTerminal?.(event, payload)
      } else if (event === 'done') {
        if (!terminal) throw streamBroken('done arrived before any outcome')
        done = payload
      }
    },
    options,
  )

  if (!terminal) throw streamBroken('it ended before any outcome')
  if (!done) throw streamBroken('it ended without done')
  return { terminal, done }
}

function abortError() {
  return new ApiError({ kind: KINDS.TIMEOUT, code: 'aborted', message: 'The question was cancelled.' })
}

function idleError() {
  return new ApiError({
    kind: KINDS.TIMEOUT,
    code: 'stream_idle',
    message: 'The answer stopped arriving and was abandoned.',
    action: 'Try again',
  })
}
