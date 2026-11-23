#!/usr/bin/env node
/**
 * npm run audit:colour
 *
 * The rule of v6.1 change list A8 and Frontend Specification §3, made
 * checkable: the §3 tokens are defined once, in src/styles/theme.css, and
 * every screen uses only those, never one-off values.
 *
 * Fails (exit 1) on, anywhere in src/ or index.html except theme.css:
 *   - a colour literal: #rgb, #rgba, #rrggbb, #rrggbbaa, rgb(), rgba(),
 *     hsl(), hsla(), hwb(), lab(), lch(), oklab(), oklch()
 *   - a Tailwind arbitrary value, such as bg-[#fff] or w-[13px], which would
 *     be a colour or a size that bypasses the theme.
 *
 * Node only; no package.
 */

import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = fileURLToPath(new URL('..', import.meta.url))
const THEME = join('src', 'styles', 'theme.css')
const EXTENSIONS = ['.js', '.jsx', '.mjs', '.css', '.html']

const RULES = [
  {
    name: 'colour literal',
    pattern: /#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b/g,
    // A hex run inside an identifier or a URL fragment is not a colour; a
    // colour is preceded by a space, a colon, a quote, a bracket or a comma.
    context: /[\s:'"`(,[]$/,
  },
  {
    name: 'colour function',
    pattern: /\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(/g,
  },
  {
    name: 'one-off Tailwind value',
    // A utility followed by an arbitrary value: bg-[...], w-[...], text-[...].
    pattern: /\b[a-z][a-z0-9]*(?:-[a-z0-9]+)*-\[[^\]\s]+\]/g,
  },
]

function files(dir) {
  const found = []
  for (const name of readdirSync(dir)) {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) found.push(...files(path))
    else if (EXTENSIONS.some((ext) => name.endsWith(ext))) found.push(path)
  }
  return found
}

export function audit(root = ROOT) {
  const targets = [...files(join(root, 'src')), join(root, 'index.html')]
  const problems = []
  for (const path of targets) {
    const rel = relative(root, path)
    if (rel === THEME || rel.split(sep).join('/') === THEME.split(sep).join('/')) continue
    const lines = readFileSync(path, 'utf8').split(/\r?\n/)
    lines.forEach((line, i) => {
      for (const rule of RULES) {
        for (const match of line.matchAll(rule.pattern)) {
          if (rule.context && !rule.context.test(line.slice(0, match.index))) continue
          problems.push(`${rel}:${i + 1}  ${rule.name}: ${match[0]}`)
        }
      }
    })
  }
  return { checked: targets.length, problems }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const { checked, problems } = audit()
  if (problems.length) {
    console.error(`${problems.length} value(s) outside the theme:\n  ` + problems.join('\n  '))
    process.exit(1)
  }
  console.log(`0 colours or one-off values outside ${THEME} (${checked} files checked)`)
}
