// Remove Python bytecode caches before packing. `files: ["lib","test"]` in
// package.json includes everything under those dirs, and .npmignore does not
// reliably override an explicit files whitelist.
import { readdirSync, rmSync, statSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const removed = []
function walk(dir) {
  let entries
  try { entries = readdirSync(dir, { withFileTypes: true }) } catch { return }
  for (const e of entries) {
    if (e.name === 'node_modules' || e.name === '.git' || e.name === '.tools' || e.name === '.omx') continue
    const p = path.join(dir, e.name)
    if (e.isDirectory()) {
      if (e.name === '__pycache__') { rmSync(p, { recursive: true, force: true }); removed.push(p); continue }
      walk(p)
    } else if (e.name.endsWith('.pyc') || e.name.endsWith('.pyo')) {
      rmSync(p, { force: true }); removed.push(p)
    }
  }
}
walk(ROOT)
console.log(`[clean-pycache] removed ${removed.length} Python cache item(s)`)
