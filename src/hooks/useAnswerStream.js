/**
 * useAnswerStream: one question's answer, as it streams (§10.6, step 4a
 * item 3).
 *
 * It owns the stage ladder. Each `stage` event marks the step before it
 * done and itself working; a step the server never reached stays pending,
 * so a question refused at layer 1 shows no generation step (test 41). The
 * one terminal event decides the outcome; `done` closes the turn and carries
 * the server's time (A3) and the ids a follow-up needs.
 *
 * A clarification's chosen option resumes the same turn: POST
 * /api/ask/{message_id}/clarify, and the ladder continues from step 6 (C5).
 *
 * Leaving the screen or asking again cancels the stream in flight; nothing
 * from a cancelled stream reaches the state.
 */

import { useCallback, useEffect, useReducer, useRef } from 'react'
import api from '../api'
import { readAnswer } from '../api/stream.js'
import { fromStreamEvent } from '../api/errors.js'

export const STEP_COUNT = 12

const pending = () => Array(STEP_COUNT).fill('pending')

export const initialState = {
  status: 'idle', // idle | streaming | done | failed
  steps: pending(), // per step: pending | working | done | failed
  current: null, // the step now working
  lastStep: null, // the last step reached before step 12
  terminal: null, // {type, payload}
  done: null, // {message_id, latency_ms, thread_id}
  error: null, // ApiError: a failure, never a refusal
  clarification: null, // the clarification this turn answered, once resumed
  choice: null, // the option chosen for it
}

export function reducer(state, action) {
  switch (action.type) {
    case 'start':
      return { ...initialState, steps: pending() }

    case 'resume': {
      // Steps 1–5 ran before the clarification; the stream resumes at 6.
      const steps = state.steps.map((s, i) => (i < 5 ? 'done' : 'pending'))
      return {
        ...initialState,
        status: 'streaming',
        steps,
        clarification: action.clarification,
        choice: action.option,
      }
    }

    case 'opened':
      return { ...state, status: 'streaming' }

    case 'stage': {
      const step = action.step
      const steps = [...state.steps]
      if (state.current) steps[state.current - 1] = 'done'
      steps[step - 1] = 'working'
      return {
        ...state,
        steps,
        current: step,
        lastStep: step === STEP_COUNT ? (state.current ?? state.lastStep) : step,
      }
    }

    case 'terminal': {
      // The step that refused (or failed) is the last one reached before the
      // log was written; it is marked where it stopped the request.
      const steps = [...state.steps]
      const stopped = ['blocked', 'refusal', 'error'].includes(action.kind)
      if (stopped && state.lastStep) steps[state.lastStep - 1] = 'failed'
      return { ...state, steps, terminal: { type: action.kind, payload: action.payload } }
    }

    case 'done': {
      const steps = [...state.steps]
      if (state.current && steps[state.current - 1] === 'working') steps[state.current - 1] = 'done'
      const failed = state.terminal?.type === 'error'
      return {
        ...state,
        steps,
        current: null,
        done: action.done,
        status: failed ? 'failed' : 'done',
        error: failed ? fromStreamEvent(state.terminal.payload) : null,
      }
    }

    case 'failed': {
      const steps = [...state.steps]
      if (state.current) steps[state.current - 1] = 'failed'
      return { ...state, steps, current: null, status: 'failed', error: action.error }
    }

    default:
      return state
  }
}

export default function useAnswerStream() {
  const [state, dispatch] = useReducer(reducer, initialState)
  const controller = useRef(null)
  const last = useRef(null) // the last request, for "Try again"
  const snapshot = useRef(state)
  snapshot.current = state

  const run = useCallback(async (open, firstAction) => {
    controller.current?.abort()
    const mine = new AbortController()
    controller.current = mine
    const live = (action) => {
      if (controller.current === mine && !mine.signal.aborted) dispatch(action)
    }

    dispatch(firstAction)
    // Wait one microtask before sending. React's StrictMode mounts a turn,
    // unmounts it and mounts it again in the same tick while developing; a
    // request sent at once would reach the API twice, and the cancelled copy
    // would still write its query_log row. A request cancelled by then is
    // never sent.
    await null
    if (mine.signal.aborted) return
    try {
      const response = await open(mine.signal)
      live({ type: 'opened' })
      const { done } = await readAnswer(
        response,
        {
          onStage: ({ step }) => live({ type: 'stage', step }),
          onTerminal: (kind, payload) => live({ type: 'terminal', kind, payload }),
        },
        { signal: mine.signal },
      )
      live({ type: 'done', done })
    } catch (error) {
      live({ type: 'failed', error })
    }
  }, [])

  /** Ask a question: {question, connectionId, threadId?, persona}. */
  const start = useCallback(
    (request) => {
      last.current = { kind: 'start', request }
      return run((signal) => api.ask.stream(request, { signal }), { type: 'start' })
    },
    [run],
  )

  /** Answer the clarification this turn ended in; resumes at step 6. */
  const choose = useCallback(
    (option) => {
      const { terminal, done } = snapshot.current
      if (terminal?.type !== 'clarification' || !done) return Promise.resolve()
      const messageId = done.message_id
      const clarificationId = terminal.payload.clarification_id
      const clarification = terminal.payload
      last.current = { kind: 'choose', option, messageId, clarificationId, clarification }
      return run(
        (signal) => api.ask.clarify(messageId, { clarificationId, optionId: option.id }, { signal }),
        { type: 'resume', option, clarification },
      )
    },
    [run],
  )

  /** Run the last request again (a failure's one action). */
  const retry = useCallback(() => {
    const previous = last.current
    if (!previous) return Promise.resolve()
    if (previous.kind === 'start') return start(previous.request)
    return run(
      (signal) =>
        api.ask.clarify(
          previous.messageId,
          { clarificationId: previous.clarificationId, optionId: previous.option.id },
          { signal },
        ),
      { type: 'resume', option: previous.option, clarification: previous.clarification },
    )
  }, [run, start])

  const cancel = useCallback(() => {
    controller.current?.abort()
    controller.current = null
  }, [])

  // Leaving the screen cancels the stream in flight.
  useEffect(() => () => controller.current?.abort(), [])

  return { state, start, choose, retry, cancel }
}
