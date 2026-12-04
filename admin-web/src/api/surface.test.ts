import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, it } from 'vitest'

it('keeps all Vue business requests on the published administration surface', () => {
  const root = join(dirname(fileURLToPath(import.meta.url)), '..')
  const paths = new Set<string>()
  function walk(dir: string) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name)
      if (entry.isDirectory()) walk(path)
      else if (/\.(ts|vue)$/.test(path) && !entry.name.endsWith('.test.ts')) {
        const source = readFileSync(path, 'utf8')
        expect(source).not.toMatch(/\/internal\//)
        for (const match of source.matchAll(/\/api\/v1\/([\w/-]+)/g)) paths.add(match[1])
      }
    }
  }
  walk(root)
  expect(paths.has('admin/session')).toBe(true)
  for (const path of paths) {
    expect(path).toMatch(/^admin\/(csrf|session|metrics|orders|members|posts|comments|form-options|accounts|roles|feature-flags|dictionaries|knowledge|audit)(\/|$)/)
  }
})
