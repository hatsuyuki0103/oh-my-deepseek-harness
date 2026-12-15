"""Pure Python math tests for character-modeling (no models / Blender / network).

Run: python -m unittest discover -s test/python -p "test_*.py"
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "lib" / "character-modeling"


def load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, LIB / filename)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


try:
    prepare = load_module("cm_prepare", "prepare.py")
    mesh = load_module("cm_mesh", "mesh.py")
    face_gate = load_module("cm_face_gate", "face_gate.py")
    HAVE_DEPS = True
    IMPORT_ERROR = ""
except Exception as exc:  # pragma: no cover - only on machines missing requirements
    HAVE_DEPS = False
    IMPORT_ERROR = str(exc)


@unittest.skipUnless(HAVE_DEPS, f"python requirements missing: {IMPORT_ERROR}")
class CoreMathTests(unittest.TestCase):
    def test_similarity_fit_recovers_transform(self):
        src = np.array([[10, 20], [80, 25], [45, 60], [20, 55], [75, 58]], dtype=np.float64)
        theta = np.deg2rad(17.0)
        s = 0.43
        R = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
        dst = (src @ R.T) * s + np.array([100.0, 15.0])
        m, resid = prepare.fit_similarity(src, dst)
        self.assertLess(float(resid.mean()), 1e-3)
        self.assertLess(float(resid.max()), 1e-3)
        pred = src @ m[:, :2].T + m[:, 2]
        self.assertLess(float(np.abs(pred - dst).max()), 1e-3)

    def test_similarity_fit_bad_correspondence_has_high_residual(self):
        src = np.array([[10, 20], [80, 25], [45, 60], [20, 55], [75, 58]], dtype=np.float64)
        dst = np.array([[200, 200], [250, 200], [225, 240], [200, 235], [260, 100]], dtype=np.float64)
        _, resid = prepare.fit_similarity(src, dst)
        self.assertGreater(float(resid.mean()), 5.0)

    def test_clean_mask_keeps_largest_blob_and_drops_noise(self):
        alpha = np.zeros((200, 300), dtype=np.float32)
        alpha[30:160, 60:200] = 1.0
        alpha[5:8, 5:8] = 1.0  # speck
        alpha[180:190, 280:290] = 0.9  # noise blob below 2% of largest
        binary, soft = prepare.clean_mask(alpha)
        self.assertEqual(binary[100, 100], True)
        self.assertEqual(binary[6, 6], False)
        self.assertEqual(binary[185, 285], False)
        self.assertAlmostEqual(float(soft[100, 100]), 1.0, places=3)

    def test_clean_mask_clip_polygon(self):
        alpha = np.ones((100, 100), dtype=np.float32)
        # left half only
        binary, _ = prepare.clean_mask(alpha, clip_poly=[[0, 0], [50, 0], [50, 100], [0, 100]])
        self.assertTrue(binary[50, 20])
        self.assertFalse(binary[50, 80])

    def test_normalize_view_pair_geometry_mask_and_highres_texture_share_frame(self):
        img = np.zeros((200, 300, 3), dtype=np.uint8)
        img[:] = (10, 20, 30)
        img[40:180, 80:220] = (200, 150, 100)
        mask = np.zeros((200, 300), dtype=bool)
        mask[40:180, 130:170] = True
        kps = np.array([[138.0, 80.0], [162.0, 82.0], [150.0, 100.0], [140.0, 130.0], [160.0, 128.0]])
        out = prepare.normalize_view_pair(img, mask, 256, 1280, kps)
        self.assertEqual(out["mask"].shape, (768, 256))
        self.assertEqual(out["tex"].shape, (3840, 1280, 3))
        self.assertTrue(out["mask_tex"].shape == (3840, 1280))
        # geometry mask bbox: full 768 height, ~centered width
        ys, xs = np.where(out["mask"] > 0.5)
        self.assertEqual(int(ys.max() - ys.min() + 1), 768)
        self.assertLessEqual(abs((xs.min() + xs.max()) / 2 - 127.5), 1.5)
        # high-res mask height matches texture rows and shares center
        yst, xst = np.where(out["mask_tex"])
        self.assertGreaterEqual(int(yst.max() - yst.min() + 1), 3700)
        # mask/texture kps stay in the same normalized frame (scale ratio ~= 5)
        ratio = (out["kps_tex"][1, 0] - out["kps_tex"][0, 0]) / (out["kps_mask"][1, 0] - out["kps_mask"][0, 0])
        self.assertAlmostEqual(float(ratio), 5.0, delta=0.05)
        self.assertAlmostEqual(float(out["kps_tex"][0, 0] / 5.0), float(out["kps_mask"][0, 0]), delta=2.0)

    def test_signed_distance_positive_inside(self):
        mask = np.zeros((100, 100), dtype=bool)
        mask[30:70, 20:80] = True
        sd = mesh.signed_distance_2d(mask, 0.01)
        self.assertGreater(float(sd[50, 50]), 0.05)
        self.assertLess(float(sd[5, 5]), 0.0)
        self.assertLess(float(sd[50, 90]), 0.0)

    def test_sample_sd_respects_orientation(self):
        # sd map: value 1 on left column, 2 on right column (increasing with x)
        sd = np.tile(np.linspace(0, 1, 100, dtype=np.float32), (10, 1))
        # Sample inside both axes: z=0 is the half-pixel boundary of row 0 and
        # must stay outside (cval=-0.5) to keep the visual hull watertight.
        out = mesh.sample_sd(sd, np.array([0.02, 0.98]), np.array([0.05, 0.95]), 0.0, 1.0, 0.0, 1.0)
        self.assertEqual(out.shape, (2, 2))
        self.assertLess(float(out[0, 0]), 0.10)
        self.assertGreater(float(out[1, 0]), 0.95)
        # z is separable; both rows close
        self.assertAlmostEqual(float(out[0, 0]), float(out[0, 1]), delta=0.02)
        # explicit boundary semantics: z=0.0 lies outside the sampled footprint
        edge = mesh.sample_sd(sd, np.array([0.5]), np.array([0.0]), 0.0, 1.0, 0.0, 1.0)
        self.assertEqual(float(edge[0, 0]), -0.5)

    def test_mask_bbox_and_transform_helpers(self):
        m = np.zeros((50, 80), dtype=bool)
        m[10:30, 15:50] = True
        self.assertEqual(prepare.crop_bbox_from_mask(m), (15, 10, 50, 30))
        with self.assertRaises(ValueError):
            prepare.crop_bbox_from_mask(np.zeros((5, 5), dtype=bool))

    # ── gate math (face_gate.py pure helpers) ──────────────────────────────
    def test_gate_cosine_and_ssim(self):
        a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        b = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        self.assertAlmostEqual(face_gate._cosine(a, b), 1.0, places=6)
        self.assertAlmostEqual(face_gate._cosine(a, -b), -1.0, places=6)
        self.assertIsNone(face_gate._cosine(None, b))
        self.assertIsNone(face_gate._cosine(np.zeros(3), b))  # zero norm -> invalid, not a pass
        g = np.zeros((32, 32), dtype=np.uint8); g[8:24, 8:24] = 200
        self.assertAlmostEqual(face_gate._ssim(g, g.copy()), 1.0, places=6)
        self.assertLess(face_gate._ssim(g, np.zeros_like(g)), 0.5)

    def test_gate_sharpness_ratio_math(self):
        rng = np.random.default_rng(7)
        sharp = rng.integers(0, 255, size=(64, 64), dtype=np.uint8)
        # Do not require cv2 here: emulate blur with a box filter from numpy.
        k = 5
        pad = np.pad(sharp.astype(np.float32), k // 2, mode="edge")
        win = np.lib.stride_tricks.sliding_window_view(pad, (k, k)).mean(axis=(-1, -2))
        v_sharp = face_gate._laplacian_var(sharp)
        v_blur = face_gate._laplacian_var(win.astype(np.uint8))
        self.assertGreater(v_sharp, v_blur)
        self.assertGreater(v_sharp / max(v_blur, 1e-9), 1.0)

    def test_gate_landmark_nrmse_formula(self):
        bbox = [10.0, 20.0, 110.0, 220.0]  # w=100, h=200
        kps = [[30.0, 60.0], [80.0, 65.0], [55.0, 110.0], [40.0, 160.0], [85.0, 155.0]]
        self.assertAlmostEqual(face_gate._landmark_nrmse(kps, bbox, kps, bbox), 0.0, places=9)
        # whole-set scaling/translation of the normalized geometry should not change NRMSE
        moved = [[x * 2 + 100, y * 0.5 - 30] for x, y in kps]
        moved_bbox = [120.0, -20.0, 320.0, 80.0]  # same relative positions after renormalisation
        self.assertAlmostEqual(face_gate._landmark_nrmse(moved, moved_bbox, kps, bbox), 0.0, places=6)
        shifted = [[x + 5, y] for x, y in kps]
        val = face_gate._landmark_nrmse(shifted, bbox, kps, bbox)
        self.assertGreater(val, 0.01)
        self.assertIsNone(face_gate._landmark_nrmse(None, bbox, kps, bbox))

    def test_gate_silhouette_iou(self):
        m = np.zeros((80, 60), dtype=bool); m[10:70, 15:45] = True
        self.assertAlmostEqual(face_gate._mask_iou(m, m.copy()), 1.0, places=9)
        tiny = np.zeros_like(m); tiny[30:40, 25:35] = True
        self.assertLess(face_gate._mask_iou(m, tiny), 0.2)
        # bbox-normalised 256x512 masks: different resolutions are comparable
        a = face_gate._norm_mask(m)
        self.assertEqual(a.shape, (512, 256))
        b = face_gate._norm_mask(np.kron(m.astype(np.uint8), np.ones((2, 2), dtype=np.uint8)).astype(bool))
        self.assertGreater(face_gate._mask_iou(a, b), 0.90)

    def test_gate_rgba_composite_uses_neutral_gray(self):
        rgba = np.zeros((4, 4, 4), dtype=np.uint8)
        rgba[..., 3] = 255  # fully transparent pixel (alpha=255 means opaque in RGBA)
        rgba[..., :3] = 10
        out = face_gate._composite_on_gray(rgba)
        self.assertEqual(out.shape, (4, 4, 3))
        self.assertEqual(int(out[0, 0, 0]), 10)
        rgba[..., 3] = 0
        out2 = face_gate._composite_on_gray(rgba)
        self.assertEqual(int(out2[0, 0, 0]), face_gate.STUDIO_GRAY)

    def test_example_mesh_uv_and_render_contract(self):
        """T-P05 / T-P11: real example mesh has per-corner UVs, 3 materials, and
        render.json reimport agrees with the mesh (skipped if example is absent)."""
        ex = ROOT / "examples" / "character-modeling" / "qingdai"
        mesh_path = ex / "work" / "mesh.npz"
        if not mesh_path.is_file():
            self.skipTest("example work/mesh.npz not generated in this checkout")
        d = np.load(mesh_path)
        V, F, UV = d["vertices"], d["faces"], d["uvs"]
        self.assertEqual(V.ndim, 2); self.assertEqual(V.shape[1], 3)
        self.assertEqual(F.ndim, 2); self.assertEqual(F.shape[1], 3)
        self.assertEqual(UV.shape, (len(F), 3, 2))
        for key in ("uv_front", "uv_back", "uv_side_left", "uv_side_right"):
            a = d[key]
            self.assertEqual(a.shape, (len(F), 3, 2))
            self.assertGreaterEqual(float(a.min()), 0.0)
            self.assertLessEqual(float(a.max()), 1.0)
        mids = d["material_ids"]
        self.assertTrue(set(np.unique(mids)).issubset({0, 1, 2}))  # front/back/side only
        # per-corner UVs must differ within most triangles (regression: face-constant UV faceting)
        diff = np.abs(UV[:, 0, :] - UV[:, 1, :]).max(axis=1)
        self.assertGreater(float((diff > 1e-6).mean()), 0.8)
        rp = ex / "work" / "render.json"
        if rp.is_file():
            r = __import__("json").loads(rp.read_text(encoding="utf-8"))
            self.assertEqual(len(r["views"]), 5)
            self.assertEqual({v["view"] for v in r["views"]}, {"hero_portrait", "front", "side", "back", "form_three_quarter"})
            self.assertEqual(r["reimport"]["triangles"], int(len(F)))
            self.assertEqual(len(r["reimport"]["materials"]), 3)
            self.assertEqual(len(r["reimport"]["images"]), 3)


if __name__ == "__main__":
    unittest.main()
