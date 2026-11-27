import { describe, expect, it } from 'vitest'
import { parseSSE, readAnswer } from './stream.js'
import { STREAMS, sse, streamResponse } from './mock.js'
import { STAGE_NAMES } from './contract.js'

const frame = (event, payload) => `event: ${event}\ndata: ${JSON.stringify(payload)}\n\n`
const stage = (step) => frame('stage', { step, name: STAGE_NAMES[step - 1] })
const done = frame('done', { message_id: 1, latency_ms: 10, thread_id: 1 })
const refusal = frame('refusal', { reason: 'no data', would_need: 'a table' })

async function frames(text, chunks) {
  const out = []
  await parseSSE(streamResponse(text, { chunks }).body, (f) => out.push(f))
  return out
}

describe('parseSSE', () => {
  // Every frame of a real answer, with a multi-byte character in it, split
  // at every single byte offset: the frames must come out the same.
  it('gives the same frames however the bytes are split', async () => {
    const text = sse(STREAMS.sales).replace('ahead of North', 'ahead of North — by 36%')
    const whole = await frames(text, 1 << 20)
    const size = new TextEncoder().encode(text).length
    for (let cut = 1; cut < size; cut += 1) {
      expect(await frames(text, [cut])).toEqual(whole)
    }
    expect(await frames(text, 1)).toEqual(whole) // one byte at a time
  })

  it('accepts CRLF and CR line endings, even with the CRLF split across chunks', async () => {
    const crlf = 'event: stage\r\ndata: {"step":1,"name":"x"}\r\n\r\n'
    const text = crlf + crlf
    const whole = await frames(text, 1 << 20)
    expect(whole).toHaveLength(2)
    for (let cut = 1; cut < text.length; cut += 1) expect(await frames(text, [cut])).toEqual(whole)
    expect(await frames('event: a\rdata: 1\r\r', 1 << 20)).toEqual([{ event: 'a', data: '1' }])
  })

  it('ignores comments and joins multi-line data', async () => {
    expect(await frames(': keep-alive\n\nevent: e\ndata: a\ndata: b\n\n', 5)).toEqual([{ event: 'e', data: 'a\nb' }])
  })

  it('drops an unfinished frame at the very end, as SSE says', async () => {
    expect(await frames('event: e\ndata: 1\n\nevent: f\ndata: 2', 4)).toEqual([{ event: 'e', data: '1' }])
  })
})

describe('readAnswer (§10.6)', () => {
  it.each([
    ['sales', 'answer'],
    ['clarify', 'clarification'],
    ['destructive', 'blocked'],
    ['creds', 'blocked'],
    ['refuse', 'refusal'],
    ['failed', 'error'],
  ])('reads "%s" to its one outcome, %s, then done', async (name, type) => {
    const seen = []
    const { terminal, done: last } = await readAnswer(streamResponse(sse(STREAMS[name]), { chunks: 7 }), {
      onStage: (s) => seen.push(s.step),
    })
    expect(terminal.type).toBe(type)
    expect(last.latency_ms).toBeGreaterThan(0)
    expect(seen.at(-1)).toBe(12)
  })

  it('accepts an answer whose explanation is withheld, as "" or absent', async () => {
    for (const name of ['withheld', 'unexplained']) {
      const { terminal } = await readAnswer(streamResponse(sse(STREAMS[name])))
      expect(terminal.type).toBe('answer')
      expect(terminal.payload.explanation || null).toBeNull()
    }
  })

  const broken = [
    ['no done', stage(1) + refusal, /without done/],
    ['no outcome', stage(1) + done, /done arrived before any outcome/],
    ['two outcomes', stage(1) + refusal + refusal + done, /a second outcome/],
    ['a stage after the outcome', refusal + stage(12) + done, /stage arrived after/],
    ['an event after done', refusal + done + stage(1), /after done/],
    ['an unknown event', frame('progress', {}) + refusal + done, /unknown event "progress"/],
    ['bad JSON', 'event: refusal\ndata: {nope\n\n' + done, /not valid JSON/],
    ['a payload off the contract', frame('refusal', { reason: 'x' }) + done, /not in the expected format/],
    ['a smuggled SQL field', frame('blocked', { rule: 'r', layer: 2, sql: 'x' }) + done, /unexpected field/],
  ]

  it.each(broken)('reports a stream with %s as broken', async (_, text, message) => {
    await expect(readAnswer(streamResponse(text))).rejects.toMatchObject({ code: 'stream_broken', message })
  })

  it('gives up on a stream that goes silent', async () => {
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(stage(1)))
      },
    })
    const response = new Response(body, { headers: { 'content-type': 'text/event-stream' } })
    await expect(readAnswer(response, {}, { idleMs: 30 })).rejects.toMatchObject({ code: 'stream_idle' })
  })

  it('stops when the caller cancels', async () => {
    const controller = new AbortController()
    const body = new ReadableStream({
      start(c) {
        c.enqueue(new TextEncoder().encode(stage(1)))
      },
    })
    const reading = readAnswer(new Response(body), { onStage: () => controller.abort() }, { signal: controller.signal })
    await expect(reading).rejects.toMatchObject({ code: 'aborted' })
  })
})
