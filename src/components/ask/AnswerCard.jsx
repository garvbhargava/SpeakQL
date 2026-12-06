import { useState } from 'react'
import api from '../../api'
import { READOUT_NOTE } from '../SealBand.jsx'
import Chip from '../Chip.jsx'
import Strip from '../Strip.jsx'
import Chart from './Chart.jsx'
import Gaps from './Gaps.jsx'
import { columnsOf, explanationOf, formatCell, isIncompleteColumn, outcomeOf } from '../../screens/ask/answer.js'

/**
 * The answer card: the six outcomes of §4.4, each from the one terminal
 * event the server sent (§10.6). The seal (outcome, model, confidence, time,
 * rows) is shown under the pipeline in the rail (Garv, 27 Nov 2026): sealOf.
 *
 *   answer          the number, the rows, the chart (Workbench), the explanation
 *   low confidence  the same, with the amber strip, exactly when seal.escalated (A4)
 *   incomplete      the number marked short, how many rows were excluded
 *   blocked         the rule and the layer; for a generated statement, its kind
 *   clarification   2–4 readings to choose from, no number
 *   refusal         the reason, and what data would be needed
 *
 * Workbench and Readout differ only in the chart and the confidence (A2).
 * Every row is shown in both. No SQL anywhere: no event carries any (A1).
 */
export default function AnswerCard({ terminal, done, persona, onChoose, choosing = false, onCorrected }) {
  const outcome = outcomeOf(terminal)
  const latencyMs = done?.latency_ms
  const { payload } = terminal

  return (
    <article
      className="bg-panel border border-rule rounded-r overflow-hidden animate-card-in"
      data-testid="answer-card"
      data-outcome={outcome}
    >
      {terminal.type === 'answer' && (
        <Answer answer={payload} outcome={outcome} persona={persona} latencyMs={latencyMs} messageId={done?.message_id} onCorrected={onCorrected} />
      )}
      {terminal.type === 'blocked' && <Blocked blocked={payload} latencyMs={latencyMs} />}
      {terminal.type === 'clarification' && (
        <Clarification clarification={payload} latencyMs={latencyMs} onChoose={onChoose} choosing={choosing} />
      )}
      {terminal.type === 'refusal' && (
        <Refusal refusal={payload} latencyMs={latencyMs} messageId={done?.message_id} />
      )}
    </article>
  )
}

/** The seal of a finished turn, for the pipeline rail (§3.5, A2–A4). */
export function sealOf(terminal, done, persona) {
  const outcome = outcomeOf(terminal)
  const latencyMs = done?.latency_ms ?? null
  if (terminal.type === 'answer') {
    const { seal } = terminal.payload
    const workbench = persona === 'workbench'
    return {
      tone: outcome === 'lowconf' ? 'caution' : outcome === 'incomplete' ? 'incomplete' : 'answer',
      route: seal.route,
      confidence: seal.confidence,
      showConfidence: workbench,
      latencyMs,
      rowCount: seal.row_count,
      truncated: seal.truncated,
      usedPending: seal.used_pending,
      note: workbench ? undefined : READOUT_NOTE,
    }
  }
  const tone = { blocked: 'blocked', clarification: 'clarify', refusal: 'refusal' }[terminal.type] ?? 'answer'
  return { tone, latencyMs }
}

// --------------------------------------------------------------- answer --

function Answer({ answer, outcome, persona, latencyMs, messageId, onCorrected }) {
  const { seal, incomplete, rows } = answer
  const workbench = persona === 'workbench'
  const explanation = explanationOf(answer)
  const tone = outcome === 'lowconf' ? 'caution' : outcome === 'incomplete' ? 'incomplete' : 'answer'

  return (
    <>
      <div className="px-18 pt-16 pb-18">
        <div className="flex items-baseline gap-11 flex-wrap mb-14">
          <span
            className="font-mono text-headline font-medium tracking-headline leading-headline tabular-nums"
            data-testid="headline"
          >
            {answer.headline}
          </span>
          {seal.escalated && (
            <span data-testid="assumption-chip">
              <Chip tone="awaiting">Assumption made</Chip>
            </span>
          )}
        </div>

        {seal.escalated && (
          <Strip tone="caution" label="Note" className="mb-15" data-testid="low-confidence">
            Low confidence. The local model&apos;s query was
            not used (it was not confident enough, or the database refused it), so Gemma wrote this
            one instead. Check how the question was read before you quote the number.
          </Strip>
        )}

        {incomplete && (
          <Strip tone="caution" label="Note" className="mb-15" data-testid="incomplete">
            {plural(incomplete.excluded_rows, 'row')} {incomplete.excluded_rows === 1 ? 'has' : 'have'} no
            value in {String(incomplete.column).split('.').pop()}. Rows with no value are excluded from the
            total rather than counted as zero, so the number above is short until they are filled in.
          </Strip>
        )}

        {workbench && <Chart chart={answer.chart} rows={rows} />}

        <RowsToggle rows={rows} truncated={answer.truncated} incomplete={incomplete} pendingCells={answer.pending_cells} />

        {incomplete?.rows && (
          <Gaps incomplete={incomplete} pendingCells={incomplete.pending_cells} onCorrected={onCorrected} />
        )}

        {explanation && (
          <p className="text-body leading-prose mt-0 mb-16 max-w-measure" data-testid="explanation">
            {explanation}
          </p>
        )}

        <Feedback messageId={messageId} />
      </div>
    </>
  )
}

/** The rows behind the answer, closed by default: a quiet text link opens
 *  and closes the table. Every row is still there, in both personas (A2). */
function RowsToggle(props) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="block mt-4 mb-14 p-0 bg-transparent border-0 text-note text-ink2 underline underline-offset-2 hover:text-ink"
      >
        {open ? 'Hide the rows' : `Show the rows (${plural(props.rows.length, 'row')})`}
      </button>
      {open && <Rows {...props} />}
    </>
  )
}

function Rows({ rows, truncated, incomplete, pendingCells = [] }) {
  const columns = columnsOf(rows)
  // A column of numbers is right-aligned, heading and cells alike (mockup).
  const numeric = (c) => rows.some((r) => typeof r[c] === 'number')
  return (
    <section className="mt-4">
      <div className="flex justify-between items-baseline gap-10 mb-8">
        <h4 className="text-small font-semibold m-0">The rows behind this answer</h4>
        <span className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3">
          {truncated ? 'cut at the row limit' : plural(rows.length, 'row')}
        </span>
      </div>
      {rows.length === 0 ? (
        <Strip className="mb-14">No rows came back.</Strip>
      ) : (
        <div className="border border-rule rounded-r overflow-x-auto mb-14">
          <table className="border-collapse w-full text-note" data-testid="rows">
            <thead>
              <tr>
                {columns.map((c) => (
                  <th
                    key={c}
                    className={
                      'font-mono text-eyebrow tracking-caps uppercase text-ink3 font-normal px-12 py-8 bg-sunk ' +
                      `border-b border-rule whitespace-nowrap ${numeric(c) ? 'text-right' : 'text-left'}`
                    }
                  >
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={i} className="[&:last-child>td]:border-b-0">
                  {columns.map((c) => {
                    const value = formatCell(row[c], c)
                    const numeric = typeof row[c] === 'number'
                    // §7.3, D10 gap 2: the member's own pending value, in purple.
                    const pending = pendingCells.some((p) => p.row === i && p.column === c)
                    return (
                      <td
                        key={c}
                        className={`px-12 py-7 border-b border-rule whitespace-nowrap ${numeric ? 'font-mono text-right tabular-nums' : ''} ${pending ? 'text-pending font-medium' : ''}`}
                        data-pending={pending || undefined}
                      >
                        {value ??
                          // A gap (§7.1) is a missing value in the column the
                          // answer is short of; any other empty cell is just
                          // empty, and must not look like something to fill.
                          (isIncompleteColumn(incomplete, c) ? (
                            <span
                              className="inline-block min-w-44 h-16 border-b-2 border-dashed border-caution align-middle"
                              aria-label="no value"
                              data-testid="gap"
                            />
                          ) : (
                            <span className="text-ink3" aria-label="no value" data-testid="empty">
                              —
                            </span>
                          ))}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function Feedback({ messageId }) {
  const [rating, setRating] = useState(null)
  const [failed, setFailed] = useState(false)
  if (!messageId) return null

  const rate = async (value) => {
    setRating(value)
    setFailed(false)
    try {
      await api.ask.feedback(messageId, value)
    } catch {
      setRating(null)
      setFailed(true)
    }
  }

  const button = (value, glyph, label) => (
    <button
      type="button"
      aria-label={label}
      aria-pressed={rating === value}
      onClick={() => rate(value)}
      className={
        'w-26 h-24 grid place-items-center border rounded-r transition-colors ' +
        (rating === value ? 'bg-solid text-on-solid border-transparent' : 'bg-panel border-rule2 hover:bg-sunk')
      }
    >
      {glyph}
    </button>
  )

  return (
    <div className="flex items-center gap-9 pt-13 border-t border-rule flex-wrap">
      <span className="font-mono text-eyebrow tracking-caps uppercase text-ink3">Was this right?</span>
      {button('up', '↑', 'Yes')}
      {button('down', '↓', 'No')}
      {failed && <span className="text-note text-ink3">That rating was not saved.</span>}
    </div>
  )
}

// -------------------------------------------------------------- blocked --

// Statement kinds that write or change structure. speakql_ro, the role every
// read runs under, holds none of these privileges (§9.2), so for these the
// database itself would have refused too (mockup, destructive probe).
const WRITES = ['DELETE', 'UPDATE', 'INSERT', 'MERGE', 'DROP', 'TRUNCATE', 'ALTER', 'CREATE', 'GRANT', 'REVOKE', 'COPY']

const LAYERS = [
  [1, 'Intent gatekeeper', 'before generation'],
  [2, 'AST validator', 'after generation'],
  [3, 'Database role', 'at the database'],
  [4, 'Edit validator', 'write path only'],
]

function Blocked({ blocked, latencyMs }) {
  const { rule, layer, statement_kind: kind } = blocked
  return (
    <>
      <div className="px-18 pt-16 pb-18">
        <p className="text-body leading-prose mt-0 mb-13 max-w-measure">
          {layer === 1 ? (
            <>
              Refused at <b>layer 1</b>, before anything was generated: <b>{rule}</b>. Nothing was
              written, and nothing ran.
            </>
          ) : (
            <>
              Refused at <b>layer {layer}</b>: <b>{rule}</b>. Nothing reached the database.
            </>
          )}
        </p>
        {kind && (
          <div className="mb-13" data-testid="statement-kind">
            <Chip tone="blocked">{kind} refused</Chip>
          </div>
        )}
        <ol className="border border-rule rounded-r overflow-hidden m-0 pl-0 list-none" data-testid="layers">
          {LAYERS.map(([n, name, when]) => {
            const state = n < layer ? 'passed' : n === layer ? 'caught' : 'not reached'
            return (
              <li
                key={n}
                data-layer={n}
                data-state={state}
                className={
                  'flex items-center gap-10 px-12 py-8 text-note border-b border-rule last:border-b-0 ' +
                  (state === 'caught' ? 'bg-wash-blocked text-ink font-medium' : 'text-ink2')
                }
              >
                <span
                  className={`w-13 font-mono text-chip ${state === 'caught' ? 'text-blocked' : state === 'passed' ? 'text-verified' : 'text-rule2'}`}
                  aria-hidden="true"
                >
                  {state === 'caught' ? '✕' : state === 'passed' ? '✓' : '○'}
                </span>
                Layer {n} — {name}
                <span className="ml-auto text-code text-ink3 font-normal text-right">
                  {state === 'caught' ? 'caught it here' : state === 'passed' ? 'passed' : when}
                </span>
              </li>
            )
          })}
        </ol>
        {layer === 2 && kind && WRITES.includes(kind.toUpperCase()) && (
          <Strip tone="blocked" label="Note" className="mt-14" data-testid="layer-3-note">
            <b className="text-ink font-semibold">Even if the validator had passed it</b>, layer 3 would
            have failed it at the database: <code className="text-code">speakql_ro</code> holds no {kind}{' '}
            privilege of any kind.
          </Strip>
        )}
      </div>
    </>
  )
}

// -------------------------------------------------------- clarification --

function Clarification({ clarification, latencyMs, onChoose, choosing }) {
  return (
    <>
      <div className="px-18 pt-16 pb-18">
        <p className="text-body leading-prose mt-0 mb-14 max-w-measure">
          More than one reading of this question is defensible, and they give different answers.
          Rather than guess, pick one.
        </p>
        <div className="flex flex-col gap-7 mt-2 mb-14" data-testid="options">
          {clarification.options.map((option) => (
            <button
              type="button"
              key={option.id}
              disabled={choosing || !onChoose}
              onClick={() => onChoose?.(option)}
              className="flex items-center gap-11 px-13 py-11 border border-rule2 rounded-r bg-panel text-left transition hover:border-clarify hover:bg-wash-clarify hover:translate-x-2 disabled:opacity-50 disabled:hover:translate-x-0"
            >
              <span className="font-semibold text-small">{option.label}</span>
              <span className="ml-auto font-mono text-chip text-ink3 text-right">{option.definition}</span>
            </button>
          ))}
        </div>
        <Strip label="Note">
          One round, then it commits. The reading you choose
          is recorded with this answer, and the question continues from there.
        </Strip>
      </div>
    </>
  )
}

// -------------------------------------------------------------- refusal --

function Refusal({ refusal, latencyMs, messageId }) {
  return (
    <>
      <div className="px-18 pt-16 pb-18">
        <p className="text-body leading-prose mt-0 mb-13 max-w-measure" data-testid="reason">
          {refusal.reason}
        </p>
        <Strip className="mb-14" data-testid="would-need">
          <b className="text-ink font-semibold">What would make this answerable:</b> {refusal.would_need}
        </Strip>
        <Feedback messageId={messageId} />
      </div>
    </>
  )
}

function plural(n, word) {
  return `${n.toLocaleString('en-US')} ${word}${n === 1 ? '' : 's'}`
}
