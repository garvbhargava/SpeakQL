import { useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import api from '../api'
import { useSession } from '../session/SessionContext.jsx'
import { CodeStep, Door, EMAIL, EmailField, Hint, Lede, Primary, Title, problemText } from '../components/door/Door.jsx'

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
 * 6–7). Creating an account is its own screen, /sign-up.
 */
export default function SignIn() {
  const { signedIn, afterSignIn } = useSession()
  const navigate = useNavigate()
  const [step, setStep] = useState('email') // email | code
  const [email, setEmail] = useState('')
  const [started, setStarted] = useState(null) // {ttl, resendAfter}
  const [problem, setProblem] = useState(null)
  const [busy, setBusy] = useState(false)

  if (signedIn) return <Navigate to="/ask" replace />

  const address = email.trim()

  const requestCode = async () => {
    const reply = await api.auth.requestCode(address)
    return { ttl: reply.ttl_seconds, resendAfter: reply.resend_after }
  }

  const start = async () => {
    setBusy(true)
    setProblem(null)
    try {
      setStarted(await requestCode())
      setStep('code')
    } catch (error) {
      setProblem(problemText(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Door>
      {step === 'email' && (
        <form
          className="animate-rise"
          onSubmit={(e) => {
            e.preventDefault()
            if (EMAIL.test(address) && !busy) start()
          }}
        >
          <div className="inline-flex items-center gap-8 rounded-pill border border-rule bg-sunk px-10 py-4 mb-18 font-mono text-eyebrow tracking-eyebrow uppercase text-ink2">
            <span className="w-6 h-6 rounded-pill bg-working motion-safe:animate-step-pulse" aria-hidden="true" />
            Plain English to checked SQL
          </div>
          <Title hero>Ask your data anything.</Title>
          <Lede>Plain English in. A checked number, a chart and a one-line explanation out.</Lede>
          <EmailField value={email} onChange={setEmail} />
          {/* The code's rules are told once the code is sent, on the next step
              (Garv, 27 Nov 2026); here a line appears only for a problem. */}
          {problem && <Hint tone="no">{problem}</Hint>}
          <div className="mt-16">
            <Primary wide type="submit" disabled={!EMAIL.test(address) || busy}>
              {busy ? 'Sending…' : 'Continue'}
            </Primary>
          </div>
          <p className="text-note text-ink3 mt-18 mb-0 text-center">
            New here?{' '}
            <Link to="/sign-up" className="text-ink underline underline-offset-2 hover:text-ink2">
              Create an account
            </Link>
          </p>
        </form>
      )}

      {step === 'code' && (
        <CodeStep
          email={address}
          lede={
            <>
              We sent a six-digit code to <span className="font-mono text-ink">{address}</span>. It works once,
              and only for a few minutes.
            </>
          }
          ttl={started?.ttl}
          resendAfter={started?.resendAfter}
          onVerify={async (code) => {
            await api.auth.verifyCode(address, code)
            await afterSignIn()
            navigate('/ask', { replace: true })
          }}
          onResend={requestCode}
          onBack={() => {
            setStep('email')
            setProblem(null)
          }}
        />
      )}
    </Door>
  )
}
