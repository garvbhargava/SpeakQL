import { useEffect, useState } from 'react'
import api from '../../api'
import { useSession } from '../../session/SessionContext.jsx'
import Strip from '../../components/Strip.jsx'
import { Button, Card } from '../../components/ui.jsx'

const WHY = {
  external: 'external: read-only by design',
  no_primary_key: 'no primary key: a change cannot be pinned to one row',
  viewer: 'viewer',
  read_only: 'marked read-only',
}

/** The read-only switch per table (§10.2 POST /api/org/tables/readonly,
 *  test 135). An owner's mark closes a table to corrections, theirs too. */
export default function ReadOnlyTables() {
  const { connections } = useSession()
  const hosted = connections.filter((c) => c.origin !== 'external')
  const [chosen, setChosen] = useState(hosted[0]?.id ?? null)
  const [tables, setTables] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    if (chosen == null) return
    api.connections
      .schema(chosen)
      .then((out) => setTables(out.tables))
      .catch((failure) => setError(failure.message))
  }, [chosen])

  async function flip(table) {
    setError(null)
    try {
      await api.org.setReadOnly(chosen, table.name, !table.read_only)
      setTables((await api.connections.schema(chosen)).tables)
    } catch (failure) {
      setError(failure.message)
    }
  }

  if (hosted.length === 0) return <div className="text-note text-ink3">No hosted database yet.</div>
  return (
    <Card>
      <label className="flex gap-8 items-center text-note text-ink2 mb-10">
        <span>Database</span>
        <select
          aria-label="Database for read-only marks"
          value={chosen ?? ''}
          onChange={(e) => setChosen(Number(e.target.value))}
          className="border border-rule2 rounded-r px-10 py-6 bg-panel text-ink"
        >
          {hosted.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
      </label>
      <div className="divide-y divide-rule" data-testid="tables">
        {tables?.map((t) => {
          const why = t.not_editable_because
          const canFlip = why == null || why === 'read_only'
          return (
            <div key={t.name} className="flex items-center gap-10 py-7 text-note">
              <span className="font-mono flex-auto">{t.name}</span>
              <span className="text-ink3">{why ? WHY[why] : 'correctable'}</span>
              {canFlip && (
                <Button onClick={() => flip(t)}>{t.read_only ? 'Open for corrections' : 'Mark read-only'}</Button>
              )}
            </div>
          )
        })}
      </div>
      {error && <Strip tone="blocked" className="mt-10" role="alert">{error}</Strip>}
    </Card>
  )
}
