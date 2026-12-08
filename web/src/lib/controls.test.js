import { afterEach, expect, test } from 'vitest'
import { controls } from './controls.svelte.js'

afterEach(() => controls.reset())

test('none open at first; showing one strip closes any other', () => {
  expect(controls.open).toBe(null)
  controls.show('LR')
  expect(controls.open).toBe('LR')
  controls.show('PAT')
  expect(controls.open).toBe('PAT')
})

test('a strip closes only its own: one that is not open leaves the open one be', () => {
  controls.show('PAT')
  controls.hide('LR')
  expect(controls.open).toBe('PAT')
  controls.hide('PAT')
  expect(controls.open).toBe(null)
})
