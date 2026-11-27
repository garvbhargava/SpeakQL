/**
 * The seal band, as explorations/mockup.html draws it (.seal): at least 32px tall, the
 * full answer width, a hairline beneath, 10.5px mono. The outcome is named
 * first, uppercase, in its colour, and an outcome that needs attention
 * (asking back, blocked, low confidence, short of data) tints the whole
 * band. Then how it was reached: route · confidence · time · rows.
 *
 * A failure never gets one: there is no answer to seal, which is why the
 * retry strip is a separate thing.
 *
 * v6.1: the time is the server's `done.latency_ms` (A3); the confidence is
 * shown only in Workbench, and reads "n/a" when the server sent none, which
 * is what it does when Gemma answered (A2, A4, §10.6). Readout carries no
 * confidence at all, and says what it withheld.
 */

export const LABEL = {
  answer: 'Answered',
  incomplete: 'Incomplete',
  caution: 'Low confidence',
  clarify: 'Clarification needed',
  blocked: 'Blocked',
  refusal: 'Cannot answer',
}

// The band's ground: tinted where the outcome needs attention. Spelled out
// in full so Tailwind finds every class.
const GROUND = {
  answer: 'bg-sunk',
  incomplete: 'bg-seal-caution',
  caution: 'bg-seal-caution',
  clarify: 'bg-seal-clarify',
  blocked: 'bg-seal-blocked',
  refusal: 'bg-sunk',
}

export const MODE = {
  answer: 'text-verified',
  incomplete: 'text-caution',
  caution: 'text-caution',
  clarify: 'text-clarify',
  blocked: 'text-blocked',
  refusal: 'text-refusal',
}

export const READOUT_NOTE = 'Chart withheld · data shown in full'

export default function SealBand({
  tone = 'answer',
  route,
  confidence,
  showConfidence = false,
  latencyMs,
  rowCount,
  truncated = false,
  usedPending = false,
  note,
}) {
  const facts = []
  if (route) facts.push(route)
  if (showConfidence)
    facts.push(typeof confidence === 'number' ? `confidence ${confidence.toFixed(2)}` : 'confidence n/a')
  if (latencyMs !== null && latencyMs !== undefined) facts.push(formatMs(latencyMs))
  if (rowCount !== null && rowCount !== undefined)
    facts.push(`${rowCount.toLocaleString('en-US')} ${rowCount === 1 ? 'row' : 'rows'}`)
  if (truncated) facts.push('truncated')

  const sep = (
    <span className="text-rule2" aria-hidden="true">
      ·
    </span>
  )

  return (
    <div
      className={
        'flex items-center flex-wrap gap-9 min-h-32 px-13 py-6 border-b border-rule font-mono ' +
        `text-seal tracking-figures text-ink2 ${GROUND[tone] ?? GROUND.answer}`
      }
      data-testid="seal"
      data-tone={tone}
    >
      <span className={`font-semibold uppercase tracking-mode ${MODE[tone] ?? MODE.answer}`}>
        {LABEL[tone] ?? tone}
      </span>
      {facts.map((fact, i) => (
        <span key={fact + i} className="contents">
          {sep}
          <span>{fact}</span>
        </span>
      ))}
      {usedPending && (
        <>
          {sep}
          <span className="text-pending font-semibold">includes your pending value</span>
        </>
      )}
      {note && <span className="ml-auto">{note}</span>}
    </div>
  )
}

/** A person reads "1.4 s", not "1412". Sub-second stays in milliseconds
 *  because "0.09 s" is harder to compare than "89 ms". */
export function formatMs(ms) {
  if (ms < 1000) return `${ms} ms`
  return `${(ms / 1000).toFixed(1)} s`
}
