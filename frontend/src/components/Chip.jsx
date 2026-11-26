/**
 * A chip, as explorations/mockup.html draws it (.chip): 20px tall, 6px horizontal
 * padding, 2px radius, 10px mono uppercase, on the panel ground.
 *
 * `tone` names a meaning, never a colour. A status tone colours the text
 * and lets the colour claim part of the hairline edge; the ground stays the
 * panel's. The optional 5px leading dot is on by default for status tones
 * and off for the neutral and solid ones, where it would be a dot meaning
 * nothing.
 *
 * Note what is deliberately NOT a chip: a product role. A filled chip there
 * read as a button somebody was supposed to press, and a product role is a
 * fact about a person, not an action.
 */

const BASE =
  'inline-flex items-center gap-5 h-20 px-6 rounded-hair border border-rule2 bg-panel font-mono ' +
  'text-meta tracking-chip uppercase whitespace-nowrap text-ink2'

// Spelled out in full, one string per tone, so Tailwind finds every class.
const TONES = {
  neutral: 'text-ink2',
  // The filled chip. Its label comes from a token, never a literal: in light
  // this is white on ink, in dark it inverts. The border is transparent over
  // the fill, which paints beneath it ('border-solid' is a border style).
  solid: 'bg-solid text-on-solid border-transparent',
  verified: 'text-verified border-tint-verified',
  pending: 'text-pending border-tint-pending',
  awaiting: 'text-awaiting border-tint-awaiting',
  blocked: 'text-blocked border-tint-blocked',
  caution: 'text-caution border-tint-caution',
  clarify: 'text-clarify border-tint-clarify',
  refusal: 'text-refusal border-tint-refusal',
  working: 'text-working border-tint-working',
  // The two database roles, carried on a grant. These are states, so they
  // stay chips, unlike the product role beside them.
  analyst: 'text-ink border-rule2',
  viewer: 'text-ink3 border-rule',
}

export default function Chip({ tone = 'neutral', dot, children, title }) {
  const showDot = dot ?? !['neutral', 'solid'].includes(tone)
  return (
    <span className={`${BASE} ${TONES[tone] ?? TONES.neutral}`} title={title} data-tone={tone}>
      {showDot && <span className="w-5 h-5 rounded-pill bg-current flex-none" aria-hidden="true" />}
      {children}
    </span>
  )
}
