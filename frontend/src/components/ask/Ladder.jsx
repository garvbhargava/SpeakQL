import { STAGE_NAMES } from '../../api/contract.js'
import { formatMs } from '../SealBand.jsx'
import { routeSummary } from '../../screens/ask/answer.js'

/**
 * The twelve steps of §4, one row each, driven only by the server's stage
 * events (useAnswerStream). A step the server never reached stays an open
 * circle, so a question refused at layer 1 shows no generation step
 * (test 41). Once the turn ends in an outcome, the ladder folds to one
 * summary row carrying the server's time (A3, test 54); a failure keeps the
 * full ladder, so a person can see how far it got.
 */

const GLYPH = { pending: '○', working: '●', done: '✓', failed: '✕' }

const ROW = {
  pending: 'text-ink3',
  working: 'text-working font-medium',
  done: 'text-ink2',
  failed: 'text-blocked',
}

const MARK = {
  pending: 'text-rule2',
  working: 'text-working animate-step-pulse',
  done: 'text-verified',
  failed: 'text-blocked',
}

export default function Ladder({ state, rail = false }) {
  const { status, steps, terminal, done } = state
  const summary = status === 'done' && terminal && done ? summarise(state) : null

  // In the feed: one line. While the steps run it names the current one; once
  // the turn ends it folds to the summary with the server's time (A3, test 54).
  // The full twelve rows live in the rail beside the feed (Garv, 27 Nov 2026).
  if (!rail) {
    const at = current(steps)
    return (
      <div className="border border-rule rounded-r bg-panel overflow-hidden" data-testid="ladder">
        <div className="flex items-center gap-9 px-12 py-9 font-mono text-chip text-ink2 animate-fade">
          {summary ? (
            <>
              <span className="text-verified" aria-hidden="true">
                ✓
              </span>
              <span data-testid="ladder-summary">{summary.text}</span>
            </>
          ) : at ? (
            <>
              <span className={MARK[at.state]} aria-hidden="true">
                {GLYPH[at.state]}
              </span>
              <span className={ROW[at.state]}>
                {at.state === 'failed' ? 'stopped at' : 'step'} {at.index + 1} of 12 · {STAGE_NAMES[at.index]}
              </span>
            </>
          ) : (
            <span className="text-ink3">starting…</span>
          )}
        </div>
      </div>
    )
  }

  // The rail: a track down the marks fills to the furthest step reached; the
  // running row is swept by a soft light, a tick pops in, a stop shakes once.
  // The furthest step reached without a gap: a blocked question stops the
  // track where it was stopped, even though step 12 still records it.
  let reached = -1
  while (reached < 11 && steps[reached + 1] !== 'pending') reached += 1
  const fill = reached <= 0 ? 0 : (reached / 11) * TRACK
  const failed = steps.includes('failed')
  return (
    <div className="border border-rule rounded-r bg-panel overflow-hidden" data-testid="rail-ladder">
      <div className="flex justify-between px-12 py-7 bg-sunk border-b border-rule font-mono text-eyebrow tracking-caps uppercase text-ink3">
        <span>Pipeline</span>
        <span>{reached < 0 ? '12 steps' : `${steps.filter((st) => st === 'done').length} / 12`}</span>
      </div>
      <ol className="relative py-6 m-0 list-none pl-0">
        <span className="absolute left-43 top-18 w-2 h-264 rounded-pill bg-rule" aria-hidden="true" />
        <span
          className={`absolute left-43 top-18 w-2 rounded-pill transition-all duration-500 ease-out ${failed ? 'bg-blocked' : status === 'done' ? 'bg-verified' : 'bg-working'}`}
          style={{ height: fill }}
          aria-hidden="true"
        />
        {STAGE_NAMES.map((name, i) => (
          <li
            key={name}
            className={`relative flex items-center gap-10 h-24 px-12 text-note overflow-hidden transition-colors duration-300 ${ROW[steps[i]]} ${
              steps[i] === 'working' ? 'bg-tint-working' : ''
            } ${steps[i] === 'failed' ? 'motion-safe:animate-shake' : ''}`}
            data-step={i + 1}
            data-state={steps[i]}
          >
            {steps[i] === 'working' && (
              <span
                className="absolute inset-0 bg-linear-to-r from-transparent via-sweep to-transparent motion-safe:animate-sweep"
                aria-hidden="true"
              />
            )}
            <span className="relative font-mono text-meta text-rule2 w-15 flex-none">{i + 1}</span>
            <span
              key={steps[i]}
              className={`relative w-14 h-14 flex-none grid place-items-center rounded-pill bg-panel font-mono text-meta ${MARK[steps[i]]} ${
                steps[i] === 'done' || steps[i] === 'failed' ? 'motion-safe:animate-pop' : ''
              }`}
              aria-hidden="true"
            >
              {GLYPH[steps[i]]}
            </span>
            <span className="relative flex-auto min-w-0 truncate">{name}</span>
            <span className="sr-only">{steps[i]}</span>
          </li>
        ))}
      </ol>
      {summary && (
        <div className="flex items-start gap-8 px-12 py-9 border-t border-rule font-mono text-chip text-ink2 animate-fade">
          <span className="text-verified" aria-hidden="true">
            ✓
          </span>
          <span>{summary.text}</span>
        </div>
      )}
    </div>
  )
}

const TRACK = 264 // eleven rows of 24 px between the first mark and the last

/** The step to name in the feed's one line: the one working, else the last failed, else the last done. */
function current(steps) {
  let pick = null
  steps.forEach((state, index) => {
    if (state === 'working' || state === 'failed') pick = { state, index }
    else if (state === 'done' && (!pick || pick.state === 'done')) pick = { state, index }
  })
  return pick
}

function summarise({ terminal, done, lastStep }) {
  const time = formatMs(done.latency_ms)
  const { type, payload } = terminal
  if (type === 'answer')
    return { text: routeSummary(payload.seal, time) }
  if (type === 'clarification')
    return { text: `paused at step ${lastStep ?? 5} — asking back · ${time}` }
  if (type === 'blocked')
    return {
      text:
        payload.layer === 1
          ? `blocked at layer 1 — before generation · ${time}`
          : `blocked at layer ${payload.layer} — nothing reached the database · ${time}`,
    }
  if (type === 'refusal')
    return { text: `refused — the data cannot answer it · ${time}` }
  return null
}
