import { describe, expect, it } from 'vitest'
import { matchRepos, mergeDecisions } from './merge'
import { buildModel } from './model'
import type { Cartography, Migration, Repo, SparkUses } from './types'

const NOW = '2026-12-07T12:00:00+01:00'
const OLD = '2026-11-01T10:00:00+01:00'
const LATER = '2026-11-20T10:00:00+01:00'

let nextId = 1
const ids: Record<string, number> = {}
const idOf = (path: string) => (ids[path] ??= nextId++)

function repo(path: string, uses: SparkUses, frameworks: string[] = [], migration?: Migration): Repo {
  const framework_links = frameworks.map((framework) => ({
    framework,
    artifact: `g:${framework}`,
    type: 'dependency',
    pom: 'pom.xml',
    declared: '1',
    resolved: '1',
    status: 'resolved',
  }))
  return {
    project_id: idOf(path),
    default_branch: 'main',
    branches: { main: { default: true, maven: true, framework_links } },
    spark: { uses },
    ...(migration ? { migration } : {}),
  }
}

/** A file with fw-a used by the given repos (each [path, migration?]), and fw-a itself. */
function file(
  generated_at: string,
  fwMigration: Migration | undefined,
  users: [string, Migration?][],
  extra: Record<string, Repo> = {},
): Cartography {
  const repos: Record<string, Repo> = { 'p/fw-a': repo('p/fw-a', 'yes', [], fwMigration) }
  for (const [path, m] of users) repos[path] = repo(path, 'yes', ['p/fw-a'], m)
  return {
    meta: { generated_at },
    frameworks: { 'p/fw-a': { used_by: users.map(([p]) => p) } },
    repos: { ...repos, ...extra },
    review: [],
  }
}

function merge(open: Cartography, other: Cartography) {
  const model = buildModel(open)
  return mergeDecisions(model, (p) => open.repos[p]?.migration ?? null, other, 'old.json', NOW)
}

const IN: Migration = { in_scope: true, updated_at: OLD }
const OUT: Migration = { in_scope: false, reason: 'legacy', updated_at: OLD }
const SKIP: Migration = { in_scope: false, skipped: true, updated_at: OLD }

describe('mergeDecisions', () => {
  it("takes the other file's decisions on repos undecided here", () => {
    const open = file(NOW, undefined, [['p/a'], ['p/b'], ['p/c'], ['p/new']])
    const other = file(OLD, undefined, [['p/a', IN], ['p/b', OUT], ['p/c', SKIP]])
    const r = merge(open, other)
    expect(r.edits).toEqual({ 'p/a': IN, 'p/b': OUT, 'p/c': SKIP })
    expect(r.taken).toEqual(['p/a', 'p/b', 'p/c'])
    expect(r.conflicts).toEqual([])
    expect(r.newer).toBe(false)
  })

  it('keeps a decision over skipped, and skipped over none', () => {
    const open = file(NOW, undefined, [['p/a', SKIP], ['p/b', IN], ['p/c', SKIP]])
    const other = file(OLD, undefined, [['p/a', OUT], ['p/b', SKIP], ['p/c']])
    expect(merge(open, other).edits).toEqual({ 'p/a': OUT })
  })

  it('keeps the more recent decision when the files disagree, and reports it', () => {
    const recentOut: Migration = { in_scope: false, updated_at: LATER }
    const open = file(NOW, undefined, [['p/a', IN], ['p/b', recentOut]])
    const other = file(OLD, undefined, [['p/a', recentOut], ['p/b', IN]])
    const r = merge(open, other)
    expect(r.edits).toEqual({ 'p/a': recentOut })
    expect(r.conflicts).toEqual([
      { path: 'p/a', here: IN, there: recentOut, kept: 'there' },
      { path: 'p/b', here: recentOut, there: IN, kept: 'here' },
    ])
  })

  it("keeps the open file's decision on a tie or without dates", () => {
    const open = file(NOW, undefined, [['p/a', { in_scope: true }]])
    const other = file(OLD, undefined, [['p/a', { in_scope: false }]])
    const r = merge(open, other)
    expect(r.edits).toEqual({})
    expect(r.conflicts[0].kept).toBe('here')
  })

  it('takes the more recent reason when both left a repo out', () => {
    const later: Migration = { in_scope: false, reason: 'newer reason', updated_at: LATER }
    const open = file(NOW, undefined, [['p/a', OUT]])
    const other = file(OLD, undefined, [['p/a', later]])
    const r = merge(open, other)
    expect(r.edits).toEqual({ 'p/a': later })
    expect(r.conflicts).toEqual([])
  })

  it('leaves out the undecided repos under a framework out, new ones included', () => {
    const fwOut: Migration = { in_scope: false, updated_at: OLD }
    const open = file(NOW, undefined, [['p/a'], ['p/b'], ['p/new'], ['p/kept-in']])
    const other = file(OLD, fwOut, [
      ['p/a', { in_scope: false, framework: 'p/fw-a', updated_at: OLD }],
      ['p/b', { in_scope: false, framework: 'p/fw-a', updated_at: OLD }],
      ['p/kept-in', IN],
    ])
    const r = merge(open, other)
    const followed = { in_scope: false, framework: 'p/fw-a', updated_at: NOW }
    expect(r.edits).toEqual({ 'p/fw-a': fwOut, 'p/a': followed, 'p/b': followed, 'p/new': followed, 'p/kept-in': IN })
    expect(r.followed).toEqual(['p/a', 'p/b', 'p/new'])
    expect(r.taken).toEqual(['p/fw-a', 'p/kept-in'])
  })

  it('makes repos undecided again when the framework that took them out is back in', () => {
    const followed: Migration = { in_scope: false, framework: 'p/fw-a', updated_at: OLD }
    const fwIn: Migration = { in_scope: true, updated_at: LATER }
    const open = file(NOW, { in_scope: false, updated_at: OLD }, [['p/a', followed], ['p/b', OUT]])
    const other = file(OLD, fwIn, [['p/a']])
    const r = merge(open, other)
    expect(r.edits).toEqual({ 'p/fw-a': fwIn, 'p/a': null })
    expect(r.released).toEqual(['p/a'])
    expect(r.conflicts.map((c) => c.path)).toEqual(['p/fw-a'])
  })

  it('does not count a framework cascade already in the open file as a change', () => {
    const fwOut: Migration = { in_scope: false, updated_at: OLD }
    const followed: Migration = { in_scope: false, framework: 'p/fw-a', updated_at: OLD }
    const open = file(NOW, fwOut, [['p/a', followed]])
    const r = merge(open, file(OLD, undefined, [['p/a']]))
    expect(r.edits).toEqual({})
  })

  it('reports decisions on repos the open file does not have', () => {
    const gone = { 'p/gone': repo('p/gone', 'yes', [], IN), 'p/undecided-gone': repo('p/undecided-gone', 'yes') }
    const r = merge(file(NOW, undefined, [['p/a']]), file(OLD, undefined, [['p/a']], gone))
    expect(r.missing).toEqual(['p/gone'])
    expect(r.edits).toEqual({})
  })

  it('says when the other file comes from a later crawl', () => {
    expect(merge(file(OLD, undefined, []), file(NOW, undefined, [])).newer).toBe(true)
  })

  it('merges on top of the unsaved changes', () => {
    const open = file(NOW, undefined, [['p/a']])
    const unsaved: Migration = { in_scope: false, updated_at: LATER }
    const r = mergeDecisions(buildModel(open), (p) => (p === 'p/a' ? unsaved : null), file(OLD, undefined, [['p/a', IN]]), 'x', NOW)
    expect(r.edits).toEqual({})
    expect(r.conflicts[0]).toMatchObject({ path: 'p/a', kept: 'here' })
  })
})

describe('matchRepos', () => {
  it('matches a renamed repo by project ID, and a path reused by another project not at all', () => {
    const here = { 'p/new-name': { project_id: 1 }, 'p/reused': { project_id: 3 } } as Record<string, Repo>
    const there = { 'p/old-name': { project_id: 1 }, 'p/reused': { project_id: 2 } } as Record<string, Repo>
    expect([...matchRepos(here, there)]).toEqual([['p/new-name', 'p/old-name']])
  })

  it('falls back on the path when a project ID is missing', () => {
    const here = { 'p/a': {} } as Record<string, Repo>
    const there = { 'p/a': { project_id: 9 } } as Record<string, Repo>
    expect([...matchRepos(here, there)]).toEqual([['p/a', 'p/a']])
  })
})
