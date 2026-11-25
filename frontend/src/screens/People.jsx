import { useCallback, useEffect, useState } from 'react'
import api from '../api'
import { useSession } from '../session/SessionContext.jsx'
import Shell from '../components/Shell.jsx'
import Strip from '../components/Strip.jsx'
import { Button, Card, Field, Section, Title } from '../components/ui.jsx'
import ReadOnlyTables from './people/ReadOnlyTables.jsx'

const ROLES = [['', '—'], ['analyst', 'analyst'], ['viewer', 'viewer']]

/**
 * People and access (mockup #screen-people; §3, §10.2; demo step 6). Owner
 * only. A row per person, a column per database, and the role each holds
 * there: the two are separate facts. Pending signups are approved here,
 * invitations sent, grants changed, and tables marked read-only.
 */
export default function People() {
  const { organisation, connections } = useSession()
  const [people, setPeople] = useState(null)
  const [access, setAccess] = useState(null)
  const [note, setNote] = useState(null)

  const load = useCallback(async () => {
    const [rows, grid] = await Promise.all([api.org.people(), api.org.access()])
    setPeople(rows)
    setAccess(grid)
  }, [])

  useEffect(() => {
    load().catch((error) => setNote({ tone: 'blocked', text: error.message }))
  }, [load])

  async function act(work, done) {
    setNote(null)
    try {
      const said = await work()
      await load()
      const text = typeof said === 'string' ? said : done
      if (text) setNote({ tone: 'verified', text })
    } catch (error) {
      setNote({ tone: 'blocked', text: error.message })
    }
  }

  const pending = people?.filter((p) => p.state === 'pending') ?? []
  const rowOf = (personId) => people?.find((p) => p.person.id === personId)

  async function setRole(personId, connectionId, role) {
    const held = rowOf(personId)?.grants.find((g) => g.connection_id === connectionId)
    await act(async () => {
      if (held?.id != null) await api.org.revoke(held.id)
      if (role) await api.org.grant(personId, connectionId, role)
    }, role ? `Granted ${role}.` : 'Grant revoked.')
  }

  return (
    <Shell title="People and access" context="§3">
      <Title sub="A row per person, a column per database, and the role each holds there. Somebody can be an analyst on one database and a viewer on another.">
        People and access
      </Title>

      {organisation && organisation.domain == null && (
        <Strip tone="blocked" className="mb-18">
          <span>
            <b>Nobody can join this workspace by email domain.</b> It has no domain: that is what a personal
            workspace is. The only way in is an invitation you send by name.
          </span>
        </Strip>
      )}

      {pending.length > 0 && (
        <Card className="mb-18" data-testid="pending">
          <div className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 mb-8">Waiting for your approval</div>
          {pending.map((p) => (
            <div key={p.person.id} className="flex items-center gap-10 py-6">
              <span className="text-small flex-auto">{p.person.email}</span>
              <Button kind="primary" onClick={() => act(() => api.org.approve(p.person.id), `Approved ${p.person.email}.`)}>
                Approve
              </Button>
            </div>
          ))}
        </Card>
      )}

      {access && (
        <div className="border border-rule rounded-r bg-panel overflow-x-auto mb-16">
          <table className="w-full text-note border-collapse" data-testid="access-grid">
            <thead>
              <tr className="text-left font-mono text-eyebrow tracking-eyebrow uppercase text-ink3">
                <th className="px-12 py-8 font-normal">Person</th>
                <th className="px-12 py-8 font-normal">Product role</th>
                {access.connections.map((c) => (
                  <th key={c.id} className="px-12 py-8 font-normal">{c.name}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {access.people.map((person, i) => {
                const row = rowOf(person.id)
                const owner = (row?.product_role ?? person.product_role) === 'owner'
                return (
                  <tr key={person.id} className="border-t border-rule">
                    <td className="px-12 py-8">{person.email}</td>
                    <td className="px-12 py-8 text-ink2">
                      {owner ? 'owner' : 'member'}
                      {row?.state === 'pending' ? ' · pending' : ''}
                    </td>
                    {access.connections.map((c, j) => (
                      <td key={c.id} className="px-12 py-8">
                        {owner ? (
                          <span className="text-ink3">every database</span>
                        ) : (
                          <select
                            aria-label={`${person.email} on ${c.name}`}
                            value={access.grid[i]?.[j] ?? ''}
                            onChange={(e) => setRole(person.id, c.id, e.target.value)}
                            className="border border-rule2 rounded-r px-6 py-4 bg-panel text-ink"
                          >
                            {ROLES.map(([value, text]) => (
                              <option key={value} value={value}>{text}</option>
                            ))}
                          </select>
                        )}
                      </td>
                    ))}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      <Invite connections={connections} onSent={(text) => act(async () => text)} />

      {note && <Strip tone={note.tone} className="mt-12" role="status">{note.text}</Strip>}

      <Section>Read-only tables</Section>
      <ReadOnlyTables />

      <Strip className="mt-18">
        <span>
          <b>The rule this grid cannot show:</b> a viewer never sees generated SQL, and nobody else does
          either: the server never sends it.
        </span>
      </Strip>
    </Shell>
  )
}

/** An invitation by name, with the grants it carries (§3.4). */
function Invite({ connections, onSent }) {
  const [email, setEmail] = useState('')
  const [roles, setRoles] = useState({})
  const [error, setError] = useState(null)

  async function send() {
    setError(null)
    const grants = Object.entries(roles)
      .filter(([, role]) => role)
      .map(([id, role]) => ({ connection_id: Number(id), db_role: role }))
    try {
      const sent = await api.org.invite(email, grants)
      setEmail('')
      setRoles({})
      onSent(`Invitation sent to ${sent.invitation.email}. It expires ${new Date(sent.expires_at).toLocaleDateString('en-GB', { day: 'numeric', month: 'long' })}.`)
    } catch (failure) {
      setError(failure.message)
    }
  }

  return (
    <Card>
      <div className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 mb-8">Invite someone</div>
      <div className="flex gap-9 flex-wrap items-end">
        <Field label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        {connections.map((c) => (
          <label key={c.id} className="flex flex-col gap-4 text-note text-ink2">
            <span>{c.name}</span>
            <select
              aria-label={`Invite to ${c.name}`}
              value={roles[c.id] ?? ''}
              onChange={(e) => setRoles({ ...roles, [c.id]: e.target.value })}
              className="border border-rule2 rounded-r px-10 py-7 text-small bg-panel text-ink"
            >
              {ROLES.map(([value, text]) => (
                <option key={value} value={value}>{text}</option>
              ))}
            </select>
          </label>
        ))}
        <Button kind="primary" onClick={send} disabled={!email.includes('@')}>Send the invitation</Button>
      </div>
      {error && <Strip tone="blocked" className="mt-10" role="alert">{error}</Strip>}
    </Card>
  )
}
