// Migration scope changes, with the repositories under a framework following it out.
//
// A repo is out of the migration until someone puts it in. Its `migration` value is one of:
// - none: not decided yet (out of the migration, and still to look at on the Scope page)
// - `{in_scope: true}`: put in
// - `{in_scope: false}`: taken out, by hand or with a framework (`framework`)
// - `{in_scope: false, skipped: true}`: still not decided, set aside on the Scope page for
//   someone else to decide (out of the migration meanwhile)

import type { ScopeEdits } from './download'
import { migratable, type Model } from './model'
import type { Migration } from './types'

export type Decision = 'in' | 'out' | 'undecided'

/** A skipped repo is still undecided: skipping only sets it aside. */
export function decision(m: Migration | null | undefined): Decision {
  if (!m || isSkipped(m)) return 'undecided'
  return m.in_scope ? 'in' : 'out'
}

/** Skipped on the Scope page: undecided, left for a later pass over the skipped repos. */
export function isSkipped(m: Migration | null | undefined): boolean {
  return !!m && !m.in_scope && m.skipped === true
}

export function sameScope(a: Migration | null | undefined, b: Migration | null | undefined): boolean {
  const d = decision(a)
  if (d !== decision(b)) return false
  if (d === 'undecided') return isSkipped(a) === isSkipped(b)
  return (a?.reason ?? '') === (b?.reason ?? '') && (a?.framework ?? '') === (b?.framework ?? '')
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
 * another framework) that has no decision of its own yet (skipped ones included), marked with `framework`: the nearest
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

export type Stage = 'framework' | 'repo' | 'review'

export const STAGES: Record<Stage, { label: string; hint: string }> = {
  framework: { label: 'Frameworks', hint: 'first: taking one out takes out the undecided repositories under it' },
  repo: { label: 'Repositories', hint: 'repositories with nothing flagged for review' },
  review: { label: 'To review', hint: 'repositories with review items: worth a closer look' },
}

export interface QueueItem {
  path: string
  stage: Stage
  /** skipped in an earlier pass: shown only when going over the skipped repos */
  skipped: boolean
}

/**
 * The repos the Scope page shows, in order: frameworks (the most used first), then
 * repositories, then repositories with review items.
 *
 * The first pass shows the undecided repos that are not skipped. Skipped repos come up only
 * in a pass over the skipped ones (`skippedPass`: the skipped repos already passed over in it,
 * which do not come back), after any undecided repo that is not skipped.
 */
export function scopeQueue(
  model: Model,
  migrationOf: (path: string) => Migration | null,
  skippedPass: string[] | null,
): QueueItem[] {
  const passed = new Set(skippedPass ?? [])
  const stageOf = (p: string): Stage =>
    model.frameworkByPath.has(p) ? 'framework' : model.repoByPath.get(p)!.review.length ? 'review' : 'repo'
  const rank: Record<Stage, number> = { framework: 0, repo: 1, review: 2 }
  const users = (p: string) => model.frameworkByPath.get(p)?.users.length ?? 0
  const items: QueueItem[] = []
  for (const r of model.repos) {
    if (!migratable(r)) continue
    const m = migrationOf(r.path)
    if (decision(m) !== 'undecided') continue
    const skipped = isSkipped(m)
    if (skipped && (!skippedPass || passed.has(r.path))) continue
    items.push({ path: r.path, stage: stageOf(r.path), skipped })
  }
  return items.sort(
    (a, b) =>
      Number(a.skipped) - Number(b.skipped) ||
      rank[a.stage] - rank[b.stage] ||
      users(b.path) - users(a.path) ||
      a.path.localeCompare(b.path),
  )
}

/** The skipped repos that can still be decided. */
export function skippedRepos(model: Model, migrationOf: (path: string) => Migration | null): string[] {
  return model.repos.filter((r) => migratable(r) && isSkipped(migrationOf(r.path))).map((r) => r.path)
}
