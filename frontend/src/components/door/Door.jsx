import { useEffect, useRef, useState } from 'react'
import Brand from '../Brand.jsx'
import Orbit from './Orbit.jsx'

/**
 * The front door's pieces (mockup #authRoot), shared by sign-in, sign-up
 * and accepting an invitation: the column, the hint line, the buttons, and
 * the six-digit code step (§3.5).
 */

export const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const DIGITS = 6

export function Door({ children }) {
  return (
    <main className="min-h-full grid md:grid-cols-2 bg-panel">
      <section className="flex flex-col px-40 py-36 min-h-full">
        <Brand />
        <div className="flex-1 flex items-center py-40">
          <div className="w-full max-w-door mx-auto motion-safe:animate-rise">{children}</div>
        </div>
        <Promises />
      </section>
      <Orbit />
    </main>
  )
}

/** Three promises every answer keeps, at the foot of the form. */
function Promises() {
  const items = ['Read-only by design', 'Checked SQL, never shown', 'Each company sees only its own']
  return (
    <ul className="list-none m-0 p-0 flex flex-wrap gap-x-18 gap-y-6 text-note text-ink3">
      {items.map((t) => (
        <li key={t} className="flex items-center gap-6">
          <span className="w-5 h-5 rounded-pill bg-verified" aria-hidden="true" />
          {t}
        </li>
      ))}
    </ul>
  )
}

export function Title({ hero = false, children }) {
  return hero ? (
    <h2 className="text-headline font-semibold tracking-headline leading-headline text-balance text-sheen mt-0 mb-12">
      {children}
    </h2>
  ) : (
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
