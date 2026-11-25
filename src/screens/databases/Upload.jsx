import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import api from '../../api'
import { useSession } from '../../session/SessionContext.jsx'
import Strip from '../../components/Strip.jsx'
import { Button, Card, Field, Switch } from '../../components/ui.jsx'

const n = (value) => Number(value).toLocaleString('en-US')

/**
 * Upload a file (§8.2; demo steps 3-5). The owner always chooses where it
 * goes. The file is read first (columns, rows, warnings), then the preview
 * is asked again with the destination, so the final "<database>.<table>"
 * and any refusal are shown before anything is created. After the load the
 * table is askable at once: "Ask about it" opens Ask on that database.
 */
export default function Upload() {
  const { connections, refreshConnections, setConnectionId } = useSession()
  const navigate = useNavigate()
  const hosted = connections.filter((c) => c.origin !== 'external')

  const [file, setFile] = useState(null)
  const [read, setRead] = useState(null)
  const [mode, setMode] = useState('new')
  const [database, setDatabase] = useState('')
  const [existing, setExisting] = useState('')
  const [table, setTable] = useState('')
  const [named, setNamed] = useState(null)
  const [done, setDone] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function choose(event) {
    const chosen = event.target.files?.[0] ?? null
    setFile(chosen)
    setRead(null)
    setNamed(null)
    setDone(null)
    setError(null)
    if (!chosen) return
    try {
      const preview = await api.datasets.preview(chosen)
      setRead(preview)
      setTable(preview.suggested_name)
      setDatabase((current) => current || preview.suggested_name)
    } catch (failure) {
      setError(failure.message)
    }
  }

  const destination =
    mode === 'new'
      ? database && table && { mode, database_name: database, table_name: table }
      : existing && table && { mode, connection_id: Number(existing), table_name: table }

  // Ask the preview again whenever the destination changes, a moment after
  // the last keystroke: the name and any refusal come from the server.
  useEffect(() => {
    if (!file || !read || !destination) {
      setNamed(null)
      return undefined
    }
    let live = true
    const timer = setTimeout(async () => {
      try {
        const preview = await api.datasets.preview(file, destination)
        if (live) setNamed({ created: preview.created_object, refused: preview.refused })
      } catch (failure) {
        if (live) setNamed({ created: null, refused: failure.message })
      }
    }, 300)
    return () => {
      live = false
      clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [file, read, mode, database, existing, table])

  async function load() {
    setBusy(true)
    setError(null)
    try {
      const result = await api.datasets.upload(file, destination)
      setDone(result)
      await refreshConnections()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  function askAboutIt() {
    setConnectionId(done.dataset.connection_id)
    navigate('/ask')
  }

  const rows = read?.row_count
  const fellBack = done?.type_report.filter((t) => t.fell_back_to_text) ?? []
  return (
    <Card>
      <label className="flex flex-col gap-4 text-note text-ink2 mb-13">
        <span>File (CSV, TSV or TXT; up to 25 MB and 500,000 rows)</span>
        <input type="file" accept=".csv,.tsv,.txt" onChange={choose} aria-label="File" />
      </label>

      {read && (
        <>
          <Strip className="mb-14" data-testid="file-read">
            <span>
              <b className="font-mono">{file.name}</b> — read, {read.columns.length}{' '}
              {read.columns.length === 1 ? 'column' : 'columns'}
              {rows != null ? `, ${n(rows)} ${rows === 1 ? 'row' : 'rows'}` : ''}. Nothing has been loaded yet.
              {read.warnings.map((w) => (
                <span key={w} className="block text-ink3">{w}</span>
              ))}
            </span>
          </Strip>

          <div className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 mb-9">Where should this live?</div>
          <Switch
            label="Destination"
            value={mode}
            onChange={setMode}
            options={[['new', 'A new database'], ['existing', 'A table in an existing one']]}
          />
          <div className="flex gap-9 flex-wrap my-12">
            {mode === 'new' ? (
              <Field label="New database" value={database} onChange={(e) => setDatabase(e.target.value)} />
            ) : (
              <label className="flex flex-col gap-4 text-note text-ink2">
                <span>Existing database</span>
                <select
                  value={existing}
                  onChange={(e) => setExisting(e.target.value)}
                  className="border border-rule2 rounded-r px-10 py-7 text-small bg-panel text-ink"
                >
                  <option value="">Choose…</option>
                  {hosted.map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
              </label>
            )}
            <Field label="Table" value={table} onChange={(e) => setTable(e.target.value)} />
          </div>

          {named?.refused && (
            <Strip tone="blocked" className="mb-14" role="alert">{named.refused}</Strip>
          )}
          {named?.created && !named.refused && (
            <Strip tone="verified" className="mb-14" data-testid="will-create">
              <span>Will create <b className="font-mono">{named.created}</b></span>
            </Strip>
          )}
          <Button kind="primary" onClick={load} disabled={busy || !named?.created || Boolean(named?.refused) || Boolean(done)}>
            {busy ? 'Loading…' : rows != null ? `Load ${n(rows)} ${rows === 1 ? 'row' : 'rows'}` : 'Load'}
          </Button>
        </>
      )}

      {error && <Strip tone="blocked" className="mt-12" role="alert">{error}</Strip>}
      {done && (
        <Strip tone="verified" className="mt-12" role="status">
          <span>
            Loaded {n(done.rows_loaded)} rows into <b className="font-mono">{done.created_object}</b>. It is
            askable now, with no reindex step.
            {fellBack.length > 0 && (
              <span className="block text-ink3">
                Read as text: {fellBack.map((t) => t.column).join(', ')} (mixed values).
              </span>
            )}
            <Button className="mt-8 block" onClick={askAboutIt}>Ask about it</Button>
          </span>
        </Strip>
      )}
    </Card>
  )
}
