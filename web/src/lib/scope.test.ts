import { describe, expect, it } from 'vitest'
import type { ScopeEdits } from './download'
import { buildModel } from './model'
import { decision, isSkipped, sameScope, scopeChanges, scopeList, scopeListText, scopeQueue, skippedRepos } from './scope'
import type { Cartography, Migration, Repo, SparkUses } from './types'

const NOW = '2026-11-30T12:00:00+01:00'

function repo(uses: SparkUses, frameworks: string[] = [], migration?: Migration): Repo {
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
    default_branch: 'main',
    branches: { main: { default: true, maven: true, framework_links } },
    spark: { uses },
    ...(migration ? { migration } : {}),
  }
}

// fw-a <- fw-b (a framework using fw-a) <- app-c; fw-a <- app-a, own-out, no-spark; fw-a <- fw-c (no Spark) <- app-d
const data: Cartography = {
  meta: {},
  frameworks: {
    'p/fw-a': { used_by: ['p/app-a', 'p/own-out', 'p/no-spark', 'p/fw-b', 'p/fw-c'] },
    'p/fw-b': { used_by: ['p/app-c'], links_to: ['p/fw-a'] },
    'p/fw-c': { used_by: ['p/app-d'], links_to: ['p/fw-a'] },
  },
  repos: {
    'p/fw-a': repo('yes'),
    'p/fw-b': repo('yes', ['p/fw-a']),
    'p/fw-c': repo('no', ['p/fw-a']),
    'p/app-a': repo('yes', ['p/fw-a']),
    'p/app-c': repo('unknown', ['p/fw-b']),
    'p/app-d': repo('yes', ['p/fw-c']),
    'p/own-out': repo('yes', ['p/fw-a'], { in_scope: false, reason: 'gone soon' }),
    'p/no-spark': repo('no', ['p/fw-a']),
    'p/alone': repo('yes'),
  },
  review: [],
}
const model = buildModel(data)

/** Applies changes on top of the file's migrations, like the store does. */
function state(edits: ScopeEdits = {}) {
  return (p: string) => (p in edits ? edits[p] : (data.repos[p]?.migration ?? null))
}

describe('scopeChanges', () => {
  it('takes the repos under a framework out with it, through other frameworks', () => {
    const out = scopeChanges(model, state(), ['p/fw-a'], false, NOW)
    expect(out).toEqual({
      'p/fw-a': { in_scope: false, updated_at: NOW },
      'p/app-a': { in_scope: false, framework: 'p/fw-a', updated_at: NOW },
      'p/fw-b': { in_scope: false, framework: 'p/fw-a', updated_at: NOW },
      // under fw-b, which is now out
      'p/app-c': { in_scope: false, framework: 'p/fw-b', updated_at: NOW },
      // fw-c has no Spark and stays as it is, but the repos under it follow fw-a
      'p/app-d': { in_scope: false, framework: 'p/fw-a', updated_at: NOW },
    })
  })

  it('leaves alone a plain repo', () => {
    expect(scopeChanges(model, state(), ['p/alone'], false, NOW)).toEqual({ 'p/alone': { in_scope: false, updated_at: NOW } })
  })

  it('puts a repo in', () => {
    expect(scopeChanges(model, state(), ['p/alone'], true, NOW)).toEqual({ 'p/alone': { in_scope: true, updated_at: NOW } })
  })

  it('leaves undecided again the repos a framework took out, and only those', () => {
    const out = scopeChanges(model, state(), ['p/fw-a'], false, NOW)
    const back = scopeChanges(model, state(out), ['p/fw-a'], true, NOW)
    expect(back).toEqual({
      'p/fw-a': { in_scope: true, updated_at: NOW },
      'p/app-a': null,
      'p/fw-b': null,
      'p/app-c': null,
      'p/app-d': null,
    })
  })

  it('leaves undecided again what a sub-framework took out when only it is put in', () => {
    const out = scopeChanges(model, state(), ['p/fw-a'], false, NOW)
    expect(scopeChanges(model, state(out), ['p/fw-b'], true, NOW)).toEqual({
      'p/fw-b': { in_scope: true, updated_at: NOW },
      'p/app-c': null,
    })
  })

  it('does not take out repos already put in, nor the repos under a framework put in', () => {
    const edits: ScopeEdits = { 'p/app-a': { in_scope: true }, 'p/fw-b': { in_scope: true } }
    const out = scopeChanges(model, state(edits), ['p/fw-a'], false, NOW)
    expect(Object.keys(out).sort()).toEqual(['p/app-d', 'p/fw-a'])
  })

  it('keeps out a repo whose own decision it is', () => {
    const out = scopeChanges(model, state(), ['p/fw-a'], false, NOW)
    const edits = { ...out, 'p/app-a': { in_scope: false, reason: 'mine', updated_at: NOW } }
    expect(scopeChanges(model, state(edits), ['p/fw-a'], true, NOW)).not.toHaveProperty('p/app-a')
  })

  it('ignores repos that cannot be in the migration', () => {
    expect(scopeChanges(model, state(), ['p/no-spark', 'p/fw-c'], false, NOW)).toEqual({})
  })
})

describe('sameScope', () => {
  it('tells repos taken out with different frameworks apart', () => {
    expect(sameScope({ in_scope: false, framework: 'a' }, { in_scope: false, framework: 'a', updated_at: NOW })).toBe(true)
    expect(sameScope({ in_scope: false, framework: 'a' }, { in_scope: false })).toBe(false)
    expect(sameScope(null, { in_scope: true })).toBe(false) // undecided is not in
    expect(sameScope({ in_scope: true }, { in_scope: true, updated_at: NOW })).toBe(true)
  })
})

const SKIPPED: Migration = { in_scope: false, skipped: true, updated_at: NOW }

describe('skipped', () => {
  it('is still undecided, and not the same scope as undecided', () => {
    expect(decision(SKIPPED)).toBe('undecided')
    expect(isSkipped(SKIPPED)).toBe(true)
    expect(isSkipped({ in_scope: false })).toBe(false)
    expect(sameScope(null, SKIPPED)).toBe(false)
    expect(sameScope({ in_scope: false, skipped: true }, SKIPPED)).toBe(true)
  })

  it('follows a framework out, like any undecided repo', () => {
    const out = scopeChanges(model, state({ 'p/app-a': SKIPPED }), ['p/fw-a'], false, NOW)
    expect(out['p/app-a']).toEqual({ in_scope: false, framework: 'p/fw-a', updated_at: NOW })
  })
})

describe('scopeQueue', () => {
  it('puts frameworks first (most used first), then repositories, review items or not', () => {
    const reviewData: Cartography = { ...data, review: [{ type: 'pom_error', repo: 'p/app-a' }] }
    const m = buildModel(reviewData)
    const q = scopeQueue(m, (p) => reviewData.repos[p]?.migration ?? null, null)
    expect(q.map(({ path, stage }) => ({ path, stage }))).toEqual([
      { path: 'p/fw-a', stage: 'framework' },
      { path: 'p/fw-b', stage: 'framework' },
      { path: 'p/alone', stage: 'repo' },
      { path: 'p/app-a', stage: 'repo' },
      { path: 'p/app-c', stage: 'repo' },
      { path: 'p/app-d', stage: 'repo' },
    ]) // own-out is decided; no-spark and fw-c have no Spark
  })

  const skipped = state({ 'p/fw-a': SKIPPED, 'p/alone': SKIPPED })

  it('leaves the skipped repos out of the first pass', () => {
    const q = scopeQueue(model, skipped, null)
    expect(q.map((i) => i.path)).not.toContain('p/fw-a')
    expect(q.map((i) => i.path)).not.toContain('p/alone')
    expect(q.every((i) => !i.skipped)).toBe(true)
    expect(skippedRepos(model, skipped).sort()).toEqual(['p/alone', 'p/fw-a'])
  })

  it('goes over the skipped repos after the rest, in the usual order, without the ones passed over', () => {
    const q = scopeQueue(model, skipped, [])
    expect(q.slice(-2)).toEqual([
      { path: 'p/fw-a', stage: 'framework', skipped: true },
      { path: 'p/alone', stage: 'repo', skipped: true },
    ])
    expect(scopeQueue(model, skipped, ['p/fw-a']).map((i) => i.path)).not.toContain('p/fw-a')
  })

  it('only the skipped repos are left once the rest is decided', () => {
    const decided = (p: string) => (p === 'p/fw-a' || p === 'p/alone' ? SKIPPED : { in_scope: true })
    expect(scopeQueue(model, decided, null)).toEqual([])
    expect(scopeQueue(model, decided, []).map((i) => i.path)).toEqual(['p/fw-a', 'p/alone'])
  })

  it('leaves out what is decided', () => {
    const q = scopeQueue(model, (p) => (p === 'p/alone' ? { in_scope: true } : null), [])
    expect(q.map((i) => i.path)).not.toContain('p/alone')
  })
})

describe('scopeList', () => {
  const listed: Cartography = {
    meta: { gitlab_url: 'https://gl.test' },
    frameworks: { 'g/b-framework': { used_by: ['g/svc'] }, 'g/a-framework': { used_by: ['g/b-framework'] } },
    repos: {
      'g/svc': {
        ...repo('yes', ['g/b-framework']),
        branches: {
          'release/2': { framework_links: [] },
          main: { default: true },
          develop: { framework_links: [] },
        },
        kind: 'linked',
        uses: { 'g/b-framework': { main: ['2.0'] } },
        project_id: 7,
        web_url: 'https://gl.test/g/svc',
        migration: { in_scope: true },
      },
      'g/b-framework': {
        ...repo('yes', ['g/a-framework']),
        kind: 'framework',
        uses: { 'g/a-framework': { main: ['1.0'] } },
        migration: { in_scope: true },
      },
      'g/adhoc': { ...repo('unknown'), kind: 'adhoc' },
      'g/out': { ...repo('yes'), kind: 'adhoc', migration: { in_scope: false } },
      'g/skipped': { ...repo('yes'), kind: 'adhoc', migration: { in_scope: false, skipped: true } },
    },
    review: [],
  }
  const m = buildModel(listed)
  const fromFile = (p: string) => listed.repos[p]?.migration ?? null

  it('lists the repos put in, with their kind and the frameworks they use', () => {
    expect(scopeList(m, fromFile)).toEqual([
      {
        path: 'g/b-framework',
        kind: 'framework',
        frameworks: ['g/a-framework'],
        project_id: null,
        branches: ['main'],
        // no web_url stored: built from the GitLab URL
        web_url: 'https://gl.test/g/b-framework',
      },
      {
        path: 'g/svc',
        kind: 'linked',
        frameworks: ['g/b-framework'],
        project_id: 7,
        // the default branch first, then the others by name
        branches: ['main', 'develop', 'release/2'],
        web_url: 'https://gl.test/g/svc',
      },
    ])
  })

  it('follows the changes not downloaded yet', () => {
    const edits: ScopeEdits = { 'g/adhoc': { in_scope: true }, 'g/b-framework': null }
    const list = scopeList(m, (p) => (p in edits ? edits[p] : fromFile(p)))
    expect(list.map((e) => [e.path, e.kind, e.frameworks])).toEqual([
      ['g/adhoc', 'adhoc', []],
      ['g/svc', 'linked', ['g/b-framework']],
    ])
  })

  it('writes indented JSON with a final newline', () => {
    expect(scopeListText([])).toBe('[]\n')
    const text = scopeListText(scopeList(m, fromFile))
    expect(text.startsWith('[\n  {\n    "path": "g/b-framework",\n    "kind": "framework",')).toBe(true)
    expect(text.endsWith('}\n]\n')).toBe(true)
  })
})
