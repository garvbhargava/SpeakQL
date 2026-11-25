import { useLocation, useNavigate } from 'react-router-dom'
import { useSession } from '../session/SessionContext.jsx'
import Brand from './Brand.jsx'
import Chip from './Chip.jsx'

/**
 * The console's frame (mockup #appRoot): the navigator on the left, the
 * stage on the right with its top bar. Everything in it comes from the
 * session, which comes from the API: who you are, your organisation, and
 * the databases you may ask.
 *
 * The navigator holds the screens this person may open: an owner's
 * organisation screens first, as in the mockup, then Ask.
 */
export default function Shell({ title, context, right, children, footer }) {
  const { person, organisation, isOwner, connections, connectionId, setConnectionId, signOut, theme, toggleTheme } =
    useSession()

  return (
    <div className="h-full grid grid-cols-(--shell-cols) overflow-hidden">
      <aside className="bg-panel border-r border-rule flex flex-col overflow-hidden" aria-label="Navigator">
        <div className="flex items-center h-(--bar-h) px-16 border-b border-rule flex-none">
          <Brand />
        </div>

        {organisation && (
          <div className="px-16 py-13 border-b border-rule flex gap-9 items-start">
            <Avatar text={organisation.name} />
            <div className="min-w-0 flex-auto">
              <div className="font-semibold text-small leading-tight truncate" data-testid="org-name">
                {organisation.name}
              </div>
              <div className="font-mono text-seal text-ink3 mt-1 truncate">
                {organisation.domain ?? 'personal workspace'}
              </div>
            </div>
          </div>
        )}

        <nav className="flex-auto overflow-y-auto py-8">
          {isOwner && <NavHead>Your organisation</NavHead>}
          {isOwner && <NavItem to="/databases" icon="▤">Databases</NavItem>}
          {isOwner && <NavItem to="/people" icon="◎">People and access</NavItem>}
          {isOwner && <NavHead>Data quality</NavHead>}
          {isOwner && <NavItem to="/merges" icon="⑂">Merge requests</NavItem>}
          {isOwner && <NavHead>Use the product</NavHead>}
          <NavItem to="/ask" icon="○">Ask</NavItem>
          {!isOwner && <NavItem to="/merges" icon="⑂">Your corrections</NavItem>}

          <div className="flex justify-between font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 px-16 pt-12 pb-5">
            <span>Databases</span>
            <span>{connections.length}</span>
          </div>
          {connections.length === 0 && (
            <div className="px-16 py-6 text-note text-ink3">None granted to you yet.</div>
          )}
          {connections.map((c) => (
            <button
              type="button"
              key={c.id}
              aria-current={c.id === connectionId}
              onClick={() => setConnectionId(c.id)}
              className={
                'flex items-center gap-8 w-full px-16 py-7 text-left border-l-2 hover:bg-sunk ' +
                (c.id === connectionId ? 'bg-sunk border-l-ink' : 'border-l-transparent')
              }
            >
              <div className="min-w-0 flex-auto">
                <div className="text-small font-medium truncate">{c.name}</div>
                <div className="font-mono text-meta text-ink3">
                  {c.origin} · {c.table_count} {c.table_count === 1 ? 'table' : 'tables'}
                </div>
              </div>
              <Chip tone={c.db_role}>{c.db_role}</Chip>
            </button>
          ))}
        </nav>

        {person && (
          <div className="flex-none border-t border-rule px-16 pt-11 pb-13 bg-sunk">
            <div className="flex items-center gap-8">
              <Avatar text={person.email} />
              <div className="min-w-0 flex-auto">
                <div className="text-note font-semibold leading-tight truncate" data-testid="who">
                  {person.email}
                </div>
                <div className="font-mono text-meta text-ink3 truncate">{person.product_role}</div>
              </div>
              <button
                type="button"
                onClick={toggleTheme}
                title="Switch theme"
                aria-label={`Switch to the ${theme === 'dark' ? 'light' : 'dark'} theme`}
                className="flex-none border border-rule2 rounded-r w-26 h-24 grid place-items-center bg-panel text-chip hover:border-ink2"
              >
                {theme === 'dark' ? '☾' : '☀'}
              </button>
              <button
                type="button"
                onClick={signOut}
                title="Sign out"
                aria-label="Sign out"
                className="flex-none border border-rule2 rounded-r w-26 h-24 grid place-items-center bg-panel text-chip hover:border-ink2"
              >
                ⏻
              </button>
            </div>
          </div>
        )}
      </aside>

      <div className="relative flex flex-col overflow-hidden bg-paper min-w-0">
        <header className="h-(--bar-h) flex-none flex items-center gap-12 px-22 border-b border-rule bg-panel">
          <h1 className="text-lead font-semibold m-0">{title}</h1>
          {context && <span className="font-mono text-note text-ink3">{context}</span>}
          <div className="ml-auto flex items-center gap-12">{right}</div>
        </header>
        <main className="flex-auto overflow-y-auto scroll-smooth" data-testid="scroll">
          <div className="max-w-console mx-auto px-22 pt-26 pb-34">{children}</div>
        </main>
        {footer}
      </div>
    </div>
  )
}

function Avatar({ text }) {
  return (
    <span
      className="w-24 h-24 border border-rule2 rounded-hair flex-none grid place-items-center font-mono text-tag text-ink2 bg-sunk"
      aria-hidden="true"
    >
      {initials(text)}
    </span>
  )
}

function initials(text) {
  const name = String(text).split('@')[0]
  const parts = name.split(/[\s._-]+/).filter(Boolean)
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : name.slice(0, 2)).toUpperCase()
}

function NavHead({ children }) {
  return (
    <div className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 px-16 pt-12 pb-5">{children}</div>
  )
}

function NavItem({ to, icon, children, count }) {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const here = pathname === to
  return (
    <button
      type="button"
      aria-current={here ? 'page' : undefined}
      onClick={() => navigate(to)}
      className={
        'flex items-center gap-10 w-full px-16 py-8 text-body text-left border-l-2 hover:bg-sunk ' +
        (here ? 'border-l-ink bg-sunk font-semibold' : 'border-l-transparent')
      }
    >
      <span className="w-15 flex-none grid place-items-center text-ink2" aria-hidden="true">
        {icon}
      </span>
      {children}
      {count ? <span className="ml-auto font-mono text-meta text-ink3">{count}</span> : null}
    </button>
  )
}
