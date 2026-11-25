/**
 * The small pieces every 4b screen shares, built only from the theme's
 * tokens (A8): a screen title, a section heading, buttons, a text field and
 * a two-way switch. The class strings are the ones 4a's screens already use.
 */

export function Title({ children, sub }) {
  return (
    <div className="mb-20">
      <h2 className="text-title font-semibold tracking-title leading-tight mt-0 mb-6">{children}</h2>
      {sub && <p className="text-note text-ink2 m-0 max-w-prose">{sub}</p>}
    </div>
  )
}

export function Section({ children }) {
  return (
    <h3 className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 mt-26 mb-10">
      {children}
    </h3>
  )
}

export function Card({ children, className = '', ...rest }) {
  return (
    <div className={`border border-rule rounded-r bg-panel px-18 py-16 ${className}`} {...rest}>
      {children}
    </div>
  )
}

const BUTTON = {
  primary: 'border border-transparent bg-solid text-on-solid font-medium',
  plain: 'border border-rule2 bg-panel hover:bg-sunk',
}

export function Button({ kind = 'plain', className = '', ...rest }) {
  return (
    <button
      type="button"
      className={`rounded-r px-12 py-6 text-note disabled:opacity-40 ${BUTTON[kind]} ${className}`}
      {...rest}
    />
  )
}

export function Field({ label, className = '', ...rest }) {
  return (
    <label className={`flex flex-col gap-4 text-note text-ink2 ${className}`}>
      <span>{label}</span>
      <input
        className="border border-rule2 rounded-r px-10 py-7 text-small bg-panel text-ink outline-none transition focus:border-focus-edge focus:shadow-ring"
        {...rest}
      />
    </label>
  )
}

/** Two choices, one pressed (mockup .seg). */
export function Switch({ value, options, onChange, label }) {
  return (
    <div role="group" aria-label={label} className="inline-grid grid-flow-col auto-cols-fr border border-rule2 rounded-r overflow-hidden bg-panel">
      {options.map(([key, text]) => (
        <button
          key={key}
          type="button"
          aria-pressed={value === key}
          onClick={() => onChange(key)}
          className={'px-12 py-6 text-note ' + (value === key ? 'bg-solid text-on-solid font-medium' : 'hover:bg-sunk')}
        >
          {text}
        </button>
      ))}
    </div>
  )
}
