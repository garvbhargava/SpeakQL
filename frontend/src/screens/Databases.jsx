import { useSession } from '../session/SessionContext.jsx'
import Shell from '../components/Shell.jsx'
import Chip from '../components/Chip.jsx'
import { Section, Title } from '../components/ui.jsx'
import Register from './databases/Register.jsx'
import Upload from './databases/Upload.jsx'

/**
 * Databases (mockup #screen-databases; §8, §14.2 demo steps 2-5). Owner only.
 *
 * Every row is a database the API lists; the external one is registered
 * through the four checks of §8.3; a file goes where the owner says, and
 * the name it will create is shown before anything is created (§8.2).
 */
export default function Databases() {
  const { connections } = useSession()
  return (
    <Shell title="Databases" context="§8">
      <Title sub="An uploaded file states where it should live. Guessing produced a sprawl of single-table databases nobody could join across.">
        Databases
      </Title>
      <div className="border border-rule rounded-r bg-panel divide-y divide-rule" data-testid="db-rows">
        {connections.length === 0 && <div className="px-16 py-12 text-note text-ink3">No databases yet.</div>}
        {connections.map((c) => (
          <div key={c.id} className="flex items-center gap-12 px-16 py-11">
            <div className="min-w-0 flex-auto">
              <div className="text-small font-medium truncate">{c.name}</div>
              <div className="font-mono text-meta text-ink3">
                {c.origin} · {c.table_count} {c.table_count === 1 ? 'table' : 'tables'}
                {c.origin === 'external' ? ' · read-only by design' : ''}
              </div>
            </div>
            <Chip tone={c.db_role}>{c.db_role}</Chip>
          </div>
        ))}
      </div>

      <Section>Register an external database</Section>
      <Register />

      <Section>Upload a file</Section>
      <Upload />
    </Shell>
  )
}
