import { useEffect, useRef, useState } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import api from '../api'
import { useSession } from '../session/SessionContext.jsx'
import Brand from '../components/Brand.jsx'

/**
 * Sign-in (§3.4, §3.5, §10.1; mockup #authRoot steps 1, 3 and 4).
 *
 *   1. email   → POST /api/auth/login/request-otp  {sent, ttl_seconds, resend_after}
 *   2. code    → POST /api/auth/login/verify       {access_token, refresh_token, ...}
 *   3. session → GET /api/auth/me, then the console
 *
 * Passwordless: a six-digit code by email. In console mail mode the backend
 * writes the code to its log instead of sending it (make logs).
 *
 * Just the form (step 4a decision): the mockup's animated right-hand panel
 * would be scripted content, not the real pipeline (A5, CLAUDE.md rules
 * 6–7). Signing up, with its one question, is not part of step 4a.
 */

const DIGITS = 6
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export default function SignIn() {
  const { signedIn, afterSignIn } = useSession()
  const navigate = useNavigate()
  const [step, setStep] = useState('email') // email | code | verifying
  const [email, setEmail] = useState('')
  const [code, setCode] = useState(Array(DIGITS).fill(''))
  const [ttl, setTtl] = useState(null)
  const [wait, setWait] = useState(0)
  const [problem, setProblem] = useState(null)
  const [busy, setBusy] = useState(false)
  const boxes = useRef([])

  // The resend countdown, from the server's resend_after.
  useEffect(() => {
    if (wait <= 0) return undefined
    const timer = setTimeout(() => setWait((s) => s - 1), 1000)
    return () => clearTimeout(timer)
  }, [wait])

  if (signedIn) return <Navigate to="/ask" replace />

  const requestCode = async () => {
    setBusy(true)
    setProblem(null)
    try {
      const started = await api.auth.requestCode(email.trim())
      setTtl(started.ttl_seconds)
      setWait(started.resend_after)
      setCode(Array(DIGITS).fill(''))
      setStep('code')
      setTimeout(() => boxes.current[0]?.focus(), 0)
    } catch (error) {
      setProblem(error.retryAfter ? `${error.message} Try again in ${error.retryAfter} s.` : error.message)
    } finally {
      setBusy(false)
    }
  }

  const verify = async (digits) => {
    setStep('verifying')
    setProblem(null)
    try {
      await api.auth.verifyCode(email.trim(), digits.join(''))
      await afterSignIn()
      navigate('/ask', { replace: true })
    } catch (error) {
      setStep('code')
      setCode(Array(DIGITS).fill(''))
      setProblem(error.retryAfter ? `${error.message} Try again in ${error.retryAfter} s.` : error.message)
      setTimeout(() => boxes.current[0]?.focus(), 0)
    }
  }

  const type = (index, raw) => {
    const typed = raw.replace(/\D/g, '')
    const next = [...code]
    // A pasted code fills the boxes from here on.
    for (let i = 0; i < typed.length && index + i < DIGITS; i += 1) next[index + i] = typed[i]
    if (!typed) next[index] = ''
    setCode(next)
    const focus = Math.min(index + Math.max(typed.length, 0), DIGITS - 1)
    if (typed) boxes.current[focus]?.focus()
  }

  // As in the mockup: Continue is enabled once all six digits are in, and
  // Enter in any box does the same. Nothing is sent before the person says so.
  const complete = code.every((d) => d !== '')

  return (
    <main className="h-full overflow-y-auto grid place-items-center px-38 py-30">
      <div className="w-full max-w-door">
        <div className="mb-30 animate-rise">
          <Brand />
        </div>

        {step === 'email' && (
          <form
            className="animate-rise"
            onSubmit={(e) => {
              e.preventDefault()
              if (EMAIL.test(email.trim()) && !busy) requestCode()
            }}
          >
            <h2 className="text-title font-semibold tracking-title leading-tight text-balance mt-0 mb-8">
              Ask your warehouse a question in plain English.
            </h2>
            <p className="text-ink2 mt-0 mb-20 text-body leading-loose">
              Sign in with your email. There is no password anywhere in this product; we send a
              six-digit code instead.
            </p>
            <label htmlFor="email" className="sr-only">
              Email
            </label>
            <input
              id="email"
              type="email"
              autoComplete="email"
              spellCheck={false}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@company.com"
              className="w-full border border-rule2 rounded-r px-13 py-11 text-base bg-panel text-ink outline-none transition focus:border-focus-edge focus:shadow-ring"
            />
            <Hint tone={problem ? 'no' : 'idle'}>
              {problem ?? 'We send a code to this address. It works once, and only for a few minutes.'}
            </Hint>
            <div className="flex gap-8 mt-14">
              <button
                type="submit"
                disabled={!EMAIL.test(email.trim()) || busy}
                className="border border-transparent rounded-r px-12 py-6 text-note bg-solid text-on-solid font-medium disabled:opacity-40"
              >
                {busy ? 'Sending…' : 'Continue'}
              </button>
            </div>
          </form>
        )}

        {step === 'code' && (
          <div className="animate-rise">
            <h2 className="text-title font-semibold tracking-title leading-tight mt-0 mb-8">Check your email.</h2>
            <p className="text-ink2 mt-0 mb-20 text-body leading-loose">
              We sent a six-digit code to <span className="font-mono text-ink">{email.trim()}</span>.
            </p>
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
                    if (e.key === 'Enter' && complete) verify(code)
                  }}
                  className="w-46 h-54 text-center font-mono text-digit border border-rule2 rounded-r bg-panel text-ink outline-none transition focus:border-focus-edge focus:shadow-ring"
                />
              ))}
            </div>
            <Hint tone={problem ? 'no' : 'idle'}>
              {problem ?? (
                <>
                  {ttl ? `Six digits, valid for ${minutes(ttl)}. ` : 'Six digits. '}
                  {wait > 0 ? `Resend in ${wait}s` : null}
                </>
              )}
            </Hint>
            <div className="flex gap-8 mt-14 flex-wrap">
              <button
                type="button"
                disabled={!complete}
                onClick={() => verify(code)}
                className="border border-transparent rounded-r px-12 py-6 text-note bg-solid text-on-solid font-medium disabled:opacity-40"
              >
                Continue
              </button>
              <button
                type="button"
                disabled={wait > 0 || busy}
                onClick={requestCode}
                className="border border-rule2 rounded-r px-12 py-6 text-note bg-panel hover:bg-sunk disabled:opacity-40"
              >
                Send a new code
              </button>
              <button
                type="button"
                onClick={() => {
                  setStep('email')
                  setProblem(null)
                }}
                className="border border-rule2 rounded-r px-12 py-6 text-note bg-panel hover:bg-sunk"
              >
                Use a different email
              </button>
            </div>
          </div>
        )}

        {step === 'verifying' && (
          <div className="flex flex-col items-center gap-16 pt-34 pb-10 text-center" role="status">
            <div className="w-44 h-44 rounded-pill border-2 border-rule2 border-t-ink animate-spin-ring" aria-hidden="true" />
            <div className="text-small text-ink2">Checking the code</div>
          </div>
        )}
      </div>
    </main>
  )
}

function Hint({ tone, children }) {
  const dot = tone === 'no' ? 'bg-blocked' : 'bg-ink3'
  return (
    <div className="text-note mt-10 text-ink2 min-h-36 flex gap-8 leading-normal" role={tone === 'no' ? 'alert' : undefined}>
      <span className={`w-5 h-5 rounded-pill mt-6 flex-none ${dot}`} aria-hidden="true" />
      <span>{children}</span>
    </div>
  )
}

function minutes(seconds) {
  const m = Math.round(seconds / 60)
  return m === 1 ? 'one minute' : `${m} minutes`
}
