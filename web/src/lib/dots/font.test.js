import { describe, expect, test } from 'vitest'
import { GLYPHS, foldText, glyph } from './font.js'

describe('GLYPHS', () => {
  test('every glyph is 7 rows of 5 dots', () => {
    for (const [ch, rows] of Object.entries(GLYPHS)) {
      expect(rows, ch).toHaveLength(7)
      for (const row of rows) expect(row, ch).toMatch(/^[01]{5}$/)
    }
  })

  test('holds the letters, digits and symbols the display uses', () => {
    const wanted = [
      ...'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
      ...' .:-/·+\'!?&▶■█><',
      ...'(),#%=_"‖□',
    ]
    for (const ch of wanted) expect(GLYPHS, ch).toHaveProperty([ch])
  })

  test('no lowercase: text is folded to capitals first', () => {
    expect(GLYPHS).not.toHaveProperty(['a'])
  })

  test('cannot be changed', () => {
    expect(Object.isFrozen(GLYPHS)).toBe(true)
    expect(Object.isFrozen(GLYPHS.A)).toBe(true)
  })

  test('the hollow box is the stop square with its middle out', () => {
    expect(GLYPHS['□']).toEqual(['00000', '11111', '10001', '10001', '10001', '11111', '00000'])
    expect(GLYPHS['■']).toEqual(['00000', '11111', '11111', '11111', '11111', '11111', '00000'])
  })
})

describe('foldText', () => {
  test('uppercases and strips accents', () => {
    expect(foldText('Café Niño')).toBe('CAFE NINO')
  })

  test('a character with no glyph is a hollow box', () => {
    expect(foldText('日本')).toBe('□□')
  })

  test('letters that do not decompose are spelled out', () => {
    expect(foldText('Straße')).toBe('STRASSE')
    expect(foldText('Æon Øl Œuvre Łódź')).toBe('AEON OL OEUVRE LODZ')
  })

  test('one box per character, even outside the basic plane or with a variation selector', () => {
    expect(foldText('😀')).toBe('□')
    expect(foldText('❤️')).toBe('□')
    expect(foldText('👨‍👩‍👧')).toBe('□□□')
  })

  test('Hangul stays one box a syllable', () => {
    expect(foldText('한국')).toBe('□□')
  })

  test('typographic punctuation folds to the plain glyph', () => {
    expect(foldText('Don’t — “Live”… [Remastered]')).toBe('DON\'T - "LIVE"... (REMASTERED)')
  })

  test('tabs and newlines are spaces', () => {
    expect(foldText('a\tb\nc')).toBe('A B C')
  })

  test('nothing is empty', () => {
    expect(foldText(null)).toBe('')
    expect(foldText(undefined)).toBe('')
  })

  test('every folded character has a glyph', () => {
    for (const ch of foldText('Ünïcødé — ½ ¿Qué? 🎵 ♫ €')) expect(GLYPHS, ch).toHaveProperty([ch])
  })
})

describe('glyph', () => {
  test('the rows of a character', () => {
    expect(glyph('A')).toBe(GLYPHS.A)
  })

  test('lowercase and accented letters fold', () => {
    expect(glyph('a')).toBe(GLYPHS.A)
    expect(glyph('é')).toBe(GLYPHS.E)
  })

  test('anything else is the hollow box', () => {
    expect(glyph('日')).toBe(GLYPHS['□'])
    expect(glyph('ß')).toBe(GLYPHS['□'])
  })
})
