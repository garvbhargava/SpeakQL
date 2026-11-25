import { useState } from 'react'
import api from '../../api'
import { useSession } from '../../session/SessionContext.jsx'
import Strip from '../../components/Strip.jsx'
import { Button, Card, Field } from '../../components/ui.jsx'

/** The four checks of §8.3, in order, as the mockup words them. */
export const CHECKS = [
  ['host', 'Host resolves, and not into a private range', 'the resolved address is checked, not the string'],
  ['tls', 'TLS negotiated', 'sslmode=require, never downgraded'],
  ['query', 'Test query succeeds', 'SELECT 1, five-second timeout'],
  ['privileges', 'Account holds no write privilege', 're-verified at every start'],
]

const EMPTY = { name: '', host: '', port: '5432', database: '', user: '', password: '' }

/** Register an external database (demo step 2). Each check is reported on
 *  its own line; a check that never ran says "not reached", never passed. */
export default function Register() {
  const { refreshConnections } = useSession()
  const [form, setForm] = useState(EMPTY)
  const [checks, setChecks] = useState(null)
  const [outcome, setOutcome] = useState(null)
  const [busy, setBusy] = useState(false)

  const set = (key) => (event) => setForm({ ...form, [key]: event.target.value })

  async function connect() {
    setBusy(true)
    setOutcome(null)
    try {
      const result = await api.connections.register({ ...form, port: Number(form.port) || 5432 })
      setChecks(result.checks)
      if (result.connection) {
        setOutcome({ tone: 'verified', text: `Connected ${result.connection.name}, read-only.` })
        setForm({ ...EMPTY })
        await refreshConnections()
      } else {
        setOutcome({ tone: 'blocked', text: 'Not connected: the first failed check says why. Nothing was stored.' })
      }
    } catch (error) {
      setOutcome({ tone: 'blocked', text: error.message })
    } finally {
      setBusy(false)
    }
  }

  const ready = form.name && form.host && form.database && form.user && form.password
  return (
    <Card>
      <div className="flex gap-9 flex-wrap mb-13">
        <Field label="Name" value={form.name} onChange={set('name')} />
        <Field label="Host" value={form.host} onChange={set('host')} />
        <Field label="Port" value={form.port} onChange={set('port')} inputMode="numeric" className="w-80" />
        <Field label="Database" value={form.database} onChange={set('database')} />
        <Field label="User" value={form.user} onChange={set('user')} autoComplete="off" />
        <Field label="Password" type="password" value={form.password} onChange={set('password')} autoComplete="new-password" />
      </div>
      <ol className="list-none p-0 m-0 mb-13 border border-rule rounded-r divide-y divide-rule" data-testid="checks">
        {CHECKS.map(([key, label, what]) => {
          const found = checks?.find((c) => c.check === key)
          const state = !found ? 'pending' : found.passed ? 'passed' : found.detail === 'not reached' ? 'not-reached' : 'failed'
          return (
            <li key={key} data-state={state} className="flex gap-10 items-baseline px-12 py-8 text-note">
              <span aria-hidden="true" className={state === 'passed' ? 'text-verified' : state === 'failed' ? 'text-blocked' : 'text-ink3'}>
                {state === 'passed' ? '✓' : state === 'failed' ? '✗' : '○'}
              </span>
              <span className="text-ink">{label}</span>
              <span className="text-ink3 ml-auto text-right">
                {state === 'pending' ? what : state === 'not-reached' ? 'not reached' : found.detail}
              </span>
            </li>
          )
        })}
      </ol>
      <Button kind="primary" onClick={connect} disabled={!ready || busy}>
        {busy ? 'Running the checks…' : 'Run the checks and connect'}
      </Button>
      {outcome && (
        <Strip tone={outcome.tone} className="mt-12" role="status">
          {outcome.text}
        </Strip>
      )}
    </Card>
  )
}
