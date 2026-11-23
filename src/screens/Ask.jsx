import { useCallback, useEffect, useRef, useState } from 'react'
import { useSession } from '../session/SessionContext.jsx'
import Shell from '../components/Shell.jsx'
import Strip from '../components/Strip.jsx'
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
  const { connection, persona, personaLocked, setPersona } = useSession()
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

  // Keep the newest turn in view as it grows.
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' })
  }, [turns.length])

  const modeSwitch = (
    <>
      <span className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3">Mode</span>
      <div
        className="grid grid-flow-col auto-cols-fr border border-rule2 rounded-r overflow-hidden bg-panel w-184"
        role="group"
        aria-label="Reading mode"
        title={personaLocked ? 'A viewer grant is always answered in Readout' : undefined}
      >
        {[
          ['workbench', 'Workbench'],
          ['readout', 'Readout'],
        ].map(([value, label]) => (
          <button
            type="button"
            key={value}
            aria-pressed={persona === value}
            disabled={personaLocked && value !== 'readout'}
            onClick={() => setPersona(value)}
            className={
              'px-10 py-5 font-mono text-seal tracking-caps uppercase whitespace-nowrap transition-colors disabled:opacity-35 ' +
              (persona === value ? 'bg-solid text-on-solid font-medium' : 'text-ink2')
            }
          >
            {label}
          </button>
        ))}
      </div>
    </>
  )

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
            {connection && (
              <span className="inline-flex items-center h-20 px-6 rounded-hair border border-rule2 font-mono text-meta tracking-chip uppercase text-ink2">
                {connection.name} · {persona}
              </span>
            )}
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
        <div className="flex gap-12 mt-8 text-chip text-ink3 flex-wrap">
          <span>
            <Kbd>Enter</Kbd> to ask · <Kbd>Shift</Kbd>+<Kbd>Enter</Kbd> for a new line
          </span>
          <span className="ml-auto font-mono">Answers are logged for accuracy measurement</span>
        </div>
      </form>
    </div>
  )

  return (
    <Shell title="Ask" context={connection?.name} right={modeSwitch} footer={composer}>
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
              <span className="block font-mono text-tag tracking-chip uppercase text-ink3 mb-4">{probe.label}</span>
              <span className="text-small font-medium">{probe.question}</span>
            </button>
          ))}
        </div>
      )}

      <div data-testid="feed">
        {turns.map((turn) => (
          <Turn key={turn.id} request={turn.request} persona={persona} onDone={onDone} />
        ))}
      </div>
      <div ref={end} />
    </Shell>
  )
}

function Kbd({ children }) {
  return (
    <kbd className="font-mono text-meta border border-rule2 rounded-hair px-4 py-1 bg-sunk text-ink2">{children}</kbd>
  )
}
