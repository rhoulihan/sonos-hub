// @vitest-environment node
import { readdirSync, readFileSync } from 'node:fs'
import { join, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { compile } from 'svelte/compiler'
import { expect, test } from 'vitest'

// Svelte scopes a descendant selector like `nav a` as `nav.svelte-x a:where(.svelte-x)`.
// Chrome 69 (the Tizen TV browser) has no :where() and drops the whole rule.
const src = fileURLToPath(new URL('../src/', import.meta.url))
const components = readdirSync(src, { recursive: true }).filter((f) => f.endsWith('.svelte'))

test('there are components to check, the kit among them', () => {
  expect(components).toContain('App.svelte')
  expect(components).toContain(join('kit', 'Key.svelte'))
})

/** The CSS that `file` (under src/) compiles to. */
function compiledCss(file) {
  const { css } = compile(readFileSync(join(src, file), 'utf8'), { filename: file, css: 'external' })
  return css?.code ?? ''
}

test.each(components)('%s compiles to CSS that Chrome 69 keeps', (file) => {
  expect(
    compiledCss(file),
    `${file}: a selector compiled to :where(); use single-compound class selectors (Chrome 69 target)`,
  ).not.toContain(':where(')
})

// Chrome before 83 doesn't make a <button> a flex or grid container: it lays the button out as a
// block and drops the centring. A kit button stays a block; an inner element does the flexing.
const kitButtons = components
  .filter((f) => f.startsWith(`kit${sep}`))
  .flatMap((file) => {
    const source = readFileSync(join(src, file), 'utf8')
    return [...source.matchAll(/<button[^>]*?\sclass="([\w-]+)/g)].map((m) => [file, m[1]])
  })

test('the kit has buttons to check', () => {
  expect(kitButtons.map(([, cls]) => cls)).toEqual(expect.arrayContaining(['key', 'toggle']))
})

test.each(kitButtons)('%s: <button class="%s"> is not a flex or grid container', (file, cls) => {
  const own = new RegExp(`^\\.${cls}(\\.svelte-[\\w-]+)?(\\[|:|\\.|$)`)
  const rules = compiledCss(file).replace(/\/\*[\s\S]*?\*\//g, '')
  let checked = 0
  for (const [, selectors, body] of rules.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    if (!selectors.split(',').some((s) => own.test(s.trim()))) continue
    checked += 1
    expect(body, `${file}: ${selectors.trim()}`).not.toMatch(/display:\s*(inline-)?(flex|grid)/)
  }
  expect(checked, `${file}: no rule for .${cls} found`).toBeGreaterThan(0)
})

// A browser without env() (or one that can't work out a value with it) drops the declaration
// and keeps the one before it: so a declaration using env() follows one of the same property
// without it, in the same rule.
const stylesheets = [
  ...components.map((file) => [file, compiledCss(file)]),
  ['app.css', readFileSync(join(src, 'app.css'), 'utf8')],
]

test('there are env() uses to check', () => {
  expect(stylesheets.filter(([, css]) => css.includes('env(')).length).toBeGreaterThan(0)
})

test.each(stylesheets)('%s: every env() declaration has a fallback before it', (file, css) => {
  const rules = css.replace(/\/\*[\s\S]*?\*\//g, '')
  for (const [, selectors, body] of rules.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const declarations = body
      .split(';')
      .map((d) => d.split(':'))
      .filter((d) => d.length > 1)
      .map(([property, ...value]) => [property.trim(), value.join(':')])
    declarations.forEach(([property, value], i) => {
      if (!value.includes('env(')) return
      const fallback = declarations
        .slice(0, i)
        .some(([p, v]) => p === property && !v.includes('env('))
      expect(fallback, `${file}: ${selectors.trim()} { ${property} } has no fallback`).toBe(true)
    })
  }
})
