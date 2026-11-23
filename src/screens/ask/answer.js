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

/** A cell as a person reads it: numbers grouped, nothing rounded away. */
export function formatCell(value) {
  if (value === null || value === undefined) return null
  if (typeof value === 'number') return value.toLocaleString('en-US', { maximumFractionDigits: 6 })
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  return String(value)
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
