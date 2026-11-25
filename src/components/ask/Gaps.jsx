import { useEffect, useState } from 'react'
import api from '../../api'
import { useSession } from '../../session/SessionContext.jsx'
import Strip from '../Strip.jsx'
import { Button } from '../ui.jsx'

/**
 * The rows an incomplete answer left out, where each gap is filled (§7.1,
 * §7.2, §7.3; demo steps 15, 16 and 19; D10 gap 1).
 *
 * The cell that is missing is where the value is typed: there is no
 * separate mode. Only an analyst may fill it, only on a database SpeakQL
 * hosts (C4, test 134) and a table the owner has not marked read-only (C3).
 * An owner's value writes the real table at once, with Undo; a member's goes
 * to their own overlay, pending, and their answers use it from then on. A
 * note is required with every correction. After either, the answer is
 * asked again (D10: no rerun route), so it recalculates on screen.
 */
export default function Gaps({ incomplete, pendingCells = [], onCorrected }) {
  const { connection, isOwner } = useSession()
  const column = incomplete.column.split('.').pop()
  const rows = incomplete.rows ?? []
  const pending = new Set(pendingCells.filter((p) => p.column === column).map((p) => p.row))
  const [why, setWhy] = useState(null)

  const external = connection?.origin === 'external'
  const viewer = connection?.db_role === 'viewer'
  const keyed = Boolean(incomplete.table && incomplete.pk_column)

  // Whether the owner marked this table read-only (C3): asked of the schema.
  useEffect(() => {
    if (!connection || external || viewer || !keyed) return
    api.connections
      .schema(connection.id)
      .then((out) => {
        const table = out.tables.find((t) => t.name === incomplete.table)
        setWhy(table?.not_editable_because ?? null)
      })
      .catch(() => setWhy(null))
  }, [connection, external, viewer, keyed, incomplete.table])

  if (rows.length === 0) return null
  const fillable = keyed && !external && !viewer && why == null
  const columns = Object.keys(rows[0])

  return (
    <section className="mb-14" data-testid="gaps">
      <div className="flex justify-between items-baseline gap-10 mb-8">
        <h4 className="text-small font-semibold m-0">The rows left out</h4>
        <span className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3">
          {rows.length < incomplete.excluded_rows ? `${rows.length} of ${incomplete.excluded_rows}` : `${rows.length} rows`}
        </span>
      </div>
      {external && (
        <Strip className="mb-10" data-testid="external-strip">
          Missing cells are marked, but corrections are only available on databases SpeakQL hosts.
        </Strip>
      )}
      {why === 'read_only' && (
        <Strip className="mb-10" data-testid="read-only-strip">
          The owner has marked <code className="text-code">{incomplete.table}</code> read-only, so its gaps cannot be filled.
        </Strip>
      )}
      <div className="border border-rule rounded-r overflow-x-auto">
        <table className="border-collapse w-full text-note">
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c} className="font-mono text-eyebrow tracking-caps uppercase text-ink3 font-normal px-12 py-8 bg-sunk border-b border-rule text-left whitespace-nowrap">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={row[incomplete.pk_column] ?? i} className="[&:last-child>td]:border-b-0">
                {columns.map((c) => (
                  <td key={c} className="px-12 py-7 border-b border-rule whitespace-nowrap align-top">
                    {c === column ? (
                      <Cell
                        value={row[c]}
                        pending={pending.has(i)}
                        fillable={fillable}
                        isOwner={isOwner}
                        edit={{
                          connection_id: connection?.id,
                          table: incomplete.table,
                          pk_column: incomplete.pk_column,
                          pk_value: row[incomplete.pk_column],
                          column,
                        }}
                        onCorrected={onCorrected}
                      />
                    ) : (
                      String(row[c] ?? '—')
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** One missing cell: its value, or the place to type one. */
function Cell({ value, pending, fillable, isOwner, edit, onCorrected }) {
  const [draft, setDraft] = useState('')
  const [note, setNote] = useState('')
  const [message, setMessage] = useState(null)
  const [busy, setBusy] = useState(false)

  async function save() {
    setBusy(true)
    setMessage(null)
    try {
      const out = await api.corrections.correct({ ...edit, value: draft, note })
      onCorrected?.({ ...out, ...edit, value: draft, owner: isOwner })
    } catch (error) {
      setMessage({ tone: 'blocked', text: error.message })
      setBusy(false)
    }
  }

  if (value != null) {
    return (
      <span className={pending ? 'text-pending font-medium' : ''} data-testid={pending ? 'pending-cell' : undefined}>
        {String(value)}
        {pending && <span className="block font-mono text-meta">includes your pending value</span>}
      </span>
    )
  }
  if (!fillable) {
    return (
      <span className="inline-block min-w-44 h-16 border-b-2 border-dashed border-caution align-middle" aria-label="no value" />
    )
  }
  return (
    <div className="flex flex-col gap-4 min-w-160" data-testid="fill">
      <input
        aria-label={`Value for ${edit.pk_column} ${edit.pk_value}`}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        className="border border-rule2 rounded-r px-8 py-4 bg-panel text-ink"
      />
      <input
        aria-label={`Note for ${edit.pk_column} ${edit.pk_value}`}
        placeholder="Why (required)"
        value={note}
        onChange={(e) => setNote(e.target.value)}
        className="border border-rule2 rounded-r px-8 py-4 bg-panel text-ink"
      />
      <Button kind="primary" onClick={save} disabled={busy || !draft.trim() || !note.trim()}>
        {isOwner ? 'Save to the table' : 'Propose this value'}
      </Button>
      {message && <Strip tone={message.tone} role="alert">{message.text}</Strip>}
    </div>
  )
}

/**
 * A correction made from this answer, kept with the turn so it outlives the
 * recalculation. An owner's has Undo (§7.2 step 5): a second correction back
 * to the before value, refused with the live value if the cell moved since
 * (409, test 136). A member's says it is pending.
 */
export function Correction({ item, onUndone }) {
  const [state, setState] = useState('saved')
  const [message, setMessage] = useState(null)
  const where = `${item.column} = ${item.value} for ${item.pk_column} ${item.pk_value}`

  async function undo() {
    setState('undoing')
    try {
      await api.corrections.undo(item.edit_id, 'undo')
      setState('undone')
      onUndone?.()
    } catch (error) {
      const live = error.liveValue !== undefined ? ` It now holds ${error.liveValue ?? 'no value'}.` : ''
      setMessage(`${error.message}${live}`)
      setState('saved')
    }
  }

  if (item.mode === 'pending') {
    return (
      <Strip tone="pending" className="mt-10" data-testid="correction">
        Proposed {where}: pending, waiting for the owner. Your answers use it from now on; nobody else's answers change.
      </Strip>
    )
  }
  return (
    <Strip tone={state === 'undone' ? 'neutral' : 'verified'} className="mt-10" data-testid="correction">
      {state === 'undone' ? (
        <>Undone: a second log entry put {item.column} back for {item.pk_column} {item.pk_value}.</>
      ) : (
        <>
          Saved {where} to the table.{' '}
          {item.owner && item.edit_id != null && (
            <Button onClick={undo} disabled={state === 'undoing'}>Undo</Button>
          )}
          {message && <span className="block text-blocked mt-6" role="alert">{message}</span>}
        </>
      )}
    </Strip>
  )
}
