// Merging the migration decisions of another cartograf file into the one open.
//
// The open file stays the base: its repos and facts are kept, and only the other file's
// `migration` decisions are brought in. Typical use: a new crawl was run on a file without
// the decisions made since in the web UI; open the new file, merge the decisions from the
// older one.
//
// Per repo (matched by project ID, then by path), the strongest decision wins:
// in or out by hand > skipped > none. Decided in both files, in one and out in the other:
// a conflict, and the more recent decision (`updated_at`) wins. Out with a framework is not
// copied: it follows from the framework, so the cascade runs again on the merged decisions.

import type { ScopeEdits } from './download'
import type { Model } from './model'
import { decision, sameScope, scopeChanges } from './scope'
import type { Cartography, Migration, Repo } from './types'

export interface MergeConflict {
  path: string
  /** the open file's decision */
  here: Migration
  /** the other file's decision */
  there: Migration
  /** which one the merge kept: the more recent one, the open file's on a tie */
  kept: 'here' | 'there'
}

export interface MergeReport {
  /** the other file's name */
  name: string
  /** what the merge changes in the open file, by path */
  edits: ScopeEdits
  /** repos whose decision (in, out, skipped) came from the other file */
  taken: string[]
  /** decided in both files, differently */
  conflicts: MergeConflict[]
  /** now out with a framework, and not out before */
  followed: string[]
  /** out with a framework before, undecided again */
  released: string[]
  /** decisions in the other file on repos the open file does not have (the other file's paths) */
  missing: string[]
  /** the other file was written by a later crawl than the open one */
  newer: boolean
}

/** The decision a person made on this repo: out with a framework is not one. */
function own(m: Migration | null | undefined): Migration | null {
  if (!m || (decision(m) === 'out' && m.framework)) return null
  return m
}

/** none < skipped < in or out */
function rank(m: Migration | null): number {
  if (!m) return 0
  return decision(m) === 'undecided' ? 1 : 2
}

function time(value: string | undefined): number {
  const t = Date.parse(value ?? '')
  return Number.isNaN(t) ? -Infinity : t
}

/**
 * The other file's repo for each repo of the open file, by path: same project ID, or else the
 * same path when either has no project ID. A repo of the other file matches at most one.
 */
export function matchRepos(here: Record<string, Repo>, there: Record<string, Repo>): Map<string, string> {
  const byId = new Map<number, string>()
  for (const [path, r] of Object.entries(there)) if (r.project_id != null) byId.set(r.project_id, path)
  const match = new Map<string, string>()
  const used = new Set<string>()
  const claim = (path: string, other: string | undefined) => {
    if (other === undefined || used.has(other)) return false
    match.set(path, other)
    used.add(other)
    return true
  }
  // Project IDs first, so that a path reused by another project does not take a renamed repo's match.
  const rest: string[] = []
  for (const [path, r] of Object.entries(here)) {
    if (r.project_id == null || !claim(path, byId.get(r.project_id))) rest.push(path)
  }
  for (const path of rest) {
    const o = there[path]
    if (o && (o.project_id == null || here[path].project_id == null)) claim(path, path)
  }
  return match
}

/** What merging the decisions of `other` into the open file changes, on top of `migrationOf` (unsaved changes included). */
export function mergeDecisions(
  model: Model,
  migrationOf: (path: string) => Migration | null,
  other: Cartography,
  name: string,
  now: string,
): MergeReport {
  const repos = model.data.repos
  const match = matchRepos(repos, other.repos)
  const merged: Record<string, Migration | null> = {}
  const taken: string[] = []
  const conflicts: MergeConflict[] = []

  for (const path of Object.keys(repos)) {
    const here = own(migrationOf(path))
    const otherPath = match.get(path)
    const there = otherPath === undefined ? null : own(other.repos[otherPath].migration)
    let m = here
    if (rank(there) > rank(here)) m = there
    else if (rank(here) === 2 && rank(there) === 2) {
      const newer = time(there!.updated_at) > time(here!.updated_at)
      if (decision(here) !== decision(there)) conflicts.push({ path, here: here!, there: there!, kept: newer ? 'there' : 'here' })
      if (newer) m = there // the same decision: the more recent one, for its reason
    }
    merged[path] = m
    if (m !== here && !sameScope(here, m)) taken.push(path)
  }

  // Frameworks out take the undecided repos under them out again, new repos included.
  const state = (p: string) => merged[p] ?? null
  const outFrameworks = Object.keys(merged).filter((p) => model.frameworkByPath.has(p) && decision(merged[p]) === 'out')
  Object.assign(merged, scopeChanges(model, state, outFrameworks, false, now))

  const edits: ScopeEdits = {}
  const followed: string[] = []
  const released: string[] = []
  const withFramework = (m: Migration | null) => decision(m) === 'out' && !!m?.framework
  for (const path of Object.keys(repos)) {
    const before = migrationOf(path)
    const after = merged[path] ?? null
    if (sameScope(before, after)) continue
    edits[path] = after
    if (withFramework(after) && decision(before) !== 'out') followed.push(path)
    if (withFramework(before) && decision(after) === 'undecided') released.push(path)
  }

  const matched = new Set(match.values())
  const missing = Object.entries(other.repos)
    .filter(([path, r]) => !matched.has(path) && own(r.migration))
    .map(([path]) => path)

  return {
    name,
    edits,
    taken: taken.sort(),
    conflicts: conflicts.sort((a, b) => a.path.localeCompare(b.path)),
    followed: followed.sort(),
    released: released.sort(),
    missing: missing.sort(),
    newer: time(other.meta.generated_at) > time(model.data.meta.generated_at),
  }
}
