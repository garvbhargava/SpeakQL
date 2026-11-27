/** A note with a coloured leading edge (mockup .strip). `tone` names a
 *  meaning; the edge is the only coloured part. */
const EDGE = {
  neutral: 'border-l-rule2',
  caution: 'border-l-caution',
  verified: 'border-l-verified',
  pending: 'border-l-pending',
  blocked: 'border-l-blocked',
  awaiting: 'border-l-awaiting',
}

// The label's colour, when a strip leads with one ("Note", Garv, 27 Nov 2026).
const INK = {
  neutral: 'text-ink',
  caution: 'text-caution',
  verified: 'text-verified',
  pending: 'text-pending',
  blocked: 'text-blocked',
  awaiting: 'text-awaiting',
}

export default function Strip({ tone = 'neutral', label, children, className = '', ...rest }) {
  return (
    <div
      className={
        'flex gap-10 px-12 py-10 border border-rule border-l-2 rounded-r bg-sunk text-note ' +
        `leading-normal text-ink2 ${EDGE[tone] ?? EDGE.neutral} ${className}`
      }
      data-tone={tone}
      {...rest}
    >
      {label && <span className={`flex-none font-semibold ${INK[tone] ?? INK.neutral}`}>{label}:</span>}
      <div className="min-w-0">{children}</div>
    </div>
  )
}
