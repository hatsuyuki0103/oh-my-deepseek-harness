#!/usr/bin/env python
"""character-modeling / prepare stage.

Local-only segmentation, identity anchors, canonical view masks and high-res
projected atlases. No network access; models are loaded from a local directory.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage as ndi


ATLAS_H = 768
FRONT_W = 256
SIDE_W = 200
TEX_SCALE = 5
TEX_H = ATLAS_H * TEX_SCALE
FRONT_TEX_W = FRONT_W * TEX_SCALE
SIDE_TEX_W = SIDE_W * TEX_SCALE


class CMError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def read_rgb(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"))


def write_rgb(path: Path, arr: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).save(path)


def write_gray(path: Path, arr: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).save(path)


def read_rgba(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGBA"))


class Tools:
    def __init__(self, models_root: Path):
        import onnxruntime as ort
        from insightface.app import FaceAnalysis

        self.ort = ort
        u2net_path = models_root / "u2net_human_seg.onnx"
        model_dir = models_root / "insightface" / "models" / "buffalo_l"
        if not u2net_path.is_file() or not (model_dir / "det_10g.onnx").is_file() or not (model_dir / "w600k_r50.onnx").is_file():
            raise CMError("MODELS_MISSING", f"local models missing under {models_root}; run doctor / setup --accept-model-license")
        self.u2net = ort.InferenceSession(
            str(u2net_path),
            providers=["CPUExecutionProvider"],
        )
        self.face = FaceAnalysis(
            name=str(model_dir),
            providers=["CPUExecutionProvider"],
            allowed_modules=["detection", "recognition"],
        )
        self.face.prepare(ctx_id=-1, det_size=(640, 640))

    def human_alpha(self, rgb: np.ndarray) -> np.ndarray:
        h, w = rgb.shape[:2]
        inp = cv2.resize(rgb, (320, 320), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
        inp = ((inp - mean) / std).transpose(2, 0, 1)[None, ...]
        name = self.u2net.get_inputs()[0].name
        out = self.u2net.run(None, {name: inp})[0][0, 0]
        out = (out - out.min()) / max(1e-8, out.max() - out.min())
        return cv2.resize(out, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)

    def faces(self, rgb: np.ndarray):
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        fs = self.face.get(bgr)
        return sorted(fs, key=lambda f: float(f.det_score), reverse=True)


def clean_mask(alpha: np.ndarray, clip_poly: list[list[int]] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Return binary clean mask + soft alpha (same HxW)."""
    a = np.asarray(alpha, dtype=np.float32).copy()
    if clip_poly:
        poly = np.asarray(clip_poly, dtype=np.int32).reshape(-1, 2)
        keep = np.zeros(a.shape, dtype=np.uint8)
        cv2.fillPoly(keep, [poly], 1)
        a *= keep
    binary = a > 0.5
    # Remove isolated noise, keep top components by area.
    lab, n = ndi.label(binary)
    if n == 0:
        return binary, a
    areas = ndi.sum(binary, lab, range(1, n + 1))
    keep_ids = [i + 1 for i, area in enumerate(areas) if area >= max(40.0, 0.02 * float(areas.max()))]
    binary = np.isin(lab, keep_ids)
    binary = ndi.binary_closing(binary, structure=np.ones((3, 3)), iterations=1)
    binary = ndi.binary_fill_holes(binary)
    binary = ndi.binary_opening(binary, structure=np.ones((2, 2)), iterations=1)
    # Re-fill after opening.
    binary = ndi.binary_fill_holes(binary)
    soft = a * ndi.binary_dilation(binary, iterations=2)
    return binary, np.clip(soft, 0, 1)


def crop_bbox_from_mask(mask: np.ndarray, pad: int = 0) -> tuple[int, int, int, int]:
    ys, xs = np.where(mask)
    if len(xs) == 0:
        raise ValueError("empty mask")
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    h, w = mask.shape
    return max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)


def normalize_view(img: np.ndarray, mask: np.ndarray, out_h: int, out_w: int, face_kps: np.ndarray | None = None):
    """Crop to bbox of mask, scale to out_h high, center on out_w canvas.

    Returns (canvas_rgb, canvas_mask, transform) where transform maps original
    crop coordinates -> canvas coordinates.
    """
    x0, y0, x1, y1 = crop_bbox_from_mask(mask)
    h = y1 - y0
    s = out_h / h
    nw = max(1, int(round((x1 - x0) * s)))
    crop_img = Image.fromarray(img[y0:y1, x0:x1]).resize((nw, out_h), Image.Resampling.LANCZOS)
    crop_mask = Image.fromarray((mask[y0:y1, x0:x1].astype(np.uint8) * 255)).resize((nw, out_h), Image.Resampling.LANCZOS)
    canvas = np.zeros((out_h, out_w, 3), dtype=np.float32)
    cmask = np.zeros((out_h, out_w), dtype=np.float32)
    ox = (out_w - nw) // 2
    canvas[:, ox:ox + nw] = np.asarray(crop_img, dtype=np.float32)
    cmask[:, ox:ox + nw] = np.asarray(crop_mask, dtype=np.float32) / 255.0
    cmask = (cmask > 0.5).astype(np.float32)
    transform = {"x0": float(x0), "y0": float(y0), "s": float(s), "ox": float(ox), "out_h": out_h}

    def map_pts(pts):
        if pts is None:
            return None
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
        q = np.empty_like(p)
        q[:, 0] = ox + (p[:, 0] - x0) * s
        q[:, 1] = (p[:, 1] - y0) * s
        return q

    return canvas, cmask, transform, map_pts(face_kps)


def normalize_view_pair(
    img: np.ndarray,
    mask: np.ndarray,
    out_w_mask: int,
    out_w_tex: int,
    face_kps: np.ndarray | None = None,
    mask_h: int = ATLAS_H,
    tex_h: int = TEX_H,
):
    """Build both the geometry mask (e.g. 256x768) and the high-res texture atlas
    (e.g. 768x2304) from the same mask bbox, keeping a shared normalized frame."""
    x0, y0, x1, y1 = crop_bbox_from_mask(mask)
    h = y1 - y0
    w = x1 - x0
    # Preserve aspect ratio. Normal tall figures are height-fitted; broad
    # inputs (e.g. a closeup/bust used as the only front view) are width-fitted
    # and vertically centered instead of being squashed to the 1:3 front atlas.
    s_mask = min(mask_h / h, out_w_mask / w)
    nw_mask = max(1, min(out_w_mask, int(round(w * s_mask))))
    nh_mask = max(1, min(mask_h, int(round(h * s_mask))))
    ox_mask = (out_w_mask - nw_mask) // 2
    oy_mask = (mask_h - nh_mask) // 2
    crop_mask = Image.fromarray((mask[y0:y1, x0:x1].astype(np.uint8) * 255)).resize((nw_mask, nh_mask), Image.Resampling.LANCZOS)
    cmask = np.zeros((mask_h, out_w_mask), dtype=np.float32)
    cmask[oy_mask:oy_mask + nh_mask, ox_mask:ox_mask + nw_mask] = np.asarray(crop_mask, dtype=np.float32) / 255.0
    cmask = (cmask > 0.5).astype(np.float32)

    s_tex = min(tex_h / h, out_w_tex / w)
    nw_tex = max(1, min(out_w_tex, int(round(w * s_tex))))
    nh_tex = max(1, min(tex_h, int(round(h * s_tex))))
    ox_tex = (out_w_tex - nw_tex) // 2
    oy_tex = (tex_h - nh_tex) // 2
    crop_mask_tex = Image.fromarray((mask[y0:y1, x0:x1].astype(np.uint8) * 255)).resize((nw_tex, nh_tex), Image.Resampling.LANCZOS)
    crop_img = Image.fromarray(img[y0:y1, x0:x1]).resize((nw_tex, nh_tex), Image.Resampling.LANCZOS)
    canvas = np.zeros((tex_h, out_w_tex, 3), dtype=np.float32)
    canvas[oy_tex:oy_tex + nh_tex, ox_tex:ox_tex + nw_tex] = np.asarray(crop_img, dtype=np.float32)
    cmask_tex = np.zeros((tex_h, out_w_tex), dtype=np.float32)
    cmask_tex[oy_tex:oy_tex + nh_tex, ox_tex:ox_tex + nw_tex] = np.asarray(crop_mask_tex, dtype=np.float32) / 255.0
    cmask_tex = cmask_tex > 0.5
    # Return the geometry mask transform for the lower-res mask canvas, and the
    # texture transform for the high-res canvas.
    tf_mask = {"x0": float(x0), "y0": float(y0), "s": float(s_mask), "ox": float(ox_mask), "oy": float(oy_mask), "out_h": mask_h}
    tf_tex = {"x0": float(x0), "y0": float(y0), "s": float(s_tex), "ox": float(ox_tex), "oy": float(oy_tex), "out_h": tex_h}
    mapped_mask = None
    mapped_tex = None
    if face_kps is not None:
        p = np.asarray(face_kps, dtype=np.float64).reshape(-1, 2)
        mapped_mask = np.empty_like(p)
        mapped_mask[:, 0] = ox_mask + (p[:, 0] - x0) * s_mask
        mapped_mask[:, 1] = oy_mask + (p[:, 1] - y0) * s_mask
        mapped_tex = np.empty_like(p)
        mapped_tex[:, 0] = ox_tex + (p[:, 0] - x0) * s_tex
        mapped_tex[:, 1] = oy_tex + (p[:, 1] - y0) * s_tex
    return {
        "tex": canvas, "mask": cmask, "mask_tex": cmask_tex, "tf_mask": tf_mask, "tf_tex": tf_tex,
        "kps_mask": mapped_mask, "kps_tex": mapped_tex,
    }


def bleed_rgb(rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Extend foreground colours into background so bilinear sampling at a
    silhouette never picks up the studio backdrop or a grey halo."""
    if mask.all() or not mask.any():
        return rgb
    mask = ndi.binary_erosion(mask, iterations=2) if mask.sum() > 200 else mask
    if not mask.any():
        return rgb
    inds = ndi.distance_transform_edt(~mask, return_distances=False, return_indices=True)
    return rgb[inds[0], inds[1]]


def fit_similarity(src: np.ndarray, dst: np.ndarray):
    m, inliers = cv2.estimateAffinePartial2D(
        np.asarray(src, dtype=np.float32).reshape(-1, 1, 2),
        np.asarray(dst, dtype=np.float32).reshape(-1, 1, 2),
        method=cv2.LMEDS,
    )
    if m is None:
        raise RuntimeError("estimateAffinePartial2D failed")
    pred = cv2.transform(np.asarray(src, dtype=np.float32).reshape(-1, 1, 2), m).reshape(-1, 2)
    resid = np.linalg.norm(pred - np.asarray(dst).reshape(-1, 2), axis=1)
    return m, resid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--models-root", required=True)
    args = ap.parse_args()

    manifest_path = Path(args.manifest).resolve()
    project = manifest_path.parent
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except Exception as e:
        raise CMError("BAD_MANIFEST", f"cannot read manifest: {e}")
    if not isinstance(manifest.get("views"), dict) or "front" not in manifest["views"]:
        raise CMError("NO_FRONT_VIEW", "manifest.views.front is required")
    height_cm = float(manifest.get("height_cm", 168))
    if not (120 <= height_cm <= 230):
        raise CMError("BAD_MANIFEST", f"height_cm out of range: {height_cm}")
    height_m = height_cm / 100.0
    tools = Tools(Path(args.models_root).resolve())

    views = manifest["views"]
    # Group views by source image to run segmentation once per image.
    sources = {}
    for name, spec in views.items():
        img_rel = spec["image"]
        img_path = (project / img_rel).resolve()
        sources.setdefault(str(img_path), {"path": img_path, "views": []})
        sources[str(img_path)]["views"].append((name, spec))

    prepared_images = {}
    all_faces = {}
    for sp, info in sources.items():
        if not info["path"].is_file():
            raise CMError("MISSING_IMAGE", f"reference image not found: {info['path'].name}")
        try:
            rgb = read_rgb(info["path"])
        except Exception as e:
            raise CMError("IMAGE_DECODE", f"cannot decode image {info['path'].name}: {e}")
        if min(rgb.shape[0], rgb.shape[1]) < 128:
            raise CMError("INPUT_TOO_SMALL", f"reference image {info['path'].name} is smaller than 128px")
        alpha = tools.human_alpha(rgb)
        faces = tools.faces(rgb)
        prepared_images[sp] = {"rgb": rgb, "alpha": alpha, "faces": faces}
        print(f"[seg] {info['path'].name}: {rgb.shape[1]}x{rgb.shape[0]} faces={len(faces)}")

    raw_masks = {}
    crops = {}
    warnings: list[str] = []
    for vname, spec in views.items():
        img_path = str((project / spec["image"]).resolve())
        rgb = prepared_images[img_path]["rgb"]
        alpha = prepared_images[img_path]["alpha"]
        box = spec.get("box")
        H, W = alpha.shape
        if box is None:
            box = [0, 0, W, H]
        x0, y0, x1, y1 = [int(round(v)) for v in box]
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(W, x1), min(H, y1)
        if x1 <= x0 or y1 <= y0:
            raise CMError("BAD_BOX", f"bad box for {vname}: {box}")
        clip = spec.get("clip")
        if clip is not None:
            if not isinstance(clip, list) or len(clip) < 3 or any(not isinstance(p, (list, tuple)) or len(p) != 2 for p in clip):
                raise CMError("BAD_MANIFEST", f"bad clip polygon for {vname}")
        clean_full, soft_full = clean_mask(alpha, clip)
        m = clean_full[y0:y1, x0:x1]
        a = soft_full[y0:y1, x0:x1]
        if int(m.sum()) < 64:
            raise CMError("NO_FIGURE", f"no visible figure inside {vname} box/clip")
        c = rgb[y0:y1, x0:x1].copy()
        if vname == "side" and spec.get("facing", "left") == "right":
            c = c[:, ::-1].copy()
            m = m[:, ::-1].copy()
            a = a[:, ::-1].copy()
            # side is not used for face overlay; no kps mapping needed
        raw_masks[vname] = (m, a)
        crops[vname] = c
        # Also write visual masks for debugging/evidence
        write_gray(work / f"masks/source_{vname}.png", np.where(m, a, 0) * 255)
        print(f"[mask] {vname}: box={x0},{y0},{x1},{y1} area={int(m.sum())}")

    # ---- Face anchors in original full images ----
    closeup_spec = views.get("closeup")
    front_spec = views["front"]
    front_path = str((project / front_spec["image"]).resolve())
    closeup_path = str((project / closeup_spec["image"]).resolve()) if closeup_spec else None

    def pick_face(faces, region_box, min_score=0.45):
        best = None
        for f in faces:
            cx = (f.bbox[0] + f.bbox[2]) / 2
            cy = (f.bbox[1] + f.bbox[3]) / 2
            if region_box:
                bx0, by0, bx1, by1 = region_box
                if not (bx0 <= cx <= bx1 and by0 <= cy <= by1):
                    continue
            if float(f.det_score) < min_score:
                continue
            area = (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])
            if best is None or area > best[0]:
                best = (area, f)
        return best[1] if best else None

    anchor_face = None
    anchor_source = None
    anchor_img = None
    closeup_face = None
    front_face = None
    if closeup_spec is not None:
        closeup_face = pick_face(prepared_images[closeup_path]["faces"], closeup_spec.get("box"))
    if closeup_face is not None:
        anchor_face = closeup_face
        anchor_source = "closeup"
        anchor_img = prepared_images[closeup_path]["rgb"]
    else:
        front_face = pick_face(prepared_images[front_path]["faces"], front_spec.get("box"))
        if front_face is None:
            raise CMError("FACE_NOT_DETECTED", "no usable face in closeup/front reference; provide a clearer closeup or frontal image")
        anchor_face = front_face
        anchor_source = "front"
        anchor_img = prepared_images[front_path]["rgb"]
        warnings.append("closeup face unavailable; identity anchor taken from front view")
    front_face = pick_face(prepared_images[front_path]["faces"], front_spec.get("box"))
    if front_face is None:
        front_face = None
        warnings.append("front full-body face not detected; identity overlay disabled")

    # Anchor crop: around face bbox with context, clamped to image.
    bx0, by0, bx1, by1 = [float(v) for v in anchor_face.bbox]
    bw, bh = bx1 - bx0, by1 - by0
    mrg_x, mrg_y = 0.45 * bw, 0.35 * bh
    ax0 = int(max(0, math.floor(bx0 - mrg_x)))
    ay0 = int(max(0, math.floor(by0 - mrg_y)))
    ax1 = int(min(anchor_img.shape[1], math.ceil(bx1 + mrg_x)))
    ay1 = int(min(anchor_img.shape[0], math.ceil(by1 + mrg_y)))
    anchor = anchor_img[ay0:ay1, ax0:ax1]
    (work / "identity").mkdir(parents=True, exist_ok=True)
    write_rgb(work / "identity/anchor.png", anchor)
    anchor_kps = np.asarray(anchor_face.kps, dtype=np.float64) - np.array([ax0, ay0])
    anchor_data = {
        "source": anchor_source,
        "anchor_path": "identity/anchor.png",
        "bbox_in_anchor": [bx0 - ax0, by0 - ay0, bx1 - ax0, by1 - ay0],
        "kps": anchor_kps.round(2).tolist(),
        "det_score": round(float(anchor_face.det_score), 4),
        "embedding_norm": round(float(np.linalg.norm(anchor_face.embedding)), 3),
        "face_width_px": round(float(anchor_face.bbox[2] - anchor_face.bbox[0]), 1),
    }
    # Independent front-view face reference (never the closeup): used by the
    # cross-view gate so the closeup-projected render is not only self-checked.
    front_ref_data = None
    if front_face is not None and anchor_source == "closeup":
        fimg = prepared_images[front_path]["rgb"]
        fb = [float(v) for v in front_face.bbox]
        fbw, fbh = fb[2] - fb[0], fb[3] - fb[1]
        ex = 0.75 * fbw
        ey = 0.65 * fbh
        rx0 = int(max(0, math.floor(fb[0] - ex)))
        ry0 = int(max(0, math.floor(fb[1] - ey)))
        rx1 = int(min(fimg.shape[1], math.ceil(fb[2] + ex)))
        ry1 = int(min(fimg.shape[0], math.ceil(fb[3] + ey)))
        write_rgb(work / "identity/front_reference.png", fimg[ry0:ry1, rx0:rx1])
        front_ref_data = {
            "path": "identity/front_reference.png",
            "source": "front",
            "bbox_in_crop": [fb[0] - rx0, fb[1] - ry0, fb[2] - rx0, fb[3] - ry0],
            "kps_in_crop": (np.asarray(front_face.kps, dtype=np.float64) - np.array([rx0, ry0])).round(2).tolist(),
            "det_score": round(float(front_face.det_score), 4),
        }

    # ---- Canonicalize atlas views (geometry mask at 768px height, textures at 3x) ----
    front_origin = front_spec.get("box") or [0, 0, 1, 1]
    front_kps_full = np.asarray(front_face.kps, dtype=np.float64) if front_face is not None else None
    front_kps_crop = front_kps_full - np.array([front_origin[0], front_origin[1]]) if front_kps_full is not None else None
    fp = normalize_view_pair(
        crops["front"], raw_masks["front"][0], FRONT_W, FRONT_TEX_W, front_kps_crop,
    )
    front_mask_tex = fp["mask_tex"]
    front_img = bleed_rgb(fp["tex"], front_mask_tex)
    front_mask = fp["mask"]
    front_tf = fp["tf_mask"]
    front_canon_kps = fp["kps_mask"]
    front_canon_tex_kps = fp["kps_tex"]
    write_gray(work / "masks/canonical_front.png", front_mask * 255)

    side_spec = views.get("side")
    back_spec = views.get("back")
    if side_spec is not None and back_spec is not None:
        mode = "multi"
    elif side_spec is not None:
        mode = "front-side"
    elif back_spec is not None:
        mode = "front-back"
    else:
        mode = "single"
    if side_spec is not None:
        sp = normalize_view_pair(crops["side"], raw_masks["side"][0], SIDE_W, SIDE_TEX_W)
        side_mask, side_mask_tex = sp["mask"], sp["mask_tex"]
        side_img = bleed_rgb(sp["tex"], side_mask_tex)
        write_gray(work / "masks/canonical_side.png", side_mask * 255)
    else:
        warnings.append("side view missing: synthesized conservative depth prior; side/back textures approximated")
        side_mask = np.zeros((ATLAS_H, SIDE_W), dtype=np.float32)
        for y in range(ATLAS_H):
            xs = np.flatnonzero(front_mask[y] > 0.5)
            if len(xs) == 0:
                continue
            w = xs.max() - xs.min() + 1
            depth = max(8.0, 0.60 * w)
            half = min(SIDE_W / 2 - 2, depth / 2)
            c = SIDE_W / 2
            xa, xb = int(round(c - half)), int(round(c + half))
            side_mask[y, max(0, xa):min(SIDE_W, xb)] = 1.0
        xc = (FRONT_TEX_W - SIDE_TEX_W) // 2
        side_img = front_img[:, xc:xc + SIDE_TEX_W].copy()
        side_mask_tex = cv2.resize(side_mask, (SIDE_TEX_W, TEX_H), interpolation=cv2.INTER_LINEAR) > 0.5
        side_img = bleed_rgb(side_img, side_mask_tex)
        write_gray(work / "masks/canonical_side.png", side_mask * 255)

    if back_spec is not None:
        bp = normalize_view_pair(crops["back"], raw_masks["back"][0], FRONT_W, FRONT_TEX_W)
        back_mask, back_mask_tex = bp["mask"], bp["mask_tex"]
        back_img = bleed_rgb(bp["tex"], back_mask_tex)
        write_gray(work / "masks/canonical_back.png", back_mask * 255)
    else:
        back_mask = front_mask[:, ::-1].copy()
        back_mask_tex = front_mask_tex[:, ::-1].copy()
        back_img = front_img[:, ::-1].copy()
        warnings.append("back view missing: mirrored front used for back")
        write_gray(work / "masks/canonical_back.png", back_mask * 255)

    # ---- Identity overlay: closeup -> front atlas (high-res texture coordinates) ----
    overlay_info = {"applied": False}
    atlas_front = front_img.copy()
    if closeup_face is not None and front_face is not None and closeup_spec is not None:
        closeup_rgb = bleed_rgb(crops["closeup"].astype(np.float32), raw_masks["closeup"][1] > 0.75)
        closeup_alpha = raw_masks["closeup"][1]
        cb = closeup_spec.get("box") or [0, 0, 1, 1]
        ck_full = np.asarray(closeup_face.kps, dtype=np.float32)
        ck_crop = ck_full - np.array([cb[0], cb[1]], dtype=np.float32)
        try:
            m_sim, resid = fit_similarity(ck_crop, front_canon_tex_kps)
            resid_mean = float(resid.mean())
            resid_max = float(resid.max())
            resid_mean_mask = resid_mean / TEX_SCALE
            resid_max_mask = resid_max / TEX_SCALE
            overlay_info.update({
                "applied": True,
                "residual_mean_px": round(resid_mean, 2),
                "residual_max_px": round(resid_max, 2),
                "residual_mean_mask_px": round(resid_mean_mask, 2),
                "residual_max_mask_px": round(resid_max_mask, 2),
            })
            if resid_mean_mask > 8.0:
                raise CMError("OVERLAY_MISALIGNED", f"closeup->front landmark residual {resid_mean_mask:.1f}px at canonical scale (>8px)")
            if resid_mean_mask > 4.0:
                warnings.append(f"closeup->front landmark residual elevated ({resid_mean_mask:.1f}px at canonical scale)")
            warped_rgb = cv2.warpAffine(closeup_rgb, m_sim, (FRONT_TEX_W, TEX_H), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
            warped_a = cv2.warpAffine(closeup_alpha.astype(np.float32), m_sim, (FRONT_TEX_W, TEX_H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            tftex = fp["tf_tex"]
            fx0 = tftex["ox"] + (float(front_face.bbox[0]) - float(front_origin[0]) - tftex["x0"]) * tftex["s"]
            fx1 = tftex["ox"] + (float(front_face.bbox[2]) - float(front_origin[0]) - tftex["x0"]) * tftex["s"]
            fy0 = tftex["oy"] + (float(front_face.bbox[1]) - float(front_origin[1]) - tftex["y0"]) * tftex["s"]
            fy1 = tftex["oy"] + (float(front_face.bbox[3]) - float(front_origin[1]) - tftex["y0"]) * tftex["s"]
            face_h = fy1 - fy0
            face_w = fx1 - fx0
            overlay_info["face_width_px"] = round(face_w, 1)
            face_cx_tex = (fx0 + fx1) / 2
            chin_tex = fy1
            limit_y = int(min(TEX_H, chin_tex + 42 * TEX_SCALE))
            limit_y = max(limit_y, int(chin_tex + 30 * TEX_SCALE))
            overlay_info["limit_y"] = limit_y
            yy = np.arange(TEX_H, dtype=np.float32)[:, None]
            xx = np.arange(FRONT_TEX_W, dtype=np.float32)[None, :]
            fade0 = max(0.0, limit_y - 22.0 * TEX_SCALE)
            vfade = np.clip((limit_y - yy) / max(1.0, limit_y - fade0), 0.0, 1.0)
            # Mask + texture agreement: use the warped closeup hair silhouette
            # for the head above the neck. This removes both the grey backdrop
            # halo and any radial bleed bands inside the head silhouette.
            core_tex = ndi.binary_fill_holes(warped_a > 0.5)
            core_tex = ndi.binary_opening(core_tex, structure=np.ones((2, 2)), iterations=1)
            core_mask = cv2.resize(core_tex.astype(np.uint8), (FRONT_W, ATLAS_H), interpolation=cv2.INTER_AREA) > 0
            chin_mask = int(round(chin_tex / TEX_SCALE))
            merge_row = int(min(ATLAS_H, max(1, chin_mask + 10)))
            new_front_mask = front_mask.copy()
            new_mask_tex = front_mask_tex.copy()
            for row in range(min(merge_row, ATLAS_H)):
                if core_mask[row].sum() >= 3:
                    new_front_mask[row] = core_mask[row]
            new_mask_tex[:merge_row * TEX_SCALE] = core_tex[:merge_row * TEX_SCALE]
            front_mask = new_front_mask
            front_mask_tex = new_mask_tex
            overlay_info["mask_merge_row"] = merge_row
            # Replace the closeup head/face pixels; below the chin taper to a
            # neck-width strip so the body/shoulders keep the full-body texture
            # (avoids a diagonal closeup-clothing seam across the shoulder).
            above = yy < (chin_tex + 4.0 * TEX_SCALE)
            neck_half = 0.95 * face_w
            xsoft = np.clip((neck_half - np.abs(xx - face_cx_tex)) / (8.0 * TEX_SCALE), 0.0, 1.0)
            wgt = core_tex.astype(np.float32) * vfade * np.where(above, 1.0, xsoft)
            atlas_front = warped_rgb * wgt[..., None] + atlas_front * (1 - wgt[..., None])
            # Gentle unsharp on the overlay head: keeps rendered eyes/brows/lips
            # crisp enough to pass the sharpness gate (spike 0.415 -> 0.70).
            ublur = ndi.gaussian_filter(atlas_front, sigma=(1.4, 1.4, 0))
            usharp = atlas_front + 0.75 * (atlas_front - ublur)
            umask = ndi.gaussian_filter((wgt > 0.02).astype(np.float32), sigma=2.0)[..., None]
            atlas_front = atlas_front * (1 - umask) + usharp * umask
            atlas_front = bleed_rgb(atlas_front, front_mask_tex)
            overlay_info["warped_alpha_ratio"] = round(float(wgt.mean()), 4)
            write_gray(work / "masks/overlay_weight.png", wgt * 255)
            write_gray(work / "masks/canonical_front.png", front_mask * 255)
        except CMError:
            raise
        except Exception as e:
            warnings.append(f"closeup overlay failed: {e}")
            overlay_info["error"] = str(e)
    else:
        if closeup_spec is None:
            warnings.append("no closeup view: face pixels come from the front view only")
        # Single-view / no-overlay path: the front face is upscaled into the 5x
        # atlas (e.g. a 540x830 closeup becomes 1280 wide), so apply the same
        # gentle unsharp inside the silhouette to keep the hero sharpness gate
        # meaningful without changing the reference geometry.
        ublur = ndi.gaussian_filter(atlas_front, sigma=(1.4, 1.4, 0))
        usharp = atlas_front + 0.75 * (atlas_front - ublur)
        umask = ndi.gaussian_filter(front_mask_tex.astype(np.float32), sigma=2.0)[..., None]
        atlas_front = atlas_front * (1 - umask) + usharp * umask
    write_rgb(work / "atlas_front.png", atlas_front)
    write_rgb(work / "atlas_front_no_overlay.png", front_img)
    write_rgb(work / "atlas_side.png", side_img)
    write_rgb(work / "atlas_back.png", back_img)

    world = {
        "height_m": height_m,
        "x_min": -(FRONT_W / 2) / (ATLAS_H / height_m),
        "x_max": (FRONT_W / 2) / (ATLAS_H / height_m),
        "y_min": -(SIDE_W / 2) / (ATLAS_H / height_m),
        "y_max": (SIDE_W / 2) / (ATLAS_H / height_m),
        "z_min": 0.0,
        "z_max": height_m,
        "px_per_m": ATLAS_H / height_m,
        "atlas_w": FRONT_W,
        "atlas_h": ATLAS_H,
        "side_w": SIDE_W,
    }
    tex_source = "prepare.identity_overlay"
    if overlay_info.get("applied") and overlay_info.get("face_width_px"):
        texture_face_width_px = float(overlay_info["face_width_px"])
    elif front_face is not None:
        # No closeup overlay: the face texture is the front view mapped into the
        # 5x atlas; report that mapped width, not the source-image face width.
        texture_face_width_px = float(front_face.bbox[2] - front_face.bbox[0]) * float(fp["tf_tex"]["s"])
        tex_source = "prepare.front_face_mapped"
    else:
        texture_face_width_px = float(anchor_data.get("face_width_px", 0.0))
        tex_source = "prepare.anchor_source"
    # Portrait framing follows the detected front face, so a wide closeup/bust
    # used as the only front image is framed correctly instead of showing only
    # the top of the hair in the hero camera.
    hero_focus = {"center_z": round(height_m * 0.905, 4), "ortho_scale": 0.48, "source": "default"}
    if front_face is not None:
        tfm = front_tf
        fbx0 = tfm["ox"] + (float(front_face.bbox[0]) - float(front_origin[0]) - tfm["x0"]) * tfm["s"]
        fbx1 = tfm["ox"] + (float(front_face.bbox[2]) - float(front_origin[0]) - tfm["x0"]) * tfm["s"]
        fby0 = tfm["oy"] + (float(front_face.bbox[1]) - float(front_origin[1]) - tfm["y0"]) * tfm["s"]
        fby1 = tfm["oy"] + (float(front_face.bbox[3]) - float(front_origin[1]) - tfm["y0"]) * tfm["s"]
        fc_y = (fby0 + fby1) / 2.0
        fh_px = max(1.0, fby1 - fby0)
        face_h_m = fh_px / float(ATLAS_H) * height_m
        ortho = min(2.0, max(0.48, 3.1 * face_h_m))
        hero_focus = {
            "center_z": round(height_m * (1.0 - fc_y / float(ATLAS_H)), 4),
            "ortho_scale": round(ortho, 4),
            "face_height_m": round(face_h_m, 4),
            "source": "front_face",
        }
    out = {
        "version": 1,
        "slug": manifest.get("slug", manifest_path.parent.name),
        "name": manifest.get("name", ""),
        "mode": mode,
        "height_cm": height_cm,
        "world": world,
        "atlases": {"front": "atlas_front.png", "side": "atlas_side.png", "back": "atlas_back.png"},
        "masks": {
            "front": "masks/canonical_front.png",
            "side": "masks/canonical_side.png",
            "back": "masks/canonical_back.png",
        },
        "identity": anchor_data,
        "front_reference": front_ref_data,
        "identity_overlay": overlay_info,
        "texture_face_width_px": round(texture_face_width_px, 1),
        "texture_face_width_source": tex_source,
        "hero_focus": hero_focus,
        "views_present": sorted(views.keys()),
        "front_face_kps_canonical": front_canon_kps.round(2).tolist() if front_canon_kps is not None else None,
        "warnings": warnings,
    }
    (work / "prepare.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "mode": mode, "overlay": overlay_info, "warnings": warnings, "anchor": anchor_data["source"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except CMError as e:
        print(f"CM_ERROR {e.code}: {e.message}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:  # noqa: BLE001 - surfaced as a stable machine code
        print(f"CM_ERROR PREPARE_FAILED: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
