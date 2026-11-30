import { describe, expect, it } from 'vitest'
import { History, undoKey } from './history'

describe('History', () => {
  it('undoes and redoes in order', () => {
    const h = new History<number>()
    let v = 0
    h.push('a', v), (v = 1)
    h.push('b', v), (v = 2)

    let step = h.undo(v)!
    expect(step.label).toBe('b')
    v = step.value
    expect(v).toBe(1)

    step = h.undo(v)!
    expect(step.label).toBe('a')
    v = step.value
    expect(v).toBe(0)
    expect(h.undo(v)).toBeNull()

    step = h.redo(v)!
    expect(step.label).toBe('a')
    v = step.value
    expect(v).toBe(1)
    step = h.redo(v)!
    v = step.value
    expect(v).toBe(2)
    expect(h.redo(v)).toBeNull()
  })

  it('drops the redo steps on a new change', () => {
    const h = new History<number>()
    h.push('a', 0)
    h.undo(1)
    expect(h.canRedo).toBe(true)
    h.push('b', 0)
    expect(h.canRedo).toBe(false)
    expect(h.undo(5)?.label).toBe('b')
  })

  it('keeps at most `limit` steps, and clears', () => {
    const h = new History<number>(2)
    h.push('a', 0)
    h.push('b', 1)
    h.push('c', 2)
    expect(h.undo(3)?.value).toBe(2)
    expect(h.undo(2)?.value).toBe(1)
    expect(h.undo(1)).toBeNull()
    h.clear()
    expect(h.canUndo || h.canRedo).toBe(false)
  })
})

describe('undoKey', () => {
  const key = (k: string, mods: Partial<KeyboardEvent> = {}, target: unknown = null) =>
    undoKey({ key: k, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false, target, ...mods } as KeyboardEvent)

  it('reads Ctrl or Cmd with Z, Shift+Z and Y', () => {
    expect(key('z', { ctrlKey: true })).toBe('undo')
    expect(key('z', { metaKey: true })).toBe('undo')
    expect(key('Z', { metaKey: true, shiftKey: true })).toBe('redo')
    expect(key('y', { ctrlKey: true })).toBe('redo')
    expect(key('z')).toBeNull()
    expect(key('z', { ctrlKey: true, altKey: true })).toBeNull()
    expect(key('x', { ctrlKey: true })).toBeNull()
  })

  it('leaves text fields their own undo, not checkboxes', () => {
    const el = (tagName: string, type?: string) => ({ tagName, type, isContentEditable: false })
    expect(key('z', { ctrlKey: true }, el('INPUT', 'text'))).toBeNull()
    expect(key('z', { ctrlKey: true }, el('INPUT', 'search'))).toBeNull()
    expect(key('z', { ctrlKey: true }, el('TEXTAREA'))).toBeNull()
    expect(key('z', { ctrlKey: true }, { tagName: 'DIV', isContentEditable: true })).toBeNull()
    expect(key('z', { ctrlKey: true }, el('INPUT', 'checkbox'))).toBe('undo')
    expect(key('z', { ctrlKey: true }, el('BODY'))).toBe('undo')
  })
})
