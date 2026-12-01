import { describe, expect, it } from 'vitest'
import {
  DRAFTS_KEY,
  MAX_DRAFTS,
  deleteDraft,
  findDraft,
  fingerprint,
  readDrafts,
  restorableEdits,
  saveDraft,
  type Draft,
} from './draft'
import type { Repo } from './types'

/** In-memory Storage, optionally refusing to hold more than `quota` characters. */
function memoryStorage(quota = Infinity): Storage {
  const items = new Map<string, string>()
  return {
    get length() {
      return items.size
    },
    clear: () => items.clear(),
    getItem: (k) => items.get(k) ?? null,
    key: (i) => [...items.keys()][i] ?? null,
    removeItem: (k) => void items.delete(k),
    setItem: (k, v) => {
      if (v.length > quota) throw new DOMException('full', 'QuotaExceededError')
      items.set(k, v)
    },
  }
}

const draft = (file: string, over: Partial<Draft> = {}): Draft => ({
  file,
  name: `${file}.json`,
  edits: { 'g/a': { in_scope: true } },
  skippedPass: null,
  saved_at: '2026-12-01T10:00:00+01:00',
  ...over,
})

describe('fingerprint', () => {
  it('is stable and tells files apart', () => {
    expect(fingerprint('{"a": 1}\n')).toBe(fingerprint('{"a": 1}\n'))
    expect(fingerprint('{"a": 1}\n')).not.toBe(fingerprint('{"a": 2}\n'))
    expect(fingerprint('')).not.toBe(fingerprint(' '))
  })
})

describe('drafts in storage', () => {
  it('saves, finds and deletes a draft by file', () => {
    const s = memoryStorage()
    expect(saveDraft(s, draft('f1'))).toBe(true)
    expect(findDraft(s, 'f1')?.edits).toEqual({ 'g/a': { in_scope: true } })
    expect(findDraft(s, 'f2')).toBeNull()
    deleteDraft(s, 'f1')
    expect(findDraft(s, 'f1')).toBeNull()
    expect(s.getItem(DRAFTS_KEY)).toBeNull()
  })

  it('keeps one draft per file, most recent first, and only the last few', () => {
    const s = memoryStorage()
    for (let i = 0; i < MAX_DRAFTS + 2; i++) saveDraft(s, draft(`f${i}`))
    saveDraft(s, draft('f3', { name: 'again.json' }))
    const files = readDrafts(s).map((d) => d.file)
    expect(files).toHaveLength(MAX_DRAFTS)
    expect(files[0]).toBe('f3')
    expect(files.filter((f) => f === 'f3')).toHaveLength(1)
    expect(files).not.toContain('f0')
  })

  it('drops older drafts when the browser runs out of room', () => {
    const one = JSON.stringify([draft('f0')]).length
    const s = memoryStorage(one * 2 + 10)
    saveDraft(s, draft('f0'))
    saveDraft(s, draft('f1'))
    expect(saveDraft(s, draft('f2'))).toBe(true)
    expect(readDrafts(s).map((d) => d.file)).toEqual(['f2', 'f1'])
    expect(saveDraft(memoryStorage(10), draft('big'))).toBe(false)
  })

  it('ignores unreadable data and works without storage', () => {
    const s = memoryStorage()
    s.setItem(DRAFTS_KEY, 'not json')
    expect(readDrafts(s)).toEqual([])
    s.setItem(DRAFTS_KEY, JSON.stringify([{ file: 'x' }, draft('ok')]))
    expect(readDrafts(s).map((d) => d.file)).toEqual(['ok'])
    expect(readDrafts(null)).toEqual([])
    expect(saveDraft(null, draft('f'))).toBe(false)
  })
})

describe('restorableEdits', () => {
  const repos: Record<string, Repo> = {
    'g/a': {},
    'g/b': { migration: { in_scope: true } },
  }

  it('keeps changes to repos in the file, drops the rest', () => {
    const d = draft('f', {
      edits: {
        'g/a': { in_scope: false, reason: 'legacy' },
        'g/b': { in_scope: true }, // already so in the file
        'g/gone': { in_scope: true }, // not in the file
        'g/bad': { in_scope: 'yes' } as never,
      },
    })
    expect(restorableEdits(d, repos)).toEqual({ 'g/a': { in_scope: false, reason: 'legacy' } })
  })

  it('keeps a change back to undecided', () => {
    expect(restorableEdits(draft('f', { edits: { 'g/b': null } }), repos)).toEqual({ 'g/b': null })
  })
})
