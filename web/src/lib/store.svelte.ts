import { applyScopeEdits, downloadName, isoLocal, saveText, serialize, type ScopeEdits } from './download'
import { browserStorage, deleteDraft, findDraft, fingerprint, restorableEdits, saveDraft } from './draft'
import { fmtDateTime, plural } from './format'
import { History } from './history'
import { mergeDecisions, type MergeReport } from './merge'
import { buildModel, type Model } from './model'
import { parseCartography } from './parse'
import { decision, isSkipped, sameScope, scopeChanges, scopeList, scopeListText, type Decision } from './scope'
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

class DataStore {
  // $state.raw: the parsed file can be large; it is replaced wholesale, never mutated.
  model = $state.raw<Model | null>(null)
  source = $state<string | null>(null)
  error = $state<string | null>(null)
  loading = $state(false)
  /** Migration scope changes made in this page and not downloaded yet, by repo path. */
  edits = $state<ScopeEdits>({})
  /** The last merge of another file's decisions, until it is undone or dismissed, or another file is opened. */
  mergeReport = $state.raw<MergeReport | null>(null)
  /** What the last undo or redo did, shown for a moment. */
  notice = $state<string | null>(null)
  /** fingerprint() of the loaded file: unsaved scope changes are kept in the browser under it (see draft.ts). */
  private fileId = $state<string | null>(null)
  private history = new History<ScopeEdits>()
  /** history.size right after the merge: undoing below it undoes the merge. 0: nothing to watch. */
  private mergeDepth = 0
  private noticeTimer: ReturnType<typeof setTimeout> | undefined

  constructor() {
    // Keep unsaved scope changes in the browser as they are made, so that leaving the page by
    // accident does not lose them; forget them once they are downloaded, undone or discarded.
    $effect.root(() => {
      $effect(() => {
        const file = this.fileId
        const edits = JSON.parse(JSON.stringify(this.edits)) as ScopeEdits
        const skippedPass = this.skippedPass ? [...this.skippedPass] : null
        if (!file || !this.source) return
        const storage = browserStorage()
        if (!Object.keys(edits).length) deleteDraft(storage, file)
        else saveDraft(storage, { file, name: this.source, edits, skippedPass, saved_at: isoLocal(new Date()) })
      })
    })
  }

  get pending(): number {
    return Object.keys(this.edits).length
  }

  private use(text: string, name: string, source: string) {
    const data = parseCartography(text, name)
    if (this.pending) this.forgetDraft() // discarded in canReplace
    this.model = buildModel(data)
    this.source = source
    this.error = null
    this.resetEdits()
    this.dismissMerge()
    this.skippedPass = null
    this.fileId = fingerprint(text)
    this.restoreDraft()
  }

  /** Bring back the scope changes left unsaved in this browser for the file just opened, as one undo step. */
  private restoreDraft() {
    if (!this.model || !this.fileId) return
    const draft = findDraft(browserStorage(), this.fileId)
    if (!draft) return
    const edits = restorableEdits(draft, this.model.data.repos)
    const n = Object.keys(edits).length
    if (!n) return
    const label = `Restored ${plural(n, 'unsaved change')} from ${fmtDateTime(draft.saved_at)}`
    this.history.push(label, {})
    this.edits = edits
    this.skippedPass = draft.skippedPass
    this.show(`${label} (Ctrl+Z or ⌘Z drops them)`, 8000)
  }

  /** Unsaved changes the user chose to discard: forget them in the browser too. */
  private forgetDraft() {
    if (this.fileId) deleteDraft(browserStorage(), this.fileId)
  }

  /** Edits are relative to the loaded file: a new file starts a new history. */
  private resetEdits() {
    this.edits = {}
    this.history.clear()
    this.notice = null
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

  /** A repo is out of the migration until it is put in. */
  inScope(path: string): boolean {
    return this.migrationOf(path)?.in_scope === true
  }

  decisionOf(path: string): Decision {
    return decision(this.migrationOf(path))
  }

  /** Repos under a framework follow it out (see scopeChanges). Returns the repos it changed. */
  setInScope(paths: string[], inScope: boolean): string[] {
    if (!this.model) return []
    const changes = scopeChanges(this.model, (p) => this.migrationOf(p), paths, inScope, isoLocal(new Date()))
    const what = paths.length === 1 ? paths[0].split('/').pop() : `${paths.length} repositories`
    this.change(inScope ? `Put ${what} in the migration` : `Took ${what} out of the migration`, () => {
      for (const [path, next] of Object.entries(changes)) this.record(path, next)
    })
    return Object.keys(changes)
  }

  /**
   * Skipping on the Scope page leaves an undecided repo undecided, marked as skipped in the
   * file: it does not come back in this pass, and whoever opens the file next can go over the
   * skipped repos only.
   */
  skip(path: string) {
    const current = this.migrationOf(path)
    if (decision(current) !== 'undecided' || isSkipped(current)) return
    this.change(`Skipped ${path.split('/').pop()}`, () =>
      this.record(path, { in_scope: false, skipped: true, updated_at: isoLocal(new Date()) }),
    )
  }

  /**
   * A pass on the Scope page over the skipped repos only, with the ones passed over in it
   * (they stay skipped and do not come back). null: the first pass, without the skipped repos.
   */
  skippedPass = $state<string[] | null>(null)

  /**
   * Giving a reason takes an undecided repo out, and makes it the repo's own decision:
   * it no longer follows its framework.
   */
  setReason(path: string, reason: string) {
    const current = this.migrationOf(path)
    if (current?.in_scope === true) return
    const r = reason.trim()
    if (r === (current?.reason ?? '')) return
    this.change(`Changed the reason for ${path.split('/').pop()}`, () =>
      this.record(path, { in_scope: false, ...(r ? { reason: r } : {}), updated_at: isoLocal(new Date()) }),
    )
  }

  /**
   * Bring in the migration decisions of another file (see merge.ts), on top of the unsaved
   * changes, as one undo step. The open file's repos and facts stay as they are.
   */
  async mergeFile(file: File) {
    if (!this.model) return
    this.loading = true
    try {
      const other = parseCartography(await file.text(), file.name)
      const report = mergeDecisions(this.model, (p) => this.migrationOf(p), other, file.name, isoLocal(new Date()))
      const changed = this.change(`Merged the decisions of ${file.name}`, () => {
        for (const [path, next] of Object.entries(report.edits)) this.record(path, next)
      })
      this.mergeReport = report
      this.mergeDepth = changed ? this.history.size : 0
      this.error = null
    } catch (err) {
      this.error = (err as Error).message
    } finally {
      this.loading = false
    }
  }

  dismissMerge() {
    this.mergeReport = null
    this.mergeDepth = 0
  }

  /** Use this decision for the repo (a merge conflict's other side), with the repos under it following, as one undo step. */
  useDecision(path: string, m: Migration) {
    if (!this.model) return
    const changes = scopeChanges(this.model, (p) => this.migrationOf(p), [path], m.in_scope, isoLocal(new Date()))
    this.change(`${m.in_scope ? 'Put' : 'Took'} ${path.split('/').pop()} ${m.in_scope ? 'in' : 'out of'} the migration`, () => {
      for (const [p, next] of Object.entries(changes)) this.record(p, next)
      this.record(path, { ...m })
    })
  }

  /** Run a scope change as one undo step, if it changed anything. True if it did. */
  private change(label: string, apply: () => void): boolean {
    const before = $state.snapshot(this.edits)
    apply()
    if (JSON.stringify(before) === JSON.stringify($state.snapshot(this.edits))) return false
    this.history.push(label, before)
    return true
  }

  undo() {
    const step = this.history.undo($state.snapshot(this.edits))
    this.show(step ? `Undone: ${step.label}` : 'Nothing to undo')
    if (step) this.edits = step.value
    if (this.mergeDepth && this.history.size < this.mergeDepth) this.dismissMerge()
  }

  redo() {
    const step = this.history.redo($state.snapshot(this.edits))
    this.show(step ? `Redone: ${step.label}` : 'Nothing to redo')
    if (step) this.edits = step.value
  }

  private show(text: string, ms = 4000) {
    this.notice = text
    clearTimeout(this.noticeTimer)
    this.noticeTimer = setTimeout(() => (this.notice = null), ms)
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
    const text = serialize(data)
    saveText(text, name)
    this.forgetDraft()
    this.model = buildModel(data)
    this.source = name
    this.fileId = fingerprint(text)
    this.resetEdits()
    this.mergeDepth = 0 // downloaded: the merge can no longer be undone, its report stays
  }

  /**
   * Download the list of repos in the migration (`migration-scope-<date>.json`), as the page
   * shows it: scope changes not downloaded yet included. The data file is left as it is.
   */
  downloadScopeList() {
    if (!this.model) return
    const entries = scopeList(this.model, (p) => this.migrationOf(p))
    saveText(scopeListText(entries), downloadName(new Date(), 'migration-scope'))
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
    this.forgetDraft()
    this.resetEdits()
    this.dismissMerge()
    this.skippedPass = null
    this.model = null
    this.source = null
    this.fileId = null
    this.error = null
  }
}

export const store = new DataStore()
