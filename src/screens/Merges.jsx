import { useCallback, useEffect, useState } from 'react'
import api from '../api'
import { useSession } from '../session/SessionContext.jsx'
import Shell from '../components/Shell.jsx'
import Strip from '../components/Strip.jsx'
import Chip from '../components/Chip.jsx'
import { Button, Title } from '../components/ui.jsx'

const STATE_TONE = { open: 'awaiting', stale: 'caution', merged: 'verified', rejected: 'refusal' }
const shown = (value) => (value == null || value === '' ? 'empty' : value)

/**
 * Merge requests (mockup #screen-merges; §7.4, §10.5; demo steps 18, 20).
 *
 * An owner sees the organisation's queue and decides: approve, reject (the
 * member is told why), and for a stale request, whose row moved after it was
 * raised, the three values side by side -- was, proposed, is now -- with
 * Reject or Apply anyway, decided against the value shown (D16). A member
 * sees their own requests and what became of them.
 */
export default function Merges() {
  const { isOwner } = useSession()
  const [items, setItems] = useState(null)
  const [note, setNote] = useState(null)

  const load = useCallback(async () => setItems(await api.corrections.merges()), [])
  useEffect(() => {
    load().catch((error) => setNote({ tone: 'blocked', text: error.message }))
  }, [load])

  async function decide(item, decision, extra) {
    setNote(null)
    try {
      const out = await api.corrections.resolve(item.id, decision, extra)
      setNote({
        tone: out.state === 'merged' ? 'verified' : 'neutral',
        text: out.state === 'merged' ? 'Merged: the value is in the real table and everybody sees it now.' : 'Rejected. The member is told why.',
      })
    } catch (error) {
      // 409 (§7.4 step 3): the row moved; nothing was written.
      if (error.status === 409)
        setNote({ tone: 'caution', text: `Stale: the row moved, so nothing was written. It now holds ${shown(error.liveValue)}.` })
      else setNote({ tone: 'blocked', text: error.message })
    }
    await load()
  }

  const open = items?.filter((i) => i.state === 'open' || i.state === 'stale') ?? []
  const decided = items?.filter((i) => i.state === 'merged' || i.state === 'rejected') ?? []
  return (
    <Shell title={isOwner ? 'Merge requests' : 'Your corrections'} context="§7.4">
      <Title
        sub={
          isOwner
            ? 'When a member fills in missing data, the change lands in their own copy, not in the real database. It waits here for you. Your own edits never appear here: they were saved the moment you made them.'
            : 'Values you filled in. They count in your own answers while they wait for the owner.'
        }
      >
        {isOwner ? 'Merge requests' : 'Your corrections'}
      </Title>
      {note && <Strip tone={note.tone} className="mb-14" role="status">{note.text}</Strip>}
      {items && open.length === 0 && (
        <Strip tone="verified" className="mb-14">
          <span><b>Nothing waiting.</b> A queue should be visibly empty when it is.</span>
        </Strip>
      )}
      <div className="flex flex-col gap-14" data-testid="merges">
        {open.map((item) => (
          <Item key={item.id} item={item} isOwner={isOwner} onDecide={decide} />
        ))}
      </div>
      {decided.length > 0 && (
        <>
          <div className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 mt-22 mb-8">Decided</div>
          <div className="flex flex-col gap-10" data-testid="decided">
            {decided.map((item) => (
              <Item key={item.id} item={item} isOwner={isOwner} />
            ))}
          </div>
        </>
      )}
    </Shell>
  )
}

function Item({ item, isOwner, onDecide }) {
  const [reason, setReason] = useState('')
  const stale = item.state === 'stale'
  return (
    <article className="border border-rule rounded-r bg-panel px-16 py-13" data-testid="merge" data-state={item.state}>
      <div className="flex items-center gap-10 mb-8">
        <span className="font-mono text-small">
          {item.connection_name ? `${item.connection_name} · ` : ''}
          {item.table}.{item.column ?? '?'} where {item.row_key}
        </span>
        <span className="ml-auto"><Chip tone={STATE_TONE[item.state]}>{item.state}</Chip></span>
      </div>
      <div className="grid grid-cols-3 gap-10 text-note mb-8" data-testid="values">
        <Value label="Was" value={item.before} />
        <Value label="Proposed" value={item.proposed} tone="text-pending" />
        <Value label="Is now" value={item.live} tone={stale ? 'text-caution' : ''} />
      </div>
      <div className="text-note text-ink2">
        {isOwner ? `${item.member.email}: ` : ''}
        {item.note || 'no note'}
      </div>
      {item.reason && <div className="text-note text-ink3 mt-4">Rejected because: {item.reason}</div>}
      {isOwner && onDecide && (
        <div className="flex gap-8 flex-wrap items-center mt-11">
          {item.state === 'open' && (
            <Button kind="primary" onClick={() => onDecide(item, 'approve')}>Approve</Button>
          )}
          {stale && (
            <Button kind="primary" onClick={() => onDecide(item, 'apply_anyway', { liveValue: item.live })}>
              Apply anyway
            </Button>
          )}
          <input
            aria-label={`Reason for rejecting ${item.row_key}`}
            placeholder="Why (told to the member)"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            className="border border-rule2 rounded-r px-8 py-5 text-note bg-panel text-ink"
          />
          <Button onClick={() => onDecide(item, 'reject', { reason: reason || null })}>Reject</Button>
        </div>
      )}
    </article>
  )
}

function Value({ label, value, tone = '' }) {
  return (
    <div>
      <div className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3">{label}</div>
      <div className={`font-mono text-small ${tone}`}>{shown(value)}</div>
    </div>
  )
}
