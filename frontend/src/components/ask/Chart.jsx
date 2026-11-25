import { useLayoutEffect, useRef, useState } from 'react'
import { formatCell } from '../../screens/ask/answer.js'

/**
 * The answer's chart, hand-drawn in SVG (CLAUDE.md rule 8: no chart
 * library). The server chooses the chart (§4.2, step 10); this only draws
 * it, from the rows it sent and the two columns it named. Workbench only
 * (A2): Readout never mounts this.
 *
 * Drawn: bar (one category and one number) and line (a date and a number).
 * A single number is the headline itself, and a table is the rows below, so
 * neither gets a drawing. Anything the rows cannot support (a missing
 * column, a value that is not a number) draws nothing rather than a guess.
 */

const ROW_H = 26
const LABEL_MIN = 66 // the mockup's label column
const CHAR_W = 6.7 // one character of 11px IBM Plex Mono
const GAP = 11
const FALLBACK_WIDTH = 640 // until the card has been measured

/** The width the chart has to fill, measured, so the SVG is drawn 1:1 and
 *  its text is never scaled up or down with the card. */
function useWidth() {
  const ref = useRef(null)
  const [width, setWidth] = useState(FALLBACK_WIDTH)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const measure = () => el.clientWidth > 0 && setWidth(el.clientWidth)
    measure()
    if (typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  return [ref, width]
}

export default function Chart({ chart, rows }) {
  if (!chart || !rows?.length) return null
  const { label_column: label, value_column: value } = chart
  if (!label || !value) return null
  const points = rows.map((row) => ({ label: row[label], value: row[value] }))
  if (!points.every((p) => typeof p.value === 'number' && Number.isFinite(p.value))) return null

  if (chart.chart === 'bar') return <Bars points={points} label={label} value={value} />
  // A line needs two points; one point is a single value, which the
  // headline and the table already show.
  if (chart.chart === 'line' && points.length >= 2) return <Line points={points} label={label} value={value} />
  return null
}

function Bars({ points, label, value }) {
  const [ref, width] = useWidth()
  const labels = points.map((p) => truncate(formatCell(p.label, label) ?? '—', 24))
  const values = points.map((p) => formatCell(p.value, value))
  const labelW = Math.max(LABEL_MIN, Math.max(...labels.map((t) => t.length)) * CHAR_W)
  const valueW = Math.max(...values.map((t) => t.length)) * CHAR_W + 9
  const track = Math.max(40, width - labelW - GAP - valueW)
  const max = Math.max(...points.map((p) => Math.abs(p.value))) || 1
  const height = points.length * ROW_H
  return (
    <figure ref={ref} className="mt-4 mb-16 mx-0" data-testid="chart" data-chart="bar">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width={width}
        height={height}
        role="img"
        aria-label={`Bar chart of ${value} by ${label}`}
        className="block"
      >
        {points.map((p, i) => {
          const y = i * ROW_H
          const w = Math.max(1, (Math.abs(p.value) / max) * track)
          return (
            <g key={`${labels[i]}-${i}`}>
              <text x={labelW} y={y + ROW_H / 2} dy="0.35em" textAnchor="end" className="fill-ink2 font-mono text-chip">
                {labels[i]}
              </text>
              <rect
                x={labelW + GAP}
                y={y + (ROW_H - 15) / 2}
                width={w}
                height={15}
                rx={1}
                className={p.value < 0 ? 'fill-s2' : 'fill-s1'}
              />
              <text x={labelW + GAP + w + 9} y={y + ROW_H / 2} dy="0.35em" className="fill-ink2 font-mono text-chip">
                {values[i]}
              </text>
            </g>
          )
        })}
      </svg>
    </figure>
  )
}

function Line({ points, label, value }) {
  const [ref, WIDTH] = useWidth()
  const height = 180
  const pad = { left: 70, right: 16, top: 12, bottom: 26 }
  const values = points.map((p) => p.value)
  const lo = Math.min(...values)
  const hi = Math.max(...values)
  const span = hi - lo || 1
  const x = (i) =>
    pad.left + (points.length === 1 ? 0 : (i / (points.length - 1)) * (WIDTH - pad.left - pad.right))
  const y = (v) => pad.top + (1 - (v - lo) / span) * (height - pad.top - pad.bottom)
  const path = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(' ')
  const last = points.length - 1

  return (
    <figure ref={ref} className="mt-4 mb-16 mx-0" data-testid="chart" data-chart="line">
      <svg
        viewBox={`0 0 ${WIDTH} ${height}`}
        width={WIDTH}
        height={height}
        role="img"
        aria-label={`Line chart of ${value} over ${label}`}
        className="block"
      >
        <line x1={pad.left} x2={WIDTH - pad.right} y1={y(lo)} y2={y(lo)} className="stroke-rule" />
        <line x1={pad.left} x2={WIDTH - pad.right} y1={y(hi)} y2={y(hi)} className="stroke-rule" />
        <text x={pad.left - 8} y={y(hi)} dy="0.35em" textAnchor="end" className="fill-ink3 font-mono text-meta">
          {formatCell(hi, value)}
        </text>
        <text x={pad.left - 8} y={y(lo)} dy="0.35em" textAnchor="end" className="fill-ink3 font-mono text-meta">
          {formatCell(lo, value)}
        </text>
        <path d={path} fill="none" strokeWidth={2} strokeLinejoin="round" className="stroke-s1" />
        {points.map((p, i) => (
          <circle key={i} cx={x(i)} cy={y(p.value)} r={2.5} className="fill-s1" />
        ))}
        <text x={x(0)} y={height - 6} className="fill-ink3 font-mono text-meta">
          {formatCell(points[0].label, label)}
        </text>
        {last > 0 && (
          <text x={x(last)} y={height - 6} textAnchor="end" className="fill-ink3 font-mono text-meta">
            {formatCell(points[last].label, label)}
          </text>
        )}
      </svg>
    </figure>
  )
}

function truncate(text, n) {
  return text.length > n ? `${text.slice(0, n - 1)}…` : text
}
