// Unsaved migration scope changes, kept in the browser (localStorage) so that closing or
// reloading the page by accident does not lose them.
//
// A draft belongs to one file: it is keyed by a fingerprint of the file's text, and is
// given back only when that same file is opened again. The few most recent drafts are kept.

import type { ScopeEdits } from './download'
import { sameScope } from './scope'
import type { Migration, Repo } from './types'

export const DRAFTS_KEY = 'cartograf:drafts'
export const MAX_DRAFTS = 5

export interface Draft {
  /** fingerprint() of the file the changes are relative to */
  file: string
  /** the file's name, to say which file to open again */
  name: string
  edits: ScopeEdits
  /** Scope page: the skipped repos already passed over in a pass over the skipped ones */
  skippedPass: string[] | null
  saved_at: string
}

/** The storage drafts live in: localStorage, or none where the browser does not allow it. */
export function browserStorage(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null // storage blocked (privacy settings, sandboxed frame)
  }
}

/**
 * A short fingerprint of a file's text: its length and a 53-bit hash (cyrb53). Not
 * cryptographic, only to tell files apart; synchronous, and works outside secure contexts
 * (crypto.subtle does not), e.g. a site served over plain http on an intranet.
 */
export function fingerprint(text: string): string {
  let h1 = 0xdeadbeef
  let h2 = 0x41c6ce57
  for (let i = 0; i < text.length; i++) {
    const c = text.charCodeAt(i)
    h1 = Math.imul(h1 ^ c, 2654435761)
    h2 = Math.imul(h2 ^ c, 1597334677)
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909)
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909)
  const hash = 4294967296 * (2097151 & h2) + (h1 >>> 0)
  return `${text.length.toString(36)}-${hash.toString(36)}`
}

function isMigration(v: unknown): v is Migration {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return false
  const m = v as Record<string, unknown>
  return (
    typeof m.in_scope === 'boolean' &&
    (m.reason === undefined || typeof m.reason === 'string') &&
    (m.framework === undefined || typeof m.framework === 'string') &&
    (m.skipped === undefined || typeof m.skipped === 'boolean') &&
    (m.updated_at === undefined || typeof m.updated_at === 'string')
  )
}

function isDraft(v: unknown): v is Draft {
  if (!v || typeof v !== 'object') return false
  const d = v as Record<string, unknown>
  return (
    typeof d.file === 'string' &&
    typeof d.name === 'string' &&
    typeof d.saved_at === 'string' &&
    !!d.edits &&
    typeof d.edits === 'object' &&
    !Array.isArray(d.edits) &&
    (d.skippedPass === null || (Array.isArray(d.skippedPass) && d.skippedPass.every((p) => typeof p === 'string')))
  )
}

/** Every draft kept, most recent first. Anything unreadable is ignored. */
export function readDrafts(storage: Storage | null): Draft[] {
  if (!storage) return []
  try {
    const list: unknown = JSON.parse(storage.getItem(DRAFTS_KEY) ?? '[]')
    return Array.isArray(list) ? list.filter(isDraft) : []
  } catch {
    return []
  }
}

/** Store the list, dropping the oldest drafts if the browser runs out of room. False if nothing could be stored. */
function writeDrafts(storage: Storage | null, drafts: Draft[]): boolean {
  if (!storage) return false
  for (let list = drafts.slice(0, MAX_DRAFTS); ; list = list.slice(0, -1)) {
    try {
      if (list.length) storage.setItem(DRAFTS_KEY, JSON.stringify(list))
      else storage.removeItem(DRAFTS_KEY)
      return list.length > 0 || drafts.length === 0
    } catch {
      if (list.length <= 1) return false // quota exceeded even for this one draft
    }
  }
}

export function findDraft(storage: Storage | null, file: string): Draft | null {
  return readDrafts(storage).find((d) => d.file === file) ?? null
}

/** Keep `draft` as the most recent one, replacing the file's previous draft. False if it could not be stored. */
export function saveDraft(storage: Storage | null, draft: Draft): boolean {
  return writeDrafts(storage, [draft, ...readDrafts(storage).filter((d) => d.file !== draft.file)])
}

export function deleteDraft(storage: Storage | null, file: string): void {
  const drafts = readDrafts(storage)
  if (drafts.some((d) => d.file === file)) writeDrafts(storage, drafts.filter((d) => d.file !== file))
}

/**
 * The draft's changes that still apply to the file: for repos it has, well-formed, and that
 * change something.
 */
export function restorableEdits(draft: Draft, repos: Record<string, Repo>): ScopeEdits {
  const edits: ScopeEdits = {}
  for (const [path, next] of Object.entries(draft.edits)) {
    if (!repos[path] || (next !== null && !isMigration(next))) continue
    if (!sameScope(repos[path].migration ?? null, next)) edits[path] = next
  }
  return edits
}
