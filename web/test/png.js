import { readFileSync } from 'node:fs'
import { inflateSync } from 'node:zlib'

/**
 * For tests: a PNG file read back, 8-bit RGB or RGBA, not interlaced (as Chromium writes them):
 * its `width`, `height` and `pixel(x, y)`, [r, g, b, a].
 */
export function readPng(path) {
  const data = readFileSync(path)
  if (data.toString('latin1', 1, 4) !== 'PNG') throw new Error(`${path}: not a PNG`)
  let width, height, channels
  const idat = []
  for (let at = 8; at < data.length; ) {
    const length = data.readUInt32BE(at)
    const type = data.toString('latin1', at + 4, at + 8)
    const body = data.subarray(at + 8, at + 8 + length)
    if (type === 'IHDR') {
      width = body.readUInt32BE(0)
      height = body.readUInt32BE(4)
      const [depth, colour, , , interlace] = body.subarray(8, 13)
      channels = { 2: 3, 6: 4 }[colour]
      if (depth !== 8 || !channels || interlace) throw new Error(`${path}: an unexpected PNG`)
    } else if (type === 'IDAT') {
      idat.push(body)
    }
    at += 12 + length
  }
  const raw = inflateSync(Buffer.concat(idat))
  const stride = width * channels
  const pixels = Buffer.alloc(stride * height)
  for (let y = 0; y < height; y += 1) {
    const filter = raw[y * (stride + 1)]
    for (let x = 0; x < stride; x += 1) {
      const value = raw[y * (stride + 1) + 1 + x]
      const left = x >= channels ? pixels[y * stride + x - channels] : 0
      const up = y > 0 ? pixels[(y - 1) * stride + x] : 0
      const corner = x >= channels && y > 0 ? pixels[(y - 1) * stride + x - channels] : 0
      const predicted = [
        0,
        left,
        up,
        (left + up) >> 1,
        paeth(left, up, corner),
      ][filter]
      pixels[y * stride + x] = (value + predicted) & 0xff
    }
  }
  return {
    width,
    height,
    pixel(x, y) {
      const at = y * stride + x * channels
      return [...pixels.subarray(at, at + 3), channels === 4 ? pixels[at + 3] : 255]
    },
  }
}

function paeth(a, b, c) {
  const p = a + b - c
  const [pa, pb, pc] = [Math.abs(p - a), Math.abs(p - b), Math.abs(p - c)]
  return pa <= pb && pa <= pc ? a : pb <= pc ? b : c
}
