/**
 * The keys' symbols, for ICON KEYS (Key's `icon`, drawn by Icon.svelte): line drawings on a
 * 24 × 24 grid, each a list of SVG path data stroked 2 px wide with round caps and joins, no fill,
 * so they all have one weight and take the key's text colour. They stay inside 2–22, clear of the
 * edges. No brand marks: SPOTIFY is a generic stream of sound.
 *
 * Most are adapted from Lucide's icons (https://lucide.dev, ISC License), whose set includes icons
 * derived from Feather (https://feathericons.com, MIT License): ADAPTED names the icon each comes
 * from. Lucide's licence, with Feather's notice, is in web/public/licenses/lucide-LICENSE.txt
 * (served with the app as /licenses/lucide-LICENSE.txt). The rest,
 * DRAWN, were drawn for this app.
 */

/**
 * Ours, adapted from Lucide (or Feather, through Lucide): our name -> the Lucide icon's name, as
 * Lucide names it now (its music, link-2, link-2-off and trash-2 are now eighth-notes,
 * link-horizontal, link-horizontal-off and trash).
 */
export const ADAPTED = Object.freeze({
  rooms: 'speaker',
  music: 'eighth-notes',
  queue: 'list-video',
  display: 'monitor',
  close: 'x',
  check: 'check',
  enter: 'corner-down-left',
  mute: 'volume-x',
  shuffle: 'shuffle',
  repeat: 'repeat',
  'repeat-one': 'repeat-1',
  sleep: 'moon',
  power: 'power',
  link: 'link-horizontal',
  sliders: 'sliders-vertical',
  house: 'house',
  edit: 'pencil',
  rename: 'pen-line',
  trash: 'trash',
  reset: 'rotate-ccw',
  retry: 'refresh-cw',
  add: 'plus',
  more: 'chevrons-down',
  play: 'play',
  'play-next': 'skip-forward',
  'queue-add': 'list-plus',
  external: 'external-link',
  busy: 'loader-circle',
  stream: 'audio-lines',
  recent: 'clock',
  playlist: 'list-music',
  album: 'disc',
  search: 'search',
  autoplay: 'circle-play',
  pair: 'speaker',
  unlink: 'link-horizontal-off',
  connect: 'plug',
  disconnect: 'plug',
  install: 'download',
})

/** Ours, drawn for this app. */
export const DRAWN = Object.freeze([
  'setup', // a gear worked out below
  'tempo', // a metronome
  'crossfade',
  'star', // worked out below
  'radio', // a radio set
  'heart',
  'discover', // a radar
])

/** A circle as path data. */
const circle = (cx, cy, r) =>
  `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0`

/** A dot: a stroke 2 px wide that hardly moves, so its round caps make a dot. */
const dot = (x, y) => `M${x} ${y}h.01`

/** A rectangle with corners of radius `r`, as path data. */
const rect = (x, y, w, h, r) =>
  `M${x + r} ${y}h${w - 2 * r}a${r} ${r} 0 0 1 ${r} ${r}v${h - 2 * r}a${r} ${r} 0 0 1 ${-r} ${r}` +
  `h${-(w - 2 * r)}a${r} ${r} 0 0 1 ${-r} ${-r}v${-(h - 2 * r)}a${r} ${r} 0 0 1 ${r} ${-r}z`

const round = (n) => Math.round(n * 100) / 100

/** A closed polygon through `points` ([x, y] pairs). */
const polygon = (points) => `M${points.map(([x, y]) => `${round(x)} ${round(y)}`).join('L')}z`

/** Points around (12, 12): at each angle (degrees, 0 up, clockwise), radius `r`. */
const around = (angles) =>
  angles.map(([deg, r]) => {
    const a = (deg * Math.PI) / 180
    return [12 + r * Math.sin(a), 12 - r * Math.cos(a)]
  })

/** A gear of eight teeth: tips 10 from its centre, roots 7.5. */
function gear() {
  const points = []
  for (let i = 0; i < 8; i += 1) {
    const at = i * 45
    points.push([at - 14, 7.6], [at - 8, 10], [at + 8, 10], [at + 14, 7.6])
  }
  return polygon(around(points))
}

/** A five-pointed star: points 10 from its centre, the inner corners 4.2. */
function star() {
  const points = []
  for (let i = 0; i < 5; i += 1) points.push([i * 72, 10], [i * 72 + 36, 4.4])
  return polygon(around(points).map(([x, y]) => [x, y + 0.8]))
}

/** One fader of the sliders: its track at `x`, broken by its cap at `y`. */
const fader = (x, y) => [`M${x} 3v${y - 5}`, `M${x} ${y + 2}V21`, `M${x - 3} ${y}h6`]

/** The two-arrow loop of repeat. */
const loop = [
  'M17 2l4 4-4 4',
  'M3 11v-1a4 4 0 0 1 4-4h14',
  'M7 22l-4-4 4-4',
  'M21 13v1a4 4 0 0 1-4 4H3',
]

/** A speaker cabinet: a box from x to x + w, a woofer and a tweeter. */
const cabinet = (x, w) => [
  rect(x, 3, w, 18, 1.5),
  circle(x + w / 2, 15, w >= 12 ? 3.5 : 2),
  dot(x + w / 2, 7.5),
]

/** A plug, its prongs up, its cord down. */
const plug = ['M9 2v4', 'M15 2v4', 'M6 6h12v4a6 6 0 0 1-12 0z', 'M12 16v6']

export const ICONS = Object.freeze({
  // The selector keys, and the display's own.
  rooms: cabinet(5, 14),
  music: ['M9 18V6l12-3v13', circle(6, 18, 3), circle(18, 16, 3)],
  queue: ['M3 4.5l5 3-5 3z', 'M12 7.5h9', 'M3 13.5h18', 'M3 19.5h18'],
  setup: [gear(), circle(12, 12, 3)],
  display: [rect(2, 4, 20, 13, 2), 'M8 21h8', 'M12 17v4', 'M6 9h7', 'M6 12.5h10'],
  tempo: ['M6.5 21h11l-3-18h-5z', 'M12 16l6-10', 'M8 17h8'],
  close: ['M6 6l12 12', 'M18 6L6 18'],
  check: ['M4 12.5l5 5L20 6.5'],
  enter: ['M20 4v8a3 3 0 0 1-3 3H5', 'M9 11l-4 4 4 4'],

  // A channel strip.
  mute: ['M11 5L6 9H2v6h4l5 4z', 'M16 9l6 6', 'M22 9l-6 6'],
  shuffle: [
    'M2 6h3.5c3.5 0 6.5 12 10 12H21',
    'M2 18h3.5c3.5 0 6.5-12 10-12H21',
    'M18 3l3 3-3 3',
    'M18 15l3 3-3 3',
  ],
  repeat: loop,
  'repeat-one': [...loop, 'M10.5 10.5l1.5-1v5'],
  crossfade: ['M3 5c7 0 11 13 18 13', 'M3 18c7 0 11-13 18-13', 'M3 21.5h18'],
  sleep: ['M20 14.5A8.5 8.5 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z'],
  power: ['M12 3v8', 'M6.6 6.4a8 8 0 1 0 10.8 0'],
  link: ['M9 7.5H7a4.5 4.5 0 0 0 0 9h2', 'M15 7.5h2a4.5 4.5 0 0 1 0 9h-2', 'M8 12h8'],
  sliders: [...fader(5, 15), ...fader(12, 8), ...fader(19, 13)],

  // Pages and lists.
  house: ['M3 10.5L12 3l9 7.5', 'M5 9v12h14V9', 'M10 21v-6h4v6'],
  edit: ['M15 4l5 5L9 20H4v-5z', 'M12.5 6.5l5 5'],
  rename: ['M16 3l4 4L9 18H5v-4z', 'M13.5 5.5l4 4', 'M4 21.5h16'],
  trash: ['M3 6h18', 'M9 6V3.5h6V6', 'M5 6l1 15h12l1-15', 'M10 10v7', 'M14 10v7'],
  reset: ['M3 3v6h6', 'M3.6 9A9 9 0 1 1 3 12'],
  retry: [
    'M20 3v5h-5',
    'M19.5 8A8.5 8.5 0 0 0 4 9',
    'M4 21v-5h5',
    'M4.5 16A8.5 8.5 0 0 0 20 15',
  ],
  add: ['M12 4v16', 'M4 12h16'],
  more: ['M6 6l6 6 6-6', 'M6 13l6 6 6-6'],
  play: ['M7 4v16l13-8z'],
  'play-next': ['M4 4v16l11-8z', 'M19 5v14'],
  'queue-add': ['M3 6h13', 'M3 12h13', 'M3 18h8', 'M18 14v8', 'M14 18h8'],
  external: ['M14 3h7v7', 'M21 3l-9 9', 'M18 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h5'],
  // A request under way (LOAD MORE, CONNECT): three quarters of a ring, turning (Icon.svelte).
  busy: ['M12 3a9 9 0 1 1-9 9'],

  // Music's sources and Spotify's lists.
  stream: ['M3 10v4', 'M7.5 6v12', 'M12 3v18', 'M16.5 7v10', 'M21 10v4'],
  star: [star()],
  radio: [rect(2, 8, 20, 13, 2), 'M6 8l11-5', circle(16, 14.5, 3), 'M6 12.5h4', 'M6 16.5h4'],
  recent: [circle(12, 12, 9.5), 'M12 6.5V12l3.5 2.5'],
  playlist: ['M3 5h12', 'M3 10h12', 'M3 15h7', circle(16, 18, 2.5), 'M18.5 18V7l3.5-1.5'],
  album: [circle(12, 12, 9.5), circle(12, 12, 2.5), 'M12 5.5a6.5 6.5 0 0 1 6.5 6.5'],
  heart: [
    'M12 20.5s-8.5-5-8.5-11A4.75 4.75 0 0 1 12 6.3a4.75 4.75 0 0 1 8.5 3.2c0 6-8.5 11-8.5 11z',
  ],
  search: [circle(10.5, 10.5, 7), 'M15.5 15.5L21 21'],

  // Settings.
  autoplay: [circle(12, 12, 9.5), 'M10 8.5v7l5.5-3.5z'],
  pair: [...cabinet(2, 8.5), ...cabinet(13.5, 8.5)],
  unlink: [
    'M9 7.5H7a4.5 4.5 0 0 0 0 9h2',
    'M15 7.5h2a4.5 4.5 0 0 1 0 9h-2',
    'M12 3v2.5',
    'M12 18.5V21',
  ],
  discover: [circle(12, 12, 9.5), circle(12, 12, 5), 'M12 12l6.7-6.7', dot(12, 12)],
  connect: plug,
  disconnect: [...plug, 'M3 3l18 18'],
  // INSTALL: into a tray.
  install: ['M12 3v12', 'M7 10l5 5 5-5', 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'],
})
