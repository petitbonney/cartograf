/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { applyScopeEdits, downloadName, isoLocal, serialize } from './download'
import { parseCartography } from './parse'

const sampleText = readFileSync(new URL('../../public/sample.json', import.meta.url), 'utf8')

describe('serialize', () => {
  it('writes exactly what the Python CLI writes', () => {
    expect(serialize(JSON.parse(sampleText))).toBe(sampleText)
  })

  it('sorts keys as plain strings, integer-like ones included', () => {
    expect(serialize({ b: 1, 10: 2, 9: 3, a: { z: [], y: {} } })).toBe(
      '{\n  "10": 2,\n  "9": 3,\n  "a": {\n    "y": {},\n    "z": []\n  },\n  "b": 1\n}\n',
    )
  })

  it('keeps unicode, escapes like json.dumps, drops undefined', () => {
    expect(serialize({ s: 'é "q" \\ \n\t\u0001', u: undefined, n: null })).toBe(
      '{\n  "n": null,\n  "s": "é \\"q\\" \\\\ \\n\\t\\u0001"\n}\n',
    )
  })
})

describe('applyScopeEdits', () => {
  const data = parseCartography(sampleText, 'sample.json')

  it('sets and removes migration flags without touching the original', () => {
    const out = applyScopeEdits(data, {
      'data/reporting': { in_scope: false, reason: 'next wave', updated_at: '2026-11-30T10:00:00+01:00' },
      'data/legacy-batch': null,
      'no/such-repo': null,
    })
    expect(out.repos['data/reporting'].migration).toEqual({ in_scope: false, reason: 'next wave', updated_at: '2026-11-30T10:00:00+01:00' })
    expect(out.repos['data/legacy-batch']).not.toHaveProperty('migration')
    expect(out.repos).not.toHaveProperty('no/such-repo')
    expect(data.repos['data/legacy-batch'].migration?.in_scope).toBe(false)
    expect(data.repos['data/reporting'].migration).toBeUndefined()
    expect(out.repos['data/ingest']).toBe(data.repos['data/ingest'])
  })
})

describe('names and dates', () => {
  it('names the download with the local date and time, without colons', () => {
    expect(downloadName(new Date(2026, 10, 30, 9, 5, 42))).toBe('cartography-2026-11-30T09-05.json')
  })

  it('formats local time with its offset', () => {
    expect(isoLocal(new Date(2026, 10, 30, 9, 5, 42))).toMatch(/^2026-11-30T09:05:42[+-]\d{2}:\d{2}$/)
  })
})
