#!/usr/bin/env node
// SPDX-License-Identifier: MIT
// character-modeling — local identity-locked character modelling engine.
//
// Node owns the contract: manifest validation, threshold policy, evidence
// levels, visual-review binding, orchestration, report and CLI exit codes.
// Heavy lifting is local Python (prepare/mesh/gate/compose) and Blender
// (render/export). No paid API is used and build/gate never touch the network.

import { createHash } from 'node:crypto'
import {
  existsSync, readFileSync, writeFileSync, mkdirSync, copyFileSync, statSync,
  readdirSync, openSync, closeSync, unlinkSync, rmSync,
} from 'node:fs'
import { spawnSync } from 'node:child_process'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const CALIBRATION_VERSION = 'v0.3.1'
export const PKG_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
export const LIB_DIR = path.join(PKG_ROOT, 'lib', 'character-modeling')
export const SKILL_DIR = path.join(PKG_ROOT, 'skills', 'character-modeling')
export const DEFAULT_VIEWS = ['hero_portrait', 'front', 'side', 'back', 'form_three_quarter']
export const FINAL_RENDER_KEYS = ['hero_portrait', 'front', 'side', 'back', 'form_three_quarter']
export const UNVERIFIED_VIEWS = ['side', 'back', 'free-angle']
export const IDENTITY_SCOPE = 'front-facing-face-only; ArcFace/SSIM cannot verify profile/back/free-angle'
export const BASELINE = { cross_view_cosine: 0.6579, cross_view_ssim: 0.435 }

export const DEFAULT_THRESHOLDS = Object.freeze({
  construction_arcface_cosine: 0.80,
  construction_aligned_ssim: 0.55,
  sharpness_ratio: 0.50,
  landmark_nrmse: 0.10,
  face_det_score: 0.60,
  independent_arcface_cosine: 0.60,
  independent_aligned_ssim: 0.39,
  silhouette_front_iou: 0.88,
  texture_face_width_px: 250,
})

export const HIGHER_IS_BETTER = new Set([
  'construction_arcface_cosine', 'construction_aligned_ssim', 'sharpness_ratio',
  'face_det_score', 'independent_arcface_cosine', 'independent_aligned_ssim',
  'silhouette_front_iou', 'texture_face_width_px',
])

export const MODEL_FILES = Object.freeze({
  u2net: {
    path: 'u2net_human_seg.onnx',
    url: 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx',
    sha256: '01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c',
    bytes: 175997641,
  },
  det: {
    path: 'insightface/models/buffalo_l/det_10g.onnx',
    url: 'https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip',
    sha256: '5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91',
    bytes: 16923827,
  },
  rec: {
    path: 'insightface/models/buffalo_l/w600k_r50.onnx',
    url: 'https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip',
    sha256: '4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43',
    bytes: 174383860,
  },
})

const HIGH_EXIT = new Set([
  'BAD_ARGS', 'BAD_MANIFEST', 'BAD_BOX', 'MISSING_IMAGE', 'IMAGE_DECODE',
  'NO_FRONT_VIEW', 'BAD_GATE_OVERRIDE', 'INPUT_TOO_SMALL', 'PROJECT_BUSY',
  'NO_FIGURE', 'UNKNOWN_COMMAND', 'FACE_NOT_DETECTED',
  'UNKNOWN_VIEW', 'NOT_PREPARED', 'MISSING_ARTIFACT', 'REVIEW_ARGS', 'OVERLAY_MISALIGNED',
])
const DEP_EXIT = new Set(['BLENDER_MISSING', 'PYTHON_MISSING', 'PYTHON_DEPS_MISSING', 'MODELS_MISSING'])

export class CMError extends Error {
  constructor(code, message, { stage = '', fix = '', exitCode = null } = {}) {
    super(message)
    this.name = 'CMError'
    this.code = code
    this.stage = stage
    this.fix = fix
    this.exitCode = exitCode ?? exitCodeFor(code)
  }
}

export function exitCodeFor(code) {
  if (code === 'GATE_FAILED') return 4
  if (DEP_EXIT.has(code)) return 3
  if (HIGH_EXIT.has(code)) return 2
  return 5
}

export function sha256File(file) {
  return createHash('sha256').update(readFileSync(file)).digest('hex')
}

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v)
const finite = (v) => typeof v === 'number' && Number.isFinite(v)
const clampStr = (s, n = 4000) => (typeof s === 'string' ? s.slice(-n) : '')

function fail(code, message, opts) { throw new CMError(code, message, opts) }

// ─────────────────────────────────────────────────────────── manifest ──────

export function computeMode(views) {
  const has = (k) => isObj(views) && isObj(views[k])
  if (has('side') && has('back')) return 'multi'
  if (has('side')) return 'front-side'
  if (has('back')) return 'front-back'
  return 'single'
}

export function applyThresholdOverrides(overrides = {}) {
  if (overrides === undefined || overrides === null) return { thresholds: { ...DEFAULT_THRESHOLDS }, strict_overrides: [] }
  if (!isObj(overrides)) fail('BAD_GATE_OVERRIDE', 'gate overrides must be an object')
  const thresholds = { ...DEFAULT_THRESHOLDS }
  const strict = []
  for (const [key, raw] of Object.entries(overrides)) {
    if (!Object.prototype.hasOwnProperty.call(DEFAULT_THRESHOLDS, key)) fail('BAD_GATE_OVERRIDE', `unknown gate override: ${key}`)
    if (!finite(raw)) fail('BAD_GATE_OVERRIDE', `gate override ${key} must be a finite number`)
    const base = DEFAULT_THRESHOLDS[key]
    if (HIGHER_IS_BETTER.has(key)) {
      if (raw < base) fail('BAD_GATE_OVERRIDE', `gate override ${key}=${raw} would weaken the pre-registered threshold (>= ${base}); overrides may only tighten`)
    } else if (raw > base) {
      fail('BAD_GATE_OVERRIDE', `gate override ${key}=${raw} would weaken the pre-registered threshold (<= ${base}); overrides may only tighten`)
    }
    if (raw < 0) fail('BAD_GATE_OVERRIDE', `gate override ${key} must be >= 0`)
    thresholds[key] = raw
    if (raw !== base) strict.push(key)
  }
  return { thresholds, strict_overrides: strict }
}

function validateBox(box, label) {
  if (!Array.isArray(box) || box.length !== 4 || !box.every(finite)) {
    fail('BAD_BOX', `${label}.box must be [x0, y0, x1, y1] numbers`)
  }
  const [x0, y0, x1, y1] = box
  if (x0 < 0 || y0 < 0 || x1 <= x0 || y1 <= y0) fail('BAD_BOX', `${label}.box has invalid extents: ${JSON.stringify(box)}`)
}

function validateClip(clip, label) {
  if (clip === undefined) return
  if (!Array.isArray(clip) || clip.length < 3 || !clip.every((p) => Array.isArray(p) && p.length === 2 && p.every(finite))) {
    fail('BAD_MANIFEST', `${label}.clip must be a polygon with at least 3 [x,y] points`)
  }
}

/**
 * Validate and normalize a manifest object. Pure (no filesystem access).
 * Image existence is checked by parseManifest/loadManifest when baseDir is known.
 */
export function validateManifest(input, { baseDir = null, warnings = [] } = {}) {
  let m = input
  if (typeof m === 'string') {
    try { m = JSON.parse(m) } catch (e) { fail('BAD_MANIFEST', `manifest is not valid JSON: ${e.message}`) }
  }
  if (!isObj(m)) fail('BAD_MANIFEST', 'manifest must be a JSON object')
  const height = m.height_cm === undefined ? 168 : m.height_cm
  if (!finite(height) || height < 120 || height > 230) fail('BAD_MANIFEST', 'height_cm must be a number in [120, 230]')
  if (!isObj(m.views)) fail('BAD_MANIFEST', 'manifest.views must be an object')
  const allowed = new Set(['closeup', 'front', 'side', 'back'])
  for (const key of Object.keys(m.views)) {
    if (!allowed.has(key)) fail('BAD_MANIFEST', `unknown view "${key}" (allowed: closeup/front/side/back; use extras for other poses)`)
  }
  if (!isObj(m.views.front)) fail('NO_FRONT_VIEW', 'manifest.views.front is required (use the most frontal/neutral full-body or portrait image)')
  const views = {}
  for (const [key, spec] of Object.entries(m.views)) {
    if (!isObj(spec) || typeof spec.image !== 'string' || spec.image.trim() === '') {
      fail('BAD_MANIFEST', `views.${key}.image is required`)
    }
    if (spec.box !== undefined) validateBox(spec.box, `views.${key}`)
    validateClip(spec.clip, `views.${key}`)
    if (spec.facing !== undefined && !['left', 'right'].includes(spec.facing)) {
      fail('BAD_MANIFEST', `views.${key}.facing must be "left" or "right"`)
    }
    const image = baseDir ? path.resolve(baseDir, spec.image) : spec.image
    views[key] = {
      image: spec.image,
      resolved_image: image,
      ...(spec.box !== undefined ? { box: spec.box.map(Number) } : {}),
      ...(spec.clip !== undefined ? { clip: spec.clip.map((p) => p.map(Number)) } : {}),
      ...(spec.facing !== undefined ? { facing: spec.facing } : {}),
    }
  }
  const extras = Array.isArray(m.extras) ? m.extras : []
  if (m.extras !== undefined && !Array.isArray(m.extras)) fail('BAD_MANIFEST', 'extras must be an array')
  for (const [i, extra] of extras.entries()) {
    if (!isObj(extra) || typeof extra.image !== 'string') fail('BAD_MANIFEST', `extras[${i}].image is required`)
    warnings.push(`UNUSED_EXTRA: extras[${i}] is recorded for reference only and is not used for geometry in v1`)
  }
  const { thresholds, strict_overrides } = applyThresholdOverrides(m.gate || {})
  const slug = typeof m.slug === 'string' && m.slug.trim() ? m.slug.trim() : 'character'
  return {
    manifest: {
      version: 1,
      slug,
      name: typeof m.name === 'string' ? m.name : '',
      height_cm: height,
      notes: typeof m.notes === 'string' ? m.notes : '',
      views,
      extras: extras.map((x) => ({ image: x.image, role: x.role || 'extra' })),
    },
    mode: computeMode(views),
    thresholds,
    strict_overrides,
    warnings,
  }
}

export function parseManifest(manifestPath, { checkFiles = true } = {}) {
  const abs = path.resolve(manifestPath)
  let raw
  try { raw = readFileSync(abs, 'utf8') } catch (e) {
    fail('BAD_MANIFEST', `cannot read manifest ${path.basename(abs)}: ${e.code || e.message}`)
  }
  const baseDir = path.dirname(abs)
  let parsed
  try { parsed = JSON.parse(String(raw).replace(/^\uFEFF/, '')) } catch (e) { fail('BAD_MANIFEST', `manifest is not valid JSON: ${e.message}`) }
  const warnings = []
  const out = validateManifest(parsed, { baseDir, warnings })
  if (checkFiles) {
    for (const [key, view] of Object.entries(out.manifest.views)) {
      if (!existsSync(view.resolved_image)) fail('MISSING_IMAGE', `views.${key}.image not found: ${view.image}`)
      if (statSync(view.resolved_image).size === 0) fail('MISSING_IMAGE', `views.${key}.image is empty: ${view.image}`)
    }
  }
  return { ...out, manifestPath: abs, projectDir: baseDir, warnings }
}

// ────────────────────────────────────────────────────────────── doctor ─────

function runCapture(bin, args, { timeout = 30000, env = process.env } = {}) {
  try {
    const r = spawnSync(bin, args, { encoding: 'utf8', timeout, env, windowsHide: true, maxBuffer: 16 * 1024 * 1024 })
    return { status: r.status, stdout: r.stdout || '', stderr: r.stderr || '', error: r.error ? String(r.error.message || r.error) : '' }
  } catch (e) {
    return { status: -1, stdout: '', stderr: '', error: String(e.message || e) }
  }
}

function findBlender(explicit) {
  const tried = []
  const candidates = []
  const env = process.env.CHARACTER_MODELING_BLENDER
  // An explicit --blender or env override is authoritative: never silently
  // fall back to another Blender when the requested binary is missing/broken
  // (the doctor must report it and build must stop with BLENDER_MISSING).
  if (explicit || env) {
    const c = explicit || env
    tried.push(c)
    if (c === 'blender' || existsSync(c)) {
      const r = runCapture(c, ['--version'], { timeout: 20000 })
      if (r.status === 0) {
        const m = (r.stdout.split(/\r?\n/)[0] || 'blender').trim()
        return { ok: true, executable: c, version: m }
      }
    }
    return { ok: false, executable: null, version: null, tried }
  }
  candidates.push('blender')
  if (process.platform === 'win32') {
    const pf = process.env.ProgramFiles || 'C:\\Program Files'
    for (const v of ['4.5', '4.4', '4.3', '4.2']) {
      candidates.push(path.join(pf, 'Blender Foundation', `Blender ${v}`, 'blender.exe'))
      candidates.push(path.join(pf, 'Blender Foundation', `Blender ${v}`, 'blender.exe'))
    }
    for (const base of [path.join(PKG_ROOT, '..', '.tools'), path.join(process.cwd(), '.tools')]) {
      try {
        const b = path.join(base, 'blender')
        if (existsSync(b)) {
          for (const d of readdirSync(b)) {
            const exe = path.join(b, d, 'blender.exe')
            if (existsSync(exe)) candidates.push(exe)
          }
        }
      } catch { /* ignore */ }
    }
  }
  for (const c of candidates) {
    tried.push(c)
    if (c !== 'blender' && !existsSync(c)) continue
    const r = runCapture(c, ['--version'], { timeout: 20000 })
    if (r.status === 0) {
      const m = (r.stdout.split(/\r?\n/)[0] || 'blender').trim()
      return { ok: true, executable: c, version: m }
    }
  }
  return { ok: false, executable: null, version: null, tried }
}

function resolvePython(explicit) {
  const cands = []
  const env = process.env.CHARACTER_MODELING_PYTHON
  // Explicit --python / env override is authoritative (no silent fallback).
  if (explicit || env) {
    const bin = explicit || env
    const r = runCapture(bin, ['-c', 'import sys; print(sys.version.split()[0])'], { timeout: 15000 })
    if (r.status === 0) return { ok: true, bin, prefix: [], version: r.stdout.trim().split(/\r?\n/).pop() }
    return { ok: false, bin: null, prefix: [], version: null, tried: [bin] }
  }
  cands.push({ bin: 'python', prefix: [] })
  if (process.platform === 'win32') cands.push({ bin: 'py', prefix: ['-3'] })
  cands.push({ bin: 'python3', prefix: [] })
  for (const c of cands) {
    const r = runCapture(c.bin, [...c.prefix, '-c', 'import sys; print(sys.version.split()[0])'], { timeout: 15000 })
    if (r.status === 0) return { ok: true, bin: c.bin, prefix: c.prefix, version: r.stdout.trim().split(/\r?\n/).pop() }
  }
  return { ok: false, bin: null, prefix: [], version: null }
}

function resolveModelsRoot(explicit) {
  if (explicit) return path.resolve(explicit)
  if (process.env.CHARACTER_MODELING_MODELS) return path.resolve(process.env.CHARACTER_MODELING_MODELS)
  for (const base of [path.join(PKG_ROOT, '..', '.tools', 'models'), path.join(process.cwd(), '.tools', 'models'), path.join(os.homedir(), '.character-modeling', 'models')]) {
    if (existsSync(path.join(base, 'u2net_human_seg.onnx')) && existsSync(path.join(base, 'insightface', 'models', 'buffalo_l', 'det_10g.onnx'))) return base
  }
  return path.join(os.homedir(), '.character-modeling', 'models')
}

function inspectModels(modelsRoot) {
  const files = {}
  let ok = true
  for (const [key, spec] of Object.entries(MODEL_FILES)) {
    const p = path.join(modelsRoot, spec.path)
    const item = { path: spec.path, exists: false, ok: false, expected_bytes: spec.bytes, expected_sha256: spec.sha256 }
    if (existsSync(p)) {
      item.exists = true
      item.bytes = statSync(p).size
      try {
        item.sha256 = sha256File(p)
        item.ok = item.sha256 === spec.sha256
        if (!item.ok) item.error = 'sha256 mismatch (corrupted or different model revision)'
      } catch (e) { item.error = String(e.message || e) }
    } else item.error = 'missing'
    if (!item.ok) ok = false
    files[key] = item
  }
  return { root: modelsRoot, files, ok }
}

export function collectDoctor({ modelsRoot = null, blender = null, python = null } = {}) {
  const nodeMajor = Number(process.versions.node.split('.')[0])
  const nodeOk = nodeMajor >= 22
  const py = resolvePython(python)
  let modules = {}
  let pythonOk = false
  if (py.ok) {
    const code = [
      'import json,importlib.util,sys',
      'mods=["numpy","PIL","scipy","skimage","trimesh","cv2","onnxruntime","insightface"]',
      'd={m:bool(importlib.util.find_spec(m)) for m in mods}',
      'print(json.dumps(d))',
    ].join(';')
    const r = runCapture(py.bin, [...py.prefix, '-c', code], { timeout: 30000 })
    if (r.status === 0) {
      try { modules = JSON.parse(r.stdout.trim().split(/\r?\n/).pop()) } catch { modules = {} }
      pythonOk = Object.values(modules).length === 8 && Object.values(modules).every(Boolean)
    }
  }
  const bl = findBlender(blender)
  const models = inspectModels(resolveModelsRoot(modelsRoot))
  const missing = []
  if (!nodeOk) missing.push('node>=22')
  if (!py.ok) missing.push('python')
  if (py.ok && !pythonOk) missing.push('python-modules')
  if (!bl.ok) missing.push('blender')
  for (const [k, v] of Object.entries(models.files)) if (!v.ok) missing.push(`model:${k}`)
  const fixes = []
  if (!py.ok) fixes.push('Install Python 3.10+ and ensure `python` is on PATH, or set CHARACTER_MODELING_PYTHON')
  if (py.ok && !pythonOk) fixes.push(`"${py.bin}" -m pip install -r "${path.join(LIB_DIR, 'requirements.txt')}"`)
  if (!bl.ok) fixes.push('Install Blender 4.5 LTS (blender.org) and set CHARACTER_MODELING_BLENDER to blender.exe (or add blender to PATH)')
  if (!models.ok) fixes.push(`node "${path.join(LIB_DIR, '..', 'character-modeling.mjs')}" setup --models-root "${models.root}" --accept-model-license`)
  return {
    ok: missing.length === 0,
    node: { version: process.versions.node, ok: nodeOk },
    python: { executable: py.bin, version: py.version, prefix: py.prefix, modules, ok: py.ok && pythonOk },
    blender: { executable: bl.executable, version: bl.version, ok: bl.ok },
    models,
    missing,
    fixes,
    networkTouched: false,
    nodeVersion: process.versions.node,
    calibration_version: CALIBRATION_VERSION,
  }
}

// ────────────────────────────────────────────────────────── visual gate ────

const REQ_REVIEW_VIEWS = FINAL_RENDER_KEYS

export function evaluateVisualReview(projectDir, finalHashes = null) {
  const file = path.join(projectDir, 'visual-review.json')
  if (!existsSync(file)) return { status: 'missing', reviewer: null, reviewed_at: null, notes: '', stale_views: [] }
  let rv
  try { rv = JSON.parse(readFileSync(file, 'utf8')) } catch { return { status: 'stale', reviewer: null, reviewed_at: null, notes: '', stale_views: [], error: 'invalid json' } }
  const hashes = finalHashes || Object.fromEntries(REQ_REVIEW_VIEWS.map((v) => {
    const p = path.join(projectDir, 'renders', `${v}.png`)
    return [v, existsSync(p) ? sha256File(p) : null]
  }))
  const stale = []
  const invalid = []
  if (!isObj(rv)) invalid.push('root')
  if (typeof rv.reviewer !== 'string' || !rv.reviewer.trim()) invalid.push('reviewer')
  if (typeof rv.reviewed_at !== 'string' || Number.isNaN(Date.parse(rv.reviewed_at))) invalid.push('reviewed_at')
  if (rv.rubric_version !== 1) invalid.push('rubric_version')
  if (!['pass', 'fail'].includes(rv.status)) invalid.push('status')
  if (!isObj(rv.views_sha256)) invalid.push('views_sha256')
  for (const v of REQ_REVIEW_VIEWS) {
    const want = isObj(rv.views_sha256) ? rv.views_sha256[v] : undefined
    if (typeof want !== 'string' || !hashes[v] || want !== hashes[v]) stale.push(v)
  }
  if (invalid.length) return { status: 'stale', reviewer: rv.reviewer || null, reviewed_at: rv.reviewed_at || null, notes: rv.notes || '', stale_views: stale, error: `invalid fields: ${invalid.join(',')}` }
  if (stale.length) return { status: 'stale', reviewer: rv.reviewer, reviewed_at: rv.reviewed_at, notes: rv.notes || '', stale_views: stale }
  return { status: rv.status, reviewer: rv.reviewer, reviewed_at: rv.reviewed_at, notes: rv.notes || '', stale_views: [] }
}

function vnum(view, key) {
  const v = view && view[key]
  return finite(v) ? v : null
}

/**
 * Deterministic gate verdict. Pure function: all IO (metrics, visual review,
 * asset metadata) is passed in. `reasons` are failure codes only;
 * `partial_reasons` explain why a pass is construction-only.
 */
export function applyGate(metrics, thresholds = DEFAULT_THRESHOLDS, evidence = {}) {
  const t = { ...DEFAULT_THRESHOLDS, ...(thresholds || {}) }
  const failure = []
  const partial = []
  const addFail = (code) => { if (!failure.includes(code)) failure.push(code) }
  const addPartial = (code) => { if (!partial.includes(code)) partial.push(code) }
  if (!isObj(metrics)) {
    return baseVerdict({
      passed: false, evidence_level: 'failed', identity_verified: 'none',
      failure_codes: ['METRIC_MISSING'], partial_reasons: [], thresholds: t,
      checks: {}, metrics: null, evidence: {},
    })
  }
  const views = isObj(metrics.views) ? metrics.views : {}
  const anchor = isObj(metrics.anchor) ? metrics.anchor : {}
  const anchorDetected = anchor.face_detected === true
  const anchorWidth = finite(anchor.face_width_px) ? anchor.face_width_px : null
  const anchorReasons = []
  if (!anchorDetected) { anchorReasons.push('FACE_NOT_DETECTED'); addFail('FACE_NOT_DETECTED') }
  if (anchorDetected && anchorWidth !== null && anchorWidth < 64) { anchorReasons.push('LOW_RES_ANCHOR'); addFail('LOW_RES_ANCHOR') }
  if (anchorDetected && anchorWidth !== null && anchorWidth >= 64 && anchorWidth < 128) { addPartial('LOW_RES_ANCHOR') }

  const buildViewCheck = (name, { sharpness = false } = {}) => {
    const v = isObj(views[name]) ? views[name] : {}
    const r = []
    if (v.face_detected !== true) { r.push('FACE_NOT_DETECTED'); return { passed: false, reasons: r, metrics: v } }
    const cos = vnum(v, 'arcface_cosine')
    const ssim = vnum(v, 'aligned_ssim')
    const det = vnum(v, 'det_score')
    const nrmse = vnum(v, 'landmark_nrmse')
    if (cos === null || ssim === null || det === null || nrmse === null) {
      r.push('METRIC_MISSING'); return { passed: false, reasons: r, metrics: v }
    }
    if (cos < t.construction_arcface_cosine) r.push('ARCFACE_LOW')
    if (ssim < t.construction_aligned_ssim) r.push('SSIM_LOW')
    if (det < t.face_det_score) r.push('FACE_DET_LOW')
    if (nrmse > t.landmark_nrmse) r.push('LANDMARK_HIGH')
    if (sharpness) {
      const sr = vnum(v, 'sharpness_ratio')
      if (sr === null) r.push('METRIC_MISSING')
      else if (sr < t.sharpness_ratio) r.push('SHARPNESS_LOW')
    }
    return { passed: r.length === 0, reasons: r, metrics: v }
  }
  const hero = buildViewCheck('hero_portrait', { sharpness: true })
  const front = buildViewCheck('front')
  const constructionReasons = [...new Set([...hero.reasons, ...front.reasons])]
  constructionReasons.forEach(addFail)
  const construction = { passed: hero.passed && front.passed, hero_portrait: hero, front, reasons: constructionReasons }

  // Independent cross-view track (front render vs a front-view face reference,
  // never the closeup used to build the front atlas).
  const indRaw = isObj(metrics.independent) ? metrics.independent : {}
  let indStatus = 'unavailable'
  const indReasons = []
  let independent
  if (indRaw.available === true && indRaw.face_detected === true) {
    const cos = finite(indRaw.arcface_cosine) ? indRaw.arcface_cosine : null
    const ssim = finite(indRaw.aligned_ssim) ? indRaw.aligned_ssim : null
    const det = finite(indRaw.det_score) ? indRaw.det_score : null
    if (cos === null || ssim === null || det === null) indReasons.push('METRIC_MISSING')
    else {
      if (cos < t.independent_arcface_cosine) indReasons.push('INDEPENDENT_ARCFACE_LOW')
      if (ssim < t.independent_aligned_ssim) indReasons.push('INDEPENDENT_SSIM_LOW')
      if (det < t.face_det_score) indReasons.push('INDEPENDENT_DET_LOW')
    }
    indStatus = indReasons.length ? 'fail' : 'pass'
    indReasons.forEach(addFail)
  } else {
    addPartial('FRONT_REF_MISSING')
  }
  independent = {
    passed: indStatus === 'pass', status: indStatus,
    metrics: { arcface_cosine: indRaw.arcface_cosine ?? null, aligned_ssim: indRaw.aligned_ssim ?? null, det_score: indRaw.det_score ?? null },
    thresholds: { independent_arcface_cosine: t.independent_arcface_cosine, independent_aligned_ssim: t.independent_aligned_ssim, face_det_score: t.face_det_score },
    reasons: indReasons,
  }

  const silRaw = isObj(metrics.silhouette) ? metrics.silhouette : {}
  const frontIou = finite(silRaw.front_iou) ? silRaw.front_iou : null
  const silReasons = []
  if (frontIou === null) silReasons.push('SILHOUETTE_MISSING')
  else if (frontIou < t.silhouette_front_iou) silReasons.push('SILHOUETTE_LOW')
  silReasons.forEach(addFail)
  const silhouette = {
    passed: silReasons.length === 0,
    metrics: { front_iou: frontIou, side_iou: silRaw.side_iou ?? null, back_iou: silRaw.back_iou ?? null },
    thresholds: { silhouette_front_iou: t.silhouette_front_iou },
    reasons: silReasons,
  }

  const texW = finite(metrics.texture_face_width_px) ? metrics.texture_face_width_px
    : finite(evidence.textureFaceWidthPx) ? evidence.textureFaceWidthPx : null
  const texReasons = []
  if (texW === null) texReasons.push('LOW_RES_FACE')
  else if (texW < t.texture_face_width_px) texReasons.push('LOW_RES_FACE')
  texReasons.forEach(addFail)
  const texture = {
    passed: texReasons.length === 0,
    metrics: { texture_face_width_px: texW },
    thresholds: { texture_face_width_px: t.texture_face_width_px },
    reasons: texReasons,
  }

  const assetRaw = isObj(metrics.asset) ? metrics.asset : {}
  const assetRe = isObj(assetRaw.reimport) ? assetRaw.reimport : {}
  const assetStructureOk = Number.isFinite(assetRe.triangles) && assetRe.triangles > 1000
    && Array.isArray(assetRe.materials) && assetRe.materials.length >= 1
    && Array.isArray(assetRe.images) && assetRe.images.length >= 1
  const assetHashesOk = assetRaw.glb_sha256_match !== false && assetRaw.blend_sha256_match !== false
  const assetOk = assetRaw.ok === true && assetRaw.glb_exists === true && assetRaw.blend_exists !== false
    && assetStructureOk && assetHashesOk
  const assetReasons = assetOk ? [] : ['ASSET_INVALID']
  assetReasons.forEach(addFail)
  const asset = { passed: assetOk, metrics: assetRaw, reasons: assetReasons }

  // Visual review: a named witness bound to the exact final renders. Missing or
  // stale => partial (never silent full); explicit fail on fresh hashes => fail.
  const vr = isObj(evidence.visualReview) ? evidence.visualReview : { status: 'missing' }
  const vrStatus = ['pass', 'fail', 'missing', 'stale'].includes(vr.status) ? vr.status : 'missing'
  let vrPass = true
  let vrComplete = false
  if (vrStatus === 'fail') { vrPass = false; addFail('VISUAL_REVIEW_FAIL') }
  else if (vrStatus === 'missing') addPartial('VISUAL_REVIEW_MISSING')
  else if (vrStatus === 'stale') addPartial('VISUAL_REVIEW_STALE')
  else if (vrStatus === 'pass') { vrComplete = true }
  const visual_review = {
    status: vrStatus, fresh: vrStatus === 'pass' || vrStatus === 'fail',
    reviewer: vr.reviewer || null, reviewed_at: vr.reviewed_at || null,
    stale_views: Array.isArray(vr.stale_views) ? vr.stale_views : [],
    passed: vrStatus === 'pass',
  }

  const hasCloseup = evidence.hasCloseup === true
  const hasSide = evidence.hasSide === true
  const hasBack = evidence.hasBack === true
  const anchorSource = evidence.anchorSource || anchor.source || null
  if (!hasCloseup) addPartial('NO_CLOSEUP')
  if (!hasSide || !hasBack) addPartial('INCOMPLETE_VIEWS')
  if (anchorSource !== 'closeup') addPartial('NO_CLOSEUP_ANCHOR')
  const full = failure.length === 0 && evidence.mode === 'multi' && hasCloseup && hasSide && hasBack &&
    anchorSource === 'closeup' && texW !== null && texW >= t.texture_face_width_px &&
    independent.status === 'pass' && vrPass && vrComplete &&
    anchorDetected && anchorWidth !== null && anchorWidth >= 128
  const passed = failure.length === 0 && vrPass
  const evidence_level = !passed ? 'failed' : full ? 'full' : 'partial'
  const identity_verified = evidence_level === 'full' ? 'full' : evidence_level === 'partial' ? 'construction-only' : 'none'
  const verified = []
  if (hero.passed) verified.push('hero_portrait')
  if (front.passed) verified.push('front')
  return baseVerdict({
    passed, evidence_level, identity_verified,
    failure_codes: failure, partial_reasons: partial,
    thresholds: t, checks: {
      anchor: {
        passed: anchorReasons.length === 0,
        metrics: { face_detected: anchorDetected, face_width_px: anchorWidth },
        thresholds: { min_face_width_px: 64 }, reasons: anchorReasons,
      },
      construction, independent, silhouette, texture, asset, visual_review,
    },
    metrics: {
      anchor: { face_detected: anchorDetected, face_width_px: anchorWidth, source: anchorSource },
      front_reference: metrics.front_reference || null,
      texture_face_width_px: texW,
    },
    evidence: {
      mode: evidence.mode || null, hasCloseup, hasSide, hasBack,
      anchorSource, verified_views: verified, unverified_views: [...UNVERIFIED_VIEWS],
      visual_review,
    },
    verified_views: verified,
    strict_overrides: evidence.strict_overrides || [],
  })
}

function baseVerdict(fields) {
  const passed = fields.passed === true
  const verified = fields.verified_views || fields.evidence?.verified_views || []
  return {
    schema_version: 1,
    calibration_version: CALIBRATION_VERSION,
    generated_at: new Date().toISOString(),
    passed,
    evidence_level: fields.evidence_level,
    identity_verified: fields.identity_verified,
    mode: fields.evidence?.mode || null,
    identity_scope: IDENTITY_SCOPE,
    verified_views: verified,
    unverified_views: [...UNVERIFIED_VIEWS],
    failure_codes: fields.failure_codes || [],
    reasons: fields.failure_codes || [],
    partial_reasons: fields.partial_reasons || [],
    thresholds: fields.thresholds || { ...DEFAULT_THRESHOLDS },
    strict_overrides: fields.strict_overrides || [],
    baseline: { ...BASELINE, note: 'cross-view baseline: reference closeup face vs reference front-view face; gate is reference consistency, not biometric certification' },
    checks: fields.checks || {},
    metrics: fields.metrics || null,
    visual_review: fields.evidence?.visual_review || null,
  }
}

// ──────────────────────────────────────────────────────────── report ──────

const fmt = (v, digits = 4) => (typeof v === 'number' && Number.isFinite(v) ? v.toFixed(digits) : '—')
const pct = (v) => (typeof v === 'number' && Number.isFinite(v) ? `${(v * 100).toFixed(1)}%` : '—')

export function renderReport({ gate, prepare = null, manifest = null, render = null, projectLabel = 'character-project' }) {
  const L = []
  L.push(`# Character Modelling Report — ${manifest?.name || prepare?.name || prepare?.slug || 'character'}`)
  L.push('')
  L.push(`- project: \`${projectLabel}\``)
  L.push(`- mode: \`${gate.mode || prepare?.mode || 'unknown'}\``)
  L.push(`- evidence_level: **${gate.evidence_level}**`)
  L.push(`- identity_verified: **${gate.identity_verified}**`)
  L.push(`- passed: **${gate.passed}**`)
  L.push(`- calibration: \`${gate.calibration_version}\``)
  L.push(`- generated_at: ${gate.generated_at}`)
  if (Array.isArray(gate.strict_overrides) && gate.strict_overrides.length) {
    L.push(`- strict_overrides: \`${gate.strict_overrides.join('`, `')}\`（仅收紧；effective thresholds 见下表/identity-gate.json）`)
  }
  L.push('')
  L.push('## 结论')
  L.push('')
  if (gate.passed && gate.evidence_level === 'full') {
    L.push('自动双轨门禁通过，且当前 5 张最终渲染有新鲜、具名的独立目检见证。**正面可见脸的身份证据为 full**；side/back/free-angle 仍不在人脸相似度验证范围内。')
  } else if (gate.passed) {
    L.push('自动门禁通过，但证据等级为 **partial（construction-only）**：缺少 closeup / 独立正面参考 / 完整 side+back / 有效目检之一。不能宣称完整身份验证。')
    if (gate.partial_reasons?.length) L.push(`- partial_reasons: \`${gate.partial_reasons.join('`, `')}\``)
  } else {
    L.push('**门禁未通过，不得作为合格交付。** 按下方 failure_codes 修复后重跑 `gate`。')
    L.push(`- failure_codes: \`${gate.failure_codes.join('`, `')}\``)
  }
  L.push('')
  L.push('## 双轨门禁指标（construction_consistency + independent_cross_view）')
  L.push('')
  L.push('| 轨 | 指标 | 实测 | 阈值 | 判定 |')
  L.push('|---|---|---:|---:|---|')
  const ck = gate.checks || {}
  const cc = ck.construction || {}
  const hero = cc.hero_portrait?.metrics || {}
  const fr = cc.front?.metrics || {}
  const th = gate.thresholds || {}
  L.push(`| A 构造一致性 | hero ArcFace cosine | ${fmt(hero.arcface_cosine)} | ≥ ${th.construction_arcface_cosine} | ${cc.hero_portrait?.passed ? 'PASS' : 'FAIL'} |`)
  L.push(`| A 构造一致性 | hero aligned SSIM | ${fmt(hero.aligned_ssim)} | ≥ ${th.construction_aligned_ssim} | ${cc.hero_portrait?.passed ? 'PASS' : 'FAIL'} |`)
  L.push(`| A 构造一致性 | hero sharpness ratio | ${fmt(hero.sharpness_ratio, 3)} | ≥ ${th.sharpness_ratio} | ${hero.sharpness_ratio >= th.sharpness_ratio ? 'PASS' : 'FAIL'} |`)
  L.push(`| A 构造一致性 | hero landmark NRMSE | ${fmt(hero.landmark_nrmse)} | ≤ ${th.landmark_nrmse} | ${hero.landmark_nrmse <= th.landmark_nrmse ? 'PASS' : 'FAIL'} |`)
  L.push(`| A 构造一致性 | front ArcFace cosine | ${fmt(fr.arcface_cosine)} | ≥ ${th.construction_arcface_cosine} | ${cc.front?.passed ? 'PASS' : 'FAIL'} |`)
  L.push(`| A 构造一致性 | front aligned SSIM | ${fmt(fr.aligned_ssim)} | ≥ ${th.construction_aligned_ssim} | ${cc.front?.passed ? 'PASS' : 'FAIL'} |`)
  L.push(`| A 构造一致性 | front landmark NRMSE | ${fmt(fr.landmark_nrmse)} | ≤ ${th.landmark_nrmse} | ${fr.landmark_nrmse <= th.landmark_nrmse ? 'PASS' : 'FAIL'} |`)
  const ind = ck.independent || {}
  L.push(`| B 独立跨视角 | front vs front-reference cosine | ${fmt(ind.metrics?.arcface_cosine)} | ≥ ${th.independent_arcface_cosine} | ${ind.status === 'pass' ? 'PASS' : ind.status === 'fail' ? 'FAIL' : 'N/A'} |`)
  L.push(`| B 独立跨视角 | front vs front-reference SSIM | ${fmt(ind.metrics?.aligned_ssim)} | ≥ ${th.independent_aligned_ssim} | ${ind.status === 'pass' ? 'PASS' : ind.status === 'fail' ? 'FAIL' : 'N/A'} |`)
  const sil = ck.silhouette?.metrics || {}
  L.push(`| 轮廓 | front silhouette IoU | ${fmt(sil.front_iou)} | ≥ ${th.silhouette_front_iou} | ${ck.silhouette?.passed ? 'PASS' : 'FAIL'} |`)
  L.push(`| 贴图 | texture face width | ${fmt(ck.texture?.metrics?.texture_face_width_px, 1)} px | ≥ ${th.texture_face_width_px} px | ${ck.texture?.passed ? 'PASS' : 'FAIL'} |`)
  L.push(`| 资产 | GLB / blend / reimport | ${ck.asset?.passed ? 'ok' : 'invalid'} | required | ${ck.asset?.passed ? 'PASS' : 'FAIL'} |`)
  const vr = ck.visual_review || {}
  L.push(`| 目检 | visual-review witness | ${vr.status}${vr.reviewer ? ` (${vr.reviewer})` : ''} | fresh pass | ${vr.status === 'pass' ? 'PASS' : vr.status === 'fail' ? 'FAIL' : 'PARTIAL'} |`)
  L.push('')
  L.push(`参考基线（同一参考图内）：特写 vs 正面全身脸 ArcFace cosine = ${BASELINE.cross_view_cosine}，SSIM = ${BASELINE.cross_view_ssim}。轨 A 是「特写贴回」的构造一致性，轨 B 才是独立跨视角证据；两者都不能替代人工目检。`)
  L.push('')
  L.push('## 产物')
  L.push('')
  for (const f of [
    'character.json', 'work/prepare.json', 'work/mesh.json', 'work/mesh.npz', 'work/mesh.ply',
    'work/render.json', 'work/gate-metrics.json', 'identity-gate.json', 'visual-review.json', 'report.md',
    'renders/hero_portrait.png', 'renders/front.png', 'renders/side.png', 'renders/back.png',
    'renders/form_three_quarter.png', 'renders/turnaround_sheet.png', 'renders/compare_reference.png',
    'renders/raw/hero_portrait.png', 'renders/raw/front.png', 'renders/raw/side.png', 'renders/raw/back.png',
    'renders/raw/form_three_quarter.png', 'model/character.glb', 'model/character.blend',
  ]) L.push(`- \`${f}\``)
  L.push('')
  if (render?.reimport) {
    L.push('## GLB 重导入校验')
    L.push('')
    L.push('```json')
    L.push(JSON.stringify(render.reimport, null, 2))
    L.push('```')
    L.push('')
  }
  L.push('## 限制与诚实边界')
  L.push('')
  L.push('- 这是**多视图图像约束的 3D proxy**：几何来自 front/side/back 轮廓 SDF 交集，遮挡区域不可见；hero/front/side/back 的贴图视图是**参考 atlas 的纯 emission 投影**（无漫反射明暗/无自阴影，避免 SDF 外壳折痕/台阶产生重影或矩形明暗）；真实几何厚度与灯光形体由 `form_three_quarter` 无贴图素模证明。')
  L.push('- **不交付带贴图的 3/4 或自由角度渲染**（三视图没有中间角度贴图源，Phase 0 已证明会重影/拉丝）；`form_three_quarter` 是无贴图素模，仅证明真实厚度/形体，不作为身份证据。自由旋转 GLB 在非基准角度会出现投影接缝。')
  L.push('- side/back 的 face 指标不用于 ArcFace/SSIM 身份验收（侧脸 vs 正面 anchor cos 实测约 0.36–0.41，远低于 0.60）；`unverified_views = side, back, free-angle`。')
  L.push('- 单视图/无 closeup/无 side+back 时仅能给 `partial`（construction-only）；不会写 full。')
  L.push('- 需要 Blender 4.5 LTS、Python 依赖与本地 ONNX 模型（不随包分发）；运行时不联网。InsightFace 预训练模型包为官方 release 的非商业研究用途；商业用途请自行确认许可或替换。')
  L.push('- 已知残留：特写发丝外缘有轻微灰晕、头顶被参考特写裁平、花簪在 hero/front 不完整、back 双手缺失（参考背面可见手，外壳投影未保留）；素模可见轻微 voxel 横纹/手臂粘连。不是生产级拓扑/绑骨资产。')
  L.push('- 门禁是参考一致性/工程验收指标，不是身份认证或法律/生物识别结论。visual review 是具名 QA 见证，不是机器认证。')
  L.push('')
  L.push('## 复跑')
  L.push('')
  L.push('```sh')
  L.push(`node "<engine>/character-modeling.mjs" build "<project>"   # prepare → mesh → render → compose → gate`)
  L.push(`node "<engine>/character-modeling.mjs" gate "<project>"    # 重算 metrics/verdict（不信任旧缓存）`)
  L.push(`node "<engine>/character-modeling.mjs" review "<project>" --reviewer "<name>" --status pass --notes "<notes>"`)
  L.push('```')
  if (gate.partial_reasons?.length) { L.push(''); L.push(`partial_reasons: \`${gate.partial_reasons.join('`, `')}\``) }
  L.push('')
  return L.join('\n')
}

// ───────────────────────────────────────────────────────────── CLI core ───

const logs = []
function log(msg) { logs.push(msg); process.stderr.write(msg + '\n') }

export function parseArgv(argv) {
  if (!argv.length) return { command: null, positional: [], flags: {} }
  const command = argv[0]
  const positional = []
  const flags = {}
  const bools = new Set(['json', 'help', 'force', 'accept-model-license'])
  for (let i = 1; i < argv.length; i++) {
    const a = argv[i]
    if (a === '-h') { flags.help = true; continue }
    if (a.startsWith('--')) {
      const eq = a.indexOf('=')
      let k = eq >= 0 ? a.slice(2, eq) : a.slice(2)
      let v = eq >= 0 ? a.slice(eq + 1) : undefined
      if (bools.has(k)) { flags[k] = v === undefined ? true : v !== 'false'; continue }
      if (v === undefined) { v = argv[++i]; if (v === undefined) fail('BAD_ARGS', `missing value for --${k}`) }
      flags[k] = v
    } else positional.push(a)
  }
  return { command, positional, flags }
}

function getManifestFor(projectArg) {
  const projectDir = path.resolve(projectArg)
  const mp = path.join(projectDir, 'character.json')
  if (!existsSync(mp)) fail('BAD_MANIFEST', `character.json not found in project: ${projectArg}`)
  return { ...parseManifest(mp), projectDir }
}

function emitSuccess(command, projectDir, extra, doJson) {
  const result = { ok: true, command, code: 'OK', project: projectDir ? path.basename(projectDir) : null, ...extra }
  if (doJson) process.stdout.write(JSON.stringify(result, null, 2) + '\n')
  else process.stdout.write(`OK ${command}${projectDir ? ' · ' + path.basename(projectDir) : ''}\n`)
  return result
}

function runChild(label, bin, args, { timeout = 900000, env = {} } = {}) {
  const r = runCapture(bin, args, { timeout, env: { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', ...env } })
  const stderr = r.stderr || ''
  if (stderr.trim()) process.stderr.write(stderr.slice(-8000) + (stderr.endsWith('\n') ? '' : '\n'))
  if (r.error) fail(label === 'render' ? 'RENDER_FAILED' : 'IO_ERROR', `${label} failed to start: ${r.error}`, { stage: label })
  if (r.status !== 0) {
    const m = /CM_ERROR\s+([A-Z0-9_]+)\s*:\s*(.*)/.exec(stderr)
    const code = m ? m[1] : label === 'render' ? 'RENDER_FAILED' : label === 'gate' ? 'GATE_METRICS_FAILED' : 'IO_ERROR'
    const msg = m ? m[2].trim() : `${label} exited with code ${r.status}`
    fail(code, msg, { stage: label, fix: label === 'render' ? 'Check Blender version (4.5 LTS) and work/mesh.npz; run doctor.' : '' })
  }
  return r
}

function pythonExec(doctor) {
  return { bin: doctor.python.executable, prefix: doctor.python.prefix || [] }
}

function ensureReady(doctor, need = ['python', 'models']) {
  if (need.includes('python') && !doctor.python.ok) fail('PYTHON_DEPS_MISSING', `Python dependencies missing: ${doctor.python.modules ? Object.entries(doctor.python.modules).filter(([, v]) => !v).map(([k]) => k).join(', ') : 'python not found'}`, { fix: doctor.fixes.join(' ; ') })
  if (need.includes('models') && !doctor.models.ok) fail('MODELS_MISSING', `local models missing or hash mismatch under ${doctor.models.root}`, { fix: doctor.fixes.find((f) => f.includes('setup')) || '' })
  if (need.includes('blender') && !doctor.blender.ok) fail('BLENDER_MISSING', 'Blender 4.5 LTS executable not found (set CHARACTER_MODELING_BLENDER)', { fix: doctor.fixes.find((f) => f.includes('Blender')) || '' })
}

function acquireProjectLock(projectDir) {
  mkdirSync(projectDir, { recursive: true })
  const lock = path.join(projectDir, '.character-modeling.lock')
  try {
    const fd = openSync(lock, 'wx')
    try { writeFileSync(fd, JSON.stringify({ pid: process.pid, at: new Date().toISOString() })) } finally { closeSync(fd) }
  } catch (e) {
    if (e.code === 'EEXIST') fail('PROJECT_BUSY', `project is locked by another run: ${path.basename(lock)}`, { fix: 'wait for the other run to finish; if it crashed, remove the stale .character-modeling.lock after confirming no process is running' })
    throw e
  }
  return () => { try { unlinkSync(lock) } catch { /* ignore */ } }
}

function withLock(projectDir, fn) {
  const release = acquireProjectLock(projectDir)
  try { return fn() } finally { release() }
}

function runPrepare(ctx, { doctor, manifestPath, workDir }) {
  const py = pythonExec(doctor)
  mkdirSync(workDir, { recursive: true })
  runChild('prepare', py.bin, [...py.prefix, path.join(LIB_DIR, 'prepare.py'), '--manifest', manifestPath, '--work', workDir, '--models-root', doctor.models.root])
  const p = path.join(workDir, 'prepare.json')
  if (!existsSync(p)) fail('MISSING_ARTIFACT', 'prepare.py did not produce work/prepare.json', { stage: 'prepare' })
  return JSON.parse(readFileSync(p, 'utf8'))
}

function mergeManifestWarnings(prepare, parsed, workDir) {
  const all = [...new Set([...(parsed.warnings || []), ...(prepare.warnings || [])])]
  prepare.warnings = all
  try {
    const fp = path.join(workDir, 'prepare.json')
    const raw = JSON.parse(readFileSync(fp, 'utf8'))
    raw.warnings = all
    writeFileSync(fp, JSON.stringify(raw, null, 2) + '\n')
  } catch { /* best-effort: returned prepare warnings are still merged */ }
  return all
}

function runMesh(ctx, { doctor, workDir }) {
  const py = pythonExec(doctor)
  runChild('mesh', py.bin, [...py.prefix, path.join(LIB_DIR, 'mesh.py'), '--work', workDir])
  const p = path.join(workDir, 'mesh.json')
  if (!existsSync(p)) fail('MISSING_ARTIFACT', 'mesh.py did not produce work/mesh.json', { stage: 'mesh' })
  return JSON.parse(readFileSync(p, 'utf8'))
}

function runRender(ctx, { doctor, workDir, projectDir, flags }) {
  const bin = doctor.blender.executable || flags.blender
  const args = ['--background', '--factory-startup', '--python', path.join(LIB_DIR, 'render_blender.py'), '--', '--work', workDir, '--project', projectDir]
  if (flags.samples !== undefined) args.push('--samples', String(flags.samples))
  if (flags.resolution !== undefined) args.push('--resolution', String(flags.resolution))
  if (flags.views !== undefined) args.push('--views', String(flags.views))
  runChild('render', bin, args, { timeout: 900000 })
  const p = path.join(workDir, 'render.json')
  if (!existsSync(p)) fail('MISSING_ARTIFACT', 'render_blender.py did not produce work/render.json', { stage: 'render' })
  return JSON.parse(readFileSync(p, 'utf8'))
}

function runCompose(ctx, { doctor, projectDir, workDir, flags }) {
  const py = pythonExec(doctor)
  const args = [...py.prefix, path.join(LIB_DIR, 'compose.py'), '--project', projectDir, '--work', workDir]
  runChild('compose', py.bin, args, { timeout: 180000 })
  for (const v of FINAL_RENDER_KEYS) {
    if (!existsSync(path.join(projectDir, 'renders', `${v}.png`))) fail('MISSING_ARTIFACT', `compose did not produce renders/${v}.png`, { stage: 'compose' })
  }
}

function runGateMetrics(ctx, { doctor, workDir }) {
  const py = pythonExec(doctor)
  const out = path.join(workDir, 'gate-metrics.json')
  runChild('gate', py.bin, [...py.prefix, path.join(LIB_DIR, 'face_gate.py'), '--work', workDir, '--models-root', doctor.models.root, '--out', out])
  if (!existsSync(out)) fail('MISSING_ARTIFACT', 'face_gate.py did not produce work/gate-metrics.json', { stage: 'gate' })
  return JSON.parse(readFileSync(out, 'utf8'))
}

function writeReportAndGate({ projectDir, workDir, manifest, prepare, render, gate }) {
  const gatePath = path.join(projectDir, 'identity-gate.json')
  writeFileSync(gatePath, JSON.stringify(gate, null, 2) + '\n', 'utf8')
  const report = renderReport({ gate, prepare, manifest, render, projectLabel: path.basename(projectDir) })
  writeFileSync(path.join(projectDir, 'report.md'), report, 'utf8')
  return { gatePath, report }
}

function gateForProject({ projectDir, parsed, doctor, workDir }) {
  const prepPath = path.join(workDir, 'prepare.json')
  if (!existsSync(prepPath)) fail('NOT_PREPARED', 'work/prepare.json not found; run build first', { stage: 'gate' })
  const prepare = JSON.parse(readFileSync(prepPath, 'utf8'))
  const renderPath = path.join(workDir, 'render.json')
  const render = existsSync(renderPath) ? JSON.parse(readFileSync(renderPath, 'utf8')) : null
  const rawMetrics = runGateMetrics(null, { doctor, workDir })
  // Make sure final renders exist before visual-review hashing.
  for (const v of FINAL_RENDER_KEYS) {
    if (!existsSync(path.join(projectDir, 'renders', `${v}.png`))) fail('MISSING_ARTIFACT', `renders/${v}.png not found; run build/compose first`, { stage: 'gate' })
  }
  const visualReview = evaluateVisualReview(projectDir)
  const views = parsed.manifest.views
  const gate = applyGate({ ...rawMetrics, texture_face_width_px: rawMetrics.texture_face_width_px ?? prepare.texture_face_width_px }, parsed.thresholds, {
    mode: prepare.mode || parsed.mode,
    hasCloseup: !!views.closeup,
    hasSide: !!views.side,
    hasBack: !!views.back,
    anchorSource: prepare.identity?.source,
    textureFaceWidthPx: prepare.texture_face_width_px,
    visualReview,
    strict_overrides: parsed.strict_overrides,
  })
  gate.inputs = {
    manifest: 'character.json',
    prepare: 'work/prepare.json',
    render: existsSync(renderPath) ? 'work/render.json' : null,
    metrics: 'work/gate-metrics.json',
    visual_review: visualReview.status === 'missing' ? null : 'visual-review.json',
    refs: Object.fromEntries(Object.entries(views).map(([k, v]) => [k, path.basename(v.image)])),
  }
  writeReportAndGate({ projectDir, workDir, manifest: parsed.manifest, prepare, render, gate })
  return { gate, prepare, render, rawMetrics }
}

function cmdDoctor(flags) {
  const d = collectDoctor({ modelsRoot: flags['models-root'] || null, blender: flags.blender || null, python: flags.python || null })
  if (flags.json) process.stdout.write(JSON.stringify(d, null, 2) + '\n')
  else {
    console.log(`doctor ok=${d.ok}`)
    console.log(`node ${d.node.version} ok=${d.node.ok}`)
    console.log(`python ${d.python.executable || '(none)'} ${d.python.version || ''} ok=${d.python.ok}`)
    console.log(`blender ${d.blender.executable || '(none)'} ${d.blender.version || ''} ok=${d.blender.ok}`)
    console.log(`models ${d.models.root} ok=${d.models.ok}`)
    for (const f of d.fixes) console.log(`fix: ${f}`)
  }
  return { result: d, exitCode: d.ok ? 0 : 3 }
}

function cmdInit(positional, flags) {
  const imageArg = flags.image
  if (!imageArg) fail('BAD_ARGS', 'init requires --image <path>')
  const src = path.resolve(imageArg)
  if (!existsSync(src) || statSync(src).size === 0) fail('MISSING_IMAGE', `image not found or empty: ${imageArg}`)
  const ext = path.extname(src).toLowerCase() || '.png'
  if (!['.png', '.jpg', '.jpeg', '.webp'].includes(ext)) fail('BAD_ARGS', 'image must be png/jpeg/webp')
  const slug = (flags.slug || path.basename(src, ext)).replace(/[^A-Za-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '') || 'character'
  const projectDir = path.resolve(positional[0] || path.join('.omx', 'character', slug))
  mkdirSync(path.join(projectDir, 'refs'), { recursive: true })
  const manifestPath = path.join(projectDir, 'character.json')
  if (existsSync(manifestPath) && !flags.force) fail('BAD_ARGS', `character.json already exists in ${path.basename(projectDir)} (use --force to overwrite)`)
  const refName = `reference${ext}`
  copyFileSync(src, path.join(projectDir, 'refs', refName))
  const manifest = {
    version: 1, slug, name: flags.name || slug, height_cm: 168,
    views: { front: { image: `refs/${refName}` } },
    notes: 'Auto-created single-view manifest. For a multi-view sheet, add closeup/side/back regions with box/clip (see references/input-layout.md).',
  }
  writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n', 'utf8')
  return { result: { ok: true, command: 'init', code: 'OK', project: path.basename(projectDir), manifest: path.relative(process.cwd(), manifestPath) || 'character.json', next: `node lib/character-modeling.mjs build "${projectDir}"` }, exitCode: 0 }
}

function fullGateResult(gate) {
  return {
    passed: gate.passed, evidence_level: gate.evidence_level, identity_verified: gate.identity_verified,
    mode: gate.mode, failure_codes: gate.failure_codes, partial_reasons: gate.partial_reasons,
    verified_views: gate.verified_views, unverified_views: gate.unverified_views,
  }
}

function cmdBuild(positional, flags) {
  const projectArg = positional[0]
  if (!projectArg) fail('BAD_ARGS', 'build requires a project directory')
  const projectDir = path.resolve(projectArg)
  const parsed = getManifestFor(projectArg)
  const workDir = path.join(projectDir, 'work')
  return withLock(projectDir, () => {
    const doctor = collectDoctor({ modelsRoot: flags['models-root'] || null, blender: flags.blender || null, python: flags.python || null })
    ensureReady(doctor, ['python', 'models', 'blender'])
    log(`[build] project=${path.basename(projectDir)} mode=${parsed.mode} calibrated=${CALIBRATION_VERSION}`)
    mkdirSync(path.join(projectDir, 'renders', 'raw'), { recursive: true })
    mkdirSync(path.join(projectDir, 'model'), { recursive: true })
    log('[build] 1/5 prepare (segmentation, identity anchors, high-res atlases)')
    const prepare = runPrepare(null, { doctor, manifestPath: parsed.manifestPath, workDir })
    const allWarnings = mergeManifestWarnings(prepare, parsed, workDir)
    log(`[build] prepare ok: mode=${prepare.mode}, texture_face_width=${prepare.texture_face_width_px}px, warnings=${prepare.warnings.length}`)
    log('[build] 2/5 mesh (3-view silhouette SDF / marching cubes)')
    const mesh = runMesh(null, { doctor, workDir })
    log(`[build] mesh ok: ${mesh.triangles} tris, watertight=${mesh.watertight}`)
    log('[build] 3/5 render (Blender, per-view projective textures + clay form) + GLB/blend')
    const render = runRender(null, { doctor, workDir, projectDir, flags })
    log(`[build] render ok: ${render.views?.length || 0} views; GLB ${render.glb?.bytes || 0} bytes`)
    log('[build] 4/5 compose (studio background, contact shadow, sheets)')
    runCompose(null, { doctor, projectDir, workDir, flags })
    log('[build] 5/5 gate (fresh metrics + verdict + report)')
    const { gate } = gateForProject({ projectDir, parsed, doctor, workDir })
    if (!gate.passed) {
      const err = new CMError('GATE_FAILED', `identity gate failed: ${gate.failure_codes.join(', ')}`, { stage: 'gate', exitCode: 4 })
      err.details = { gate: fullGateResult(gate), report: 'report.md' }
      throw err
    }
    return {
      result: {
        ok: true, command: 'build', code: 'OK', project: path.basename(projectDir),
        gate: fullGateResult(gate), artifacts: ['identity-gate.json', 'report.md', 'renders/hero_portrait.png', 'renders/turnaround_sheet.png', 'renders/compare_reference.png', 'model/character.glb', 'model/character.blend'],
        warnings: allWarnings,
      },
      exitCode: 0,
    }
  })
}

function cmdGate(positional, flags) {
  const projectArg = positional[0]
  if (!projectArg) fail('BAD_ARGS', 'gate requires a project directory')
  const projectDir = path.resolve(projectArg)
  const parsed = getManifestFor(projectArg)
  const workDir = path.join(projectDir, 'work')
  return withLock(projectDir, () => {
    const doctor = collectDoctor({ modelsRoot: flags['models-root'] || null, blender: flags.blender || null, python: flags.python || null })
    ensureReady(doctor, ['python', 'models'])
    const { gate } = gateForProject({ projectDir, parsed, doctor, workDir })
    if (!gate.passed) {
      const err = new CMError('GATE_FAILED', `identity gate failed: ${gate.failure_codes.join(', ')}`, { stage: 'gate', exitCode: 4 })
      err.details = { gate: fullGateResult(gate), report: 'report.md' }
      throw err
    }
    return { result: { ok: true, command: 'gate', code: 'OK', project: path.basename(projectDir), gate: fullGateResult(gate) }, exitCode: 0 }
  })
}

function cmdReview(positional, flags) {
  const projectArg = positional[0]
  if (!projectArg) fail('BAD_ARGS', 'review requires a project directory')
  const projectDir = path.resolve(projectArg)
  const reviewer = typeof flags.reviewer === 'string' ? flags.reviewer.trim() : ''
  const status = flags.status
  const notes = typeof flags.notes === 'string' ? flags.notes.trim() : ''
  if (!reviewer || !['pass', 'fail'].includes(status) || !notes) fail('REVIEW_ARGS', 'review requires --reviewer <name> --status pass|fail --notes <non-empty text> (after actually looking at the renders)')
  return withLock(projectDir, () => {
    const hashes = {}
    for (const v of FINAL_RENDER_KEYS) {
      const p = path.join(projectDir, 'renders', `${v}.png`)
      if (!existsSync(p)) fail('MISSING_ARTIFACT', `renders/${v}.png not found; run build first`)
      hashes[v] = sha256File(p)
    }
    const review = { reviewer, reviewed_at: new Date().toISOString(), rubric_version: 1, status, notes, views_sha256: hashes }
    writeFileSync(path.join(projectDir, 'visual-review.json'), JSON.stringify(review, null, 2) + '\n', 'utf8')
    return { result: { ok: true, command: 'review', code: 'OK', project: path.basename(projectDir), reviewer, status, views_sha256: hashes }, exitCode: 0 }
  })
}

function cmdReport(positional, flags) {
  const projectArg = positional[0]
  if (!projectArg) fail('BAD_ARGS', 'report requires a project directory')
  const projectDir = path.resolve(projectArg)
  return withLock(projectDir, () => {
    const gp = path.join(projectDir, 'identity-gate.json')
    if (!existsSync(gp)) fail('MISSING_ARTIFACT', 'identity-gate.json not found; run gate first')
    const gate = JSON.parse(readFileSync(gp, 'utf8'))
    const manifest = existsSync(path.join(projectDir, 'character.json')) ? JSON.parse(readFileSync(path.join(projectDir, 'character.json'), 'utf8')) : null
    const prepare = existsSync(path.join(projectDir, 'work', 'prepare.json')) ? JSON.parse(readFileSync(path.join(projectDir, 'work', 'prepare.json'), 'utf8')) : null
    const render = existsSync(path.join(projectDir, 'work', 'render.json')) ? JSON.parse(readFileSync(path.join(projectDir, 'work', 'render.json'), 'utf8')) : null
    writeFileSync(path.join(projectDir, 'report.md'), renderReport({ gate, prepare, manifest, render, projectLabel: path.basename(projectDir) }), 'utf8')
    return { result: { ok: true, command: 'report', code: 'OK', project: path.basename(projectDir), report: 'report.md' }, exitCode: 0 }
  })
}

function cmdSimple(command, positional, flags) {
  const projectArg = positional[0]
  if (!projectArg) fail('BAD_ARGS', `${command} requires a project directory`)
  const projectDir = path.resolve(projectArg)
  const parsed = getManifestFor(projectArg)
  const workDir = path.join(projectDir, 'work')
  return withLock(projectDir, () => {
    const doctor = collectDoctor({ modelsRoot: flags['models-root'] || null, blender: flags.blender || null, python: flags.python || null })
    let extra = {}
    if (command === 'prepare') { ensureReady(doctor, ['python', 'models']); const p = runPrepare(null, { doctor, manifestPath: parsed.manifestPath, workDir }); const merged = mergeManifestWarnings(p, parsed, workDir); extra = { mode: p.mode, texture_face_width_px: p.texture_face_width_px, warnings: merged } }
    else if (command === 'mesh') { ensureReady(doctor, ['python']); const m = runMesh(null, { doctor, workDir }); extra = { triangles: m.triangles, watertight: m.watertight } }
    else if (command === 'render') { ensureReady(doctor, ['python', 'blender']); const r = runRender(null, { doctor, workDir, projectDir, flags }); extra = { views: r.views?.length || 0, glb_bytes: r.glb?.bytes || 0 } }
    else if (command === 'compose') { ensureReady(doctor, ['python']); runCompose(null, { doctor, projectDir, workDir, flags }); extra = {} }
    else fail('UNKNOWN_COMMAND', `unknown command: ${command}`)
    return { result: { ok: true, command, code: 'OK', project: path.basename(projectDir), ...extra }, exitCode: 0 }
  })
}

function cmdSetup(positional, flags) {
  if (!flags['accept-model-license']) fail('BAD_ARGS', 'setup downloads third-party local model weights; pass --accept-model-license after reviewing THIRD_PARTY_NOTICES.md and the upstream licences (InsightFace buffalo_l: non-commercial research; U-2-Net: Apache-2.0)')
  const modelsRoot = resolveModelsRoot(flags['models-root'] || null)
  const py = resolvePython(flags.python || null)
  if (!py.ok) fail('PYTHON_MISSING', 'Python not found; install Python 3.10+ first')
  mkdirSync(modelsRoot, { recursive: true })
  log(`[setup] downloading official model weights into ${modelsRoot} (explicit network step)`)
  runChild('setup', py.bin, [...py.prefix, path.join(LIB_DIR, 'setup_models.py'), '--models-root', modelsRoot], { timeout: 1800000 })
  const d = collectDoctor({ modelsRoot, python: flags.python || null })
  if (!d.models.ok) fail('MODELS_MISSING', 'setup finished but model verification failed', { fix: 're-run setup and check network / disk space / hashes' })
  return { result: { ok: true, command: 'setup', code: 'OK', models_root: modelsRoot, models_ok: d.models.ok, note: 'local model weights verified by SHA-256; no API key required' }, exitCode: 0 }
}

export function runCli(argv, { stdout = process.stdout, stderr = process.stderr } = {}) {
  const jsonWanted = argv.includes('--json')
  if (!argv.length || ['--help', '-h', 'help'].includes(argv[0])) {
    const help = usageText()
    if (jsonWanted) stdout.write(JSON.stringify({ ok: true, command: 'help', code: 'OK', usage: help }, null, 2) + '\n')
    else stdout.write(help + '\n')
    return 0
  }
  let parsed
  try {
    parsed = parseArgv(argv)
    const { command, positional, flags } = parsed
    if (!command || flags.help || command === 'help') {
      const help = usageText()
      if (jsonWanted) stdout.write(JSON.stringify({ ok: true, command: 'help', code: 'OK', usage: help }, null, 2) + '\n')
      else stdout.write(help + '\n')
      return 0
    }
    let out
    if (command === 'doctor') out = cmdDoctor(flags)
    else if (command === 'init') out = cmdInit(positional, flags)
    else if (command === 'build') out = cmdBuild(positional, flags)
    else if (command === 'gate') out = cmdGate(positional, flags)
    else if (command === 'review') out = cmdReview(positional, flags)
    else if (command === 'report') out = cmdReport(positional, flags)
    else if (command === 'setup') out = cmdSetup(positional, flags)
    else if (['prepare', 'mesh', 'render', 'compose'].includes(command)) out = cmdSimple(command, positional, flags)
    else fail('UNKNOWN_COMMAND', `unknown command: ${command} (try --help)`)
    if (command !== 'doctor') {
      if (flags.json) stdout.write(JSON.stringify(out.result, null, 2) + '\n')
      else {
        if (out.result.gate) {
          const g = out.result.gate
          stdout.write(`${out.result.ok ? 'OK' : 'FAIL'} ${command} · passed=${g.passed} evidence=${g.evidence_level} identity=${g.identity_verified}\n`)
        } else stdout.write(`OK ${command}${out.result.project ? ' · ' + out.result.project : ''}\n`)
      }
    }
    return out.exitCode
  } catch (e) {
    const code = e instanceof CMError ? e.code : 'INTERNAL_ERROR'
    const exitCode = e instanceof CMError ? e.exitCode : 5
    const payload = { ok: false, command: parsed?.command || argv[0] || null, code, message: e.message || String(e), stage: e.stage || '', fix: e.fix || '', ...(e.details || {}) }
    if (jsonWanted) stdout.write(JSON.stringify(payload, null, 2) + '\n')
    else stderr.write(`ERROR ${code}: ${e.message || e}\n${e.fix ? 'fix: ' + e.fix + '\n' : ''}`)
    return exitCode
  }
}

function usageText() {
  return [
    'character-modeling — local identity-locked character modelling (no paid API, no runtime network)',
    '',
    'Usage:',
    '  node lib/character-modeling.mjs doctor [--json] [--models-root <dir>] [--blender <exe>]',
    '  node lib/character-modeling.mjs init <project> --image <path> [--name <name>] [--slug <slug>] [--force]',
    '  node lib/character-modeling.mjs build <project> [--models-root <dir>] [--blender <exe>] [--samples N] [--resolution WxH] [--json]',
    '  node lib/character-modeling.mjs gate <project> [--models-root <dir>] [--json]',
    '  node lib/character-modeling.mjs review <project> --reviewer <name> --status pass|fail --notes "<text>" [--json]',
    '  node lib/character-modeling.mjs report <project> [--json]',
    '  node lib/character-modeling.mjs prepare|mesh|render|compose <project> [--json]',
    '  node lib/character-modeling.mjs setup [--models-root <dir>] --accept-model-license [--json]',
    '',
    'Exit codes: 0 ok · 2 usage/manifest · 3 missing local dependency · 4 identity gate failed · 5 runtime failure',
    'A project is a directory containing character.json (see skills/character-modeling/references/input-layout.md).',
  ].join('\n')
}

const invokedDirectly = process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))
if (invokedDirectly) process.exitCode = runCli(process.argv.slice(2))
