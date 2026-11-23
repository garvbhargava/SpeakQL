/** A ring and one line saying what is being waited for: never a bare
 *  spinner, because "loading" alone tells a person nothing. */
export default function Loading({ label = 'Loading' }) {
  return (
    <div className="h-full grid place-items-center" role="status" aria-live="polite">
      <div className="flex flex-col items-center gap-16">
        <div
          className="w-44 h-44 rounded-pill border-2 border-rule2 border-t-ink animate-spin-ring"
          aria-hidden="true"
        />
        <div className="text-small text-ink2">{label}</div>
      </div>
    </div>
  )
}
