// SPDX-License-Identifier: MIT
// Real local e2e for character-modeling. NOT part of `npm test` (it lives in
// test/e2e so the test/*.test.mjs glob does not pick it up).
//
// Run explicitly:
//   node --test test/e2e/character-modeling.e2e.mjs
// Requires: Blender 4.5 LTS, local models, Python requirements, and the
// examples reference images. Env overrides:
//   CHARACTER_MODELING_MODELS, CHARACTER_MODELING_BLENDER, CHARACTER_MODELING_PYTHON
// In this development workspace the parent `.tools/{models,blender}` are
// auto-detected; on another machine set the env vars or run doctor first.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  mkdtempSync, existsSync, readFileSync, writeFileSync, copyFileSync,
  mkdirSync, readdirSync, rmSync, statSync,
} from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { sha256File } from '../../lib/character-modeling.mjs'

process.stderr.write('[e2e] module loaded\n')
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const CLI = path.join(ROOT, 'lib', 'character-modeling.mjs')
const EXAMPLES = path.join(ROOT, 'examples', 'character-modeling')
const OTHER_FACE = path.join(ROOT, 'test', 'fixtures', 'character-modeling', 'other_face.jpg')

function findBlenderFromWorkspace() {
  const base = path.join(ROOT, '..', '.tools', 'blender')
  if (!existsSync(base)) return null
  for (const d of readdirSync(base)) {
    const exe = path.join(base, d, 'blender.exe')
    if (existsSync(exe)) return exe
  }
  return null
}

function e2eEnv() {
  const env = { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' }
  if (!env.CHARACTER_MODELING_MODELS) {
    const m = path.join(ROOT, '..', '.tools', 'models')
    if (existsSync(path.join(m, 'u2net_human_seg.onnx'))) env.CHARACTER_MODELING_MODELS = m
  }
  if (!env.CHARACTER_MODELING_BLENDER) {
    const b = findBlenderFromWorkspace()
    if (b) env.CHARACTER_MODELING_BLENDER = b
  }
  return env
}

function run(args, env, { cwd = ROOT } = {}) {
  const r = spawnSync(process.execPath, [CLI, ...args], { encoding: 'utf8', cwd, env, timeout: 900000, maxBuffer: 64 * 1024 * 1024, windowsHide: true })
  let json = null
  try { json = JSON.parse((r.stdout || '').trim()) } catch { /* not JSON */ }
  if (json === null) { try { json = JSON.parse((r.stdout || '').trim().split(/\r?\n/).slice(-1)[0]) } catch { /* human output */ } }
  return { status: r.status, stdout: r.stdout || '', stderr: r.stderr || '', json }
}

function readJson(p) { return JSON.parse(readFileSync(p, 'utf8')) }
// Avoid fs.cpSync recursive on Windows (Node 24.13 crashes with 0xC0000409 in
// this environment on a recursive copy); a tiny portable copyTree is enough.
function copyTree(src, dst) {
  if (statSync(src).isDirectory()) {
    mkdirSync(dst, { recursive: true })
    for (const name of readdirSync(src)) copyTree(path.join(src, name), path.join(dst, name))
  } else {
    mkdirSync(path.dirname(dst), { recursive: true })
    copyFileSync(src, dst)
  }
}
function hashFinalRenders(project) {
  return Object.fromEntries(['hero_portrait', 'front', 'side', 'back', 'form_three_quarter'].map((v) => [v, sha256File(path.join(project, 'renders', `${v}.png`))]))
}

const tmpRoot = mkdtempSync(path.join(os.tmpdir(), 'cm-e2e-'))
const env = e2eEnv()
const keep = process.env.CHARACTER_MODELING_E2E_KEEP === '1'

test('character-modeling real e2e: build → QA review → gate(full) → idempotency → negatives → single-view', { timeout: 1500000 }, () => {
  process.stderr.write('[e2e] test started\n')
  assert.ok(OTHER_FACE && existsSync(OTHER_FACE), 'negative fixture other_face.jpg missing')

  // ── doctor ─────────────────────────────────────────────────────────────
  const doc = run(['doctor', '--json'], env)
  process.stderr.write(`[e2e] doctor finished status=${doc.status}\n`)
  assert.equal(doc.status, 0, `doctor must be green. stdout=${doc.stdout}\nstderr=${doc.stderr}`)
  assert.equal(doc.json.ok, true)
  assert.equal(doc.json.networkTouched, false)
  process.stderr.write('[e2e] doctor assertions passed\n')

  // ── main multi-view build ──────────────────────────────────────────────
  const main = path.join(tmpRoot, 'qingdai')
  mkdirSync(main, { recursive: true })
  copyTree(path.join(EXAMPLES, 'qingdai', 'character.json'), path.join(main, 'character.json'))
  copyTree(path.join(EXAMPLES, 'qingdai', 'refs'), path.join(main, 'refs'))
  process.stderr.write(`[e2e] copied example to ${main}; starting build\n`)

  let r = run(['build', main, '--json'], env)
  process.stderr.write(`[e2e] build finished status=${r.status}\n`)
  assert.equal(r.status, 0, `build must pass auto gate: ${r.stdout}\n${r.stderr}`)
  assert.equal(r.json.gate.passed, true)
  assert.equal(r.json.gate.evidence_level, 'partial', 'before visual review the honest evidence level is partial')
  assert.ok(r.json.gate.partial_reasons.includes('VISUAL_REVIEW_MISSING'))

  const gate0 = readJson(path.join(main, 'identity-gate.json'))
  assert.equal(gate0.passed, true)
  assert.equal(gate0.mode, 'multi')
  assert.equal(gate0.evidence_level, 'partial')
  assert.equal(gate0.identity_verified, 'construction-only')
  assert.deepEqual(gate0.thresholds, {
    construction_arcface_cosine: 0.8, construction_aligned_ssim: 0.55, sharpness_ratio: 0.5,
    landmark_nrmse: 0.1, face_det_score: 0.6, independent_arcface_cosine: 0.6,
    independent_aligned_ssim: 0.39, silhouette_front_iou: 0.88, texture_face_width_px: 250,
  })
  for (const v of ['hero_portrait', 'front', 'side', 'back', 'form_three_quarter']) {
    assert.ok(existsSync(path.join(main, 'renders', `${v}.png`)), `missing final render ${v}`)
    assert.ok(existsSync(path.join(main, 'renders', 'raw', `${v}.png`)), `missing raw render ${v}`)
  }
  assert.ok(!existsSync(path.join(main, 'renders', 'three_quarter.png')), 'no textured 3/4 may be shipped')
  assert.ok(!existsSync(path.join(main, 'renders', 'raw', 'three_quarter.png')), 'no textured 3/4 raw may be shipped')
  for (const f of ['renders/turnaround_sheet.png', 'renders/compare_reference.png', 'model/character.glb', 'model/character.blend', 'report.md', 'work/prepare.json', 'work/mesh.npz', 'work/mesh.json', 'work/render.json', 'work/gate-metrics.json']) {
    assert.ok(existsSync(path.join(main, f)), `missing artifact ${f}`)
    assert.ok(statSync(path.join(main, f)).size > 0, `empty artifact ${f}`)
  }
  const prepare = readJson(path.join(main, 'work', 'prepare.json'))
  assert.equal(prepare.mode, 'multi')
  assert.ok(prepare.texture_face_width_px >= 250, `texture_face_width_px=${prepare.texture_face_width_px}`)
  assert.equal(prepare.identity.source, 'closeup')
  assert.ok(prepare.identity_overlay.applied)
  assert.equal(prepare.warnings.length, 0)
  const render = readJson(path.join(main, 'work', 'render.json'))
  assert.equal(render.views.length, 5)
  assert.ok(render.reimport.triangles > 100000, `unexpected triangle count ${render.reimport.triangles}`)
  assert.equal(render.reimport.materials.length, 3)
  assert.equal(render.reimport.images.length, 3)
  assert.ok(render.glb.bytes > 1_000_000)
  const mesh = readJson(path.join(main, 'work', 'mesh.json'))
  assert.equal(mesh.watertight, true)
  assert.equal(mesh.winding_consistent, true)
  assert.equal(render.reimport.triangles, mesh.triangles, 'GLB reimport must match mesh.json')

  // review must never be written by build
  assert.ok(!existsSync(path.join(main, 'visual-review.json')), 'build must not write visual-review.json')
  // and the report must not claim full before review
  const report0 = readFileSync(path.join(main, 'report.md'), 'utf8')
  assert.ok(report0.includes('partial'))
  assert.ok(report0.includes('VISUAL_REVIEW_MISSING'))
  assert.ok(!report0.includes('D:\\') && !report0.includes('C:\\'))

  // ── QA review (mechanics witness) → gate full ──────────────────────────
  r = run(['review', main, '--reviewer', 'e2e-mechanics', '--status', 'pass', '--notes', 'automated e2e mechanics run; visual judgment is recorded separately by the named QA reviewer in examples/character-modeling/qingdai/visual-review.json'], env)
  assert.equal(r.status, 0, `${r.stdout}\n${r.stderr}`)
  const rv = readJson(path.join(main, 'visual-review.json'))
  assert.equal(rv.rubric_version, 1)
  assert.equal(rv.status, 'pass')
  assert.deepEqual(Object.keys(rv.views_sha256).sort(), ['back', 'form_three_quarter', 'front', 'hero_portrait', 'side'].sort())
  r = run(['gate', main, '--json'], env)
  assert.equal(r.status, 0, `${r.stdout}\n${r.stderr}`)
  assert.equal(r.json.gate.passed, true)
  assert.equal(r.json.gate.evidence_level, 'full')
  assert.equal(r.json.gate.identity_verified, 'full')
  const gateFull = readJson(path.join(main, 'identity-gate.json'))
  assert.equal(gateFull.evidence_level, 'full')
  assert.equal(gateFull.checks.construction.passed, true)
  assert.equal(gateFull.checks.construction.hero_portrait.metrics.arcface_cosine >= 0.80, true)
  assert.equal(gateFull.checks.construction.hero_portrait.metrics.aligned_ssim >= 0.55, true)
  assert.equal(gateFull.checks.construction.hero_portrait.metrics.sharpness_ratio >= 0.50, true)
  assert.equal(gateFull.checks.construction.hero_portrait.metrics.landmark_nrmse <= 0.10, true)
  assert.equal(gateFull.checks.construction.front.metrics.arcface_cosine >= 0.80, true)
  assert.equal(gateFull.checks.construction.front.metrics.aligned_ssim >= 0.55, true)
  assert.equal(gateFull.checks.construction.front.metrics.sharpness_ratio, null, 'front sharpness is not a gate metric')
  assert.equal(gateFull.checks.independent.status, 'pass')
  assert.equal(gateFull.checks.independent.metrics.arcface_cosine >= 0.60, true)
  assert.equal(gateFull.checks.independent.metrics.aligned_ssim >= 0.39, true)
  assert.equal(gateFull.checks.silhouette.metrics.front_iou >= 0.88, true)
  assert.equal(gateFull.checks.texture.metrics.texture_face_width_px >= 250, true)
  assert.equal(gateFull.checks.asset.passed, true)
  assert.equal(gateFull.checks.visual_review.status, 'pass')
  assert.deepEqual(gateFull.unverified_views, ['side', 'back', 'free-angle'])
  assert.ok(gateFull.verified_views.includes('hero_portrait') && gateFull.verified_views.includes('front'))
  assert.deepEqual(gateFull.failure_codes, [])
  assert.deepEqual(gateFull.partial_reasons, [])
  assert.equal(gateFull.identity_scope.includes('front-facing-face-only'), true)
  assert.ok(readFileSync(path.join(main, 'report.md'), 'utf8').includes('evidence_level: **full**'))

  // ── E-05: second build + visual-review hash binding ────────────────────
  const hashesBefore = hashFinalRenders(main)
  const rvBefore = readJson(path.join(main, 'visual-review.json'))
  r = run(['build', main, '--json'], env)
  assert.equal(r.status, 0, `second build must still pass automatic gate: ${r.stdout}\n${r.stderr}`)
  const hashesAfter = hashFinalRenders(main)
  const same = Object.keys(hashesBefore).every((k) => hashesBefore[k] === hashesAfter[k])
  const gate2 = readJson(path.join(main, 'identity-gate.json'))
  assert.equal(gate2.passed, true)
  if (same) {
    assert.equal(gate2.evidence_level, 'full', 'deterministic renders keep the old review valid')
    assert.equal(gate2.checks.visual_review.status, 'pass')
  } else {
    assert.equal(gate2.evidence_level, 'partial', 'changed render bytes must invalidate the old review')
    assert.ok(gate2.partial_reasons.includes('VISUAL_REVIEW_STALE'))
    assert.equal(readJson(path.join(main, 'visual-review.json')).views_sha256.hero_portrait, rvBefore.views_sha256.hero_portrait)
    r = run(['review', main, '--reviewer', 'e2e-mechanics', '--status', 'pass', '--notes', 're-reviewed after rebuild: automated e2e mechanics only; QA visual review is separate'], env)
    assert.equal(r.status, 0, `${r.stdout}\n${r.stderr}`)
    r = run(['gate', main, '--json'], env)
    assert.equal(r.status, 0)
    assert.equal(readJson(path.join(main, 'identity-gate.json')).evidence_level, 'full')
  }

  // ── E-06: different-person and wrong-view negatives ────────────────────
  const neg = path.join(tmpRoot, 'neg-other')
  copyTree(main, neg)
  copyFileSync(OTHER_FACE, path.join(neg, 'work', 'identity', 'anchor.png'))
  r = run(['gate', neg, '--json'], env)
  assert.equal(r.status, 4, `other-person anchor must fail gate: ${r.stdout}`)
  let negGate = readJson(path.join(neg, 'identity-gate.json'))
  assert.equal(negGate.passed, false)
  assert.equal(negGate.evidence_level, 'failed')
  assert.ok(negGate.failure_codes.includes('ARCFACE_LOW'), `expected ARCFACE_LOW, got ${negGate.failure_codes}`)
  // also replace the independent front reference with the other person → independent track must fail too
  copyFileSync(OTHER_FACE, path.join(neg, 'work', 'identity', 'front_reference.png'))
  r = run(['gate', neg, '--json'], env)
  assert.equal(r.status, 4, r.stdout)
  negGate = readJson(path.join(neg, 'identity-gate.json'))
  assert.ok(negGate.failure_codes.includes('ARCFACE_LOW'), `expected ARCFACE_LOW; got ${negGate.failure_codes}`)
  assert.ok(negGate.failure_codes.includes('INDEPENDENT_ARCFACE_LOW'), `expected INDEPENDENT_ARCFACE_LOW; got ${negGate.failure_codes}`)

  // wrong view: side-profile face crop as anchor (same person, wrong angle)
  const negSide = path.join(tmpRoot, 'neg-side')
  copyTree(main, negSide)
  const cropCode = [
    'from PIL import Image',
    `im=Image.open(${JSON.stringify(path.join(EXAMPLES, 'qingdai', 'refs', 'reference.png'))}).convert("RGB")`,
    `im.crop((690,30,890,170)).save(${JSON.stringify(path.join(negSide, 'work', 'identity', 'anchor.png'))})`,
  ].join('\n')
  const py = spawnSync(env.CHARACTER_MODELING_PYTHON || 'python', ['-c', cropCode], { encoding: 'utf8', env })
  assert.equal(py.status, 0, `side crop failed: ${py.stderr}`)
  r = run(['gate', negSide, '--json'], env)
  assert.equal(r.status, 4, `wrong-view anchor must fail gate: ${r.stdout}`)
  negGate = readJson(path.join(negSide, 'identity-gate.json'))
  assert.ok(negGate.failure_codes.includes('ARCFACE_LOW') || negGate.failure_codes.includes('FACE_NOT_DETECTED'), `expected anchor failure, got ${negGate.failure_codes}`)
  if (negGate.checks?.construction?.hero_portrait?.metrics?.arcface_cosine != null) {
    assert.ok(negGate.checks.construction.hero_portrait.metrics.arcface_cosine < 0.60, 'side-view anchor cosine must be far below 0.60')
  }

  // ── project lock ───────────────────────────────────────────────────────
  const lockFile = path.join(main, '.character-modeling.lock')
  writeFileSync(lockFile, JSON.stringify({ pid: 999999, at: new Date().toISOString() }))
  r = run(['gate', main, '--json'], env)
  assert.equal(r.status, 2)
  assert.equal(r.json.code, 'PROJECT_BUSY')
  rmSync(lockFile, { force: true })

  // ── E-07: single-view fixture (closeup as the only front image) ────────
  const single = path.join(tmpRoot, 'single-closeup')
  mkdirSync(single, { recursive: true })
  copyTree(path.join(EXAMPLES, 'single-closeup', 'character.json'), path.join(single, 'character.json'))
  copyTree(path.join(EXAMPLES, 'single-closeup', 'refs'), path.join(single, 'refs'))
  r = run(['build', single, '--json'], env)
  assert.equal(r.status, 0, `single-view build should pass automatic construction gate as partial: ${r.stdout}\n${r.stderr.slice(-2000)}`)
  assert.equal(r.json.gate.passed, true)
  assert.equal(r.json.gate.evidence_level, 'partial')
  const sg = readJson(path.join(single, 'identity-gate.json'))
  assert.equal(sg.mode, 'single')
  assert.equal(sg.identity_verified, 'construction-only')
  assert.ok(sg.partial_reasons.includes('NO_CLOSEUP'))
  assert.ok(sg.partial_reasons.includes('FRONT_REF_MISSING'))
  assert.equal(sg.checks.independent.status, 'unavailable')
  assert.equal(sg.checks.construction.passed, true)
  assert.ok(!existsSync(path.join(single, 'renders', 'three_quarter.png')))
  const singleReport = readFileSync(path.join(single, 'report.md'), 'utf8')
  assert.ok(singleReport.includes('partial'))
  assert.ok(!singleReport.includes('evidence_level: **full**'))

  // ── E-07b: given full-body front-only sheet is honestly low-res, not partial-pass ──
  const lowres = path.join(tmpRoot, 'front-only-sheet')
  mkdirSync(lowres, { recursive: true })
  copyTree(path.join(EXAMPLES, 'qingdai', 'refs'), path.join(lowres, 'refs'))
  writeFileSync(path.join(lowres, 'character.json'), JSON.stringify({
    version: 1, slug: 'front-only-sheet', name: 'Front only', height_cm: 168,
    views: { front: { image: 'refs/reference.png', box: [495, 8, 700, 816], clip: [[495, 0], [700, 0], [700, 816], [540, 816], [540, 550], [495, 550]] } },
  }, null, 2))
  r = run(['build', lowres, '--json'], env)
  assert.equal(r.status, 4, `front-only full-body sheet should fail LOW_RES_ANCHOR honestly: ${r.stdout}`)
  assert.ok(r.json.gate.failure_codes.includes('LOW_RES_ANCHOR'), `got ${r.json.gate.failure_codes}`)
  assert.ok(!readFileSync(path.join(lowres, 'report.md'), 'utf8').includes('evidence_level: **full**'))

  console.log(`[e2e] PASS (renders deterministic across rebuild: ${same}); tmp=${tmpRoot}`)
  if (!keep) rmSync(tmpRoot, { recursive: true, force: true })
})
