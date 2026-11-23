/**
 * 20px tall, 6px horizontal padding, 3px radius, 11px mono uppercase (§3.5).
 *
 * `tone` names a meaning, never a colour. The optional 5px leading dot is on
 * by default for status tones and off for the neutral and solid ones, where
 * it would be a dot meaning nothing.
 *
 * Note what is deliberately NOT a chip: a product role. A filled chip there
 * read as a button somebody was supposed to press, and a product role is a
 * fact about a person, not an action.
 */

const BASE =
  'inline-flex items-center gap-5 h-20 px-6 rounded-r border border-rule2 font-mono text-chip ' +
  'font-medium tracking-chip uppercase whitespace-nowrap text-ink2 bg-transparent'

// Spelled out in full, one string per tone, so Tailwind finds every class.
const TONES = {
  neutral: 'text-ink2',
  // The filled chip. Its label comes from a token, never a literal: in light
  // this is white on ink, in dark it inverts. The border is transparent over
  // the fill, which paints beneath it ('border-solid' is a border style).
  solid: 'bg-solid text-on-solid border-transparent',
  verified: 'text-verified border-tint-verified bg-tint-verified',
  pending: 'text-pending border-tint-pending bg-tint-pending',
  awaiting: 'text-awaiting border-tint-awaiting bg-tint-awaiting',
  blocked: 'text-blocked border-tint-blocked bg-tint-blocked',
  caution: 'text-caution border-tint-caution bg-tint-caution',
  clarify: 'text-clarify border-tint-clarify bg-tint-clarify',
  refusal: 'text-refusal border-tint-refusal bg-tint-refusal',
  working: 'text-working border-tint-working bg-tint-working',
  // The two database roles, carried on a grant. These are states, so they
  // stay chips, unlike the product role beside them.
  analyst: 'text-ink border-rule2',
  viewer: 'text-ink3 border-rule',
}

export default function Chip({ tone = 'neutral', dot, children, title }) {
  const showDot = dot ?? !['neutral', 'solid'].includes(tone)
  return (
    <span className={`${BASE} ${TONES[tone] ?? TONES.neutral}`} title={title} data-tone={tone}>
      {showDot && (
        <span className="w-5 h-5 rounded-pill bg-current flex-none" aria-hidden="true" />
      )}
      {children}
    </span>
  )
}
