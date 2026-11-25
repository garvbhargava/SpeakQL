import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import * as contract from './contract.js'
import { ROUTES, STREAM_EVENTS, check } from './contract.js'
import * as live from './live.js'
import * as tokens from './tokens.js'
import { ERROR_SAMPLES, RESPONSES, STREAMS, jsonResponse, sse, streamResponse } from './mock.js'
import { readAnswer } from './stream.js'
import { findSql } from '../test/noSql.js'

const SRC = join(process.cwd(), 'src')

// Arguments for each live.js function, and the request body it must send.
const file = () => new File(['shipment_id,units\n84120,203\n'], 'q3_shipments.csv', { type: 'text/csv' })
const CALLS = {
  'auth.signup': [['dhruv@northwind.co']],
  'auth.verify': [['dhruv@northwind.co', '246810', 'setting_up']],
  'auth.requestCode': [['garv@northwind.co']],
  'auth.verifyCode': [['garv@northwind.co', '246810']],
  'auth.refresh': [['mock-refresh-token']],
  'auth.logout': [[]],
  'auth.me': [[]],
  'org.get': [[]],
  'org.people': [[]],
  'org.invite': [['dhruv@northwind.co', [{ connection_id: 1, db_role: 'viewer' }]]],
  'org.approve': [[2], { id: 2 }],
  'org.grant': [[2, 1, 'viewer']],
  'org.revoke': [[7], { id: 7 }],
  'org.access': [[]],
  'org.setReadOnly': [[1, 'shipments', true]],
  'connections.list': [[]],
  'connections.register': [[{ name: 'ops', host: 'db.example', port: 5432, database: 'ops', user: 'reader', password: 'x' }]],
  'datasets.preview': [[file()]],
  'datasets.upload': [[file(), { mode: 'new', table_name: 'q3_shipments' }]],
  'connections.schema': [[1], { id: 1 }],
  'ask.stream': [[{ question: 'How many customers are there?', connectionId: 1, persona: 'workbench' }]],
  'ask.clarify': [[22, { clarificationId: 41, optionId: '1' }], { id: 22 }],
  'ask.feedback': [[21, 'up'], { id: 21 }],
  'ask.threads': [[]],
  'ask.thread': [[5], { id: 5 }],
  'corrections.correct': [
    [{ connection_id: 1, table: 'shipments', pk_column: 'shipment_id', pk_value: 84120, column: 'units', value: 203, note: 'manifest' }],
  ],
  'corrections.undo': [[9]],
  'corrections.merges': [[]],
  'corrections.resolve': [[4, 'apply_anyway'], { id: 4 }],
  'meta.health': [[]],
}

function liveFunction(call) {
  const [group, name] = call.split('.')
  return live[group]?.[name]
}

describe('the contract (v6.1 §10, as step 3 implements it)', () => {
  it('lists every §10 route except voice and export, which wait for step 6', () => {
    expect(ROUTES).toHaveLength(30)
    expect(ROUTES.some((r) => /voice|export/.test(r.path))).toBe(false)
    expect(live.ask.voice).toBeUndefined()
    expect(live.ask.export).toBeUndefined()
    // No route outside /api/, and no route twice.
    expect(ROUTES.every((r) => r.path.startsWith('/api/'))).toBe(true)
    const keys = ROUTES.map((r) => `${r.method} ${r.path}`)
    expect(new Set(keys).size).toBe(keys.length)
  })

  it('has no shape with a field the SQL could occupy (A1)', () => {
    const shapes = Object.values(contract).filter((v) => v && typeof v === 'object')
    const problems = []
    const walk = (shape, path) => {
      if (Array.isArray(shape)) return shape.forEach((s, i) => walk(s, `${path}[${i}]`))
      if (shape && typeof shape === 'object')
        for (const [key, sub] of Object.entries(shape)) {
          if (/sql|^statement$/i.test(key)) problems.push(`${path}.${key}`)
          walk(sub, `${path}.${key}`)
        }
    }
    shapes.forEach((s, i) => walk(s, `#${i}`))
    expect(problems).toEqual([])
  })

  it('checks a value strictly: missing, extra and wrong fields are all reported', () => {
    expect(check(contract.Seal, { route: 'local' })).toContain('$.confidence: missing (it may be null, but must be sent)')
    expect(check(contract.RefusalEvent, { reason: 'x', would_need: 'y', sql: 'z' })).toEqual(['$.sql: unexpected field'])
    expect(check(contract.BlockedEvent, { rule: 'r', layer: '2' })).toEqual(['$.layer: expected int, got string'])
  })
})

describe('the mock matches the contract', () => {
  it('has a valid reply for every JSON route', () => {
    for (const route of ROUTES.filter((r) => r.response)) {
      expect(RESPONSES[route.call], route.call).toBeDefined()
      expect(check(route.response, RESPONSES[route.call], route.call)).toEqual([])
    }
  })

  it('uses only the §10.7 envelope for errors', () => {
    for (const body of ERROR_SAMPLES) expect(check(contract.ErrorOut, body)).toEqual([])
  })

  it.each(Object.keys(STREAMS))('stream "%s" follows §10.6 event by event', async (name) => {
    for (const [event, payload] of STREAMS[name]) {
      expect(check(STREAM_EVENTS[event], payload, event)).toEqual([])
    }
    const { terminal, done } = await readAnswer(streamResponse(sse(STREAMS[name])))
    expect(terminal.type).toBeTruthy()
    expect(done.message_id).toBeGreaterThan(0)
  })

  it('contains no SQL anywhere: no reply, no event, no error', () => {
    expect(findSql(RESPONSES)).toEqual([])
    expect(findSql(STREAMS)).toEqual([])
    expect(findSql(ERROR_SAMPLES)).toEqual([])
  })
})

describe('live.js sends what §10 says', () => {
  let fetchMock

  beforeEach(() => {
    tokens.write({ access_token: 'mock-access-token', refresh_token: 'mock-refresh-token' })
    fetchMock = vi.fn(async (url) => {
      const route = ROUTES.find((r) => r.call === current)
      if (route.stream) return streamResponse(sse(STREAMS.plain))
      if (route.status === 204) return jsonResponse(null, 204)
      return jsonResponse(RESPONSES[route.call])
    })
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    tokens.clear()
  })

  let current = null

  it.each(ROUTES.map((r) => [r.call, r]))('%s', async (call, route) => {
    current = call
    const fn = liveFunction(call)
    expect(fn, `live.${call} exists`).toBeTypeOf('function')
    const [args, ids] = CALLS[call]
    await fn(...args)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    const path = route.path.replace('{id}', String(ids?.id))
    expect(new URL(url, 'http://x').pathname).toBe(path)
    expect(init.method).toBe(route.method)

    if (route.multipart) {
      expect(init.body).toBeInstanceOf(FormData)
      expect(init.headers['Content-Type']).toBeUndefined()
    } else if (route.request) {
      expect(check(route.request, JSON.parse(init.body), call)).toEqual([])
    } else {
      expect(init.body).toBeUndefined()
    }

    if (route.stream) expect(init.headers.Accept).toBe('text/event-stream')
    if (route.open) expect(init.headers.Authorization).toBeUndefined()
    else expect(init.headers.Authorization).toBe('Bearer mock-access-token')
  })

  it('sends the destination beside the file for a preview (PROPOSED, gap 14)', async () => {
    current = 'datasets.preview'
    const destination = { mode: 'existing', connection_id: 1, table_name: 'q3_shipments' }
    await live.datasets.preview(file(), destination)
    const [, init] = fetchMock.mock.calls[0]
    expect(init.body).toBeInstanceOf(FormData)
    expect(JSON.parse(init.body.get('destination'))).toEqual(destination)
    expect(check(contract.Destination, destination)).toEqual([])
  })

  it('keeps only the two tokens from a sign-in', async () => {
    current = 'auth.verifyCode'
    await live.auth.verifyCode('garv@northwind.co', '246810')
    expect(tokens.read()).toEqual({ access_token: 'mock-access-token', refresh_token: 'mock-refresh-token' })
  })
})

describe('the mock stays out of the application (A5)', () => {
  it('is imported by test files only', () => {
    const offenders = []
    const walk = (dir) => {
      for (const name of readdirSync(dir)) {
        const path = join(dir, name)
        if (statSync(path).isDirectory()) walk(path)
        else if (/\.(js|jsx)$/.test(name) && !/\.test\.(js|jsx)$/.test(name) && name !== 'mock.js') {
          if (/from\s+['"][^'"]*mock(\.js)?['"]/.test(readFileSync(path, 'utf8'))) offenders.push(path)
        }
      }
    }
    walk(SRC)
    expect(offenders).toEqual([])
  })
})
