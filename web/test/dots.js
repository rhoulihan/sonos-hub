/**
 * For dot-engine tests: how many dots in the box [x0, x1) × [y0, y1) are at least `min` bright
 * (any lit dot by default). The box defaults to the whole buffer.
 */
export function lit(buf, x0 = 0, y0 = 0, x1 = buf.cols, y1 = buf.rows, min = Number.MIN_VALUE) {
  let n = 0
  for (let y = Math.max(0, y0); y < Math.min(buf.rows, y1); y++) {
    for (let x = Math.max(0, x0); x < Math.min(buf.cols, x1); x++) {
      if (buf.data[y * buf.cols + x] >= min) n++
    }
  }
  return n
}

/** The brightness of one dot. */
export const dot = (buf, x, y) => buf.data[y * buf.cols + x]

/** The box [x0, x1) × [y0, y1) as rows of '#' (lit) and '.', to compare two drawings. */
export function picture(buf, x0 = 0, y0 = 0, x1 = buf.cols, y1 = buf.rows, min = Number.MIN_VALUE) {
  const rows = []
  for (let y = y0; y < y1; y++) {
    let row = ''
    for (let x = x0; x < x1; x++) row += buf.data[y * buf.cols + x] >= min ? '#' : '.'
    rows.push(row)
  }
  return rows.join('\n')
}
