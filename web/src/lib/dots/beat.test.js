import { describe, expect, test } from 'vitest'
import { beatPulse, hubTime, tapTempo, tapTimeMs, trackPosition } from './beat.js'

describe('trackPosition', () => {
  const playing = { transport: 'PLAYING', position_s: 10, position_at: 1000, duration_s: 300 }

  test('null without a position', () => {
    expect(trackPosition({ transport: 'PLAYING', position_s: null }, 1000, 0, 0)).toBeNull()
    expect(trackPosition({ transport: 'PLAYING' }, 1000, 0, 0)).toBeNull()
    expect(trackPosition(null, 1000, 0, 0)).toBeNull()
  })

  test('while playing, adds the age at sending and the time since receipt', () => {
    expect(trackPosition(playing, 1002, 5000, 8000)).toBe(15)
  })

  test('a message without its send time counts as age 0', () => {
    expect(trackPosition(playing, undefined, 5000, 8000)).toBe(13)
    expect(trackPosition(playing, null, 5000, 8000)).toBe(13)
  })

  test('missing receipt or current time adds no elapsed time, and is never NaN', () => {
    expect(trackPosition(playing, 1002, undefined, 8000)).toBe(12)
    expect(trackPosition(playing, 1002, 5000, null)).toBe(12)
    expect(trackPosition(playing, 1002, NaN, NaN)).toBe(12)
    expect(trackPosition({ ...playing, position_at: null }, 1002, 5000, 8000)).toBe(13)
    expect(trackPosition(playing, NaN, 5000, 8000)).toBe(13)
    expect(trackPosition({ ...playing, position_s: NaN }, 1002, 5000, 8000)).toBeNull()
  })

  test('clamped to the duration', () => {
    expect(trackPosition({ ...playing, duration_s: 12 }, 1002, 5000, 8000)).toBe(12)
  })

  test('clamped at 0', () => {
    expect(trackPosition({ ...playing, position_s: 1 }, 995, 5000, 5000)).toBe(0)
  })

  test('no duration (or 0, as a stream reports) means no upper clamp', () => {
    expect(trackPosition({ ...playing, duration_s: null }, 1002, 5000, 8000)).toBe(15)
    expect(trackPosition({ ...playing, duration_s: 0 }, 1002, 5000, 8000)).toBe(15)
  })

  test('paused or stopped does not advance', () => {
    for (const transport of ['PAUSED_PLAYBACK', 'STOPPED', 'TRANSITIONING']) {
      expect(trackPosition({ ...playing, transport }, 1002, 5000, 8000)).toBe(10)
    }
  })
})

describe('beatPulse', () => {
  test('1 at the phase, and on every beat after it', () => {
    expect(beatPulse(120, 0.25, 0.25)).toBe(1)
    expect(beatPulse(120, 0.25, 0.25 + 0.5 * 7)).toBeCloseTo(1, 6)
  })

  test('below 0.01 just before the next beat', () => {
    expect(beatPulse(120, 0.25, 0.25 + 0.5 - 0.001)).toBeLessThan(0.01)
  })

  test('exp(-6 × the fraction of the beat gone)', () => {
    expect(beatPulse(120, 0, 0.25)).toBeCloseTo(Math.exp(-3))
    expect(beatPulse(60, 0, 0.1)).toBeCloseTo(Math.exp(-0.6))
  })

  test('a missing phase is 0', () => {
    expect(beatPulse(120, null, 1)).toBe(1)
    expect(beatPulse(120, undefined, 0.25)).toBeCloseTo(Math.exp(-3))
  })

  test('before the phase it still runs 0..1, on the same grid', () => {
    expect(beatPulse(120, 10, 10 - 0.5)).toBeCloseTo(1, 6)
    expect(beatPulse(120, 10, 10 - 0.25)).toBeCloseTo(Math.exp(-3))
  })

  test('no tempo or no position is 0', () => {
    expect(beatPulse(null, 0, 1)).toBe(0)
    expect(beatPulse(0, 0, 1)).toBe(0)
    expect(beatPulse(120, 0, null)).toBe(0)
  })
})

describe('tapTempo', () => {
  test('four taps 500 ms apart are 120 bpm', () => {
    expect(tapTempo([0, 500, 1000, 1500])).toEqual({ bpm: 120, lastTapMs: 1500 })
  })

  test('three taps are not enough', () => {
    expect(tapTempo([0, 500, 1000])).toBeNull()
    expect(tapTempo([])).toBeNull()
    expect(tapTempo(null)).toBeNull()
  })

  test('an interval more than 20 % off the median spoils the run', () => {
    expect(tapTempo([0, 500, 1000, 1900])).toBeNull()
    expect(tapTempo([0, 500, 1000, 1590])).toEqual({ bpm: 60000 / 530, lastTapMs: 1590 })
  })

  test('taps 2000 ms apart (30 bpm) are too slow', () => {
    expect(tapTempo([0, 2000, 4000, 6000])).toBeNull()
  })

  test('valid from 40 to 250 bpm', () => {
    expect(tapTempo([0, 1500, 3000, 4500])).toEqual({ bpm: 40, lastTapMs: 4500 })
    expect(tapTempo([0, 240, 480, 720])).toEqual({ bpm: 250, lastTapMs: 720 })
    expect(tapTempo([0, 230, 460, 690])).toBeNull()
  })

  test('only taps within 6 s of the newest count', () => {
    expect(tapTempo([0, 100, 7000, 7500, 8000, 8500])).toEqual({ bpm: 120, lastTapMs: 8500 })
    expect(tapTempo([0, 100, 200, 7000, 7500, 8000])).toBeNull()
  })

  test('the span sets the tempo, (last − first) / (taps − 1); the median only finds outliers', () => {
    // Intervals 500, 500, 500, 600: the median is 500 (120 bpm), the span 2100 / 4 = 525.
    expect(tapTempo([0, 500, 1000, 1500, 2100])).toEqual({ bpm: 60000 / 525, lastTapMs: 2100 })
    // Each tap a little off the beat: the span averages them out.
    expect(tapTempo([0, 520, 980, 1510, 1990, 2500])).toEqual({ bpm: 120, lastTapMs: 2500 })
  })

  test('taps in any order', () => {
    expect(tapTempo([1500, 0, 1000, 500])).toEqual({ bpm: 120, lastTapMs: 1500 })
  })
})

describe("hubTime: a moment on this screen's clock, on the hub's", () => {
  test("the hub's clock when it sent the state, plus the time since it came", () => {
    // Sent at hub time 1002 (s), received at 5000 ms here: 8000 ms here is 1005 there.
    expect(hubTime(1002, 1000, 5000, 8000)).toBe(1005)
  })

  test("without the send time, the group's reading time stands in (age 0, as trackPosition)", () => {
    expect(hubTime(null, 1000, 5000, 8000)).toBe(1003)
    expect(hubTime(undefined, 1000, 5000, 8000)).toBe(1003)
  })

  test('null with no hub time, or no receipt or moment', () => {
    expect(hubTime(null, null, 5000, 8000)).toBeNull()
    expect(hubTime(1002, 1000, null, 8000)).toBeNull()
    expect(hubTime(1002, 1000, 5000, undefined)).toBeNull()
  })
})

describe('tapTimeMs: when a tap happened, by its event', () => {
  const ORIGIN = 1_765_000_000_000

  test('the time origin plus the event time stamp, when that is about now', () => {
    expect(tapTimeMs(1500, ORIGIN, ORIGIN + 1600)).toBe(ORIGIN + 1500)
  })

  test("now, when the stamp isn't a time near now (none, or one on another clock)", () => {
    expect(tapTimeMs(undefined, ORIGIN, ORIGIN + 5)).toBe(ORIGIN + 5)
    expect(tapTimeMs(1500, undefined, 42)).toBe(42)
    expect(tapTimeMs(ORIGIN, ORIGIN, ORIGIN + 5)).toBe(ORIGIN + 5) // an epoch stamp
    expect(tapTimeMs(1500, ORIGIN, ORIGIN + 60000)).toBe(ORIGIN + 60000)
  })
})
