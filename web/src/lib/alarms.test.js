import { describe, expect, test } from 'vitest'
import { WEEK, daysText, durationText, sourceBody, sourceText, sourceValue } from './alarms.js'

describe('days', () => {
  test.each([
    [WEEK, 'Every day'],
    [['MO', 'TU', 'WE', 'TH', 'FR'], 'Weekdays'],
    [['SA', 'SU'], 'Weekends'],
    [[], 'Once'],
    [['MO', 'WE', 'FR'], 'Mon, Wed, Fri'],
    [['SU'], 'Sun'],
  ])('%j reads as %s', (days, text) => {
    expect(daysText(days)).toBe(text)
  })
})

describe('durations', () => {
  test.each([
    [null, 'Until stopped'],
    ['00:15', '15 min'],
    ['01:00', '1 hour'],
    ['02:00', '2 hours'],
    ['01:30', '1 h 30 min'],
    ['00:00', '0 min'],
  ])('%s reads as %s', (duration, text) => {
    expect(durationText(duration)).toBe(text)
  })
})

describe('sources', () => {
  test.each([
    [{ kind: 'favorite', id: 'FV:2/1', title: 'Morning Jazz' }, 'Morning Jazz'],
    [{ kind: 'station', id: 3, title: 'Example FM' }, 'Example FM'],
    [{ kind: 'chime', id: null, title: null }, 'Sonos Chime'],
    [{ kind: 'queue', id: null, title: null }, "The room's queue"],
    [{ kind: 'other', id: null, title: 'A Podcast' }, 'A Podcast'],
    [{ kind: 'other', id: null, title: null }, 'Set in the Sonos app'],
  ])('%j reads as %s', (source, text) => {
    expect(sourceText(source)).toBe(text)
  })

  test.each([
    [
      { kind: 'favorite', id: 'FV:2/1', title: 'x' },
      'favorite:FV:2/1',
      { kind: 'favorite', id: 'FV:2/1' },
    ],
    [{ kind: 'station', id: 3, title: 'x' }, 'station:3', { kind: 'station', id: 3 }],
    [{ kind: 'chime', id: null, title: null }, 'chime', { kind: 'chime' }],
    [{ kind: 'queue', id: null, title: null }, 'queue', { kind: 'queue' }],
    [{ kind: 'other', id: null, title: 'x' }, 'other', { kind: 'other' }],
  ])('%j is the choice %s, sent as %j', (source, value, body) => {
    expect(sourceValue(source)).toBe(value)
    expect(sourceBody(value)).toEqual(body)
  })
})
