import Chip from './Chip.jsx'

/**
 * 32px tall, sunk ground, full answer width, hairline beneath. Carries
 * route · confidence · latency · rows, right-aligned, mono (§3.5).
 *
 * The seal is what makes an answer checkable at a glance: the tone says which
 * outcome this is, and the right-hand figures say how it was reached. A
 * failure never gets one (there is no answer to seal), which is why the
 * retry strip is a separate thing.
 *
 * v6.1: the time is the server's `done.latency_ms` (A3); the confidence is
 * shown only in Workbench, and reads "n/a" when the server sent none, which
 * is what it does when Gemma answered (A2, A4, §10.6). Readout carries
 * no confidence at all, and says what it withheld.
 */

const LABEL = {
  answer: 'answered',
  blocked: 'refused by the validator',
  clarify: 'asking back',
  refusal: 'cannot be answered',
  caution: 'low confidence',
  incomplete: 'short of data',
}

// The leading edge is the whole signal. Nothing else on the band is
// coloured, so a person scanning a thread sees the tone before a word.
const EDGE = {
  answer: 'border-l-verified',
  blocked: 'border-l-blocked',
  clarify: 'border-l-clarify',
  refusal: 'border-l-refusal',
  caution: 'border-l-caution',
  incomplete: 'border-l-caution',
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
    facts.push(
      typeof confidence === 'number' ? `confidence ${confidence.toFixed(2)}` : 'confidence n/a',
    )
  if (latencyMs !== null && latencyMs !== undefined) facts.push(formatMs(latencyMs))
  if (rowCount !== null && rowCount !== undefined)
    facts.push(`${rowCount.toLocaleString('en-US')} ${rowCount === 1 ? 'row' : 'rows'}`)
  if (truncated) facts.push('truncated')

  return (
    <div
      className={
        'flex items-center justify-between gap-12 h-32 px-12 bg-sunk border-b border-rule ' +
        `border-l-2 ${EDGE[tone] ?? EDGE.answer}`
      }
      data-testid="seal"
      data-tone={tone}
    >
      <div className="flex items-center gap-10 min-w-0">
        <Chip tone={chipTone(tone)}>{LABEL[tone] ?? tone}</Chip>
        {usedPending && (
          <span className="font-mono text-chip text-pending whitespace-nowrap">
            includes your pending values
          </span>
        )}
        {note && <span className="text-note text-ink2 truncate">{note}</span>}
      </div>
      <div className="flex items-center gap-14 font-mono text-chip text-ink3 whitespace-nowrap">
        {facts.map((fact, i) => (
          <span key={fact + i} className="flex items-center gap-14">
            {i > 0 && (
              <span className="text-rule2" aria-hidden="true">
                ·
              </span>
            )}
            <span>{fact}</span>
          </span>
        ))}
      </div>
    </div>
  )
}

function chipTone(tone) {
  if (tone === 'answer') return 'verified'
  if (tone === 'incomplete') return 'caution'
  return tone
}

/** A person reads "1.4 s", not "1412". Sub-second stays in milliseconds
 *  because "0.09 s" is harder to compare than "89 ms". */
export function formatMs(ms) {
  if (ms < 1000) return `${ms} ms`
  return `${(ms / 1000).toFixed(1)} s`
}
