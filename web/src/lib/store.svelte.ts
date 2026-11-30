import { applyScopeEdits, downloadName, isoLocal, saveText, serialize, type ScopeEdits } from './download'
import { buildModel, type Model } from './model'
import { parseCartography } from './parse'
import type { Migration } from './types'

/**
 * config.json ships with every build and says which data file, if any, the page
 * opens on load: `{"data": "cartography.json"}`. The default is `{"data": null}`,
 * so a site without published data makes no request that can 404.
 */
export const CONFIG_FILE = 'config.json'
export const SAMPLE_FILE = 'sample.json'

/**
 * Only same-site relative paths are accepted (from config.json or `?data=`):
 * a link must not make the page load a file from somewhere else.
 */
export function dataPath(value: unknown): string | null {
  if (typeof value !== 'string' || !value.trim()) return null
  const v = value.trim()
  if (/^[a-z][a-z0-9+.-]*:/i.test(v) || v.startsWith('//') || v.includes('\\')) return null
  return v
}

function sameScope(a: Migration | null | undefined, b: Migration | null | undefined): boolean {
  const out = (m: Migration | null | undefined) => m?.in_scope === false
  return out(a) === out(b) && (!out(a) || (a?.reason ?? '') === (b?.reason ?? ''))
}

class DataStore {
  // $state.raw: the parsed file can be large; it is replaced wholesale, never mutated.
  model = $state.raw<Model | null>(null)
  source = $state<string | null>(null)
  error = $state<string | null>(null)
  loading = $state(false)
  /** Migration scope changes made in this page and not downloaded yet, by repo path. */
  edits = $state<ScopeEdits>({})

  get pending(): number {
    return Object.keys(this.edits).length
  }

  private use(text: string, name: string, source: string) {
    const data = parseCartography(text, name)
    this.model = buildModel(data)
    this.source = source
    this.error = null
    this.edits = {}
  }

  /** Loading another file drops unsaved scope changes: ask first. */
  private canReplace(): boolean {
    if (!this.pending || typeof window === 'undefined') return true
    return window.confirm(`Discard ${this.pending} unsaved migration scope change(s)? Download the file first to keep them.`)
  }

  // -- migration scope --

  migrationOf(path: string): Migration | null {
    if (path in this.edits) return this.edits[path]
    return this.model?.data.repos[path]?.migration ?? null
  }

  /** Every repo is in the migration unless it was explicitly taken out. */
  inScope(path: string): boolean {
    return this.migrationOf(path)?.in_scope !== false
  }

  setInScope(paths: string[], inScope: boolean) {
    const now = isoLocal(new Date())
    for (const path of paths) {
      const current = this.migrationOf(path)
      const next: Migration | null = inScope
        ? null
        : { in_scope: false, ...(current?.reason ? { reason: current.reason } : {}), updated_at: now }
      this.record(path, next)
    }
  }

  setReason(path: string, reason: string) {
    const current = this.migrationOf(path)
    if (current?.in_scope !== false) return
    const r = reason.trim()
    const { reason: _old, ...rest } = current
    this.record(path, { ...rest, ...(r ? { reason: r } : {}), updated_at: isoLocal(new Date()) })
  }

  private record(path: string, next: Migration | null) {
    const original = this.model?.data.repos[path]?.migration ?? null
    if (sameScope(original, next)) delete this.edits[path]
    else this.edits[path] = next
  }

  /** Download the file with the scope changes, then carry on from that file. */
  download() {
    if (!this.model) return
    const data = applyScopeEdits(this.model.data, $state.snapshot(this.edits))
    const name = downloadName(new Date())
    saveText(serialize(data), name)
    this.model = buildModel(data)
    this.source = name
    this.edits = {}
  }

  async loadFile(file: File) {
    if (!this.canReplace()) return
    this.loading = true
    try {
      this.use(await file.text(), file.name, file.name)
    } catch (err) {
      this.error = (err as Error).message
    } finally {
      this.loading = false
    }
  }

  async loadUrl(url: string, label = url) {
    if (!this.canReplace()) return
    this.loading = true
    try {
      const res = await fetch(url, { cache: 'no-cache' })
      if (!res.ok) throw new Error(`${label}: HTTP ${res.status}`)
      this.use(await res.text(), label, label)
    } catch (err) {
      this.error = (err as Error).message
    } finally {
      this.loading = false
    }
  }

  /** Open the data file named by `?data=` or by config.json, if any. */
  async autoload() {
    const fromQuery = new URLSearchParams(window.location.search).get('data')
    if (fromQuery !== null) {
      const path = dataPath(fromQuery)
      if (path) return this.loadUrl(path, path.split('/').pop())
      this.error = '?data= must be a relative path on this site'
      return
    }
    this.loading = true
    let path: string | null = null
    try {
      const res = await fetch(`./${CONFIG_FILE}`, { cache: 'no-cache' })
      if (res.ok) path = dataPath(((await res.json()) as { data?: unknown }).data)
    } catch {
      // no usable config.json (or a dev server's HTML fallback): nothing to open
    } finally {
      this.loading = false
    }
    if (path) await this.loadUrl(path, path.split('/').pop())
  }

  close() {
    if (!this.canReplace()) return
    this.edits = {}
    this.model = null
    this.source = null
    this.error = null
  }
}

export const store = new DataStore()
