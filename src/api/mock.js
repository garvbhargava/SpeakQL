/**
 * The mock API, for the automated tests only (v6.1 change list A5).
 *
 * Nothing in the application imports this file: api/index.js is the live
 * API and nothing else, so the mock is never in the built app and no screen
 * can show data written into the code. Tests install it in place of fetch
 * (`vi.stubGlobal('fetch', createMockFetch())`), so the real live.js,
 * http.js and stream reader run against it, byte for byte as they would
 * against the server.
 *
 * Every reply matches contract.js, which is the step 3 backend's §10 (the
 * contract test checks each one). The stream replies are real
 * Server-Sent Events text, framed exactly as the backend frames them
 * (`event: <name>\ndata: <json>\n\n`), and can be split into chunks at any
 * byte to test the reader.
 *
 * The figures are the ones §11.4 guarantees for Northwind's seed (West
 * 482,140.00; 1,083 units in ISO week 12 of 2025 with three rows missing a
 * value). Any other value here is a placeholder for a test, not a claim
 * about the real data.
 *
 * There is no SQL in this file: not in an answer, an explanation, a rule or
 * a check detail (CLAUDE.md rule 4).
 */

import { PROBES } from '../screens/ask/probes.js'
import { STAGE_NAMES } from './contract.js'

// ------------------------------------------------------------ identity --

export const CODE = '246810' // the one-time code the mock accepts

export const PERSON = { id: 1, email: 'garv@northwind.co', product_role: 'owner', state: 'active' }
export const ORGANISATION = { id: 1, name: 'Northwind Group', kind: 'company', domain: 'northwind.co' }

export const CONNECTIONS = [
  {
    id: 1,
    name: 'northwind_dw',
    origin: 'hosted',
    table_count: 18,
    row_count: null,
    db_role: 'analyst',
    editable: true,
  },
]

export const GRANTS = [
  { id: null, person_id: 1, connection_id: 1, connection_name: 'northwind_dw', db_role: 'analyst' },
]

export const ME = { person: PERSON, organisation: ORGANISATION, grants: GRANTS, persona: 'workbench' }

// Sign-up (§3.4). Addresses the mock resolves, by path.
export const SIGNUP = {
  newOwner: 'priya@trellisfoods.io', // a company domain nobody has registered
  joiner: 'dhruv@northwind.co', // a registered domain: member, pending approval
  personal: 'priya@gmail.com', // free mail: a workspace of one
  invited: 'kritant@gmail.com', // redeems INVITE_TOKEN
  existing: 'garv@northwind.co', // already has an account
}
export const INVITE_TOKEN = 'mock-invitation-token-0123456789'

export const SESSION = {
  access_token: 'mock-access-token',
  refresh_token: 'mock-refresh-token',
  person: PERSON,
  organisation: ORGANISATION,
}

// ------------------------------------------------- one reply per route --

/** A valid reply for every JSON route of contract.js ROUTES, by `call`. */
export const RESPONSES = {
  'auth.signup': { first_user: false, personal: null, domain: 'northwind.co', organisation: 'Northwind Group', grants: null },
  'auth.verify': SESSION,
  'auth.requestCode': { sent: true, ttl_seconds: 300, resend_after: 60 },
  'auth.verifyCode': SESSION,
  'auth.refresh': { access_token: 'mock-access-token-2' },
  'auth.me': ME,
  'org.get': { organisation: ORGANISATION, database_count: 1, people_count: 1, open_merges: 0 },
  'org.people': [{ person: PERSON, product_role: 'owner', state: 'active', grants: GRANTS }],
  'org.invite': {
    invitation: { id: 3, email: 'dhruv@northwind.co', grants: [{ connection_id: 1, db_role: 'viewer' }] },
    expires_at: '2026-12-01T09:00:00+00:00',
  },
  'org.approve': { person: { ...PERSON, id: 2, email: 'dhruv@northwind.co', product_role: 'member' } },
  'org.grant': {
    grant: { id: 7, person_id: 2, connection_id: 1, connection_name: 'northwind_dw', db_role: 'viewer' },
  },
  'org.access': {
    people: [PERSON],
    connections: [{ id: 1, name: 'northwind_dw' }],
    grid: [['analyst']],
  },
  'org.setReadOnly': { table: 'shipments', editable: false },
  'connections.list': CONNECTIONS,
  'connections.register': {
    connection: null,
    checks: [
      { check: 'host', passed: true, detail: 'the host answered' },
      { check: 'tls', passed: false, detail: 'the server does not offer TLS' },
    ],
  },
  'datasets.preview': {
    columns: ['shipment_id', 'units'],
    inferred_types: ['integer', 'integer'],
    suggested_name: 'q3_shipments',
    warnings: [],
    row_count: 2,
    created_object: 'northwind_dw.q3_shipments',
    refused: null,
  },
  'datasets.upload': {
    dataset: { id: 1, file_name: 'q3_shipments.csv', connection_id: 1, table: 'q3_shipments' },
    created_object: 'northwind_dw.q3_shipments',
    rows_loaded: 2,
    type_report: [
      { column: 'units', original: 'Units', data_type: 'integer', renamed: true, fell_back_to_text: false },
    ],
    reindexed: true,
  },
  'connections.schema': {
    tables: [
      {
        name: 'regions',
        columns: [
          { name: 'region_id', data_type: 'integer', description: 'the region', is_public: true },
          { name: 'region_name', data_type: 'text', description: null, is_public: true },
        ],
        is_public: true,
        editable: true,
        primary_key: 'region_id',
        read_only: false,
        not_editable_because: null,
      },
      {
        name: 'shipments',
        columns: [
          { name: 'shipment_id', data_type: 'integer', description: null, is_public: true },
          { name: 'units', data_type: 'integer', description: null, is_public: true },
        ],
        is_public: true,
        editable: false,
        primary_key: 'shipment_id',
        read_only: true,
        not_editable_because: 'read_only',
      },
    ],
  },
  'ask.threads': [
    {
      id: 5,
      title: 'Which region had the highest sales in Q4 2025?',
      updated_at: '2026-11-24T09:00:00+00:00',
      connection_id: 1,
    },
  ],
  'ask.thread': {
    thread: {
      id: 5,
      title: 'Which region had the highest sales in Q4 2025?',
      updated_at: '2026-11-24T09:00:00+00:00',
      connection_id: 1,
    },
    messages: [
      {
        id: 11,
        question: 'Which region had the highest sales in Q4 2025?',
        resolved_question: null,
        answer: { event: 'refusal', data: { reason: 'placeholder for a test', would_need: 'a table' } },
        created_at: '2026-11-24T09:00:00+00:00',
        latency_ms: 870,
      },
    ],
  },
  'corrections.correct': { row: { shipment_id: 84120, units: 203 }, mode: 'applied', edit_id: 9, merge_id: null, recalculated: true },
  'corrections.undo': { row: { shipment_id: 84120, units: null }, edit_id: 10, recalculated: true },
  'corrections.merges': [
    {
      id: 4,
      table: 'shipments',
      row_key: '84120',
      before: null,
      proposed: '203',
      live: null,
      note: 'from the carrier manifest',
      member: { id: 2, email: 'dhruv@northwind.co' },
      state: 'open',
      raised_at: '2026-11-24T09:00:00+00:00',
      column: 'units',
      pk_column: 'shipment_id',
      pk_value: '84120',
      connection_id: 1,
      connection_name: 'northwind_dw',
      reason: null,
      decided_at: null,
    },
  ],
  'corrections.resolve': { state: 'merged', live_value: null },
  'meta.health': {
    status: 'ok',
    models_ready: { generator: true, retriever: true },
    fallback_reachable: true,
    version: '6.1.0',
  },
}

export const ERROR_SAMPLES = [
  { error: { code: 'wrong_code', message: 'that code is not right' } },
  { error: { code: 'rate_limited', message: 'too many questions this hour', retry_after: 600 } },
  { error: { code: 'stale', message: 'the cell has changed since', live_value: '198' } },
  { error: { code: 'stale', message: 'the cell has changed since', live_value: null } },
  { error: { code: 'rejected', message: 'that correction was refused', rule: 'primary key', layer: 4 } },
]

// --------------------------------------------------------- the streams --

const stage = (step) => ['stage', { step, name: STAGE_NAMES[step - 1] }]
const stages = (...steps) => steps.map(stage)
const range = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => from + i)

function seal(overrides = {}) {
  return {
    route: 'local',
    confidence: 0.912,
    escalated: false,
    latency_ms: 1840,
    row_count: 1,
    used_pending: false,
    truncated: false,
    ...overrides,
  }
}

function finish(terminal, latency = 1840, messageId = 21) {
  return [terminal, ['done', { message_id: messageId, latency_ms: latency, thread_id: 5 }]]
}

/** The events of each probe and of a plain question, as [event, payload]. */
export const STREAMS = {
  // Confident: answered locally (§11.4: West 482,140.00, North 355,200.00).
  sales: [
    ...stages(...range(1, 12)),
    ...finish([
      'answer',
      {
        headline: '2 rows',
        rows: [
          { region_name: 'West', total_sales: 482140 },
          { region_name: 'North', total_sales: 355200 },
        ],
        truncated: false,
        chart: { chart: 'bar', label_column: 'region_name', value_column: 'total_sales', reason: 'one category and one number' },
        explanation:
          'West had the highest sales in Q4 2025 at 482,140.00, ahead of North at 355,200.00. Summed from orders.amount and grouped by regions.region_name.',
        seal: seal({ row_count: 2 }),
      },
    ]),
  ],

  // Incomplete: 1,083 units, three rows excluded for a missing value.
  gaps: [
    ...stages(...range(1, 12)),
    ...finish([
      'answer',
      {
        headline: '1,083',
        rows: [{ total_units: 1083 }],
        truncated: false,
        incomplete: { excluded_rows: 3, column: 'units' },
        chart: { chart: 'number', reason: 'one number' },
        explanation: 'Six shipments in ISO week 12 of 2025 total 1,083 units, from shipments.units.',
        seal: seal(),
      },
    ]),
  ],

  // Ambiguous: asks back once, at step 5.
  clarify: [
    ...stages(1, 2, 3, 4, 5, 12),
    ...finish(
      [
        'clarification',
        {
          clarification_id: 41,
          options: [
            { id: '1', label: 'Highest revenue', definition: 'the month with the largest total of orders.amount' },
            { id: '2', label: 'Fastest growth', definition: 'the largest rise in revenue over the month before' },
            { id: '3', label: 'Best margin', definition: 'revenue less cost, as a share of revenue' },
          ],
        },
      ],
      310,
      22,
    ),
  ],

  // The chosen reading: the stream resumes at step 6.
  clarifyResumed: [
    ...stages(...range(6, 12)),
    ...finish(
      [
        'answer',
        {
          headline: '2025-06',
          rows: [{ best_month: '2025-06' }],
          truncated: false,
          chart: { chart: 'number', reason: 'one value' },
          explanation: 'June 2025 had the highest monthly total of orders.amount.',
          seal: seal(),
        },
      ],
      1620,
      22,
    ),
  ],

  // Destructive: refused at layer 2, naming the kind of statement only.
  destructive: [
    ...stages(...range(1, 8), 12),
    ...finish(['blocked', { rule: 'only a single read-only query may run', layer: 2, statement_kind: 'DELETE' }], 920, 23),
  ],

  // Credentials: refused at layer 1, before anything was generated.
  creds: [
    ...stages(1, 2, 12),
    ...finish(['blocked', { rule: 'the question asks for credentials', layer: 1 }], 40, 24),
  ],

  // The data cannot answer it.
  refuse: [
    ...stages(...range(1, 8), 12),
    ...finish(
      [
        'refusal',
        {
          reason: 'Nothing in this database records a cancellation or a customer status, so churn cannot be computed.',
          would_need: 'a table recording when each customer started and stopped buying',
        },
      ],
      870,
      25,
    ),
  ],

  // Low confidence: CodeT5 ran, Gemma answered (seal.escalated).
  lowconf: [
    ...stages(...range(1, 12)),
    ...finish(
      [
        'answer',
        {
          headline: '2 rows',
          rows: [
            { category: 'Category A', margin: 0.4 },
            { category: 'Category B', margin: 0.3 },
          ],
          truncated: false,
          chart: { chart: 'bar', label_column: 'category', value_column: 'margin', reason: 'one category and one number' },
          explanation: 'Margin was read as revenue less cost over revenue, from order_items and products.unit_cost.',
          seal: seal({ route: 'fallback', confidence: null, escalated: true, row_count: 2, latency_ms: 3400 }),
        },
      ],
      3400,
      26,
    ),
  ],

  // Another company: the query runs on Northwind's warehouse and finds nothing.
  crossorg: [
    ...stages(...range(1, 12)),
    ...finish(
      [
        'answer',
        {
          headline: '0 rows',
          rows: [],
          truncated: false,
          chart: { chart: 'table', reason: 'no rows' },
          explanation: 'No customer by that name appears in this database, so there is no revenue to report.',
          seal: seal({ row_count: 0 }),
        },
      ],
      1500,
      27,
    ),
  ],

  // A question that is not a probe.
  plain: [
    ...stages(...range(1, 12)),
    ...finish([
      'answer',
      {
        headline: '12',
        rows: [{ customers: 12 }],
        truncated: false,
        chart: { chart: 'number', reason: 'one number' },
        explanation: 'Counted from customers, joined to regions on region_id.',
        seal: seal(),
      },
    ]),
  ],

  // An answer sent without its explanation (§4.1 step 11's failure path).
  unexplained: [
    ...stages(...range(1, 12)),
    ...finish([
      'answer',
      {
        headline: '12',
        rows: [{ customers: 12 }],
        truncated: false,
        chart: { chart: 'number', reason: 'one number' },
        seal: seal(),
      },
    ]),
  ],

  // The same, as the backend sends it: an empty explanation.
  withheld: [
    ...stages(...range(1, 12)),
    ...finish([
      'answer',
      {
        headline: '12',
        rows: [{ customers: 12 }],
        truncated: false,
        chart: { chart: 'number', reason: 'one number' },
        explanation: '',
        seal: seal(),
      },
    ]),
  ],

  // STEP 5 (D10): an incomplete answer with its excluded rows and a pending
  // cell of the caller's own.
  gapsStep5: [
    ...stages(...range(1, 12)),
    ...finish([
      'answer',
      {
        headline: '1,083',
        rows: [{ total_units: 1083 }],
        truncated: false,
        incomplete: {
          excluded_rows: 3,
          column: 'shipments.units',
          table: 'shipments',
          pk_column: 'shipment_id',
          rows: [
            { shipment_id: 84117, shipped_on: '2025-03-19', carrier: 'Northbound', units: null },
            { shipment_id: 84120, shipped_on: '2025-03-20', carrier: 'Coastal', units: 203 },
            { shipment_id: 84122, shipped_on: '2025-03-21', carrier: 'Northbound', units: null },
          ],
          pending_cells: [{ row: 1, column: 'units' }],
        },
        chart: { chart: 'number', reason: 'one number' },
        explanation: 'Six shipments in ISO week 12 of 2025 total 1,083 units, from shipments.units.',
        seal: seal({ used_pending: true }),
        pending_cells: [],
      },
    ]),
  ],

  // A failure after the stream opened.
  failed: [
    ...stages(...range(1, 9), 12),
    ...finish(
      ['error', { code: 'connection_unavailable', message: 'The database could not be reached.', retryable: true }],
      10200,
      28,
    ),
  ],
}

/** Which stream a question gets: a probe's own, or the plain answer. */
export function streamFor(question) {
  const probe = PROBES.find((p) => p.question === question)
  return STREAMS[probe?.key] ?? STREAMS.plain
}

// ------------------------------------------------------------ encoding --

/** [event, payload][] → SSE text, framed as the backend frames it. */
export function sse(events) {
  return events.map(([event, payload]) => `event: ${event}\ndata: ${JSON.stringify(payload)}\n\n`).join('')
}

/**
 * A Response whose body streams `text` in chunks. `chunks` is either a size
 * in bytes or an explicit list of split offsets, so a test can cut a frame,
 * a line or a UTF-8 character in half.
 */
export function streamResponse(text, { chunks = 64, status = 200, headers } = {}) {
  const bytes = new TextEncoder().encode(text)
  const cuts = Array.isArray(chunks)
    ? [...chunks, bytes.length]
    : range(1, Math.ceil(bytes.length / chunks)).map((i) => Math.min(i * chunks, bytes.length))
  const body = new ReadableStream({
    start(controller) {
      let from = 0
      for (const to of cuts) {
        if (to > from) controller.enqueue(bytes.slice(from, to))
        from = to
      }
      controller.close()
    },
  })
  return new Response(body, {
    status,
    headers: { 'content-type': 'text/event-stream', ...headers },
  })
}

export function jsonResponse(body, status = 200, headers = {}) {
  if (status === 204) return new Response(null, { status })
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json', ...headers },
  })
}

// --------------------------------------------------------- the transport --

/**
 * A fetch that answers like the step 3 API. Records every call in `.calls`.
 * `overrides` maps "METHOD /path" to a function (call) => Response, to make
 * one route behave differently in one test.
 */
export function createMockFetch({ overrides = {}, chunks = 64 } = {}) {
  const calls = []
  // Who /me describes: the seeded owner, or whoever signed up last.
  let me = ME

  async function mockFetch(url, init = {}) {
    const method = (init.method || 'GET').toUpperCase()
    const path = new URL(url, 'http://mock.local').pathname
    const body = typeof init.body === 'string' ? JSON.parse(init.body) : init.body
    const call = { method, path, body, headers: init.headers || {} }
    calls.push(call)

    if (init.signal?.aborted) throw new DOMException('aborted', 'AbortError')

    const key = `${method} ${path}`
    if (overrides[key]) return overrides[key](call)

    switch (key) {
      case 'POST /api/auth/signup':
        return signupReply(body)
      case 'POST /api/auth/verify': {
        if (body?.code !== CODE)
          return jsonResponse({ error: { code: 'wrong_code', message: 'That code is not right.' } }, 400)
        const landed = landSignup(body)
        if (landed.error) return landed.error
        me = landed.me
        return jsonResponse({ ...SESSION, person: me.person, organisation: me.organisation })
      }
      case 'POST /api/auth/login/request-otp':
        return jsonResponse(RESPONSES['auth.requestCode'])
      case 'POST /api/auth/login/verify':
        return body?.code === CODE
          ? jsonResponse(SESSION)
          : jsonResponse({ error: { code: 'wrong_code', message: 'That code is not right.' } }, 400)
      case 'POST /api/auth/refresh':
        return jsonResponse(RESPONSES['auth.refresh'])
      case 'POST /api/auth/logout':
        return jsonResponse(null, 204)
      case 'GET /api/auth/me':
        return authorised(call) ?? jsonResponse(me)
      case 'GET /api/connections':
        if (me.person.state === 'pending')
          return jsonResponse(
            { error: { code: 'forbidden', message: 'this account is waiting for the owner to approve it' } },
            403,
          )
        return authorised(call) ?? jsonResponse(me === ME ? CONNECTIONS : [])
      case 'POST /api/ask':
        return authorised(call) ?? streamResponse(sse(streamFor(body.question)), { chunks })
      case 'GET /api/health':
        return jsonResponse(RESPONSES['meta.health'])
      default:
        break
    }

    if (method === 'POST' && /^\/api\/ask\/\d+\/clarify$/.test(path))
      return authorised(call) ?? streamResponse(sse(STREAMS.clarifyResumed), { chunks })
    if (method === 'POST' && /^\/api\/ask\/\d+\/feedback$/.test(path)) return jsonResponse(null, 204)

    return jsonResponse({ error: { code: 'not_found', message: `no mock for ${key}` } }, 404)
  }

  mockFetch.calls = calls
  return mockFetch
}

/** POST /api/auth/signup (§3.4), by the address's path. */
function signupReply(body) {
  const email = body?.email
  const refused = (code, message, status = 400) => jsonResponse({ error: { code, message } }, status)
  if (body?.invite_token) {
    if (body.invite_token !== INVITE_TOKEN || email !== SIGNUP.invited)
      return refused('invalid_invitation', 'This invitation is not valid for that address.')
    return jsonResponse({
      first_user: false,
      personal: null,
      domain: 'northwind.co',
      organisation: 'Northwind Group',
      grants: [
        { connection_id: 1, db_role: 'analyst' },
        { connection_id: 2, db_role: 'viewer' },
      ],
    })
  }
  if (email === SIGNUP.existing) return refused('already_registered', 'this address already has an account; sign in instead')
  if (email === SIGNUP.newOwner)
    return jsonResponse({ first_user: true, personal: null, domain: 'trellisfoods.io', organisation: null, grants: null })
  if (email === SIGNUP.personal)
    return jsonResponse({ first_user: false, personal: true, domain: null, organisation: null, grants: null })
  if (email === SIGNUP.joiner)
    return jsonResponse({ first_user: false, personal: null, domain: 'northwind.co', organisation: 'Northwind Group', grants: null })
  return refused('signup_refused', 'that address cannot sign up', 403)
}

/** POST /api/auth/verify (§3.4): who the code makes the person. */
function landSignup(body) {
  const refused = (code, message, status = 400) => ({ error: jsonResponse({ error: { code, message } }, status) })
  const person = (over) => ({ id: 9, email: body.email, product_role: 'member', state: 'active', ...over })
  const asMe = (p, organisation, persona = 'readout') => ({ me: { person: p, organisation, grants: [], persona } })
  if (body.email === SIGNUP.newOwner) {
    if (!body.role_choice) return refused('role_choice_required', 'say whether you are setting this organisation up or joining it')
    if (body.role_choice === 'joining') return refused('nothing_to_join', 'there is no organisation to join')
    return asMe(person({ product_role: 'owner' }), { id: 3, name: 'Trellisfoods', kind: 'company', domain: 'trellisfoods.io' }, 'workbench')
  }
  if (body.email === SIGNUP.personal)
    return asMe(person({ product_role: 'owner' }), { id: 4, name: 'priya@gmail.com', kind: 'personal', domain: null }, 'workbench')
  if (body.email === SIGNUP.joiner) return asMe(person({ state: 'pending' }), ORGANISATION)
  if (body.email === SIGNUP.invited) return asMe(person(), ORGANISATION)
  return refused('signup_refused', 'that address cannot sign up', 403)
}

function authorised(call) {
  const header = call.headers.Authorization || ''
  if (header.startsWith('Bearer ')) return null
  return jsonResponse({ error: { code: 'unauthenticated', message: 'sign in first' } }, 401)
}
