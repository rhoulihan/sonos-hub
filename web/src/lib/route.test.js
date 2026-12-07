import { expect, test } from 'vitest'
import { parseRoute } from './route.js'

test.each([
  ['', { name: 'rooms' }],
  ['#', { name: 'rooms' }],
  ['#/', { name: 'rooms' }],
  ['#/pick/RINCON_000E58A1B2C301400', { name: 'pick', coord: 'RINCON_000E58A1B2C301400' }],
  ['#/queue/RINCON_000E58A1B2C301400', { name: 'queue', coord: 'RINCON_000E58A1B2C301400' }],
  ['#/queue/R%201', { name: 'queue', coord: 'R 1' }],
  ['#/settings', { name: 'settings' }],
])('%s', (hash, route) => {
  expect(parseRoute(hash)).toEqual(route)
})

test.each(['#/nowhere', '#/pick', '#/pick/', '#/pick/a/b', '#/settings/x', '#/queue/%E0%A4%A'])(
  'an unknown or malformed route %s falls back to rooms',
  (hash) => {
    expect(parseRoute(hash)).toEqual({ name: 'rooms' })
  },
)
