import { useState } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import api from '../api'
import { useSession } from '../session/SessionContext.jsx'
import Strip from '../components/Strip.jsx'
import {
  CodeStep,
  Door,
  EMAIL,
  EmailField,
  Hint,
  Lede,
  Primary,
  Secondary,
  Title,
  problemText,
} from '../components/door/Door.jsx'

/**
 * Creating an account (§3.4, §10.1; mockup #authRoot steps 1, 2, 2b and 3;
 * §14.2 demo steps 1 and 7), and accepting an invitation at /join?token=
 * (the link the backend's mailer sends).
 *
 *   1. email     → POST /api/auth/signup {email, invite_token?}
 *                  {first_user, personal?, domain?, organisation?, grants?}:
 *                  what will happen, said before the person commits to it
 *   2. the one question, only when first_user: setting up, or joining (a
 *      dead end: there is nothing to join)
 *   3. code      → POST /api/auth/verify {email, code, role_choice?}
 *   4. session   → the console, or the waiting screen for a member who
 *                  joined by domain and waits for the owner's approval
 */
export default function SignUp({ invitation = false }) {
  const { signedIn, afterSignIn } = useSession()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const token = invitation ? params.get('token') : null

  const [step, setStep] = useState('email') // email | question | deadend | code
  const [email, setEmail] = useState('')
  const [plan, setPlan] = useState(null) // the SignupOut reply
  const [roleChoice, setRoleChoice] = useState(null)
  const [problem, setProblem] = useState(null)
  const [busy, setBusy] = useState(false)

  if (signedIn) return <Navigate to="/ask" replace />

  const address = email.trim()

  const start = async () => {
    setBusy(true)
    setProblem(null)
    try {
      const reply = await api.auth.signup(address, token)
      setPlan(reply)
      setRoleChoice(null)
      setStep(reply.first_user ? 'question' : 'code')
    } catch (error) {
      setProblem(error)
    } finally {
      setBusy(false)
    }
  }

  const back = () => {
    setStep('email')
    setProblem(null)
  }

  if (invitation && !token)
    return (
      <Door>
        <Title>This link has no invitation in it.</Title>
        <Lede>
          An invitation link carries its own token. Open the link from the email again, or ask the
          person who invited you to send a new one.
        </Lede>
        <SignInLink />
      </Door>
    )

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
          {invitation ? (
            <>
              <Title hero>Accept your invitation.</Title>
              <Lede>
                Type the address the invitation was sent to. The invitation decides the organisation,
                your role and your databases, so nothing else is asked.
              </Lede>
            </>
          ) : (
            <>
              <Title hero>Create your account.</Title>
              <Lede>
                A work address joins your company, a personal one gets a workspace of its own. There is
                no password anywhere in this product; we send a six-digit code instead.
              </Lede>
            </>
          )}
          <EmailField value={email} onChange={setEmail} />
          <Hint tone={problem ? 'no' : 'idle'}>
            {problem ? (
              <>
                {problemText(problem)}
                {problem.code === 'already_registered' && (
                  <>
                    {' '}
                    <Link to="/sign-in" className="text-ink">
                      Sign in
                    </Link>
                  </>
                )}
              </>
            ) : invitation ? (
              'The invitation works once, for this address only.'
            ) : (
              'Your email domain decides which company you join.'
            )}
          </Hint>
          <div className="mt-16">
            <Primary wide type="submit" disabled={!EMAIL.test(address) || busy}>
              {busy ? 'Sending…' : 'Continue'}
            </Primary>
          </div>
          <p className="text-center mt-18 mb-0">
            <SignInLink />
          </p>
        </form>
      )}

      {step === 'question' && (
        <div className="animate-rise">
          <Title>
            Nobody from <span className="font-mono">{plan.domain}</span> is here yet.
          </Title>
          <Lede>
            So we ask once, and only once. Everyone who signs up from this domain after you joins as a
            member, and is never shown this screen.
          </Lede>
          <div className="flex flex-col gap-10 my-20">
            <Choice
              title="I am setting SpeakQL up for my company"
              detail="Creates the organisation and makes you its owner. You will be the only one."
              onClick={() => {
                setRoleChoice('setting_up')
                setStep('code')
              }}
            />
            <Choice
              title="I was invited by a colleague"
              detail="Joins a team that is already here."
              onClick={() => setStep('deadend')}
            />
          </div>
          <Secondary onClick={back}>Back</Secondary>
        </div>
      )}

      {step === 'deadend' && (
        <div className="animate-rise">
          <Title>A dead end, by construction.</Title>
          <Lede>
            There is no organisation to join. An invitation is issued <i>by</i> an organisation, and
            nobody from this domain has registered one, so an invitation to it cannot exist.
          </Lede>
          <Strip label="Note" className="mb-18">
            This is the honest end of the branch, not a greyed-out button. The interface does not
            pretend the path could work and then fail you later.
          </Strip>
          <Secondary onClick={() => setStep('question')}>Back to the question</Secondary>
        </div>
      )}

      {step === 'code' && (
        <CodeStep
          email={address}
          lede={
            <>
              We sent a six-digit code to <span className="font-mono text-ink">{address}</span>.{' '}
              {consequence(plan, roleChoice, address)}
            </>
          }
          onVerify={async (code) => {
            await api.auth.verify(address, code, roleChoice)
            await afterSignIn()
            navigate('/ask', { replace: true })
          }}
          onResend={async () => {
            await api.auth.signup(address, token)
            return null
          }}
          onBack={back}
        />
      )}
    </Door>
  )
}

/** What verifying the code will do, stated before it happens (§3.4).
 *  The paths, as the signup reply gives them: a new company domain (and
 *  the person chose to set it up); an invitation (it carries `grants`,
 *  possibly none); a free-mail address (`personal`); a registered domain,
 *  which joins as a member pending the owner's approval. */
function consequence(plan, roleChoice, address) {
  if (!plan) return null
  if (plan.first_user)
    return roleChoice === 'setting_up'
      ? 'Verifying it creates the organisation and makes you its owner. Nobody else from this domain will ever see the previous screen.'
      : null
  if (Array.isArray(plan.grants)) {
    if (!plan.grants.length) return `Verifying it joins ${plan.organisation} as a member.`
    const analyst = plan.grants.filter((g) => g.db_role === 'analyst').length
    const viewer = plan.grants.length - analyst
    const roles = [analyst && `analyst on ${analyst}`, viewer && `viewer on ${viewer}`].filter(Boolean).join(', ')
    const count = `${plan.grants.length} ${plan.grants.length === 1 ? 'database' : 'databases'}`
    return `Verifying it joins ${plan.organisation} as a member, with access to ${count} (${roles}).`
  }
  if (plan.personal)
    return `${address} is a personal address, so it gets a workspace of its own: an organisation of one. Nobody joins it except by your invitation.`
  if (plan.organisation)
    return `Verifying it asks to join ${plan.organisation} as a member. Its owner approves you before you can ask anything.`
  return null
}

function Choice({ title, detail, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="text-left px-16 py-14 border border-rule2 rounded-r bg-panel transition hover:border-ink hover:bg-sunk hover:translate-x-2"
    >
      <div className="font-semibold text-body mb-3">{title}</div>
      <div className="text-note text-ink2 leading-normal">{detail}</div>
    </button>
  )
}

function SignInLink() {
  return (
    <span className="text-note text-ink3">
      Already have an account?{' '}
      <Link to="/sign-in" className="text-ink underline underline-offset-2 hover:text-ink2">
        Sign in
      </Link>
    </span>
  )
}
