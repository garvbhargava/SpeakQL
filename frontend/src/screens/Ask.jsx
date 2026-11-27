import { useCallback, useEffect, useRef, useState } from 'react'
import { useSession } from '../session/SessionContext.jsx'
import Shell from '../components/Shell.jsx'
import Strip from '../components/Strip.jsx'
import Ladder from '../components/ask/Ladder.jsx'
import Turn from '../components/ask/Turn.jsx'
import { PROBES } from './ask/probes.js'

/**
 * The Ask screen (mockup #screen-ask, with the v6.1 change list).
 *
 * Every answer on it comes from POST /api/ask, streamed (A5, test 133): the
 * page holds questions, never answers. The eight probes are the suggested
 * questions of §11.4, labelled as change list B gives them; pressing one
 * asks it, exactly as typing it would.
 *
 * A turn asked after another in the same feed carries the thread the server
 * named in the last `done`, so a follow-up is read in context (§4.1 step 3).
 */

let nextTurnId = 1

export default function Ask() {
  const { connection, persona } = useSession()
  const [turns, setTurns] = useState([])
  const [threadId, setThreadId] = useState(null)
  const [draft, setDraft] = useState('')
  const field = useRef(null)
  const end = useRef(null)

  // A different database is a different conversation.
  useEffect(() => {
    setTurns([])
    setThreadId(null)
  }, [connection?.id])

  const ask = useCallback(
    (question) => {
      const text = question.trim()
      if (!text || !connection) return
      const request = { question: text, connectionId: connection.id, threadId, persona }
      setTurns((list) => [...list, { id: nextTurnId++, request }])
      setDraft('')
    },
    [connection, threadId, persona],
  )

  const onDone = useCallback((done) => setThreadId(done.thread_id), [])
  // The newest turn's stream state, for the pipeline rail.
  const [live, setLive] = useState(null)
  const onState = useCallback((state) => setLive(state), [])

  // Keep the newest turn in view as it grows.
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' })
  }, [turns.length])

  // No reading-mode switch (Garv, 27 Nov 2026): an analyst's answers are always
  // Workbench, with the chart; a viewer grant is still answered in Readout
  // (SessionContext), as §3 requires.

  const composer = (
    <div className="relative z-3 flex-none border-t border-rule bg-panel px-22 pt-13 pb-15 shadow-lift-up">
      <form
        className="max-w-console mx-auto"
        onSubmit={(e) => {
          e.preventDefault()
          ask(draft)
        }}
      >
        <div className="border border-rule2 rounded-r bg-panel px-12 py-10 transition focus-within:border-focus-edge focus-within:shadow-ring">
          <label htmlFor="question" className="sr-only">
            Your question
          </label>
          <textarea
            id="question"
            ref={field}
            rows={1}
            value={draft}
            disabled={!connection}
            onChange={(e) => {
              setDraft(e.target.value)
              e.target.style.height = 'auto'
              e.target.style.height = `${e.target.scrollHeight}px`
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                ask(draft)
              }
            }}
            placeholder="Ask about sales, customers, shipments…"
            className="w-full border-0 bg-transparent text-base text-ink resize-none outline-none min-h-21 leading-normal placeholder:text-ink3 focus-visible:shadow-none"
          />
          <div className="flex items-center gap-8 mt-9">
            <div className="ml-auto">
              <button
                type="submit"
                disabled={!draft.trim() || !connection}
                className="border border-transparent rounded-r px-12 py-6 text-note bg-solid text-on-solid font-medium disabled:opacity-40"
              >
                Ask
              </button>
            </div>
          </div>
        </div>
      </form>
    </div>
  )

  return (
    <Shell title="Ask" context={connection?.name} footer={composer} aside={<Rail state={live} />}>
      {!connection && (
        <Strip className="mb-18">
          <b className="text-ink font-semibold">No database is granted to you yet.</b> Your owner grants
          access; until then there is nothing to ask.
        </Strip>
      )}

      {connection && turns.length === 0 && (
        <div className="grid grid-cols-2 max-work:grid-cols-1 gap-9 mb-18" data-testid="probes">
          {PROBES.map((probe) => (
            <button
              type="button"
              key={probe.key}
              onClick={() => ask(probe.question)}
              className="text-left px-13 py-11 border border-rule rounded-r bg-panel transition hover:border-ink2 hover:bg-sunk hover:-translate-y-1"
              data-testid="probe"
            >
              <span className="block font-mono text-tag tracking-mode uppercase text-ink3 mb-4">{probe.label}</span>
              <span className="text-small font-medium">{probe.question}</span>
            </button>
          ))}
        </div>
      )}

      <div data-testid="feed">
        {turns.map((turn, i) => (
          <Turn
            key={turn.id}
            request={turn.request}
            persona={persona}
            onDone={onDone}
            onState={i === turns.length - 1 ? onState : undefined}
          />
        ))}
      </div>
      <div ref={end} />
    </Shell>
  )
}

/** The pipeline rail: the newest question's twelve steps, as they run. */
const IDLE = { status: 'idle', steps: Array(12).fill('pending'), terminal: null, done: null }

function Rail({ state }) {
  return (
    <>
      <Ladder state={state ?? IDLE} rail />
      <p className="text-note text-ink3 leading-normal mt-12 mb-0">
        {state
          ? 'The newest question. Each step lights up when the server reports it.'
          : 'Ask a question to watch the twelve steps run, one event each.'}
      </p>
    </>
  )
}
