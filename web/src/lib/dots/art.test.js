import { expect, test, vi } from 'vitest'
import { artUrl, createArtCache } from './art.js'

const DOTS = new Uint8Array(1024).fill(1)
const settle = () => new Promise((resolve) => setTimeout(resolve, 0))

test('art loads through the hub, which serves it same-origin for the canvas to read', () => {
  expect(artUrl('http://192.168.1.21:1400/getaa?s=1&u=x')).toBe(
    '/api/art?u=http%3A%2F%2F192.168.1.21%3A1400%2Fgetaa%3Fs%3D1%26u%3Dx',
  )
})

test('undefined while loading, then the dots; loaded once', async () => {
  const load = vi.fn(async () => DOTS)
  const cache = createArtCache({ load })
  expect(cache.get('https://i.example.com/a.jpg')).toBe(undefined)
  expect(cache.get('https://i.example.com/a.jpg')).toBe(undefined) // not asked twice
  await settle()
  expect(cache.get('https://i.example.com/a.jpg')).toBe(DOTS)
  expect(load).toHaveBeenCalledOnce()
  expect(load).toHaveBeenCalledWith('https://i.example.com/a.jpg')
})

test('a failure is kept as null (the glyph shows), not tried again (Review Focus 3)', async () => {
  const load = vi.fn(async () => {
    throw new Error('502')
  })
  const cache = createArtCache({ load })
  cache.get('http://192.168.1.21:1400/getaa?s=1')
  await settle()
  for (let i = 0; i < 100; i++) expect(cache.get('http://192.168.1.21:1400/getaa?s=1')).toBe(null)
  expect(load).toHaveBeenCalledOnce()
})

test('no art: null at once, nothing loaded', () => {
  const load = vi.fn()
  const cache = createArtCache({ load })
  expect(cache.get(null)).toBe(null)
  expect(cache.get('')).toBe(null)
  expect(load).not.toHaveBeenCalled()
})

test('keeps the 32 used last: the least recently used goes', async () => {
  const load = vi.fn(async () => DOTS)
  const cache = createArtCache({ load })
  for (let i = 0; i < 32; i++) cache.get(`u${i}`)
  await settle()
  cache.get('u0') // used again: now the newest
  cache.get('u32') // the 33rd: u1 goes
  await settle()
  expect(load).toHaveBeenCalledTimes(33)
  expect(cache.get('u0')).toBe(DOTS)
  expect(cache.get('u1')).toBe(undefined) // asked for afresh
  await settle()
  expect(load).toHaveBeenCalledTimes(34)
})
