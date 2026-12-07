// Undo and redo for a value that is replaced wholesale: each step keeps the value to go back to.

export interface Step<T> {
  /** What the step did, for the "Undone: …" notice. */
  label: string
  value: T
}

export class History<T> {
  private past: Step<T>[] = []
  private future: Step<T>[] = []

  constructor(private readonly limit = 200) {}

  get canUndo(): boolean {
    return this.past.length > 0
  }

  get canRedo(): boolean {
    return this.future.length > 0
  }

  /** How many steps can be undone. */
  get size(): number {
    return this.past.length
  }

  /** A new change: it can be undone, and what was undone can no longer be redone. */
  push(label: string, before: T) {
    this.past.push({ label, value: before })
    if (this.past.length > this.limit) this.past.shift()
    this.future = []
  }

  /** The value to go back to, given the current one, or null when there is nothing to undo. */
  undo(current: T): Step<T> | null {
    const step = this.past.pop()
    if (!step) return null
    this.future.push({ label: step.label, value: current })
    return step
  }

  /** The value to go forward to, given the current one, or null when there is nothing to redo. */
  redo(current: T): Step<T> | null {
    const step = this.future.pop()
    if (!step) return null
    this.past.push({ label: step.label, value: current })
    return step
  }

  clear() {
    this.past = []
    this.future = []
  }
}

/**
 * Whether the keyboard event is an undo or redo shortcut: Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y,
 * or Cmd on macOS. Text fields keep their own undo.
 */
export function undoKey(e: KeyboardEvent): 'undo' | 'redo' | null {
  if (!(e.ctrlKey || e.metaKey) || e.altKey) return null
  if (isTextField(e.target)) return null
  const key = e.key.toLowerCase()
  if (key === 'z') return e.shiftKey ? 'redo' : 'undo'
  if (key === 'y' && !e.shiftKey) return 'redo'
  return null
}

const NOT_TEXT = new Set(['checkbox', 'radio', 'button', 'submit', 'reset', 'file', 'range', 'color', 'image'])

function isTextField(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el || typeof el.tagName !== 'string') return false
  const tag = el.tagName.toLowerCase()
  if (tag === 'textarea' || tag === 'select' || el.isContentEditable) return true
  return tag === 'input' && !NOT_TEXT.has(((el as HTMLInputElement).type || 'text').toLowerCase())
}
