// Migration scope changes, with the repositories under a framework following it out.
//
// A repo is out of the migration until someone puts it in. Its `migration` value is one of:
// - none: not decided yet (out of the migration, and still to look at on the Scope page)
// - `{in_scope: true}`: put in
// - `{in_scope: false}`: taken out, by hand or with a framework (`framework`)

import type { ScopeEdits } from './download'
import { migratable, type Model } from './model'
import type { Migration } from './types'

export type Decision = 'in' | 'out' | 'undecided'

export function decision(m: Migration | null | undefined): Decision {
  if (!m) return 'undecided'
  return m.in_scope ? 'in' : 'out'
}

export function sameScope(a: Migration | null | undefined, b: Migration | null | undefined): boolean {
  const d = decision(a)
  return (
    d === decision(b) &&
    (d === 'undecided' || ((a?.reason ?? '') === (b?.reason ?? '') && (a?.framework ?? '') === (b?.framework ?? '')))
  )
}

/** The repos that use a framework, and the frameworks that link to it. */
export function under(model: Model, fw: string): string[] {
  const row = model.frameworkByPath.get(fw)
  if (!row) return []
  return [...new Set([...row.users.map((u) => u.repo), ...row.linkedFrom])].filter((p) => p !== fw).sort()
}

/**
 * What putting `paths` in or out of the migration changes, as new `migration` values by path.
 *
 * Taking a framework out also takes out every repo under it (that uses it, directly or through
 * another framework) that has no decision of its own yet, marked with `framework`: the nearest
 * framework out of the migration above it. A framework put in stops the cascade. Putting a
 * framework back in makes the repos it took out undecided again, and theirs in turn.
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
  const isOut = (p: string) => decision(current(p)) === 'out'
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
        if (canMigrate(p) && decision(current(p)) === 'undecided')
          changes[p] = { in_scope: false, framework: marker, updated_at: now }
        if (model.frameworkByPath.has(p) && decision(current(p)) !== 'in') cascade(p, isOut(p) ? p : marker)
      }
    }
    for (const p of paths) {
      if (!canMigrate(p)) continue
      const m = current(p)
      if (decision(m) !== 'out') changes[p] = { in_scope: false, updated_at: now }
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
    if (decision(current(p)) !== 'in') changes[p] = { in_scope: true, updated_at: now }
    restore(p)
  }
  return changes
}

// -- the Scope page's queue --------------------------------------------------------

export type Stage = 'framework' | 'repo' | 'review' | 'skipped'

export const STAGES: Record<Stage, { label: string; hint: string }> = {
  framework: { label: 'Frameworks', hint: 'first: taking one out takes out the undecided repositories under it' },
  repo: { label: 'Repositories', hint: 'repositories with nothing flagged for review' },
  review: { label: 'To review', hint: 'repositories with review items: worth a closer look' },
  skipped: { label: 'Skipped', hint: 'skipped earlier, back at the end' },
}

export interface QueueItem {
  path: string
  stage: Stage
}

/**
 * The undecided repos, in the order the Scope page shows them: frameworks (the most used
 * first), then repositories, then repositories with review items, then the skipped ones in
 * the order they were skipped.
 */
export function scopeQueue(model: Model, decisionOf: (path: string) => Decision, skipped: string[]): QueueItem[] {
  const skippedSet = new Set(skipped)
  const stageOf = (p: string): Stage =>
    model.frameworkByPath.has(p) ? 'framework' : model.repoByPath.get(p)!.review.length ? 'review' : 'repo'
  const rank: Record<Stage, number> = { framework: 0, repo: 1, review: 2, skipped: 3 }
  const users = (p: string) => model.frameworkByPath.get(p)?.users.length ?? 0
  const open = model.repos
    .filter((r) => migratable(r) && decisionOf(r.path) === 'undecided' && !skippedSet.has(r.path))
    .map((r) => ({ path: r.path, stage: stageOf(r.path) }))
    .sort((a, b) => rank[a.stage] - rank[b.stage] || users(b.path) - users(a.path) || a.path.localeCompare(b.path))
  const later = skipped
    .filter((p) => {
      const r = model.repoByPath.get(p)
      return !!r && migratable(r) && decisionOf(p) === 'undecided'
    })
    .map((path) => ({ path, stage: 'skipped' as Stage }))
  return [...open, ...later]
}

/** Skip `path`: it goes to the end of the skipped list. */
export function skip(skipped: string[], path: string): string[] {
  return [...skipped.filter((p) => p !== path), path]
}
