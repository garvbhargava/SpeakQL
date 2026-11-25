/**
 * The API contract, in the form the interface can check.
 *
 * Backend Specification v6.1 §10, as the step 3 backend implements it
 * (backend `api/schemas.py` and `app/errors.py`, branch v61/3-api, which is
 * the single definition of every request, response and stream event). This
 * file restates those shapes as data, so they can be executed:
 * `contract.test.js` checks every route of `live.js` against ROUTES below,
 * and every mock response and stream event against these shapes, so a mock
 * that drifts from the API fails a test.
 *
 * **No shape here has a field the generated SQL could occupy** (v6.1 A1,
 * §10.6). Not in an answer, not in a blocked event, not in an error.
 *
 * Where step 3's code and docs/step3-gap-analysis.md disagree, the code
 * wins. Each such case is marked "STEP 3:" beside the field.
 *
 * Step 4b adds fields the step 4b screens need (docs/step5-contract-gaps.md):
 *   "STEP 5 (D10)"       committed on the backend's v61/5-internals
 *                        (docs/decisions.md D10), not yet served on :8000.
 *   "PROPOSED (step 5)"  not yet in any backend branch; the shape proposed
 *                        in docs/step5-contract-gaps.md (gaps 13 and 14).
 * Each is optional here ('opt') so the interface works against the step 3
 * API that is live today and against step 5 when it lands. Tighten them to
 * required once step 5 is live.
 *
 * The vocabulary is deliberately small:
 *   'str' 'int' 'num' 'bool' 'any'        a scalar
 *   ['one', 'a', 'b']                     a literal union
 *   ['arr', <shape>]                      an array of
 *   ['opt', <shape>]                      may be null or absent
 *   ['nullable', <shape>]                 always present, may be null
 *   ['map', <shape>]                      an object whose values all match
 *   { field: <shape> }                    an object, exact: no extra keys
 */

const DbRole = ['one', 'analyst', 'viewer']
const Persona = ['one', 'workbench', 'readout']
const Scalar = 'any' // a cell: number, string (dates are ISO text), bool or null

// ================================================================ errors ====

/** Every 4xx and 5xx (§10.7). STEP 3: `layer` and `live_value` are added to
 *  §10.7's envelope (agreed in step 3, recorded for step 9). `live_value` is
 *  present only on a 409, and may itself be null. */
export const ErrorOut = {
  error: {
    code: 'str',
    message: 'str',
    rule: ['opt', 'str'],
    layer: ['opt', 'int'],
    retry_after: ['opt', 'int'],
    live_value: ['opt', 'any'],
  },
}

// ======================================================= shared objects ====

export const PersonOut = {
  id: 'int',
  email: 'str',
  product_role: ['one', 'owner', 'member'],
  state: 'str',
}

export const OrganisationOut = {
  id: 'int',
  name: 'str',
  kind: ['one', 'company', 'personal'],
  domain: ['nullable', 'str'],
}

/** STEP 3: `id` is null for an owner's implicit analyst access, which is not
 *  a stored grant. */
export const GrantOut = {
  id: ['nullable', 'int'],
  person_id: 'int',
  connection_id: 'int',
  connection_name: 'str',
  db_role: DbRole,
}

export const GrantIn = { connection_id: 'int', db_role: DbRole }

// ========================================================= 10.1 auth ====

export const SignupIn = { email: 'str', invite_token: ['opt', 'str'] }

/** STEP 3 (gap analysis Q11): first_user = a company domain nobody has
 *  registered; personal = the free-mail workspace path; organisation = the
 *  name of the one being joined. */
export const SignupOut = {
  first_user: 'bool',
  personal: ['opt', 'bool'],
  domain: ['opt', 'str'],
  organisation: ['opt', 'str'],
  grants: ['opt', ['arr', GrantIn]],
}

/** STEP 3: role_choice is "setting_up" or "joining", and only consulted when
 *  signup said first_user. */
export const VerifyIn = {
  email: 'str',
  code: 'str',
  role_choice: ['opt', ['one', 'setting_up', 'joining']],
}

export const SessionOut = {
  access_token: 'str',
  refresh_token: 'str',
  person: PersonOut,
  organisation: OrganisationOut,
}

export const LoginIn = { email: 'str' }

/** `sent` is true for any well-formed address, so accounts cannot be
 *  discovered. `ttl_seconds` and `resend_after` are seconds. */
export const LoginStarted = { sent: 'bool', ttl_seconds: 'int', resend_after: 'int' }

export const LoginVerifyIn = { email: 'str', code: 'str' }

export const RefreshIn = { refresh_token: 'str' }

/** v6.1: only a new access token; the refresh token is kept. */
export const RefreshOut = { access_token: 'str' }

/** STEP 3 (Q10): persona is "workbench" when the person is an owner or holds
 *  any analyst grant, otherwise "readout". */
export const MeOut = {
  person: PersonOut,
  organisation: OrganisationOut,
  grants: ['arr', GrantOut],
  persona: Persona,
}

// ================================================= 10.2 organisation ====

export const OrgSummary = {
  organisation: OrganisationOut,
  database_count: 'int',
  people_count: 'int',
  open_merges: 'int',
}

export const PersonRow = {
  person: PersonOut,
  product_role: ['one', 'owner', 'member'],
  state: 'str',
  grants: ['arr', GrantOut],
}

export const InvitationIn = { email: 'str', grants: ['arr', GrantIn] }

/** Never the token: that goes to the invitee's inbox and nowhere else. */
export const InvitationOut = {
  invitation: { id: 'int', email: 'str', grants: ['arr', GrantIn] },
  expires_at: 'str',
}

export const ApproveOut = { person: PersonOut }

export const GrantCreate = { person_id: 'int', connection_id: 'int', db_role: DbRole }

export const GrantWrapped = { grant: GrantOut }

/** people × connections; grid[i][j] is the db_role person i holds on
 *  connection j, or null. */
export const AccessOut = {
  people: ['arr', PersonOut],
  connections: ['arr', { id: 'int', name: 'str' }],
  grid: ['arr', ['arr', ['nullable', DbRole]]],
}

export const ReadOnlyIn = { connection_id: 'int', table: 'str', read_only: 'bool' }

export const ReadOnlyOut = { table: 'str', editable: 'bool' }

// ===================================== 10.3 databases, uploads, schema ====

/** Note what is absent: credentials. Not masked: absent. */
export const ConnectionItem = {
  id: 'int',
  name: 'str',
  origin: ['one', 'hosted', 'external', 'upload'],
  table_count: 'int',
  row_count: ['nullable', 'int'],
  db_role: DbRole,
  editable: 'bool',
}

export const RegisterConnection = {
  name: 'str',
  host: 'str',
  port: 'int',
  database: 'str',
  user: 'str',
  password: 'str',
}

/** The four checks of §8.3, reported one at a time. */
export const ConnectionCheck = {
  check: ['one', 'host', 'tls', 'query', 'privileges'],
  passed: 'bool',
  detail: 'str',
}

/** `connection` is null when a check failed; `checks` says which. */
export const RegisterResult = {
  connection: ['nullable', ConnectionItem],
  checks: ['arr', ConnectionCheck],
}

/** PROPOSED (step 5, gaps 13 and 14): `row_count` before anything is
 *  loaded; with a `destination` sent beside the file, `created_object` is
 *  the name the upload would create and `refused` why it would not be. */
export const PreviewOut = {
  columns: ['arr', 'str'],
  inferred_types: ['arr', 'str'],
  suggested_name: 'str',
  warnings: ['arr', 'str'],
  row_count: ['opt', 'int'],
  created_object: ['opt', 'str'],
  refused: ['opt', 'str'],
}

/** Where an upload lands (§8.2); sent as a JSON string in the multipart
 *  field `destination`, to POST /api/datasets and (PROPOSED, gap 14) to the
 *  preview. */
export const Destination = {
  mode: ['one', 'new', 'existing'],
  connection_id: ['opt', 'int'],
  database_name: ['opt', 'str'],
  table_name: 'str',
}

export const DatasetOut = {
  dataset: { id: 'int', file_name: 'str', connection_id: 'int', table: 'str' },
  created_object: 'str',
  rows_loaded: 'int',
  type_report: [
    'arr',
    { column: 'str', original: 'str', data_type: 'str', renamed: 'bool', fell_back_to_text: 'bool' },
  ],
  reindexed: 'bool',
}

/** STEP 5 (D10, gaps 4 and 5): `primary_key` is the column a correction
 *  names (null when there is none, or a viewer cannot see it);
 *  `not_editable_because` says why `editable` is false, and is null exactly
 *  when it is true. */
export const SchemaTable = {
  name: 'str',
  columns: ['arr', { name: 'str', data_type: 'str', description: ['nullable', 'str'], is_public: 'bool' }],
  is_public: 'bool',
  editable: 'bool',
  primary_key: ['opt', 'str'],
  read_only: ['opt', 'bool'],
  not_editable_because: ['opt', ['one', 'external', 'read_only', 'no_primary_key', 'viewer']],
}

export const SchemaOut = { tables: ['arr', SchemaTable] }

// ============================================================ 10.4 ask ====

/** Organisation and connection come from the session; `connection_id` only
 *  picks one of the caller's own, and is checked (§4.3). */
export const AskIn = {
  question: 'str',
  connection_id: 'int',
  thread_id: ['opt', 'int'],
  persona: Persona,
}

/** STEP 3: option ids are strings ("1", "2", ...). */
export const ClarifyIn = { clarification_id: 'int', option_id: 'str' }

export const FeedbackIn = { rating: ['one', 'up', 'down'], comment: ['opt', 'str'] }

/** STEP 5 (D10, gap 9): `connection_id` is the database the thread asks;
 *  null for threads from before. */
export const ThreadOut = { id: 'int', title: 'str', updated_at: 'str', connection_id: ['opt', 'int'] }

/** The terminal event a turn ended with, as it was sent (STEP 5, D10 gap
 *  10, types what step 3 already stores). */
export const StoredOutcome = { event: 'str', data: ['map', 'any'] }

/** One turn as typed, as understood, and the terminal event that was shown;
 *  never the SQL, which is not stored with a message at all. */
export const ThreadDetail = {
  thread: ThreadOut,
  messages: [
    'arr',
    {
      id: 'int',
      question: 'str',
      resolved_question: ['nullable', 'str'],
      answer: ['nullable', StoredOutcome],
      created_at: 'str',
      latency_ms: ['opt', 'int'], // STEP 5 (D10, gap 10): what `done` said
    },
  ],
}

// -------------------------------------------------- the stream (§10.6) ----
// One `stage` per pipeline step reached, then exactly one terminal event
// (answer, clarification, blocked, refusal or error), then `done`.

/** STEP 3: `step` is the §4.1 number; `name` is one of STAGE_NAMES. */
export const StageEvent = { step: 'int', name: 'str' }

/** STEP 3: the names the server sends, so the ladder and query_log agree. */
export const STAGE_NAMES = [
  'Checking what you can see',
  'Opening the answer',
  'Reading your last question',
  'Finding the right tables',
  'Checking it is not ambiguous',
  'Writing the query',
  'Checking it is safe to run',
  'Choosing a model',
  'Running it',
  'Drawing the chart',
  'Explaining it',
  'Recording it',
]

/** STEP 3 (Q9): options are {id, label, definition}. */
export const ClarificationEvent = {
  clarification_id: 'int',
  options: ['arr', { id: 'str', label: 'str', definition: 'str' }],
}

/** statement_kind names what was refused (DELETE, say), never the statement
 *  itself, and is absent when layer 1 fired: nothing was generated. */
export const BlockedEvent = { rule: 'str', layer: 'int', statement_kind: ['opt', 'str'] }

export const RefusalEvent = { reason: 'str', would_need: 'str' }

/** confidence is null on a fallback answer (§5.3) and is always present.
 *  escalated: CodeT5 ran and the question went to Gemma (§5.2). */
export const Seal = {
  route: ['one', 'local', 'fallback'],
  confidence: ['nullable', 'num'],
  escalated: 'bool',
  latency_ms: 'int',
  row_count: 'int',
  used_pending: 'bool',
  truncated: 'bool',
}

/** STEP 5 (D10, gap 2): a cell showing the caller's own pending correction;
 *  `row` indexes the rows it sits in. */
export const PendingCell = { row: 'int', column: 'str' }

/** {excluded_rows, column} as §10.6 says; `column` is in `table.column` form.
 *  STEP 5 (D10, gap 1): `table`, `pk_column`, and `rows`, the excluded rows
 *  themselves with their key, at most 100 of them while `excluded_rows`
 *  stays the full count; `pending_cells` among those rows (gap 2). */
export const Incomplete = {
  excluded_rows: 'int',
  column: 'str',
  table: ['opt', 'str'],
  pk_column: ['opt', 'str'],
  rows: ['opt', ['arr', ['map', Scalar]]],
  pending_cells: ['opt', ['arr', PendingCell]],
}

/** STEP 3 (Q5): the chart types the code has today (§4.2's donut, scatter
 *  and diverging bars are not built). */
export const ChartOut = {
  chart: ['one', 'number', 'bar', 'line', 'table'],
  label_column: ['opt', 'str'],
  value_column: ['opt', 'str'],
  reason: 'str',
}

/**
 * STEP 3 (Q5): `rows` are objects keyed by column name (a repeated name is
 * numbered: name, name_2). `headline` is the single value when the result is
 * one value, otherwise "N rows" (the gap analysis recommended the chart's
 * top label and value; the code does not). `chart` is sent in both personas
 * (the gap analysis recommended omitting it in Readout; the code sends it,
 * and Readout hides it on screen). `explanation` may be withheld (§4.1 step
 * 11's failure path): the backend sends it as "" (Garv, step 4a). The
 * interface treats "", null and absent alike and renders nothing for them.
 */
export const AnswerEvent = {
  headline: 'str',
  rows: ['arr', ['map', Scalar]],
  truncated: 'bool',
  incomplete: ['opt', Incomplete],
  chart: ['opt', ChartOut],
  explanation: ['opt', 'str'],
  seal: Seal,
  pending_cells: ['opt', ['arr', PendingCell]], // STEP 5 (D10, gap 2)
}

export const ErrorEvent = { code: 'str', message: 'str', retryable: 'bool' }

/** STEP 3 (Q7): `thread_id` is added to §10.6's `done`, so a follow-up can
 *  name its thread (recorded for step 9). */
export const DoneEvent = { message_id: 'int', latency_ms: 'int', thread_id: 'int' }

export const STREAM_EVENTS = {
  stage: StageEvent,
  clarification: ClarificationEvent,
  blocked: BlockedEvent,
  refusal: RefusalEvent,
  answer: AnswerEvent,
  error: ErrorEvent,
  done: DoneEvent,
}

export const TERMINAL_EVENTS = ['answer', 'clarification', 'blocked', 'refusal', 'error']

// ========================================== 10.5 corrections, merges ====

export const CorrectIn = {
  connection_id: 'int',
  table: 'str',
  pk_column: 'str',
  pk_value: 'any',
  column: 'str',
  value: 'any',
  note: 'str',
}

export const CorrectOut = {
  row: ['map', Scalar],
  mode: ['one', 'applied', 'pending'],
  edit_id: ['opt', 'int'],
  merge_id: ['opt', 'int'],
  recalculated: 'bool',
}

export const UndoIn = { edit_id: 'int', note: ['opt', 'str'] }

export const UndoOut = { row: ['map', Scalar], edit_id: 'int', recalculated: 'bool' }

export const MergeItem = {
  id: 'int',
  table: 'str',
  row_key: 'str',
  before: ['nullable', 'str'],
  proposed: ['nullable', 'str'],
  live: ['nullable', 'str'],
  note: ['nullable', 'str'],
  member: { id: 'int', email: 'str' },
  state: ['one', 'open', 'merged', 'rejected', 'stale'],
  raised_at: 'str',
  // STEP 5 (D10, gaps 7 and 8): the corrected cell and its database (all
  // required on step 5), and the decision.
  column: ['opt', 'str'],
  pk_column: ['opt', 'str'],
  pk_value: ['opt', 'str'],
  connection_id: ['opt', 'int'],
  connection_name: ['opt', 'str'],
  reason: ['opt', 'str'],
  decided_at: ['opt', 'str'],
}

export const ResolveIn = {
  decision: ['one', 'approve', 'reject', 'apply_anyway'],
  reason: ['opt', 'str'],
  // STEP 5 (D16): with apply_anyway, the live value the owner was shown.
  live_value: ['opt', ['nullable', 'str']],
}

export const ResolveOut = {
  state: ['one', 'merged', 'rejected', 'stale'],
  live_value: ['opt', 'str'],
}

export const HealthOut = {
  status: ['one', 'ok', 'degraded'],
  models_ready: { generator: 'bool', retriever: 'bool' },
  fallback_reachable: 'bool',
  version: 'str',
}

// ============================================================= routes ====

/**
 * Every route of §10 the interface calls, with its method and path. Voice
 * (`POST /api/ask/voice`) and export (`GET /api/ask/{id}/export`) wait for
 * step 6 and are deliberately absent. `call` is the live.js function, by
 * name; `stream` routes answer with §10.6 events instead of JSON.
 */
export const ROUTES = [
  // 10.1
  { call: 'auth.signup', method: 'POST', path: '/api/auth/signup', request: SignupIn, response: SignupOut, open: true },
  { call: 'auth.verify', method: 'POST', path: '/api/auth/verify', request: VerifyIn, response: SessionOut, open: true },
  { call: 'auth.requestCode', method: 'POST', path: '/api/auth/login/request-otp', request: LoginIn, response: LoginStarted, open: true },
  { call: 'auth.verifyCode', method: 'POST', path: '/api/auth/login/verify', request: LoginVerifyIn, response: SessionOut, open: true },
  { call: 'auth.refresh', method: 'POST', path: '/api/auth/refresh', request: RefreshIn, response: RefreshOut, open: true },
  { call: 'auth.logout', method: 'POST', path: '/api/auth/logout', status: 204 },
  { call: 'auth.me', method: 'GET', path: '/api/auth/me', response: MeOut },
  // 10.2
  { call: 'org.get', method: 'GET', path: '/api/org', response: OrgSummary },
  { call: 'org.people', method: 'GET', path: '/api/org/people', response: ['arr', PersonRow] },
  { call: 'org.invite', method: 'POST', path: '/api/org/invitations', request: InvitationIn, response: InvitationOut },
  { call: 'org.approve', method: 'POST', path: '/api/org/people/{id}/approve', response: ApproveOut },
  { call: 'org.grant', method: 'POST', path: '/api/org/grants', request: GrantCreate, response: GrantWrapped },
  { call: 'org.revoke', method: 'DELETE', path: '/api/org/grants/{id}', status: 204 },
  { call: 'org.access', method: 'GET', path: '/api/org/access', response: AccessOut },
  { call: 'org.setReadOnly', method: 'POST', path: '/api/org/tables/readonly', request: ReadOnlyIn, response: ReadOnlyOut },
  // 10.3
  { call: 'connections.list', method: 'GET', path: '/api/connections', response: ['arr', ConnectionItem] },
  { call: 'connections.register', method: 'POST', path: '/api/connections', request: RegisterConnection, response: RegisterResult },
  { call: 'datasets.preview', method: 'POST', path: '/api/datasets/preview', multipart: true, response: PreviewOut },
  { call: 'datasets.upload', method: 'POST', path: '/api/datasets', multipart: true, response: DatasetOut },
  { call: 'connections.schema', method: 'GET', path: '/api/schema/{id}', response: SchemaOut },
  // 10.4
  { call: 'ask.stream', method: 'POST', path: '/api/ask', request: AskIn, stream: true },
  { call: 'ask.clarify', method: 'POST', path: '/api/ask/{id}/clarify', request: ClarifyIn, stream: true },
  { call: 'ask.feedback', method: 'POST', path: '/api/ask/{id}/feedback', request: FeedbackIn, status: 204 },
  { call: 'ask.threads', method: 'GET', path: '/api/threads', response: ['arr', ThreadOut] },
  { call: 'ask.thread', method: 'GET', path: '/api/threads/{id}', response: ThreadDetail },
  // 10.5
  { call: 'corrections.correct', method: 'POST', path: '/api/rows/correct', request: CorrectIn, response: CorrectOut },
  { call: 'corrections.undo', method: 'POST', path: '/api/rows/undo', request: UndoIn, response: UndoOut },
  { call: 'corrections.merges', method: 'GET', path: '/api/merges', response: ['arr', MergeItem] },
  { call: 'corrections.resolve', method: 'POST', path: '/api/merges/{id}/resolve', request: ResolveIn, response: ResolveOut },
  { call: 'meta.health', method: 'GET', path: '/api/health', response: HealthOut, open: true },
]

// ----------------------------------------------------------- the checker --

const SCALARS = {
  str: (v) => typeof v === 'string',
  int: (v) => typeof v === 'number' && Number.isInteger(v),
  num: (v) => typeof v === 'number' && Number.isFinite(v),
  bool: (v) => typeof v === 'boolean',
  any: () => true,
}

/**
 * Walk a value against a shape and collect every problem, rather than
 * throwing on the first. A report naming three wrong fields is worth three
 * runs of a report naming one.
 *
 * @returns {string[]} empty when the value matches
 */
export function check(shape, value, path = '$') {
  const problems = []

  if (typeof shape === 'string') {
    if (!SCALARS[shape]) return [`${path}: unknown shape '${shape}'`]
    if (!SCALARS[shape](value)) problems.push(`${path}: expected ${shape}, got ${describe(value)}`)
    return problems
  }

  if (Array.isArray(shape)) {
    const [kind, ...rest] = shape

    if (kind === 'opt') {
      if (value === null || value === undefined) return []
      return check(rest[0], value, path)
    }

    if (kind === 'nullable') {
      if (value === undefined) return [`${path}: missing (it may be null, but must be sent)`]
      if (value === null) return []
      return check(rest[0], value, path)
    }

    if (kind === 'one') {
      if (!rest.includes(value))
        problems.push(
          `${path}: expected one of ${rest.map((s) => JSON.stringify(s)).join(', ')}, got ${describe(value)}`,
        )
      return problems
    }

    if (kind === 'arr') {
      if (!Array.isArray(value)) return [`${path}: expected an array, got ${describe(value)}`]
      value.forEach((item, i) => problems.push(...check(rest[0], item, `${path}[${i}]`)))
      return problems
    }

    if (kind === 'map') {
      if (!isObject(value)) return [`${path}: expected an object, got ${describe(value)}`]
      for (const [key, item] of Object.entries(value))
        problems.push(...check(rest[0], item, `${path}.${key}`))
      return problems
    }

    return [`${path}: unknown shape kind '${kind}'`]
  }

  if (isObject(shape)) {
    if (!isObject(value)) return [`${path}: expected an object, got ${describe(value)}`]
    for (const [key, sub] of Object.entries(shape)) {
      const optional = Array.isArray(sub) && sub[0] === 'opt'
      const nullable = Array.isArray(sub) && sub[0] === 'nullable'
      if (!(key in value)) {
        if (nullable) problems.push(`${path}.${key}: missing (it may be null, but must be sent)`)
        else if (!optional) problems.push(`${path}.${key}: missing`)
        continue
      }
      problems.push(...check(sub, value[key], `${path}.${key}`))
    }
    // extra="forbid" on the server; the same rule here. A field the mock
    // invents is a field a screen will read and the API will never send.
    for (const key of Object.keys(value)) {
      if (!(key in shape)) problems.push(`${path}.${key}: unexpected field`)
    }
    return problems
  }

  return [`${path}: unusable shape`]
}

function isObject(value) {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function describe(value) {
  if (value === null) return 'null'
  if (value === undefined) return 'undefined'
  if (Array.isArray(value)) return 'an array'
  return typeof value
}

/** Throwing form, for the places that want to stop rather than report. */
export function assertShape(shape, value, label = 'value') {
  const problems = check(shape, value)
  if (problems.length)
    throw new Error(`${label} does not match the contract:\n  ` + problems.join('\n  '))
  return value
}
