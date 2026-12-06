import { describe, expect, test } from 'vitest'
import { ApiError } from './api.js'
import { errorText, nowPlaying } from './format.js'

describe('nowPlaying', () => {
  test('station first', () =>
    expect(nowPlaying({ station: 'Example FM', title: 'Song' })).toEqual({
      line1: 'Example FM',
      line2: 'Song',
    }))

  test('nothing playing', () =>
    expect(nowPlaying({})).toEqual({ line1: 'Nothing playing', line2: '' }))

  test('title with artist and album', () =>
    expect(nowPlaying({ title: 'T', artist: 'A', album: 'B' })).toEqual({
      line1: 'T',
      line2: 'A — B',
    }))

  test('a station with no title has an empty second line', () =>
    expect(nowPlaying({ station: 'Example FM', title: null })).toEqual({
      line1: 'Example FM',
      line2: '',
    }))

  test('a title with only an artist', () =>
    expect(nowPlaying({ title: 'T', artist: 'A', album: null })).toEqual({
      line1: 'T',
      line2: 'A',
    }))

  test('the hub sends every field, null when unknown', () =>
    expect(
      nowPlaying({ title: null, artist: null, album: null, art_url: null, uri: null, station: null }),
    ).toEqual({ line1: 'Nothing playing', line2: '' }))

  test('no track at all', () =>
    expect(nowPlaying(undefined)).toEqual({ line1: 'Nothing playing', line2: '' }))
})

describe('errorText', () => {
  test('a speaker that did not answer is named', () =>
    expect(errorText(new ApiError(503, 'unreachable', 'Patio'))).toBe("Patio isn't responding"))

  test('a 503 without a room name', () =>
    expect(errorText(new ApiError(503, 'unreachable'))).toBe("A speaker isn't responding"))

  test('the hub could not be reached', () =>
    expect(errorText(new ApiError(0, 'network'))).toBe("Can't reach the hub"))

  test.each([
    new ApiError(409, 'not_supported'),
    new ApiError(404, 'unknown_room'),
    new ApiError(500, 'http_error'),
    new TypeError('a bug'),
  ])('anything else is a short generic message: %s', (error) =>
    expect(errorText(error)).toBe('Something went wrong'))
})
