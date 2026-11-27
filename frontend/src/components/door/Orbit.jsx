import { useEffect, useState } from 'react'
import { PROBES } from '../../screens/ask/probes.js'

/**
 * The right half of the front door: the twelve steps every answer goes
 * through (§4), drawn as an orbit, with a light that laps them once every
 * twelve seconds, and above it the questions people can ask here.
 *
 * Nothing in it is an answer. The steps and the safety layers are true of
 * every question; the questions are the eight suggested ones, shown as
 * questions only (CLAUDE.md rules 6 and 7: no scripted result on screen).
 */

const STEPS = [
  'Who is asking',
  'Intent check',
  'Context',
  'Find tables',
  'Clarify',
  'Write SQL',
  'Validate',
  'Route',
  'Run read-only',
  'Chart',
  'Explain',
  'Record',
]
const LAYER = { 1: 'L1', 6: 'L2', 8: 'L3' } // where safety layers 1–3 act

const W = 680 // the drawing is 680 × 520, wide enough for the labels
const H = 520
const CX = W / 2
const CY = H / 2
const C = CX // the centre's x, for the labels' left-or-right test
const R = 184 // the orbit
const LAP = 2 * Math.PI * R

function at(i, radius) {
  const a = ((i * 30 - 90) * Math.PI) / 180
  return [CX + radius * Math.cos(a), CY + radius * Math.sin(a)]
}

function Questions() {
  const [n, setN] = useState(0)
  useEffect(() => {
    const t = setInterval(() => setN((k) => (k + 1) % PROBES.length), 4200)
    return () => clearInterval(t)
  }, [])
  return (
    <div className="w-full max-w-door">
      <div className="font-mono text-eyebrow tracking-eyebrow uppercase text-ink3 mb-8">Questions people ask</div>
      <div className="flex items-center gap-10 bg-panel border border-rule rounded-r shadow-lift px-16 py-13 min-h-48">
        <span className="font-mono text-working text-base" aria-hidden="true">
          ›
        </span>
        <span key={n} className="text-body text-ink leading-tight motion-safe:animate-swap">
          {PROBES[n].question}
        </span>
        <span className="w-2 h-16 bg-working ml-auto flex-none motion-safe:animate-caret" aria-hidden="true" />
      </div>
    </div>
  )
}

export default function Orbit() {
  return (
    <aside
      aria-label="How SpeakQL answers"
      className="hidden md:flex flex-col items-center justify-center gap-28 bg-sunk bg-dots border-l border-rule px-40 py-44 overflow-hidden"
    >
      <Questions />

      <div className="relative w-full max-w-console">
        {/* the light that laps the steps */}
        <svg viewBox={`0 0 ${W} ${H}`} className="absolute inset-0 w-full h-full motion-safe:animate-orbit" aria-hidden="true">
          <circle
            cx={CX}
            cy={CY}
            r={R}
            fill="none"
            className="stroke-working"
            strokeWidth="3"
            strokeLinecap="round"
            strokeDasharray={`${LAP * 0.05} ${LAP}`}
            transform={`rotate(-90 ${CX} ${CY})`}
          />
        </svg>
        <svg viewBox={`0 0 ${W} ${H}`} className="relative block w-full h-auto" aria-hidden="true">
          {/* the orbit and an inner hairline */}
          <circle cx={CX} cy={CY} r={R} fill="none" className="stroke-rule2" strokeWidth="1" />
          <circle cx={CX} cy={CY} r={R - 46} fill="none" className="stroke-rule" strokeWidth="1" strokeDasharray="2 6" />

          {STEPS.map((name, i) => {
            const [x, y] = at(i, R)
            const [lx, ly] = at(i, R + 30)
            const safe = i in LAYER
            const anchor = Math.abs(lx - C) < 8 ? 'middle' : lx > C ? 'start' : 'end'
            const delay = `${(((i - 0.6) % 12) + 12) % 12}s`
            return (
              <g key={name}>
                <circle
                  cx={x}
                  cy={y}
                  r="17"
                  className={`${safe ? 'fill-caution' : 'fill-working'} opacity-0 motion-safe:animate-node-lit`}
                  style={{ animationDelay: delay, fillOpacity: 0.16 }}
                />
                <circle
                  cx={x}
                  cy={y}
                  r="10"
                  className={`fill-panel ${safe ? 'stroke-caution' : 'stroke-rule2'}`}
                  strokeWidth={safe ? 1.5 : 1}
                />
                <text
                  x={x}
                  y={y + 3.4}
                  textAnchor="middle"
                  className={`font-mono ${safe ? 'fill-caution' : 'fill-ink2'}`}
                  fontSize="9.5"
                >
                  {i + 1}
                </text>
                <text x={lx} y={ly + 4} textAnchor={anchor} className="fill-ink2" fontSize="12.5">
                  {name}
                </text>
                {safe && (
                  <text
                    x={lx}
                    y={ly + 18}
                    textAnchor={anchor}
                    className="font-mono fill-caution"
                    fontSize="9"
                    letterSpacing="0.08em"
                  >
                    {`SAFETY ${LAYER[i]}`}
                  </text>
                )}
              </g>
            )
          })}

          {/* the centre */}
          <text x={CX} y={CY - 14} textAnchor="middle" className="fill-ink font-semibold" fontSize="64" letterSpacing="-0.03em">
            12
          </text>
          <text x={CX} y={CY + 14} textAnchor="middle" className="fill-ink2" fontSize="13">
            steps between your question
          </text>
          <text x={CX} y={CY + 31} textAnchor="middle" className="fill-ink2" fontSize="13">
            and the number
          </text>
          <text x={CX} y={CY + 60} textAnchor="middle" className="font-mono fill-ink3" fontSize="9.5" letterSpacing="0.09em">
            4 SAFETY LAYERS · NO SQL SHOWN
          </text>
        </svg>

      </div>

      <div className="flex gap-20 text-note text-ink3">
        <span className="flex items-center gap-6">
          <span className="w-7 h-7 rounded-pill bg-working" aria-hidden="true" />
          the step running
        </span>
        <span className="flex items-center gap-6">
          <span className="w-7 h-7 rounded-pill bg-caution" aria-hidden="true" />
          where a safety layer acts
        </span>
      </div>
    </aside>
  )
}
