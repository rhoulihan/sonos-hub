import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { ApiError } from './api.js'
import { MODES, MODE_KEY, VALUE_MS, display, layer } from './display.svelte.js'
import { toast } from './toast.svelte.js'

beforeEach(() => {
  localStorage.clear()
  display.reset()
  toast.clear()
})

afterEach(() => {
  display.reset()
  toast.clear()
  vi.useRealTimers()
})

describe('layer', () => {
  const all = { form: {}, message: {}, value: {}, context: ['A'], group: {} }

  test('form, message, value, context, group, then idle: the first one there wins', () => {
    expect(layer(all)).toBe('form')
    expect(layer({ ...all, form: null })).toBe('message')
    expect(layer({ ...all, form: null, message: null })).toBe('value')
    expect(layer({ ...all, form: null, message: null, value: null })).toBe('context')
    expect(layer({ group: {}, context: null })).toBe('group')
    expect(layer({})).toBe('idle')
  })
})

describe('context', () => {
  test('setContext sets the lines, null clears them', () => {
    display.setContext(['SOURCE: SPOTIFY', 'TO ▶ KITCHEN'])
    expect(display.context).toEqual(['SOURCE: SPOTIFY', 'TO ▶ KITCHEN'])
    display.setContext(null)
    expect(display.context).toBe(null)
  })

  test('no lines is none', () => {
    display.setContext([])
    expect(display.context).toBe(null)
  })
})

describe('showValue', () => {
  test('shows a readout, cleared 1.5 s after the last call', () => {
    vi.useFakeTimers()
    expect(VALUE_MS).toBe(1500)
    display.showValue({ label: 'DEN · BASS', value: 2, min: -10, max: 10, text: '+2' })
    vi.advanceTimersByTime(1000)
    display.showValue({ label: 'DEN · BASS', value: 3, min: -10, max: 10, text: '+3' })
    vi.advanceTimersByTime(1499)
    expect(display.value).toMatchObject({ value: 3, text: '+3' })
    vi.advanceTimersByTime(1)
    expect(display.value).toBe(null)
  })
})

describe('openForm', () => {
  const form = (extra) => ({ title: 'RENAME PATIO', value: 'Patio', maxLength: 30, ...extra })

  test('opens a form, and close() closes it', () => {
    const close = display.openForm(form())
    expect(display.form).toMatchObject({ title: 'RENAME PATIO', value: 'Patio', kind: 'text' })
    close()
    expect(display.form).toBe(null)
  })

  test("an old form's close() leaves a newer one open", () => {
    const closeOld = display.openForm(form())
    display.openForm(form({ title: 'SEARCH SPOTIFY', kind: 'search' }))
    closeOld()
    expect(display.form.title).toBe('SEARCH SPOTIFY')
  })

  test("save hands the value to onSave and leaves the form open: onSave closes it", () => {
    const onSave = vi.fn()
    display.openForm(form({ onSave }))
    display.saveForm('Garden')
    expect(onSave).toHaveBeenCalledWith('Garden')
    expect(display.form).not.toBe(null)
  })

  test('cancel closes the form, then tells onCancel', () => {
    const onCancel = vi.fn(() => expect(display.form).toBe(null))
    display.openForm(form({ onCancel }))
    display.cancelForm()
    expect(onCancel).toHaveBeenCalledOnce()
    expect(display.form).toBe(null)
  })

  test('input goes to onInput', () => {
    const onInput = vi.fn()
    display.openForm(form({ onInput }))
    display.inputForm('Gar')
    expect(onInput).toHaveBeenCalledWith('Gar')
  })
})

describe('a form over messages', () => {
  const REFUSED = new ApiError(422, 'spotify_login', null, null, 'That address is old.')

  test('a form covers the message shown as it opens (its `over`); closing uncovers it', () => {
    const cover = vi.spyOn(toast, 'cover')
    const uncover = vi.spyOn(toast, 'uncover')
    toast.show('Saved')
    const close = display.openForm({ title: 'A' })
    expect(cover).toHaveBeenCalledOnce()
    expect(display.form.over).toBe(toast.message)
    close()
    expect(uncover).toHaveBeenCalledOnce()
    display.openForm({ title: 'B' })
    display.cancelForm()
    expect(uncover).toHaveBeenCalledTimes(2)
  })

  test("refuse: says why, as the open form's own refusal, until its field is typed in", () => {
    const form = display.openForm({ title: 'PASTE ADDRESS', onSave() {} }) && display.form
    display.refuse(REFUSED)
    expect(toast.message).toMatchObject({ text: 'That address is old.', kind: 'error' })
    expect(display.refusal).toEqual({ form, text: 'That address is old.' })
    display.inputForm('x')
    expect(display.refusal).toBe(null)
  })

  test('refuse again with the same reason: said anew', () => {
    display.openForm({ title: 'PASTE ADDRESS', onSave() {} })
    display.refuse(REFUSED)
    const first = toast.message
    display.refuse(REFUSED)
    expect(toast.message).not.toBe(first)
    expect(toast.message.text).toBe('That address is old.')
  })

  test('refuse with no form open only says why', () => {
    display.refuse(REFUSED)
    expect(toast.text).toBe('That address is old.')
    expect(display.refusal).toBe(null)
  })
})

describe('mode', () => {
  test('now playing first, then DISP cycles spectrum, clock and round again', () => {
    expect(MODES).toEqual(['now', 'spectrum', 'clock'])
    expect(display.mode).toBe('now')
    display.cycle()
    expect(display.mode).toBe('spectrum')
    display.cycle()
    expect(display.mode).toBe('clock')
    display.cycle()
    expect(display.mode).toBe('now')
  })

  test('the mode is remembered on this device', () => {
    display.cycle()
    expect(localStorage.getItem(MODE_KEY)).toBe('spectrum')
    expect(MODE_KEY).toBe('sh1400.displayMode')
  })

  test('a fresh start reads the remembered mode', async () => {
    localStorage.setItem(MODE_KEY, 'clock')
    vi.resetModules()
    const fresh = await import('./display.svelte.js')
    expect(fresh.display.mode).toBe('clock')
  })

  test('a remembered mode it does not know is now playing', async () => {
    localStorage.setItem(MODE_KEY, 'disco')
    vi.resetModules()
    const fresh = await import('./display.svelte.js')
    expect(fresh.display.mode).toBe('now')
  })

  test('storage that throws (private mode) still cycles', () => {
    const set = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied')
    })
    display.cycle()
    expect(display.mode).toBe('spectrum')
    set.mockRestore()
  })
})
