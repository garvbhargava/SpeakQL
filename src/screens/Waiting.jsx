import { useState } from 'react'
import { Navigate } from 'react-router-dom'
import { useSession } from '../session/SessionContext.jsx'
import Loading from '../components/Loading.jsx'
import { Door, Hint, Lede, Primary, Secondary, Title } from '../components/door/Door.jsx'

/**
 * A member who joined by company domain waits for the owner's approval
 * (§3.4; §14.2 demo step 7). Until then the account may read /me and
 * nothing else, so this is the only screen there is.
 */
export default function Waiting() {
  const { loading, signedIn, pending, person, organisation, afterSignIn, signOut } = useSession()
  const [checked, setChecked] = useState(false)

  if (loading) return <Loading label="Checking what you can see" />
  if (!signedIn) return <Navigate to="/sign-in" replace />
  if (!pending) return <Navigate to="/ask" replace />

  return (
    <Door>
      <div className="animate-rise" data-testid="waiting">
        <Title>Waiting for {organisation?.name} to let you in.</Title>
        <Lede>
          <span className="font-mono text-ink">{person?.email}</span> joins {organisation?.name} as a
          member. Its owner approves new members; once they do, you can ask questions about the
          databases they grant you.
        </Lede>
        <Hint>{checked ? 'Still waiting. Nothing has changed yet.' : 'Nothing is needed from you meanwhile.'}</Hint>
        <div className="flex gap-8 mt-14 flex-wrap">
          <Primary
            onClick={async () => {
              await afterSignIn()
              setChecked(true)
            }}
          >
            Check again
          </Primary>
          <Secondary onClick={signOut}>Sign out</Secondary>
        </div>
      </div>
    </Door>
  )
}
