// Writing the output file back from the browser, with the migration scope edits applied.
//
// The text matches what cartograf's store.py writes (json.dumps with sort_keys=True,
// indent=2, ensure_ascii=False, and a final newline), so a downloaded file diffs
// cleanly against one the CLI wrote and the CLI can use it as its state.

import type { Cartography, Migration, Repo } from './types'

/** path -> the repo's new `migration` value; null puts it back in scope (no field). */
export type ScopeEdits = Record<string, Migration | null>

const byCodeUnit = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0)

/**
 * JSON with keys sorted at every level and two-space indentation. Written by hand rather
 * than with JSON.stringify(_, null, 2): JS objects put integer-like keys first in numeric
 * order, which would not match Python's plain string sort.
 */
export function serialize(value: unknown): string {
  return write(value, 0) + '\n'
}

function write(v: unknown, depth: number): string {
  if (v === null || typeof v !== 'object') return JSON.stringify(v) ?? 'null'
  const pad = '  '.repeat(depth + 1)
  const end = '  '.repeat(depth)
  if (Array.isArray(v)) {
    if (!v.length) return '[]'
    return `[\n${v.map((x) => pad + write(x, depth + 1)).join(',\n')}\n${end}]`
  }
  const obj = v as Record<string, unknown>
  const keys = Object.keys(obj)
    .filter((k) => obj[k] !== undefined)
    .sort(byCodeUnit)
  if (!keys.length) return '{}'
  return `{\n${keys.map((k) => `${pad}${JSON.stringify(k)}: ${write(obj[k], depth + 1)}`).join(',\n')}\n${end}}`
}

/** A copy of `data` with the edits applied; untouched repos are shared, not copied. */
export function applyScopeEdits(data: Cartography, edits: ScopeEdits): Cartography {
  const repos: Record<string, Repo> = { ...data.repos }
  for (const [path, migration] of Object.entries(edits)) {
    if (!repos[path]) continue
    const { migration: _old, ...rest } = repos[path]
    repos[path] = migration ? { ...rest, migration } : rest
  }
  return { ...data, repos }
}

const two = (n: number) => String(n).padStart(2, '0')

/** `cartography-2026-11-30T15-30.json`, local time. No colons: they are not allowed in Windows file names. */
export function downloadName(d: Date, prefix = 'cartography'): string {
  return `${prefix}-${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}T${two(d.getHours())}-${two(d.getMinutes())}.json`
}

/** Local time with its offset and no milliseconds, like Python's isoformat(timespec="seconds"). */
export function isoLocal(d: Date): string {
  const off = -d.getTimezoneOffset()
  const sign = off >= 0 ? '+' : '-'
  const abs = Math.abs(off)
  return (
    `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}` +
    `T${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}` +
    `${sign}${two(Math.floor(abs / 60))}:${two(abs % 60)}`
  )
}

/** Hand a text file to the browser's download. */
export function saveText(text: string, name: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
