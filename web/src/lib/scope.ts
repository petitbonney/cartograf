// Migration scope changes, with the repositories under a framework following it.

import type { ScopeEdits } from './download'
import { migratable, type Model } from './model'
import type { Migration } from './types'

export function sameScope(a: Migration | null | undefined, b: Migration | null | undefined): boolean {
  const out = (m: Migration | null | undefined) => m?.in_scope === false
  return (
    out(a) === out(b) &&
    (!out(a) || ((a?.reason ?? '') === (b?.reason ?? '') && (a?.framework ?? '') === (b?.framework ?? '')))
  )
}

/** The repos that use a framework, and the frameworks that link to it. */
function under(model: Model, fw: string): string[] {
  const row = model.frameworkByPath.get(fw)
  if (!row) return []
  return [...new Set([...row.users.map((u) => u.repo), ...row.linkedFrom])].filter((p) => p !== fw).sort()
}

/**
 * What putting `paths` in or out of the migration changes, as new `migration` values by path.
 *
 * Taking a framework out also takes out every repo under it (that uses it, directly or through
 * another framework), marked with `framework`: the nearest framework out of the migration above it.
 * Repos already out keep their own decision. Putting a framework back in brings back the repos
 * it took out, and theirs in turn.
 */
export function scopeChanges(
  model: Model,
  migrationOf: (path: string) => Migration | null,
  paths: string[],
  inScope: boolean,
  now: string,
): ScopeEdits {
  const changes: ScopeEdits = {}
  const current = (p: string) => (p in changes ? changes[p] : migrationOf(p))
  const isOut = (p: string) => current(p)?.in_scope === false
  const canMigrate = (p: string) => {
    const row = model.repoByPath.get(p)
    return !!row && migratable(row)
  }

  if (!inScope) {
    const seen = new Set<string>()
    const cascade = (fw: string, marker: string) => {
      if (seen.has(fw)) return
      seen.add(fw)
      for (const p of under(model, fw)) {
        if (canMigrate(p) && !isOut(p)) changes[p] = { in_scope: false, framework: marker, updated_at: now }
        if (model.frameworkByPath.has(p)) cascade(p, isOut(p) ? p : marker)
      }
    }
    for (const p of paths) {
      if (!canMigrate(p)) continue
      const m = current(p)
      if (m?.in_scope !== false) changes[p] = { in_scope: false, ...(m?.reason ? { reason: m.reason } : {}), updated_at: now }
    }
    for (const p of paths) if (isOut(p) && model.frameworkByPath.has(p)) cascade(p, p)
    return changes
  }

  const seen = new Set<string>()
  const restore = (fw: string) => {
    if (seen.has(fw)) return
    seen.add(fw)
    for (const r of model.repos) {
      const m = current(r.path)
      if (m?.in_scope === false && m.framework === fw) {
        changes[r.path] = null
        restore(r.path)
      }
    }
  }
  for (const p of paths) {
    if (!canMigrate(p)) continue
    if (isOut(p)) changes[p] = null
    restore(p)
  }
  return changes
}
