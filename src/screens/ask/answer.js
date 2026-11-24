/**
 * Small, pure readings of an answer event (§10.6), shared by the card, the
 * ladder and their tests. Nothing here invents a value: each function only
 * reads what the server sent.
 */

/** The explanation, or null when it was withheld. The backend sends "" when
 *  the explainer failed (§4.1 step 11); "", null and absent are the same. */
export function explanationOf(answer) {
  const text = answer?.explanation
  return typeof text === 'string' && text.trim() !== '' ? text : null
}

/** Which of the six outcomes of §4.4 a terminal event is. An answer can be
 *  low-confidence (seal.escalated, A4) and incomplete at once; both are true
 *  and both are shown. */
export function outcomeOf(terminal) {
  if (!terminal) return null
  if (terminal.type !== 'answer') return terminal.type
  if (terminal.payload.seal.escalated) return 'lowconf'
  if (terminal.payload.incomplete) return 'incomplete'
  return 'answer'
}

/** The columns of the rows, in the order the server sent them. Rows are
 *  objects keyed by column name (§10.6, step 3). */
export function columnsOf(rows) {
  const seen = []
  for (const row of rows) for (const key of Object.keys(row)) if (!seen.includes(key)) seen.push(key)
  return seen
}

// An ISO 8601 timestamp at midnight (the server sends dates and times as ISO
// text, step 3 `plain`): a month or a day, whose time part says nothing.
const MIDNIGHT = /^(\d{4}-\d{2}-\d{2})T00:00(?::00(?:\.0+)?)?(?:Z|[+-]\d{2}:?\d{2})?$/

const INTEGER = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })
const DECIMAL = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

// A column holding a year: `year`, or any name ending `_year` (fiscal_year).
const YEAR_COLUMN = /^(?:year|.+_year)$/i

/**
 * A cell as a person reads it. Display only: the row the server sent is
 * never changed, and every chart and table reads the original value.
 *
 *   an integer        thousands grouped              482140 → 482,140
 *   ... in a year column, as written                 2025 → 2025
 *   any other number  grouped, two decimals          188.5 → 188.50
 *   a midnight time   the date alone                 2025-06-01T00:00:00+00:00 → 2025-06-01
 *   true / false      yes / no
 *
 * `column` is the name of the column the value came from, when known.
 */
export function formatCell(value, column = null) {
  if (value === null || value === undefined) return null
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return String(value)
    if (!Number.isInteger(value)) return DECIMAL.format(value)
    return column && YEAR_COLUMN.test(column) ? String(value) : INTEGER.format(value)
  }
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  const text = String(value)
  const midnight = MIDNIGHT.exec(text)
  return midnight ? midnight[1] : text
}

/** Whether `key` (a row's column) is the column an incomplete answer is
 *  short of. The server may name it with its table ("shipments.units"). */
export function isIncompleteColumn(incomplete, key) {
  if (!incomplete?.column) return false
  const column = incomplete.column
  return column === key || column.split('.').pop() === key
}

/** How the answer was reached, in one line, with the server's time (A3). */
export function routeSummary(seal, latency) {
  if (seal.route === 'local') return `answered locally in ${latency}`
  if (seal.escalated) return `escalated to Gemma — ${latency}`
  return `answered by Gemma in ${latency}`
}

/** "10:47": when a rate-limited person may ask again. */
export function clockAfter(seconds, now = new Date()) {
  const at = new Date(now.getTime() + seconds * 1000)
  return at.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
}
