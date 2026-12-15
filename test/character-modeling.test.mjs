// SPDX-License-Identifier: MIT
// Node-side contract tests for character-modeling. No Blender / models needed.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, existsSync, rmSync, copyFileSync, readdirSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import {
  DEFAULT_THRESHOLDS, CALIBRATION_VERSION, DEFAULT_VIEWS, CMError,
  validateManifest, parseManifest, applyThresholdOverrides, applyGate,
  evaluateVisualReview, renderReport, sha256File, parseArgv, exitCodeFor,
  computeMode,
} from '../lib/character-modeling.mjs'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const CLI = path.join(ROOT, 'lib', 'character-modeling.mjs')
const tinyPng = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII=', 'base64')

function tmp(prefix = 'cm-test-') {
  return mkdtempSync(path.join(os.tmpdir(), prefix))
}

function manifestObj(overrides = {}) {
  return {
    version: 1, slug: 'demo', name: 'Demo', height_cm: 168,
    views: {
      closeup: { image: 'ref.png', box: [0, 0, 500, 700] },
      front: { image: 'ref.png', box: [500, 0, 700, 800], clip: [[500, 0], [700, 0], [700, 800], [500, 800]] },
      side: { image: 'ref.png', box: [700, 0, 900, 800], facing: 'left' },
      back: { image: 'ref.png', box: [900, 0, 1080, 800] },
    },
    ...overrides,
  }
}

function idealMetrics(over = {}) {
  const base = {
    anchor: { face_detected: true, face_width_px: 293.4, source: 'closeup' },
    front_reference: { available: true, face_detected: true, det_score: 0.849 },
    texture_face_width_px: 276.4,
    views: {
      hero_portrait: { face_detected: true, det_score: 0.807, arcface_cosine: 0.944, aligned_ssim: 0.680, sharpness_ratio: 0.594, landmark_nrmse: 0.030 },
      front: { face_detected: true, det_score: 0.866, arcface_cosine: 0.928, aligned_ssim: 0.649, sharpness_ratio: null, landmark_nrmse: 0.033 },
      side: { face_detected: true, det_score: 0.8, arcface_cosine: 0.26, aligned_ssim: 0.22, informational: true },
      back: { face_detected: false, informational: true },
      form_three_quarter: { face_detected: false, informational: true },
    },
    independent: { available: true, face_detected: true, arcface_cosine: 0.659, aligned_ssim: 0.443, det_score: 0.866, front_ref_det_score: 0.849 },
    silhouette: { front_iou: 0.926, side_iou: 0.967, back_iou: 0.893 },
    asset: { ok: true, glb_exists: true, blend_exists: true, glb_bytes: 1000, blend_bytes: 2000, reimport: { meshes: 1, triangles: 120000, materials: ['CM_front'], images: ['atlas_front'] } },
  }
  return { ...base, ...over }
}

function idealEvidence(over = {}) {
  return {
    mode: 'multi', hasCloseup: true, hasSide: true, hasBack: true,
    anchorSource: 'closeup', textureFaceWidthPx: 276.4,
    visualReview: { status: 'pass', reviewer: 'qa', reviewed_at: '2026-12-15T00:00:00.000Z' },
    ...over,
  }
}

function cli(args, { env = {}, cwd = ROOT } = {}) {
  const r = spawnSync(process.execPath, [CLI, ...args], { encoding: 'utf8', cwd, env: { ...process.env, ...env }, timeout: 120000, windowsHide: true })
  return { status: r.status, stdout: r.stdout || '', stderr: r.stderr || '' }
}

test('manifest: valid three-view manifest, mode, clip, and extras warning', () => {
  const out = validateManifest(manifestObj({ extras: [{ image: 'pose.png', role: 'action' }] }))
  assert.equal(out.mode, 'multi')
  assert.equal(out.manifest.views.front.box.length, 4)
  assert.equal(out.manifest.views.side.facing, 'left')
  assert.ok(out.warnings.some((w) => w.includes('UNUSED_EXTRA')))
  assert.equal(out.thresholds.construction_arcface_cosine, 0.80)
  assert.deepEqual(out.strict_overrides, [])
})

test('manifest: single / front-side / front-back modes', () => {
  assert.equal(computeMode({ front: {} }), 'single')
  assert.equal(computeMode({ front: {}, side: {} }), 'front-side')
  assert.equal(computeMode({ front: {}, back: {} }), 'front-back')
  assert.equal(computeMode({ front: {}, side: {}, back: {} }), 'multi')
})

test('manifest: missing front, bad boxes, bad clip, bad facing, bad height', () => {
  assert.throws(() => validateManifest({ views: { side: { image: 'x.png' } } }), (e) => e.code === 'NO_FRONT_VIEW')
  assert.throws(() => validateManifest({ views: { front: { image: 'x.png', box: [0, 0, 0, 10] } } }), (e) => e.code === 'BAD_BOX')
  assert.throws(() => validateManifest({ views: { front: { image: 'x.png', box: [0, 0, 10] } } }), (e) => e.code === 'BAD_BOX')
  assert.throws(() => validateManifest({ views: { front: { image: 'x.png', clip: [[0, 0], [1, 1]] } } }), (e) => e.code === 'BAD_MANIFEST')
  assert.throws(() => validateManifest({ views: { front: { image: 'x.png', facing: 'up' } } }), (e) => e.code === 'BAD_MANIFEST')
  assert.throws(() => validateManifest({ height_cm: 400, views: { front: { image: 'x.png' } } }), (e) => e.code === 'BAD_MANIFEST')
  assert.throws(() => validateManifest({ views: { front: { image: 'x.png' }, top: { image: 'x.png' } } }), (e) => e.code === 'BAD_MANIFEST')
})

test('manifest: external ../ refs resolve against manifest dir; parseManifest checks files', () => {
  const dir = tmp()
  try {
    const proj = path.join(dir, 'proj')
    mkdirSync(proj, { recursive: true })
    writeFileSync(path.join(dir, 'outside.png'), tinyPng)
    const mp = path.join(proj, 'character.json')
    writeFileSync(mp, JSON.stringify({ views: { front: { image: '../outside.png' } } }))
    const parsed = parseManifest(mp)
    assert.equal(parsed.manifest.views.front.resolved_image, path.join(dir, 'outside.png'))
    assert.equal(parsed.mode, 'single')
    assert.equal(parsed.projectDir, proj)
    writeFileSync(mp, JSON.stringify({ views: { front: { image: './nope.png' } } }))
    assert.throws(() => parseManifest(mp), (e) => e.code === 'MISSING_IMAGE')
    writeFileSync(mp, '{broken')
    assert.throws(() => parseManifest(mp), (e) => e.code === 'BAD_MANIFEST')
  } finally { rmSync(dir, { recursive: true, force: true }) }
})

test('thresholds: overrides may only tighten, valid override applied', () => {
  const a = applyThresholdOverrides({ construction_arcface_cosine: 0.90, landmark_nrmse: 0.05, texture_face_width_px: 300 })
  assert.equal(a.thresholds.construction_arcface_cosine, 0.90)
  assert.equal(a.thresholds.landmark_nrmse, 0.05)
  assert.deepEqual(a.strict_overrides.sort(), ['construction_arcface_cosine', 'landmark_nrmse', 'texture_face_width_px'].sort())
  assert.throws(() => applyThresholdOverrides({ construction_arcface_cosine: 0.70 }), (e) => e.code === 'BAD_GATE_OVERRIDE')
  assert.throws(() => applyThresholdOverrides({ landmark_nrmse: 0.20 }), (e) => e.code === 'BAD_GATE_OVERRIDE')
  assert.throws(() => applyThresholdOverrides({ silhouette_front_iou: 0 }), (e) => e.code === 'BAD_GATE_OVERRIDE')
  assert.throws(() => applyThresholdOverrides({ nope: 1 }), (e) => e.code === 'BAD_GATE_OVERRIDE')
  assert.throws(() => applyThresholdOverrides({ construction_arcface_cosine: NaN }), (e) => e.code === 'BAD_GATE_OVERRIDE')
})

test('gate: ideal metrics + fresh visual review => passed / full', () => {
  const g = applyGate(idealMetrics(), DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, true)
  assert.equal(g.evidence_level, 'full')
  assert.equal(g.identity_verified, 'full')
  assert.equal(g.mode, 'multi')
  assert.deepEqual(g.failure_codes, [])
  assert.deepEqual(g.partial_reasons, [])
  assert.ok(g.unverified_views.includes('side') && g.unverified_views.includes('back') && g.unverified_views.includes('free-angle'))
  assert.ok(g.verified_views.includes('hero_portrait') && g.verified_views.includes('front'))
  assert.equal(g.calibration_version, CALIBRATION_VERSION)
  assert.equal(g.checks.construction.passed, true)
  assert.equal(g.checks.independent.status, 'pass')
  assert.equal(g.checks.visual_review.status, 'pass')
})

test('gate: construction failures carry precise reasons', () => {
  const weak = (mut) => { const m = idealMetrics(); mut(m.views.hero_portrait, m.views.front, m); return applyGate(m, DEFAULT_THRESHOLDS, idealEvidence()) }
  let g = weak((h) => { h.arcface_cosine = 0.45 })
  assert.equal(g.passed, false); assert.equal(g.evidence_level, 'failed'); assert.ok(g.failure_codes.includes('ARCFACE_LOW'))
  g = weak((h) => { h.aligned_ssim = 0.30 })
  assert.ok(g.failure_codes.includes('SSIM_LOW'))
  g = weak((h) => { h.sharpness_ratio = 0.20 })
  assert.ok(g.failure_codes.includes('SHARPNESS_LOW'))
  g = weak((h) => { h.landmark_nrmse = 0.30 })
  assert.ok(g.failure_codes.includes('LANDMARK_HIGH'))
  g = weak((h) => { h.det_score = 0.30 })
  assert.ok(g.failure_codes.includes('FACE_DET_LOW'))
  g = weak((h) => { h.face_detected = false })
  assert.ok(g.failure_codes.includes('FACE_NOT_DETECTED'))
  g = weak((h, f) => { f.arcface_cosine = 0.50 })
  assert.ok(g.failure_codes.includes('ARCFACE_LOW'))
})

test('gate: missing / NaN metrics never pass', () => {
  let m = idealMetrics(); delete m.views.hero_portrait.arcface_cosine
  let g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, false); assert.ok(g.failure_codes.some((c) => c === 'METRIC_MISSING'))
  m = idealMetrics(); m.views.hero_portrait.aligned_ssim = NaN
  g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, false)
  g = applyGate(null, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, false); assert.ok(g.failure_codes.includes('METRIC_MISSING'))
})

test('gate: independent track unavailable => partial; low => failed', () => {
  let m = idealMetrics(); m.independent = { available: false }
  let g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, true); assert.equal(g.evidence_level, 'partial'); assert.equal(g.identity_verified, 'construction-only')
  assert.ok(g.partial_reasons.includes('FRONT_REF_MISSING'))
  m = idealMetrics(); m.independent.arcface_cosine = 0.40
  g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, false); assert.ok(g.failure_codes.includes('INDEPENDENT_ARCFACE_LOW'))
  m = idealMetrics(); m.independent.aligned_ssim = 0.25
  g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.ok(g.failure_codes.includes('INDEPENDENT_SSIM_LOW'))
})

test('gate: silhouette / texture / asset failures', () => {
  let m = idealMetrics(); m.silhouette.front_iou = 0.80
  let g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.ok(g.failure_codes.includes('SILHOUETTE_LOW'))
  m = idealMetrics(); m.texture_face_width_px = 120
  g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.ok(g.failure_codes.includes('LOW_RES_FACE')); assert.equal(g.passed, false)
  m = idealMetrics(); m.asset.ok = false
  g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.ok(g.failure_codes.includes('ASSET_INVALID'))
})

test('gate: asset integrity is fail-closed (reimport counts + render hashes)', () => {
  let m = idealMetrics(); m.asset.reimport.triangles = 12
  let g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, false); assert.ok(g.failure_codes.includes('ASSET_INVALID'))
  m = idealMetrics(); m.asset.reimport.materials = []
  g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, false); assert.ok(g.failure_codes.includes('ASSET_INVALID'))
  m = idealMetrics(); m.asset.glb_sha256_match = false
  g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, false); assert.ok(g.failure_codes.includes('ASSET_INVALID'))
  m = idealMetrics(); delete m.asset.reimport
  g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, false); assert.ok(g.failure_codes.includes('ASSET_INVALID'))
})

test('gate: visual review missing/stale => partial; fresh fail => failed', () => {
  let g = applyGate(idealMetrics(), DEFAULT_THRESHOLDS, idealEvidence({ visualReview: { status: 'missing' } }))
  assert.equal(g.passed, true); assert.equal(g.evidence_level, 'partial'); assert.ok(g.partial_reasons.includes('VISUAL_REVIEW_MISSING'))
  g = applyGate(idealMetrics(), DEFAULT_THRESHOLDS, idealEvidence({ visualReview: { status: 'stale', stale_views: ['front'] } }))
  assert.equal(g.evidence_level, 'partial'); assert.ok(g.partial_reasons.includes('VISUAL_REVIEW_STALE'))
  g = applyGate(idealMetrics(), DEFAULT_THRESHOLDS, idealEvidence({ visualReview: { status: 'fail', reviewer: 'qa' } }))
  assert.equal(g.passed, false); assert.equal(g.evidence_level, 'failed'); assert.ok(g.failure_codes.includes('VISUAL_REVIEW_FAIL'))
})

test('gate: single view / anchor front / incomplete views cannot be full', () => {
  let g = applyGate(idealMetrics({ anchor: { face_detected: true, face_width_px: 293, source: 'front' } }), DEFAULT_THRESHOLDS, idealEvidence({ anchorSource: 'front' }))
  assert.equal(g.passed, true); assert.equal(g.evidence_level, 'partial')
  g = applyGate(idealMetrics(), DEFAULT_THRESHOLDS, idealEvidence({ mode: 'single', hasCloseup: false, hasSide: false, hasBack: false, anchorSource: 'front' }))
  assert.equal(g.evidence_level, 'partial')
  g = applyGate(idealMetrics(), DEFAULT_THRESHOLDS, idealEvidence({ hasBack: false, mode: 'front-side' }))
  assert.equal(g.evidence_level, 'partial')
  g = applyGate(idealMetrics(), DEFAULT_THRESHOLDS, idealEvidence({ hasSide: false, mode: 'front-back' }))
  assert.equal(g.evidence_level, 'partial')
})

test('gate: exact thresholds pass (>= for higher, <= for nrmse); low anchor fails', () => {
  const m = idealMetrics()
  m.views.hero_portrait.arcface_cosine = DEFAULT_THRESHOLDS.construction_arcface_cosine
  m.views.hero_portrait.aligned_ssim = DEFAULT_THRESHOLDS.construction_aligned_ssim
  m.views.hero_portrait.sharpness_ratio = DEFAULT_THRESHOLDS.sharpness_ratio
  m.views.hero_portrait.landmark_nrmse = DEFAULT_THRESHOLDS.landmark_nrmse
  m.views.hero_portrait.det_score = DEFAULT_THRESHOLDS.face_det_score
  const g = applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, true)
  const low = idealMetrics(); low.anchor.face_width_px = 40
  const g2 = applyGate(low, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g2.passed, false); assert.ok(g2.failure_codes.includes('LOW_RES_ANCHOR'))
})

test('gate: face-width boundary matrix (anchor 63/64/127/128, texture 249/250)', () => {
  const mk = (anchorW, texW) => {
    const m = idealMetrics()
    m.anchor.face_width_px = anchorW
    m.texture_face_width_px = texW
    return applyGate(m, DEFAULT_THRESHOLDS, idealEvidence())
  }
  let g = mk(63, 276)
  assert.equal(g.passed, false); assert.equal(g.evidence_level, 'failed'); assert.ok(g.failure_codes.includes('LOW_RES_ANCHOR'))
  for (const w of [64, 127]) {
    g = mk(w, 276)
    assert.equal(g.passed, true, `anchor ${w} should pass automatic checks`)
    assert.equal(g.evidence_level, 'partial', `anchor ${w} must not allow full`)
    assert.equal(g.identity_verified, 'construction-only')
  }
  g = mk(128, 276)
  assert.equal(g.evidence_level, 'full')
  g = mk(293, 249)
  assert.equal(g.passed, false); assert.ok(g.failure_codes.includes('LOW_RES_FACE'))
  g = mk(293, 250)
  assert.equal(g.evidence_level, 'full')
  // front sharpness is not checked; null or tiny values must not fail front.
  let m = idealMetrics(); m.views.front.sharpness_ratio = null
  assert.equal(applyGate(m, DEFAULT_THRESHOLDS, idealEvidence()).passed, true)
  m = idealMetrics(); m.views.front.sharpness_ratio = 0.097
  assert.equal(applyGate(m, DEFAULT_THRESHOLDS, idealEvidence()).passed, true)
})

test('gate-metrics contract: frozen producer fixture round-trips through applyGate', () => {
  const sample = JSON.parse(readFileSync(path.join(ROOT, 'test', 'fixtures', 'character-modeling', 'gate-metrics.sample.json'), 'utf8'))
  for (const k of ['anchor', 'front_reference', 'texture_face_width_px', 'views', 'independent', 'silhouette', 'asset']) assert.ok(k in sample, `sample missing ${k}`)
  for (const k of ['hero_portrait', 'front', 'side', 'back', 'form_three_quarter']) assert.ok(k in sample.views, `sample.views missing ${k}`)
  for (const k of ['face_detected', 'det_score', 'arcface_cosine', 'aligned_ssim', 'sharpness_ratio', 'landmark_nrmse']) assert.ok(k in sample.views.hero_portrait, `hero missing ${k}`)
  for (const k of ['available', 'face_detected', 'arcface_cosine', 'aligned_ssim', 'det_score']) assert.ok(k in sample.independent, `independent missing ${k}`)
  for (const k of ['ok', 'glb_exists', 'glb_bytes', 'blend_exists', 'blend_bytes', 'reimport']) assert.ok(k in sample.asset, `asset missing ${k}`)
  const g = applyGate(sample, DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(g.passed, true)
  assert.equal(g.evidence_level, 'full')
  assert.ok(g.checks.construction.hero_portrait.metrics.arcface_cosine > 0.9)
  assert.ok(g.checks.independent.metrics.arcface_cosine > 0.6)
})

test('gate: tightening overrides applied; reasons empty implies passed (except partial)', () => {
  const g = applyGate(idealMetrics(), { ...DEFAULT_THRESHOLDS, construction_arcface_cosine: 0.97 }, idealEvidence({ strict_overrides: ['construction_arcface_cosine'] }))
  assert.equal(g.passed, false); assert.ok(g.failure_codes.includes('ARCFACE_LOW'))
  assert.deepEqual(g.strict_overrides, ['construction_arcface_cosine'])
  const ok = applyGate(idealMetrics(), DEFAULT_THRESHOLDS, idealEvidence())
  assert.equal(ok.reasons.length, 0); assert.equal(ok.passed, true)
  const fail = applyGate(idealMetrics({ texture_face_width_px: 10 }), DEFAULT_THRESHOLDS, idealEvidence())
  assert.ok(fail.reasons.length > 0); assert.equal(fail.passed, false)
})

test('visual-review binding: fresh pass, stale on render change, fail, missing', () => {
  const dir = tmp()
  try {
    mkdirSync(path.join(dir, 'renders'), { recursive: true })
    const hashes = {}
    for (const v of ['hero_portrait', 'front', 'side', 'back', 'form_three_quarter']) {
      writeFileSync(path.join(dir, 'renders', `${v}.png`), Buffer.from(`render-${v}-v1`))
      hashes[v] = sha256File(path.join(dir, 'renders', `${v}.png`))
    }
    assert.equal(evaluateVisualReview(dir).status, 'missing')
    writeFileSync(path.join(dir, 'visual-review.json'), JSON.stringify({ reviewer: 'qa', reviewed_at: '2026-12-15T00:00:00.000Z', rubric_version: 1, status: 'pass', notes: 'ok', views_sha256: hashes }))
    assert.equal(evaluateVisualReview(dir).status, 'pass')
    writeFileSync(path.join(dir, 'renders', 'hero_portrait.png'), Buffer.from('tampered'))
    const stale = evaluateVisualReview(dir)
    assert.equal(stale.status, 'stale'); assert.deepEqual(stale.stale_views, ['hero_portrait'])
    writeFileSync(path.join(dir, 'renders', 'hero_portrait.png'), Buffer.from('render-hero_portrait-v1'))
    writeFileSync(path.join(dir, 'visual-review.json'), JSON.stringify({ reviewer: 'qa', reviewed_at: '2026-12-15T00:00:00.000Z', rubric_version: 1, status: 'fail', notes: 'bad', views_sha256: hashes }))
    assert.equal(evaluateVisualReview(dir).status, 'fail')
    writeFileSync(path.join(dir, 'visual-review.json'), JSON.stringify({ reviewer: '', status: 'pass', views_sha256: hashes }))
    assert.equal(evaluateVisualReview(dir).status, 'stale')
  } finally { rmSync(dir, { recursive: true, force: true }) }
})

test('report: includes verdict, dual tracks, artifacts, limitations; no absolute paths', () => {
  const gate = applyGate(idealMetrics(), DEFAULT_THRESHOLDS, idealEvidence())
  gate.generated_at = '2026-12-15T00:00:00.000Z'
  const report = renderReport({ gate, prepare: { mode: 'multi', slug: 'demo', warnings: [] }, manifest: { name: 'Demo' }, render: { reimport: { triangles: 1000 } }, projectLabel: 'qingdai' })
  for (const s of ['evidence_level: **full**', 'identity_verified: **full**', '双轨门禁指标', '特写贴回', 'independent', 'form_three_quarter', '自由角度', '不是生产级拓扑', '复跑']) assert.ok(report.includes(s), `missing ${s}`)
  assert.ok(!report.includes('D:\\') && !report.includes('C:\\'))
  const partialGate = applyGate(idealMetrics(), DEFAULT_THRESHOLDS, idealEvidence({ visualReview: { status: 'missing' } }))
  const partial = renderReport({ gate: partialGate, manifest: { name: 'Demo' }, projectLabel: 'p' })
  assert.ok(partial.includes('partial'))
  assert.ok(partial.includes('VISUAL_REVIEW_MISSING'))
})

test('CLI: help, unknown command, bad args, init, doctor JSON shape', () => {
  let r = cli(['--help'])
  assert.equal(r.status, 0); assert.ok(r.stdout.includes('Usage:')); assert.ok(r.stdout.includes('character-modeling'))
  r = cli(['nope', '--json'])
  assert.equal(r.status, 2); const e = JSON.parse(r.stdout); assert.equal(e.code, 'UNKNOWN_COMMAND')
  r = cli(['init', '--json'])
  assert.equal(r.status, 2); assert.equal(JSON.parse(r.stdout).code, 'BAD_ARGS')
  const dir = tmp()
  try {
    const img = path.join(dir, 'face photo.png'); writeFileSync(img, tinyPng)
    const proj = path.join(dir, 'my project')
    r = cli(['init', proj, '--image', img, '--name', '测试', '--json'])
    assert.equal(r.status, 0, r.stderr); const j = JSON.parse(r.stdout); assert.equal(j.ok, true)
    assert.ok(existsSync(path.join(proj, 'character.json')))
    const m = JSON.parse(readFileSync(path.join(proj, 'character.json'), 'utf8'))
    assert.equal(m.views.front.image, 'refs/reference.png')
    r = cli(['init', proj, '--image', img, '--json'])
    assert.equal(r.status, 2); assert.equal(JSON.parse(r.stdout).code, 'BAD_ARGS')
    // init --force overwrites the manifest (and only the manifest)
    r = cli(['init', proj, '--image', img, '--name', '覆盖', '--force', '--json'])
    assert.equal(r.status, 0, r.stderr)
    assert.equal(JSON.parse(readFileSync(path.join(proj, 'character.json'), 'utf8')).name, '覆盖')
    // explicit bad --blender must be authoritative (no silent auto fallback)
    const missingBlender = path.join(dir, 'no-blender.exe')
    r = cli(['doctor', '--blender', missingBlender, '--json'])
    assert.equal(r.status, 3, r.stderr)
    const db = JSON.parse(r.stdout)
    assert.equal(db.blender.ok, false)
    assert.ok(db.missing.includes('blender'), `missing=${db.missing}`)
    assert.ok(db.fixes.some((x) => x.includes('Blender')))
    // explicit --python is authoritative too (no silent fallback)
    r = cli(['doctor', '--python', path.join(dir, 'no-python.exe'), '--json'])
    assert.equal(r.status, 3, r.stderr)
    const dp = JSON.parse(r.stdout)
    assert.equal(dp.python.ok, false)
    assert.ok(dp.missing.includes('python'), `missing=${dp.missing}`)
    // build must stop before any work/ artifact when the explicitly requested Blender is broken
    if (db.models.ok && db.python.ok) {
      r = cli(['build', proj, '--blender', missingBlender, '--json'])
      assert.equal(r.status, 3, r.stderr)
      assert.equal(JSON.parse(r.stdout).code, 'BLENDER_MISSING')
      assert.ok(!existsSync(path.join(proj, 'work')), 'build must not create work/ before doctor is green')
    }
    // doctor: force an empty models root -> must report missing (exit 3) and never network
    const emptyModels = path.join(dir, 'empty-models'); mkdirSync(emptyModels)
    r = cli(['doctor', '--models-root', emptyModels, '--json'], { env: { CHARACTER_MODELING_BLENDER: path.join(dir, 'no-blender.exe') } })
    assert.equal(r.status, 3, r.stderr)
    const d = JSON.parse(r.stdout)
    assert.equal(d.networkTouched, false)
    assert.equal(d.models.ok, false)
    for (const k of ['node', 'python', 'blender', 'models', 'missing', 'fixes', 'ok']) assert.ok(k in d, `doctor missing ${k}`)
    assert.ok(d.missing.includes('model:u2net'))
  } finally { rmSync(dir, { recursive: true, force: true }) }
})

test('CLI: review requires fresh final renders + reviewer/notes; stale/partial flow at CLI boundary is covered by e2e', () => {
  const dir = tmp()
  try {
    let r = cli(['review', dir, '--json'])
    assert.equal(r.status, 2); assert.equal(JSON.parse(r.stdout).code, 'REVIEW_ARGS')
    mkdirSync(path.join(dir, 'renders'), { recursive: true })
    for (const v of ['hero_portrait', 'front', 'side', 'back']) writeFileSync(path.join(dir, 'renders', `${v}.png`), Buffer.from(v))
    r = cli(['review', dir, '--reviewer', 'qa', '--status', 'pass', '--notes', 'looked', '--json'])
    assert.equal(r.status, 2); assert.equal(JSON.parse(r.stdout).code, 'MISSING_ARTIFACT') // clay form missing
    writeFileSync(path.join(dir, 'renders', 'form_three_quarter.png'), Buffer.from('clay'))
    r = cli(['review', dir, '--reviewer', 'qa', '--status', 'pass', '--notes', 'looked', '--json'])
    assert.equal(r.status, 0, r.stderr)
    const rv = JSON.parse(readFileSync(path.join(dir, 'visual-review.json'), 'utf8'))
    assert.equal(rv.rubric_version, 1); assert.equal(rv.reviewer, 'qa'); assert.equal(Object.keys(rv.views_sha256).length, 5)
  } finally { rmSync(dir, { recursive: true, force: true }) }
})

test('exit code map and arg parsing', () => {
  assert.equal(exitCodeFor('GATE_FAILED'), 4)
  assert.equal(exitCodeFor('MODELS_MISSING'), 3)
  assert.equal(exitCodeFor('BAD_BOX'), 2)
  assert.equal(exitCodeFor('MISSING_ARTIFACT'), 2)
  assert.equal(exitCodeFor('OVERLAY_MISALIGNED'), 2)
  assert.equal(exitCodeFor('LOW_RES_ANCHOR'), 5) // verdict code only; real gate failure uses GATE_FAILED=4
  assert.equal(exitCodeFor('EMPTY_HULL'), 5)
  const a = parseArgv(['build', 'proj', '--json', '--samples', '32', '--models-root=C:/x'])
  assert.equal(a.command, 'build'); assert.deepEqual(a.positional, ['proj']); assert.equal(a.flags.samples, '32'); assert.equal(a.flags.json, true)
  assert.throws(() => parseArgv(['build', '--samples']), (e) => e.code === 'BAD_ARGS')
  // prototype-pollution style keys are unknown overrides, not inherited values
  for (const k of ['constructor', '__proto__', 'toString']) {
    assert.throws(() => applyThresholdOverrides(JSON.parse(`{"${k}": 0.99}`)), (e) => e.code === 'BAD_GATE_OVERRIDE')
  }
})

test('docs contract: SKILL.md + references exist; no paid API / no auto-download in skill docs', () => {
  const skill = path.join(ROOT, 'skills', 'character-modeling', 'SKILL.md')
  assert.ok(existsSync(skill), 'SKILL.md exists')
  const text = readFileSync(skill, 'utf8')
  assert.match(text, /^---\r?\nname: character-modeling\r?\ndescription: .+/m)
  assert.ok(text.includes('本地'))
  assert.ok(text.includes('不')) // disclaimers
  for (const f of ['input-layout.md', 'identity-gate.md', 'local-setup.md', 'prior-art.md']) assert.ok(existsSync(path.join(ROOT, 'skills', 'character-modeling', 'references', f)), `missing reference ${f}`)
  assert.ok(existsSync(path.join(ROOT, 'lib', 'character-modeling', 'requirements.txt')))
  assert.ok(!existsSync(path.join(ROOT, 'skills', 'character-modeling', 'requirements.txt')), 'requirements must live under lib, not skills (TA-07)')
  assert.ok(existsSync(path.join(ROOT, 'lib', 'character-modeling', 'render_blender.py')))
  assert.ok(existsSync(path.join(ROOT, 'lib', 'character-modeling', 'face_gate.py')))
  assert.ok(existsSync(path.join(ROOT, 'lib', 'character-modeling', 'compose.py')))
})

test('privacy/network static contract: runtime has no network/client code or credential access', () => {
  const mjs = readFileSync(path.join(ROOT, 'lib', 'character-modeling.mjs'), 'utf8')
  assert.ok(!/\bfetch\s*\(/.test(mjs), 'runtime must not call fetch')
  assert.ok(!/from ['"]node:https?['"]|require\(['"]https?['"]\)/.test(mjs), 'runtime must not import http(s)')
  assert.ok(!/credentials(?:\.ya?ml)?|process\.env\.[A-Z_]*(?:KEY|TOKEN|SECRET)/.test(mjs), 'must not read credentials/API keys')
  const lib = path.join(ROOT, 'lib', 'character-modeling')
  for (const name of readdirSync(lib).filter((n) => n.endsWith('.py'))) {
    const src = readFileSync(path.join(lib, name), 'utf8')
    if (name === 'setup_models.py') {
      assert.ok(src.includes('urllib.request'), 'setup is the explicit network exception')
      assert.ok(src.includes('sha256'), 'setup verifies downloaded weights')
      continue
    }
    assert.ok(!/^\s*(?:import|from)\s+(?:urllib|requests|socket|http\.client|httpx|aiohttp)\b/m.test(src), `${name} must not import network modules`)
    assert.ok(!/\b(?:urlopen|requests\.(?:get|post)|socket\.socket)\s*\(/.test(src), `${name} must not call network APIs`)
  }
})
