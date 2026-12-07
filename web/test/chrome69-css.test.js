// @vitest-environment node
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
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

test.each(components)('%s compiles to CSS that Chrome 69 keeps', (file) => {
  const { css } = compile(readFileSync(join(src, file), 'utf8'), { filename: file, css: 'external' })
  expect(
    css?.code ?? '',
    `${file}: a selector compiled to :where(); use single-compound class selectors (Chrome 69 target)`,
  ).not.toContain(':where(')
})
