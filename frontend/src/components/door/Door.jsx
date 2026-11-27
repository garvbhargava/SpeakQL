import { useEffect, useRef, useState } from 'react'
import Brand from '../Brand.jsx'

/**
 * The front door's pieces (mockup #authRoot), shared by sign-in, sign-up
 * and accepting an invitation: the column, the hint line, the buttons, and
 * the six-digit code step (§3.5).
 */

export const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const DIGITS = 6

export function Door({ children }) {
  return (
    <main className="min-h-full grid place-items-center px-24 py-40 overflow-y-auto">
      <div className="w-full max-w-console grid md:grid-cols-2 bg-panel border border-rule rounded-r shadow-lift overflow-hidden animate-rise">
        <section className="px-40 py-44 flex flex-col">
          <div className="mb-34">
            <Brand />
          </div>
          {children}
        </section>
        <HowItWorks />
      </div>
    </main>
  )
}

/** The right half of the front door: what SpeakQL does, in three plain steps.
 *  Static and true of every answer; no scripted example (A5, CLAUDE.md 6-7). */
const STEPS = [
  ['Ask in plain English', 'Type a question the way you would ask a colleague. No SQL needed.'],
  ['Checked before it runs', 'The query is read-only and validated by four safety layers.'],
  ['A clear answer', 'A number, a chart, a one-line explanation, and every row behind it.'],
]

function HowItWorks() {
  return (
    <aside className="hidden md:flex flex-col justify-between gap-30 bg-sunk border-l border-rule px-40 py-44">
      <div>
        <div className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 mb-22">How it works</div>
        <ol className="list-none m-0 p-0 flex flex-col gap-22">
          {STEPS.map(([title, text], i) => (
            <li key={title} className="flex gap-13">
              <span className="w-24 h-24 flex-none rounded-pill border border-rule2 bg-panel grid place-items-center font-mono text-meta text-ink2">
                {i + 1}
              </span>
              <span>
                <span className="block text-small font-semibold leading-tight mb-4">{title}</span>
                <span className="block text-note text-ink2 leading-normal">{text}</span>
              </span>
            </li>
          ))}
        </ol>
      </div>
      <div className="flex gap-8 items-start text-note text-ink2 leading-normal border-t border-rule pt-16">
        <span className="w-6 h-6 rounded-pill bg-verified mt-6 flex-none" aria-hidden="true" />
        <span>Questions can only read. Nothing you ask can change your data, and each company sees only its own.</span>
      </div>
    </aside>
  )
}

export function Title({ children }) {
  return (
    <h2 className="text-title font-semibold tracking-title leading-tight text-balance mt-0 mb-8">{children}</h2>
  )
}

export function Lede({ children }) {
  return <p className="text-ink2 mt-0 mb-20 text-body leading-loose">{children}</p>
}

export function Hint({ tone = 'idle', children }) {
  const dot = tone === 'no' ? 'bg-blocked' : tone === 'new' ? 'bg-clarify' : tone === 'ok' ? 'bg-verified' : 'bg-ink3'
  return (
    <div
      className="text-note mt-10 text-ink2 min-h-36 flex gap-8 leading-normal"
      role={tone === 'no' ? 'alert' : undefined}
    >
      <span className={`w-5 h-5 rounded-pill mt-6 flex-none ${dot}`} aria-hidden="true" />
      <span>{children}</span>
    </div>
  )
}

export function Primary({ children, wide = false, ...rest }) {
  return (
    <button
      type="button"
      className={`border border-transparent rounded-r text-note bg-solid text-on-solid font-medium disabled:opacity-40 ${
        wide ? 'w-full px-16 py-11' : 'px-12 py-6'
      }`}
      {...rest}
    >
      {children}
    </button>
  )
}

export function Secondary({ children, ...rest }) {
  return (
    <button
      type="button"
      className="border border-rule2 rounded-r px-12 py-6 text-note bg-panel hover:bg-sunk disabled:opacity-40"
      {...rest}
    >
      {children}
    </button>
  )
}

export function EmailField({ value, onChange }) {
  return (
    <>
      <label htmlFor="email" className="block text-note font-medium text-ink2 mb-6">
        Email
      </label>
      <input
        id="email"
        type="email"
        autoComplete="email"
        spellCheck={false}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="you@company.com"
        className="w-full border border-rule2 rounded-r px-13 py-11 text-base bg-panel text-ink outline-none transition focus:border-focus-edge focus:shadow-ring"
      />
    </>
  )
}

/** What a person reads when a request was refused or limited. */
export function problemText(error) {
  return error?.retryAfter ? `${error.message} Try again in ${error.retryAfter} s.` : error?.message
}

/**
 * The six boxes, Continue, and the way back (mockup step 3). Continue is
 * enabled once all six digits are in, and Enter in any box does the same;
 * nothing is sent before the person says so.
 *
 * `onVerify(code)` resolves when the session exists (the parent moves on)
 * or throws an ApiError, which is shown here. `onResend()` asks for a new
 * code and may resolve to {ttl, resendAfter} from the server.
 */
export function CodeStep({ email, lede, ttl = null, resendAfter = 0, onVerify, onResend, onBack }) {
  const [code, setCode] = useState(Array(DIGITS).fill(''))
  const [problem, setProblem] = useState(null)
  const [verifying, setVerifying] = useState(false)
  const [busy, setBusy] = useState(false)
  const [lifetime, setLifetime] = useState(ttl)
  const [wait, setWait] = useState(resendAfter ?? 0)
  const boxes = useRef([])

  useEffect(() => {
    boxes.current[0]?.focus()
  }, [])

  // The resend countdown, from the server's resend_after.
  useEffect(() => {
    if (wait <= 0) return undefined
    const timer = setTimeout(() => setWait((s) => s - 1), 1000)
    return () => clearTimeout(timer)
  }, [wait])

  const complete = code.every((d) => d !== '')

  const verify = async () => {
    if (!complete || verifying) return
    setVerifying(true)
    setProblem(null)
    try {
      await onVerify(code.join(''))
    } catch (error) {
      setVerifying(false)
      setCode(Array(DIGITS).fill(''))
      setProblem(problemText(error))
      setTimeout(() => boxes.current[0]?.focus(), 0)
    }
  }

  const resend = async () => {
    setBusy(true)
    setProblem(null)
    try {
      const again = await onResend()
      if (again?.ttl) setLifetime(again.ttl)
      setWait(again?.resendAfter ?? 0)
      setCode(Array(DIGITS).fill(''))
      boxes.current[0]?.focus()
    } catch (error) {
      setProblem(problemText(error))
    } finally {
      setBusy(false)
    }
  }

  const type = (index, raw) => {
    const typed = raw.replace(/\D/g, '')
    const next = [...code]
    // A pasted code fills the boxes from here on.
    for (let i = 0; i < typed.length && index + i < DIGITS; i += 1) next[index + i] = typed[i]
    if (!typed) next[index] = ''
    setCode(next)
    const focus = Math.min(index + typed.length, DIGITS - 1)
    if (typed) boxes.current[focus]?.focus()
  }

  if (verifying)
    return (
      <div className="flex flex-col items-center gap-16 pt-34 pb-10 text-center" role="status">
        <div className="w-44 h-44 rounded-pill border-2 border-rule2 border-t-ink animate-spin-ring" aria-hidden="true" />
        <div className="text-small text-ink2">Checking the code</div>
      </div>
    )

  return (
    <div className="animate-rise">
      <Title>Check your email.</Title>
      <Lede>
        {lede ?? (
          <>
            We sent a six-digit code to <span className="font-mono text-ink">{email}</span>.
          </>
        )}
      </Lede>
      <div className="flex gap-8 mt-20 mb-6" role="group" aria-label="Six-digit code">
        {code.map((digit, i) => (
          <input
            key={i}
            ref={(el) => {
              boxes.current[i] = el
            }}
            value={digit}
            inputMode="numeric"
            autoComplete={i === 0 ? 'one-time-code' : 'off'}
            maxLength={i === 0 ? DIGITS : 1}
            aria-label={`Digit ${i + 1}`}
            onChange={(e) => type(i, e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Backspace' && !code[i] && i > 0) boxes.current[i - 1]?.focus()
              if (e.key === 'Enter') verify()
            }}
            className="w-46 h-54 text-center font-mono text-digit border border-rule2 rounded-r bg-panel text-ink outline-none transition focus:border-focus-edge focus:shadow-ring"
          />
        ))}
      </div>
      <Hint tone={problem ? 'no' : 'idle'}>
        {problem ?? (
          <>
            {lifetime ? `Six digits, valid for ${minutes(lifetime)}. ` : 'Six digits. '}
            {wait > 0 ? `Resend in ${wait}s` : null}
          </>
        )}
      </Hint>
      <div className="flex gap-8 mt-14 flex-wrap">
        <Primary disabled={!complete} onClick={verify}>
          Continue
        </Primary>
        <Secondary disabled={wait > 0 || busy} onClick={resend}>
          Send a new code
        </Secondary>
        <Secondary onClick={onBack}>Use a different email</Secondary>
      </div>
    </div>
  )
}

function minutes(seconds) {
  const m = Math.round(seconds / 60)
  return m === 1 ? 'one minute' : `${m} minutes`
}
