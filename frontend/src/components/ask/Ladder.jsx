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

  return (
    <div className="border border-rule rounded-r bg-panel overflow-hidden" data-testid="rail-ladder">
      <div className="flex justify-between px-12 py-7 bg-sunk border-b border-rule font-mono text-eyebrow tracking-caps uppercase text-ink3">
        <span>Pipeline</span>
        <span>12 steps</span>
      </div>
      <ol className="py-5 m-0 list-none pl-0">
        {STAGE_NAMES.map((name, i) => (
          <li
            key={name}
            className={`flex items-center gap-10 h-24 px-12 text-note transition-colors ${ROW[steps[i]]}`}
            data-step={i + 1}
            data-state={steps[i]}
          >
            <span className="font-mono text-meta text-rule2 w-15 flex-none">{i + 1}</span>
            <span className={`w-11 flex-none grid place-items-center font-mono text-meta ${MARK[steps[i]]}`} aria-hidden="true">
              {GLYPH[steps[i]]}
            </span>
            <span className="flex-auto min-w-0 truncate">{name}</span>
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
