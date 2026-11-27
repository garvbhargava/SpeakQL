import { useEffect, useRef, useState } from 'react'
import useAnswerStream from '../../hooks/useAnswerStream.js'
import { KINDS } from '../../api/errors.js'
import { clockAfter } from '../../screens/ask/answer.js'
import AnswerCard from './AnswerCard.jsx'
import Strip from '../Strip.jsx'
import { Correction } from './Gaps.jsx'

/**
 * One question and its answer, as it streams. The question is asked once,
 * when the turn appears; the persona can change afterwards without asking
 * again (test 65), because the card only decides what to show.
 */
export default function Turn({ request, persona, onDone, onState }) {
  const { state, start, choose, retry } = useAnswerStream()
  const reported = useRef(null)
  // Corrections made from this answer. After each one the answer is asked
  // again (D10: no rerun route), so it recalculates on screen.
  const [edits, setEdits] = useState([])
  const corrected = (item) => {
    setEdits((list) => [...list, { ...item, key: list.length }])
    start(request)
  }

  useEffect(() => {
    start(request)
  }, [request, start])

  // Tell the screen when the turn has finished, once per `done`, so a
  // follow-up can name the thread (§14.2 step 12).
  useEffect(() => {
    if (state.done && reported.current !== state.done) {
      reported.current = state.done
      onDone?.(state.done)
    }
  }, [state.done, onDone])

  // The newest turn shows its twelve steps in the rail beside the feed.
  useEffect(() => {
    onState?.(state)
  }, [state, onState])

  const { status, terminal, done, error, choice } = state
  const answered = terminal && terminal.type !== 'error'

  return (
    <section className="mb-22" data-testid="turn" data-status={status}>
      <div className="flex gap-9 items-baseline mb-11">
        <h3 className="text-lead font-semibold tracking-tight m-0" data-testid="question">
          {request.question}
        </h3>
      </div>

      {choice && (
        <Strip className="mb-11" data-testid="understood-as">
          <b className="text-ink font-semibold">Understood as:</b> {choice.label}, {choice.definition}.
        </Strip>
      )}

      {!answered && status === 'streaming' && <Working />}

      {answered && (
        <div>
          <AnswerCard
            terminal={terminal}
            done={done}
            persona={persona}
            onChoose={status === 'done' ? choose : undefined}
            choosing={status === 'streaming'}
            onCorrected={corrected}
          />
        </div>
      )}

      {edits.map((item) => (
        <Correction key={item.key} item={item} onUndone={() => start(request)} />
      ))}

      {status === 'failed' && error && <Failure error={error} onRetry={retry} />}
    </section>
  )
}

/** A failure, not a refusal: the retry strip, never a seal band, because
 *  there is no answer to seal (Frontend Specification §13). */
function Failure({ error, onRetry }) {
  const limited = error.kind === KINDS.RATE_LIMITED
  return (
    <div className="mt-11" role="alert" data-testid="failure">
      <Strip tone={limited ? 'awaiting' : 'blocked'}>
        <b className="text-ink font-semibold">{error.message}</b>
        {limited && error.retryAfter != null && (
          <>
            {' '}
            Asking resumes at <span className="font-mono">{clockAfter(error.retryAfter)}</span>. There is
            nothing to retry until then.
          </>
        )}
        {!limited && error.action && (
          <div className="mt-10">
            <button
              type="button"
              onClick={onRetry}
              className="border border-rule2 rounded-r px-12 py-6 text-note bg-panel hover:bg-sunk transition-colors"
            >
              {error.action}
            </button>
          </div>
        )}
      </Strip>
    </div>
  )
}

/** While the steps run (they are shown in the rail), a quiet placeholder. */
function Working() {
  return (
    <div className="relative overflow-hidden border border-rule rounded-card bg-panel px-18 py-16" aria-hidden="true">
      <span className="absolute inset-0 bg-linear-to-r from-transparent via-sweep to-transparent motion-safe:animate-sweep" />
      <div className="h-24 w-140 rounded-r bg-sunk mb-12" />
      <div className="h-10 w-4/5 rounded-r bg-sunk mb-8" />
      <div className="h-10 w-3/5 rounded-r bg-sunk" />
    </div>
  )
}
