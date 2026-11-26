/**
 * One function per route of Backend Specification v6.1 §10 (contract.js
 * ROUTES lists them, and contract.test.js checks each method, path and
 * body). Every screen calls one of these. No screen builds a URL.
 *
 * Not here yet, by design: voice and export, which wait for step 6.
 */

import { del, get, openStream, post } from './http.js'
import * as tokens from './tokens.js'

/** Keep only what a later request needs: the two tokens. */
function keep(session) {
  tokens.write({ access_token: session.access_token, refresh_token: session.refresh_token })
  return session
}

// ------------------------------------------------------- 10.1 auth --

export const auth = {
  /** Say who you are, and be told what happens next before committing to
   *  it: {first_user, personal?, domain?, organisation?, grants?}. */
  signup: (email, inviteToken = null) =>
    post('/api/auth/signup', inviteToken ? { email, invite_token: inviteToken } : { email }, {
      auth: false,
    }),

  /** The signup code. `roleChoice` ('setting_up' | 'joining') only when
   *  signup said first_user. */
  verify: async (email, code, roleChoice = null) =>
    keep(
      await post(
        '/api/auth/verify',
        roleChoice ? { email, code, role_choice: roleChoice } : { email, code },
        { auth: false },
      ),
    ),

  /** {sent, ttl_seconds, resend_after}. `sent` is true for any well-formed
   *  address; whether an account exists is not something a stranger learns. */
  requestCode: (email) => post('/api/auth/login/request-otp', { email }, { auth: false }),

  verifyCode: async (email, code) =>
    keep(await post('/api/auth/login/verify', { email, code }, { auth: false })),

  /** http.js refreshes by itself on a 401; this is the same call, by hand. */
  refresh: (refreshToken) =>
    post('/api/auth/refresh', { refresh_token: refreshToken }, { auth: false, retryOn401: false }),

  logout: async () => {
    try {
      await post('/api/auth/logout', undefined, { retryOn401: false })
    } finally {
      // The local session goes whatever the server said. A logout that
      // leaves a token behind because the network blinked is a bug with
      // security consequences.
      tokens.clear()
    }
  },

  me: () => get('/api/auth/me'),

  session: () => tokens.read(),
}

// ----------------------------------------------- 10.2 organisation --

export const org = {
  get: () => get('/api/org'),
  people: () => get('/api/org/people'),
  invite: (email, grants = []) => post('/api/org/invitations', { email, grants }),
  approve: (personId) => post(`/api/org/people/${personId}/approve`, undefined),
  grant: (personId, connectionId, dbRole) =>
    post('/api/org/grants', { person_id: personId, connection_id: connectionId, db_role: dbRole }),
  revoke: (grantId) => del(`/api/org/grants/${grantId}`),
  access: () => get('/api/org/access'),
  setReadOnly: (connectionId, table, readOnly) =>
    post('/api/org/tables/readonly', { connection_id: connectionId, table, read_only: readOnly }),
}

// ------------------------------------ 10.3 databases, uploads, schema --

export const connections = {
  list: () => get('/api/connections'),
  /** {connection, checks[]}: the four checks of §8.3, one at a time. A failed
   *  check is an answer, not an error. */
  register: (form) => post('/api/connections', form),
  schema: (connectionId) => get(`/api/schema/${connectionId}`),
}

export const datasets = {
  /** {columns, inferred_types, suggested_name, warnings}; PROPOSED (step 5,
   *  gaps 13 and 14): with a destination, also the name it would create and
   *  why it would be refused, before anything is created. */
  preview: (file, destination = null) =>
    post(
      '/api/datasets/preview',
      form(destination ? { file, destination: JSON.stringify(destination) } : { file }),
    ),
  /** `destination` = {mode: 'new'|'existing', connection_id?, database_name?,
   *  table_name}, sent as a JSON string beside the file (§8.2). */
  upload: (file, destination) =>
    post('/api/datasets', form({ file, destination: JSON.stringify(destination) })),
}

function form(fields) {
  const data = new FormData()
  for (const [name, value] of Object.entries(fields)) data.append(name, value)
  return data
}

// ------------------------------------------------------ 10.4 asking --

export const ask = {
  /** Opens the §10.6 stream and returns the Response; read it with
   *  api/stream.js (the useAnswerStream hook does). */
  stream: ({ question, connectionId, threadId = null, persona }, { signal } = {}) =>
    openStream(
      '/api/ask',
      threadId == null
        ? { question, connection_id: connectionId, persona }
        : { question, connection_id: connectionId, thread_id: threadId, persona },
      { signal },
    ),

  /** The chosen reading of a clarification; the stream resumes at step 6. */
  clarify: (messageId, { clarificationId, optionId }, { signal } = {}) =>
    openStream(
      `/api/ask/${messageId}/clarify`,
      { clarification_id: clarificationId, option_id: optionId },
      { signal },
    ),

  feedback: (messageId, rating, comment = null) =>
    post(`/api/ask/${messageId}/feedback`, comment ? { rating, comment } : { rating }),

  threads: () => get('/api/threads'),
  thread: (threadId) => get(`/api/threads/${threadId}`),
}

// ---------------------------------------- 10.5 corrections, merges --

export const corrections = {
  /** {row, mode: applied|pending, edit_id?, merge_id?, recalculated}. */
  correct: (edit) => post('/api/rows/correct', edit),
  /** 409 with the live value when the cell has moved since (v6.1). */
  undo: (editId, note = null) =>
    post('/api/rows/undo', note ? { edit_id: editId, note } : { edit_id: editId }),
  merges: () => get('/api/merges'),
  /** `liveValue`, with apply_anyway only (D16): the "is now" value the owner
   *  was shown; the new request is raised against it, and goes stale again
   *  if the row has moved since. */
  resolve: (mergeId, decision, { reason = null, liveValue } = {}) =>
    post(`/api/merges/${mergeId}/resolve`, {
      decision,
      ...(reason ? { reason } : {}),
      ...(decision === 'apply_anyway' ? { live_value: liveValue ?? null } : {}),
    }),
}

// ------------------------------------------------------------- meta --

export const meta = {
  health: () => get('/api/health', { auth: false }),
}
