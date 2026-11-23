/** The mark and the name: a framed square with a filled one inside it, and
 *  "Speak" in ink beside a muted "QL" (mockup .brand-mark, .brand-name). */
export default function Brand() {
  return (
    <span className="inline-flex items-center gap-9">
      <span
        className="w-17 h-17 border-mark border-ink rounded-hair grid place-items-center flex-none"
        aria-hidden="true"
      >
        <span className="w-6 h-6 bg-ink rounded-hair" />
      </span>
      <span className="font-semibold text-lead tracking-tight">
        Speak<span className="text-ink3 font-medium">QL</span>
      </span>
    </span>
  )
}
