import { STAGE_NAMES } from '../../api/contract.js'
import { formatMs, LABEL, MODE } from '../SealBand.jsx'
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

export default function Ladder({ state, rail = false, seal = null }) {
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

  // The rail: no box, a line of stations. A segment fills as the step above
  // it finishes; the running station ripples; a tick pops in; a stop shakes.
  const doneCount = steps.filter((st) => st === 'done').length
  const tone = !summary ? null : terminal.type === 'answer' ? 'verified' : terminal.type === 'blocked' ? 'blocked' : 'caution'
  return (
    <div data-testid="rail-ladder">
      <div className="flex items-baseline justify-between font-mono text-eyebrow tracking-caps uppercase text-ink3">
        <span>Pipeline</span>
        <span className="tabular-nums">{status === 'idle' ? '12 steps' : `${doneCount} / 12`}</span>
      </div>
      <div className="h-3 rounded-pill bg-rule overflow-hidden mt-8 mb-20" aria-hidden="true">
        <div
          className={`h-full rounded-pill transition-all duration-700 ease-out ${BAR[tone ?? 'working']}`}
          style={{ width: `${(doneCount / 12) * 100}%` }}
        />
      </div>
      <ol className="m-0 p-0 list-none">
        {STAGE_NAMES.map((name, i) => {
          const st = steps[i]
          const next = steps[i + 1]
          const filled = st === 'done' && next !== undefined && next !== 'pending'
          return (
            <li key={name} className="flex gap-12" data-step={i + 1} data-state={st}>
              <div className="flex flex-col items-center w-18 flex-none">
                <span className="relative w-18 h-18 flex-none grid place-items-center">
                  {st === 'working' && (
                    <span className="absolute inset-0 rounded-pill bg-working motion-safe:animate-ripple" aria-hidden="true" />
                  )}
                  <span
                    key={st}
                    className={`relative w-18 h-18 rounded-pill grid place-items-center text-meta font-semibold transition-colors duration-300 ${NODE[st]} ${
                      st === 'done' || st === 'failed' ? 'motion-safe:animate-pop' : ''
                    } ${st === 'failed' ? 'motion-safe:animate-shake' : ''}`}
                    aria-hidden="true"
                  >
                    {st === 'done' ? '✓' : st === 'failed' ? '✕' : ''}
                  </span>
                </span>
                {i < 11 && (
                  <span className="relative w-2 flex-1 min-h-12 my-3 rounded-pill bg-rule overflow-hidden" aria-hidden="true">
                    <span
                      className={`absolute inset-x-0 top-0 rounded-pill transition-all duration-500 ease-out ${
                        next === 'failed' ? 'bg-blocked' : 'bg-verified'
                      }`}
                      style={{ height: filled ? '100%' : '0%' }}
                    />
                  </span>
                )}
              </div>
              <div className={`pb-10 min-w-0 transition-colors duration-300 ${ROW[st]}`}>
                <div className="text-note leading-18 truncate">{name}</div>
                {st === 'working' && (
                  <div className="font-mono text-meta text-working motion-safe:animate-fade">running…</div>
                )}
                <span className="sr-only">{st}</span>
              </div>
            </li>
          )
        })}
      </ol>
      {summary && (
        <div className="mt-10 pt-14 border-t border-rule motion-safe:animate-rise">
          <div className={`flex items-start gap-8 text-note ${TEXT[tone]}`}>
            <span className="font-semibold" aria-hidden="true">
              {tone === 'verified' ? '✓' : tone === 'blocked' ? '✕' : '!'}
            </span>
            <span className="text-ink2" data-testid="ladder-summary">{summary.text}</span>
          </div>
          {seal && <SealFacts {...seal} />}
        </div>
      )}
    </div>
  )
}

const NODE = {
  pending: 'bg-panel border-mark border-rule2',
  working: 'bg-working text-on-solid',
  done: 'bg-verified text-on-solid',
  failed: 'bg-blocked text-on-solid',
}
const BAR = { working: 'bg-working', verified: 'bg-verified', blocked: 'bg-blocked', caution: 'bg-caution' }
const TEXT = { verified: 'text-verified', blocked: 'text-blocked', caution: 'text-caution' }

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

const ROUTE = { local: 'Local model (CodeT5)', fallback: 'Gemma (fallback)' }

/** The seal (§3.5) as a short list of facts at the foot of the rail. */
export function SealFacts({ tone, route, confidence, showConfidence, latencyMs, rowCount, truncated, usedPending, note }) {
  const facts = []
  if (route) facts.push(['Model', ROUTE[route] ?? route])
  if (showConfidence)
    facts.push(['Confidence', typeof confidence === 'number' ? confidence.toFixed(2) : 'n/a'])
  if (latencyMs !== null && latencyMs !== undefined) facts.push(['Time', formatMs(latencyMs)])
  if (rowCount !== null && rowCount !== undefined)
    facts.push(['Rows', `${rowCount.toLocaleString('en-US')}${truncated ? ' (truncated)' : ''}`])
  return (
    <dl className="mt-12 mb-0 rounded-r bg-sunk px-12 py-10 grid grid-cols-2 gap-x-10 gap-y-7" data-testid="seal" data-tone={tone}>
      <dt className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 self-center">Outcome</dt>
      <dd className={`m-0 text-note font-semibold ${MODE[tone] ?? MODE.answer}`}>{LABEL[tone] ?? tone}</dd>
      {facts.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 self-center">{k}</dt>
          <dd className="m-0 text-note text-ink tabular-nums">{v}</dd>
        </div>
      ))}
      {usedPending && <dd className="col-span-2 m-0 text-note text-pending font-semibold">Includes your pending value</dd>}
      {note && <dd className="col-span-2 m-0 text-note text-ink3">{note}</dd>}
    </dl>
  )
}
