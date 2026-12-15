#!/usr/bin/env python
"""character-modeling / local face-gate metrics (face_gate.py).

Reads a prepared work directory and the raw RGBA renders, then writes the
measurement document consumed by the Node gate (`applyGate` in
`lib/character-modeling.mjs`).  This script only MEASURES: it never decides
pass/fail.  Everything is local: InsightFace is loaded straight from the
buffalo_l directory (detection + recognition only) and PIL decodes every
image, so Unicode paths are safe.  No network modules are imported.

CLI
    python face_gate.py --work <workdir> --models-root <models>
                        [--project <project>] [--out <work/gate-metrics.json>]
                        [--json] [--debug]

Inputs (all read-only)
    <work>/prepare.json
    <work>/identity/anchor.png
    <work>/identity/front_reference.png           (optional; needs prepare metadata)
    <project>/renders/raw/{hero_portrait,front,side,back,form_three_quarter}.png
    <work>/masks/canonical_{front,side,back}.png
    <work>/render.json                            (optional; asset/reimport evidence)

Output (work/gate-metrics.json, schema_version 1)
    schema_version, generated_at, anchor, front_reference,
    texture_face_width_px, views{hero_portrait,front,side,back,form_three_quarter},
    independent, silhouette, asset, checks_meta

    Additive, non-breaking compatibility fields (Node ignores them):
    ok (always true on a successful measurement run, even when no face was
    found), faces (all detected render faces), faces_detected,
    texture_face_width_source, anchor.faces_detected, view.available,
    view.informational, view.faces, view.faces_detected, front_reference.bbox,
    front_reference.kps_source, independent.kps_source, independent.reason.

Metric definitions (frozen by PRD v0.3.1 / test-spec v0.3.1)
    * arcface_cosine   cosine of InsightFace buffalo_l w600k_r50 embeddings.
    * aligned_ssim     grayscale SSIM of face_align.norm_crop(...,112) crops.
    * sharpness_ratio  Laplacian variance (112 aligned gray) render/anchor.
                       Computed for hero_portrait only (front: null).
    * landmark_nrmse   RMSE over 10 coordinates of the five landmarks after
                       normalising each face's landmarks by its own bbox:
                       k_norm = (kps - bbox_min) / [bbox_w, bbox_h].
    * silhouette iou   raw alpha (>32) and canonical mask (>127), each cropped
                       to its own bbox and resized to 256x512 (INTER_AREA),
                       then IoU.  front_iou is gated by Node; side/back are
                       informational only.
    * independent      front render face vs work/identity/front_reference.png.
                       Landmarks are taken from prepare.json
                       (`front_reference.kps_in_crop` / `bbox_in_crop`), i.e.
                       the full-resolution front-view detection, because
                       re-detecting on the small crop shifts landmarks by
                       ~1-2 px and makes SSIM needlessly unstable.  When the
                       metadata is absent/invalid/stale the crop is
                       re-detected and kps_source="detection".
    * texture_face_width_px
                       prepare.identity_overlay.face_width_px when present;
                       otherwise the largest face bbox width measured on
                       work/atlas_front.png (source recorded in
                       checks_meta.texture_face_width_source).

Important nuance: rendered RGBA is composited on neutral gray 205 before face
detection (straight alpha); silhouette IoU uses the raw alpha channel.

Exit codes / error codes (stderr always carries `CM_ERROR <CODE>: <message>`
so the Node orchestrator can surface the code):
    0  metrics written (even if no face was detected: face_detected=false,
       faces=[], ok=true; Node turns that into FACE_NOT_DETECTED)
    2  BAD_ARGS / NOT_PREPARED / MISSING_IMAGE / MISSING_ARTIFACT / IMAGE_DECODE
    3  MODELS_MISSING / PYTHON_DEPS_MISSING
    5  MODELS_LOAD_FAILED / FACE_DETECT_FAILED / FACE_EMBED_FAILED / IO_ERROR /
       GATE_METRICS_FAILED
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:  # Kept lazy-friendly: --help still works when Python deps are absent.
    import cv2
    import numpy as np
    from PIL import Image, UnidentifiedImageError
    from skimage.metrics import structural_similarity as _skimage_ssim

    _DEP_IMPORT_ERROR: Exception | None = None
except Exception as _exc:  # pragma: no cover - exercised only in broken envs
    cv2 = None  # type: ignore[assignment]
    np = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]
    UnidentifiedImageError = Exception  # type: ignore[assignment,misc]
    _skimage_ssim = None  # type: ignore[assignment]
    _DEP_IMPORT_ERROR = _exc


SCHEMA_VERSION = 1
CALIBRATION_VERSION = "v0.3.1"
BASELINE = {"cross_view_cosine": 0.6579, "cross_view_ssim": 0.435}
STUDIO_GRAY = 205
ALIGNED_SIZE = 112
DET_SIZE = (640, 640)
REQUIRED_VIEWS = ("hero_portrait", "front")
INFORMATIONAL_VIEWS = ("side", "back", "form_three_quarter")
ALL_VIEWS = REQUIRED_VIEWS + INFORMATIONAL_VIEWS
SILHOUETTE_VIEWS = ("front", "side", "back")
MODEL_FILES = ("det_10g.onnx", "w600k_r50.onnx")


# ────────────────────────────────────────────────────────────── errors ──────
class GateError(RuntimeError):
    """A stable, machine-readable failure of the metrics stage."""

    def __init__(self, code: str, message: str, *, fix: str = "", exit_code: int = 5) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.fix = fix
        self.exit_code = exit_code


class _ArgParser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise GateError("BAD_ARGS", message, fix="see: python face_gate.py --help", exit_code=2)


# ─────────────────────────────────────────────────────────────── helpers ────
def _r(value: Any, digits: int = 4) -> float | None:
    """Round a finite number for JSON; None/NaN/Inf -> None."""
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    out = round(num, digits)
    return 0.0 if out == 0 else out


def _rlist(values: Any, digits: int = 2) -> list[float] | None:
    if values is None:
        return None
    try:
        arr = [float(v) for v in values]
    except (TypeError, ValueError):
        return None
    if any(not math.isfinite(v) for v in arr):
        return None
    return [round(v, digits) for v in arr]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _resolve_under(base: Path, rel: Any, default: str) -> Path:
    raw = rel.strip() if isinstance(rel, str) and rel.strip() else default
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def _join_base(base: Path, rel: Any, default: str) -> Path:
    raw = rel.strip() if isinstance(rel, str) and rel.strip() else default
    path = Path(raw).expanduser()
    return path if path.is_absolute() else base / path


def _rel_posix(path: Path, base: Path) -> str:
    try:
        rel = os.path.relpath(str(path), str(base))
    except ValueError:  # different drive on Windows
        return path.as_posix()
    return Path(rel).as_posix()


def _read_json_object(path: Path, what: str) -> dict | None:
    """Load a JSON object; return None when the file is absent, raise IO_ERROR when corrupt."""
    if not path.is_file():
        return None
    try:
        with path.open("r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise GateError(
            "IO_ERROR",
            f"{what} is not readable JSON ({path.name}): {type(exc).__name__}: {exc}",
            fix="re-run the upstream stage so the file is regenerated as valid JSON",
            exit_code=5,
        ) from exc
    if not isinstance(data, dict):
        raise GateError("IO_ERROR", f"{what} must be a JSON object ({path.name})", exit_code=5)
    return data


def _open_rgb(path: Path, label: str) -> "np.ndarray":
    if _DEP_IMPORT_ERROR is not None:
        raise GateError(
            "PYTHON_DEPS_MISSING",
            f"Python dependency import failed: {type(_DEP_IMPORT_ERROR).__name__}: {_DEP_IMPORT_ERROR}",
            fix="pip install -r lib/character-modeling/requirements.txt",
            exit_code=3,
        )
    if not path.is_file():
        raise GateError(
            "MISSING_IMAGE",
            f"{label} not found: {path}",
            fix="run the upstream stage (prepare / render) first; --work and --project must point at the same project",
            exit_code=2,
        )
    try:
        with Image.open(path) as im:
            im.load()
            rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise GateError(
            "IMAGE_DECODE",
            f"{label} could not be decoded by PIL: {path} ({type(exc).__name__}: {exc})",
            fix="regenerate the image; the file is missing, truncated or not an image",
            exit_code=2,
        ) from exc
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.shape[0] < 2 or rgb.shape[1] < 2:
        raise GateError("IMAGE_DECODE", f"{label} has an unusable shape: {tuple(rgb.shape)}", exit_code=2)
    return rgb


def _open_rgba(path: Path, label: str) -> "np.ndarray":
    if _DEP_IMPORT_ERROR is not None:
        raise GateError(
            "PYTHON_DEPS_MISSING",
            f"Python dependency import failed: {type(_DEP_IMPORT_ERROR).__name__}: {_DEP_IMPORT_ERROR}",
            fix="pip install -r lib/character-modeling/requirements.txt",
            exit_code=3,
        )
    if not path.is_file():
        raise GateError("MISSING_IMAGE", f"{label} not found: {path}", exit_code=2)
    try:
        with Image.open(path) as im:
            im.load()
            rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise GateError(
            "IMAGE_DECODE",
            f"{label} could not be decoded by PIL: {path} ({type(exc).__name__}: {exc})",
            fix="re-render the view; the raw PNG is corrupt",
            exit_code=2,
        ) from exc
    if rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.shape[0] < 2 or rgba.shape[1] < 2:
        raise GateError("IMAGE_DECODE", f"{label} has an unusable shape: {tuple(rgba.shape)}", exit_code=2)
    return rgba


def _composite_on_gray(rgba: "np.ndarray", gray: int = STUDIO_GRAY) -> "np.ndarray":
    """Straight-alpha composite on neutral studio gray (matches the Phase 0 probe)."""
    a = rgba.astype(np.float32)
    alpha = a[..., 3:4] / 255.0
    out = a[..., :3] * alpha + float(gray) * (1.0 - alpha)
    return np.clip(out, 0.0, 255.0).astype(np.uint8)


# ────────────────────────────────────────────────────────── face runtime ────
class FaceRuntime:
    """InsightFace loaded directly from a local directory (detection + recognition only)."""

    def __init__(self, app: Any, face_cls: Any, face_align_mod: Any) -> None:
        self.app = app
        self.face_cls = face_cls
        self.face_align = face_align_mod

    @classmethod
    def load(cls, model_dir: Path) -> "FaceRuntime":
        if _DEP_IMPORT_ERROR is not None:
            raise GateError(
                "PYTHON_DEPS_MISSING",
                f"Python dependency import failed: {type(_DEP_IMPORT_ERROR).__name__}: {_DEP_IMPORT_ERROR}",
                fix="pip install -r lib/character-modeling/requirements.txt",
                exit_code=3,
            )
        warnings.filterwarnings("ignore", message=r".*`estimate` is deprecated.*", category=FutureWarning)
        try:
            from insightface.app import FaceAnalysis
            from insightface.app.common import Face
            from insightface.utils import face_align as face_align_mod
        except Exception as exc:  # noqa: BLE001 - reported as a stable code
            raise GateError(
                "PYTHON_DEPS_MISSING",
                f"InsightFace is not importable: {type(exc).__name__}: {exc}",
                fix="pip install -r lib/character-modeling/requirements.txt",
                exit_code=3,
            ) from exc
        try:
            # name is a local DIRECTORY path: FaceAnalysis uses it as-is and
            # never invokes its model-acquisition helper for an existing directory.
            app = FaceAnalysis(
                name=str(model_dir),
                providers=["CPUExecutionProvider"],
                allowed_modules=["detection", "recognition"],
            )
            app.prepare(ctx_id=-1, det_size=DET_SIZE)
        except Exception as exc:  # noqa: BLE001
            raise GateError(
                "MODELS_LOAD_FAILED",
                f"could not load the local InsightFace pack from {model_dir}: {type(exc).__name__}: {exc}",
                fix="verify the local model pack (doctor); only the local directory given is read by this script",
                exit_code=5,
            ) from exc
        loaded = getattr(app, "models", {}) or {}
        missing = [m for m in ("detection", "recognition") if m not in loaded]
        if missing:
            raise GateError(
                "MODELS_LOAD_FAILED",
                f"InsightFace pack {model_dir.name} did not provide modules: {', '.join(missing)}",
                fix="check det_10g.onnx and w600k_r50.onnx in the buffalo_l directory",
                exit_code=5,
            )
        return cls(app, Face, face_align_mod)

    def detect(self, rgb: "np.ndarray", label: str) -> list[Any]:
        """Detect faces (plus embeddings); largest bbox area first, det_score as tie-break."""
        try:
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            faces = self.app.get(bgr)
        except Exception as exc:  # noqa: BLE001
            raise GateError(
                "FACE_DETECT_FAILED",
                f"InsightFace detection failed for {label}: {type(exc).__name__}: {exc}",
                exit_code=5,
            ) from exc

        def _area(face: Any) -> float:
            box = np.asarray(face.bbox, dtype=np.float64).reshape(-1)
            return max(0.0, float(box[2] - box[0])) * max(0.0, float(box[3] - box[1]))

        return sorted(list(faces), key=lambda f: (_area(f), float(f.det_score)), reverse=True)

    def aligned_gray(self, rgb: "np.ndarray", kps: Any) -> "np.ndarray":
        """112x112 ArcFace-aligned crop as grayscale (uint8)."""
        kps_arr = np.asarray(kps, dtype=np.float32).reshape(5, 2)
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        aligned = self.face_align.norm_crop(bgr, kps_arr, image_size=ALIGNED_SIZE)[:, :, ::-1]
        return cv2.cvtColor(np.ascontiguousarray(aligned), cv2.COLOR_RGB2GRAY)

    def embedding(self, rgb: "np.ndarray", kps: Any) -> "np.ndarray | None":
        """Recognition embedding for caller-supplied landmarks (used for prepare kps)."""
        face = self.face_cls(kps=np.asarray(kps, dtype=np.float32).reshape(5, 2))
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        try:
            self.app.models["recognition"].get(bgr, face)
        except Exception as exc:  # noqa: BLE001
            raise GateError(
                "FACE_EMBED_FAILED",
                f"InsightFace recognition failed: {type(exc).__name__}: {exc}",
                exit_code=5,
            ) from exc
        emb = getattr(face, "embedding", None)
        return None if emb is None else np.asarray(emb, dtype=np.float64)


# ─────────────────────────────────────────────────────── metric primitives ──
def _cosine(a: Any, b: Any) -> float | None:
    va = np.asarray(a, dtype=np.float64).reshape(-1)
    vb = np.asarray(b, dtype=np.float64).reshape(-1)
    if va.size == 0 or va.size != vb.size:
        return None
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na <= 0.0 or nb <= 0.0:
        return None
    return float(np.dot(va, vb) / (na * nb))


def _ssim(gray_a: "np.ndarray", gray_b: "np.ndarray") -> float | None:
    try:
        return float(_skimage_ssim(gray_a, gray_b, data_range=255))
    except Exception:  # noqa: BLE001 - too-small crops etc.; Node reports METRIC_MISSING
        return None


def _laplacian_var(gray: "np.ndarray") -> float:
    return float(cv2.Laplacian(gray.astype(np.float32), cv2.CV_32F).var())


def _landmark_nrmse(kps: Any, bbox: Any, ref_kps: Any, ref_bbox: Any) -> float | None:
    """sqrt(mean((norm(kps)-norm(ref_kps))^2)) over the 10 bbox-normalised coordinates."""
    try:
        k = np.asarray(kps, dtype=np.float64).reshape(5, 2)
        rk = np.asarray(ref_kps, dtype=np.float64).reshape(5, 2)
        b = np.asarray(bbox, dtype=np.float64).reshape(4)
        rb = np.asarray(ref_bbox, dtype=np.float64).reshape(4)
    except (TypeError, ValueError):
        return None
    bw, bh = float(b[2] - b[0]), float(b[3] - b[1])
    rbw, rbh = float(rb[2] - rb[0]), float(rb[3] - rb[1])
    if bw <= 0.0 or bh <= 0.0 or rbw <= 0.0 or rbh <= 0.0:
        return None
    k_norm = (k - np.array([b[0], b[1]], dtype=np.float64)) / np.array([bw, bh], dtype=np.float64)
    r_norm = (rk - np.array([rb[0], rb[1]], dtype=np.float64)) / np.array([rbw, rbh], dtype=np.float64)
    return float(np.sqrt(np.mean((k_norm - r_norm) ** 2)))


def _norm_mask(mask: "np.ndarray", size: tuple[int, int] = (256, 512)) -> "np.ndarray":
    """Crop to mask bbox, resize to 256x512, binarise (>127)."""
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return np.zeros((size[1], size[0]), dtype=np.uint8)
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255
    out = cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
    return (out > 127).astype(np.uint8)


def _mask_iou(a: "np.ndarray", b: "np.ndarray") -> float:
    inter = int(np.logical_and(a, b).sum())
    union = int(np.logical_or(a, b).sum())
    return float(inter) / max(1, union)


def _bbox_iou(a: Any, b: Any) -> float:
    ax0, ay0, ax1, ay1 = [float(v) for v in a]
    bx0, by0, bx1, by1 = [float(v) for v in b]
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    union = (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter
    return inter / union if union > 0 else 0.0


def _valid_kps(value: Any, width: int, height: int, tol: float = 6.0) -> "np.ndarray | None":
    try:
        arr = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if arr.shape != (5, 2) or not np.all(np.isfinite(arr)):
        return None
    if np.any(arr[:, 0] < -tol) or np.any(arr[:, 0] > width - 1 + tol):
        return None
    if np.any(arr[:, 1] < -tol) or np.any(arr[:, 1] > height - 1 + tol):
        return None
    return arr


def _valid_bbox(value: Any, width: int, height: int, tol: float = 8.0) -> "np.ndarray | None":
    try:
        arr = np.asarray(value, dtype=np.float64).reshape(-1)
    except (TypeError, ValueError):
        return None
    if arr.shape != (4,) or not np.all(np.isfinite(arr)):
        return None
    x0, y0, x1, y1 = [float(v) for v in arr]
    if x1 <= x0 or y1 <= y0:
        return None
    if x0 < -tol or y0 < -tol or x1 > width - 1 + tol or y1 > height - 1 + tol:
        return None
    return arr


def _face_summary(face: Any, primary: bool) -> dict:
    box = np.asarray(face.bbox, dtype=np.float64).reshape(-1)
    return {
        "det_score": _r(face.det_score, 4),
        "bbox": _rlist(box, 2),
        "face_width_px": _r(float(box[2] - box[0]), 2),
        "primary": bool(primary),
    }


# ──────────────────────────────────────────────────────────── model dir ─────
def resolve_model_dir(models_root: str | None) -> Path:
    root_value = models_root or os.environ.get("CHARACTER_MODELING_MODELS") or ""
    if not root_value.strip():
        raise GateError(
            "MODELS_MISSING",
            "no --models-root given and CHARACTER_MODELING_MODELS is not set",
            fix="pass --models-root <dir> or run: node lib/character-modeling.mjs setup --accept-model-license",
            exit_code=3,
        )
    root = Path(root_value).expanduser()
    candidates = [
        root / "insightface" / "models" / "buffalo_l",
        root / "models" / "buffalo_l",
        root / "buffalo_l",
        root,
    ]
    seen: set[str] = set()
    for cand in candidates:
        key = str(cand)
        if key in seen:
            continue
        seen.add(key)
        try:
            if all((cand / f).is_file() and (cand / f).stat().st_size > 0 for f in MODEL_FILES):
                return cand
        except OSError:
            continue
    raise GateError(
        "MODELS_MISSING",
        f"InsightFace buffalo_l pack not found under {root} (need det_10g.onnx and w600k_r50.onnx); "
        "only the local directory given is read by this script",
        fix="node lib/character-modeling.mjs setup --accept-model-license   (or pass --models-root <dir>)",
        exit_code=3,
    )


# ───────────────────────────────────────────────────────────── evaluation ───
def evaluate_anchor(rt: FaceRuntime, work: Path, prepare: dict) -> tuple[dict, dict | None]:
    ident = prepare.get("identity") if isinstance(prepare.get("identity"), dict) else {}
    rel = ident.get("anchor_path") if isinstance(ident.get("anchor_path"), str) else "identity/anchor.png"
    path = _resolve_under(work, rel, "identity/anchor.png")
    source = ident.get("source")
    source = source if isinstance(source, str) and source else "closeup"
    rgb = _open_rgb(path, "identity anchor")
    faces = rt.detect(rgb, "identity anchor")
    info: dict[str, Any] = {
        "source": source,
        "face_detected": False,
        "det_score": None,
        "bbox": None,
        "face_width_px": None,
        "faces_detected": len(faces),
    }
    if not faces:
        return info, None
    face = faces[0]
    box = np.asarray(face.bbox, dtype=np.float64).reshape(-1)
    kps = np.asarray(face.kps, dtype=np.float64).reshape(5, 2)
    gray = rt.aligned_gray(rgb, kps)
    emb = getattr(face, "embedding", None)
    info.update(
        {
            "face_detected": True,
            "det_score": _r(face.det_score, 4),
            "bbox": _rlist(box, 2),
            "face_width_px": _r(float(box[2] - box[0]), 2),
        }
    )
    state = {
        "face": face,
        "kps": kps,
        "bbox": box,
        "gray": gray,
        "sharpness": _laplacian_var(gray),
        "embedding": None if emb is None else np.asarray(emb, dtype=np.float64),
    }
    return info, state


def evaluate_front_reference(
    rt: FaceRuntime, work: Path, project: Path, prepare: dict, notes: list[str]
) -> dict:
    """Resolve the independent front-view reference face (never the closeup)."""
    meta = prepare.get("front_reference")
    declared = isinstance(meta, dict)
    rel = "identity/front_reference.png"
    if declared and isinstance(meta.get("path"), str) and meta["path"].strip():
        rel = meta["path"].strip()
    path = _resolve_under(work, rel, "identity/front_reference.png")
    info: dict[str, Any] = {
        "available": False,
        "face_detected": False,
        "det_score": None,
        "path": _rel_posix(path, project),
        "bbox": None,
        "kps_source": None,
    }
    state: dict[str, Any] = {
        "available": False,
        "face_detected": False,
        "det_score": None,
        "embedding": None,
        "gray": None,
        "bbox": None,
        "kps": None,
        "kps_source": None,
        "reason": None,
    }
    if not declared:
        reason = "prepare.json has no front_reference (single-view or no usable front-view face)"
        info["reason"] = reason
        state["reason"] = reason
        return {"info": info, "state": state}
    if not path.is_file():
        reason = f"front_reference image not found: {_rel_posix(path, project)}"
        info["reason"] = reason
        state["reason"] = reason
        return {"info": info, "state": state}
    rgb = _open_rgb(path, "front_reference")
    height, width = int(rgb.shape[0]), int(rgb.shape[1])
    det = rt.detect(rgb, "front_reference")
    det_face = det[0] if det else None
    info["available"] = True
    state["available"] = True

    meta_kps = _valid_kps(meta.get("kps_in_crop"), width, height)
    meta_bbox = _valid_bbox(meta.get("bbox_in_crop"), width, height)
    meta_score = float(meta["det_score"]) if _is_number(meta.get("det_score")) else None
    kps = bbox = score = kps_source = None
    embedding = None
    prepared_gray = None
    if meta_kps is not None and meta_bbox is not None:
        stale = det_face is not None and _bbox_iou(meta_bbox, det_face.bbox) < 0.35
        if stale:
            notes.append(
                "front_reference metadata bbox disagrees with the crop; re-detected landmarks were used instead of prepare kps"
            )
        else:
            candidate_gray = rt.aligned_gray(rgb, meta_kps)
            if float(candidate_gray.std()) >= 8.0:
                kps, bbox, kps_source = meta_kps, meta_bbox, "prepare"
                score = meta_score if meta_score is not None else (
                    float(det_face.det_score) if det_face is not None else None
                )
                prepared_gray = candidate_gray
            else:
                # A blank/replaced crop must not inherit face_detected=true from
                # stale prepare metadata; the aligned patch has no facial relief.
                notes.append(
                    "front_reference metadata is present but the aligned crop is blank/flat; the crop is treated as having no face"
                )
    if kps is None and det_face is not None:
        kps = np.asarray(det_face.kps, dtype=np.float64).reshape(5, 2)
        bbox = np.asarray(det_face.bbox, dtype=np.float64).reshape(-1)
        score = float(det_face.det_score)
        kps_source = "detection"
        emb = getattr(det_face, "embedding", None)
        embedding = None if emb is None else np.asarray(emb, dtype=np.float64)
        if declared and (meta_kps is None or meta_bbox is None):
            notes.append("front_reference kps metadata missing/invalid; landmarks re-detected on the crop (kps_source=detection)")
    if kps is None:
        reason = "no face detected in front_reference"
        info["reason"] = reason
        state["reason"] = reason
        return {"info": info, "state": state}
    if embedding is None:
        embedding = rt.embedding(rgb, kps)
    gray = prepared_gray if prepared_gray is not None else rt.aligned_gray(rgb, kps)
    info.update(
        {
            "face_detected": True,
            "det_score": _r(score, 4),
            "bbox": _rlist(bbox, 2),
            "kps_source": kps_source,
        }
    )
    state.update(
        {
            "face_detected": True,
            "det_score": score,
            "embedding": embedding,
            "gray": gray,
            "bbox": bbox,
            "kps": kps,
            "kps_source": kps_source,
            "reason": None,
        }
    )
    return {"info": info, "state": state}


def evaluate_views(
    rt: FaceRuntime, project: Path, anchor_state: dict | None
) -> tuple[dict, list[dict], dict, dict]:
    """Detect faces and compute construction metrics for the five raw renders."""
    views: dict[str, dict] = {}
    all_faces: list[dict] = []
    raw_alpha: dict[str, "np.ndarray"] = {}
    internals: dict[str, dict] = {}
    a_emb = anchor_state.get("embedding") if anchor_state else None
    a_gray = anchor_state.get("gray") if anchor_state else None
    a_kps = anchor_state.get("kps") if anchor_state else None
    a_bbox = anchor_state.get("bbox") if anchor_state else None
    a_sharp = anchor_state.get("sharpness") if anchor_state else None

    for name in ALL_VIEWS:
        informational = name in INFORMATIONAL_VIEWS
        entry: dict[str, Any] = {
            "available": False,
            "face_detected": False,
            "informational": informational,
            "det_score": None,
            "arcface_cosine": None,
            "aligned_ssim": None,
            "sharpness_ratio": None,
            "landmark_nrmse": None,
            "bbox": None,
            "face_width_px": None,
            "faces": [],
            "faces_detected": 0,
        }
        raw_path = project / "renders" / "raw" / f"{name}.png"
        if not raw_path.is_file():
            if informational:
                entry["reason"] = f"raw render missing: renders/raw/{name}.png"
                views[name] = entry
                continue
            raise GateError(
                "MISSING_IMAGE",
                f"required raw render not found: renders/raw/{name}.png",
                fix="run render first (node lib/character-modeling.mjs render <project>)",
                exit_code=2,
            )
        rgba = _open_rgba(raw_path, f"renders/raw/{name}.png")
        raw_alpha[name] = rgba[..., 3] > 32
        rgb = _composite_on_gray(rgba)
        faces = rt.detect(rgb, f"renders/raw/{name}.png")
        entry["available"] = True
        entry["faces_detected"] = len(faces)
        summaries = [_face_summary(face, idx == 0) for idx, face in enumerate(faces)]
        entry["faces"] = summaries
        for summary in summaries:
            all_faces.append({"view": name, **summary})
        if not faces:
            views[name] = entry
            continue
        primary = faces[0]
        box = np.asarray(primary.bbox, dtype=np.float64).reshape(-1)
        kps = np.asarray(primary.kps, dtype=np.float64).reshape(5, 2)
        entry["face_detected"] = True
        entry["det_score"] = _r(primary.det_score, 4)
        entry["bbox"] = _rlist(box, 2)
        entry["face_width_px"] = _r(float(box[2] - box[0]), 2)
        gray = rt.aligned_gray(rgb, kps)
        internals[name] = {"primary": primary, "gray": gray, "kps": kps, "bbox": box}
        f_emb = getattr(primary, "embedding", None)
        if a_emb is not None and f_emb is not None:
            entry["arcface_cosine"] = _r(_cosine(a_emb, f_emb), 4)
        if a_gray is not None:
            entry["aligned_ssim"] = _r(_ssim(a_gray, gray), 4)
            if a_kps is not None and a_bbox is not None:
                entry["landmark_nrmse"] = _r(_landmark_nrmse(kps, box, a_kps, a_bbox), 4)
        if name == "hero_portrait" and a_sharp is not None and a_sharp > 0.0:
            entry["sharpness_ratio"] = _r(_laplacian_var(gray) / a_sharp, 4)
        views[name] = entry
    return views, all_faces, raw_alpha, internals


def evaluate_silhouette(
    work: Path, prepare: dict, raw_alpha: dict, notes: list[str]
) -> dict:
    masks = prepare.get("masks") if isinstance(prepare.get("masks"), dict) else {}
    out: dict[str, Any] = {"front_iou": None, "side_iou": None, "back_iou": None}
    for name in SILHOUETTE_VIEWS:
        alpha = raw_alpha.get(name)
        if alpha is None:
            continue
        rel = masks.get(name) if isinstance(masks.get(name), str) else f"masks/canonical_{name}.png"
        mask_path = _resolve_under(work, rel, f"masks/canonical_{name}.png")
        if not mask_path.is_file():
            if name == "front":
                raise GateError(
                    "MISSING_ARTIFACT",
                    f"canonical front mask not found: {_rel_posix(mask_path, work)}",
                    fix="run prepare first; work/masks/canonical_front.png is required for the silhouette IoU",
                    exit_code=2,
                )
            notes.append(f"silhouette: canonical {name} mask missing; {name}_iou left null")
            continue
        try:
            with Image.open(mask_path) as im:
                im.load()
                arr = np.asarray(im.convert("L"), dtype=np.uint8)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise GateError(
                "IMAGE_DECODE",
                f"silhouette mask could not be decoded: {_rel_posix(mask_path, work)} ({type(exc).__name__}: {exc})",
                exit_code=2,
            ) from exc
        ref = arr > 127
        out[f"{name}_iou"] = _r(_mask_iou(_norm_mask(alpha), _norm_mask(ref)), 4)
    return out


def evaluate_texture_width(rt: FaceRuntime, work: Path, prepare: dict, notes: list[str]) -> tuple[float | None, str | None]:
    overlay = prepare.get("identity_overlay") if isinstance(prepare.get("identity_overlay"), dict) else {}
    raw = overlay.get("face_width_px")
    if _is_number(raw) and float(raw) > 0.0:
        return _r(raw, 2), "prepare.identity_overlay"
    raw_prepare = prepare.get("texture_face_width_px")
    if _is_number(raw_prepare) and float(raw_prepare) > 0.0:
        return _r(raw_prepare, 2), "prepare.texture_face_width_px"
    atlases = prepare.get("atlases") if isinstance(prepare.get("atlases"), dict) else {}
    atlas_rel = atlases.get("front") if isinstance(atlases.get("front"), str) and atlases["front"].strip() else "atlas_front.png"
    atlas_path = _resolve_under(work, atlas_rel, "atlas_front.png")
    if not atlas_path.is_file():
        notes.append("texture_face_width_px unavailable: prepare.identity_overlay.face_width_px absent and atlas_front.png missing")
        return None, None
    try:
        with Image.open(atlas_path) as im:
            im.load()
            atlas_rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        notes.append(
            f"texture_face_width_px unavailable: atlas_front.png could not be decoded ({type(exc).__name__}); "
            "prepare.identity_overlay.face_width_px was absent"
        )
        return None, None
    faces = rt.detect(atlas_rgb, "atlas_front")
    if not faces:
        notes.append(
            "texture_face_width_px unavailable: prepare.identity_overlay.face_width_px absent and no face detected in atlas_front.png"
        )
        return None, None
    box = np.asarray(faces[0].bbox, dtype=np.float64).reshape(-1)
    width = float(box[2] - box[0])
    notes.append(
        "prepare.identity_overlay.face_width_px absent; texture_face_width_px measured on atlas_front.png "
        f"by face detection ({width:.1f} px)"
    )
    return _r(width, 2), "atlas_front_detection"


def evaluate_independent(ref: dict, internals: dict) -> dict:
    """front render face vs prepare's front-view reference face."""
    ref_info = ref["info"]
    ref_state = ref["state"]
    front = internals.get("front")
    ind: dict[str, Any] = {
        "available": False,
        "face_detected": False,
        "arcface_cosine": None,
        "aligned_ssim": None,
        "det_score": None,
        "front_ref_det_score": None,
    }
    if front is not None:
        ind["det_score"] = _r(front["primary"].det_score, 4)
    if ref_state.get("det_score") is not None:
        ind["front_ref_det_score"] = _r(ref_state["det_score"], 4)
    if not (ref_info.get("available") is True and ref_info.get("face_detected") is True):
        ind["reason"] = ref_state.get("reason") or "front_reference unavailable"
        return ind
    ind["available"] = True
    if front is None:
        ind["reason"] = "front render face not detected"
        return ind
    ref_emb = ref_state.get("embedding")
    f_emb = getattr(front["primary"], "embedding", None)
    cos = _cosine(f_emb, ref_emb) if (f_emb is not None and ref_emb is not None) else None
    ssim = _ssim(front["gray"], ref_state["gray"])
    ind.update(
        {
            "face_detected": True,
            "arcface_cosine": _r(cos, 4),
            "aligned_ssim": _r(ssim, 4),
            "kps_source": ref_state.get("kps_source"),
        }
    )
    return ind


def evaluate_asset(project: Path, render: dict | None) -> dict:
    """Recompute asset integrity from current files; thresholds live in Node.

    The render-time GLB/blend checks are not trusted as cached evidence: gate
    re-hashes the current files against render.json and requires structural
    reimport counts, so swapping the GLB after a review fails with ASSET_INVALID.
    """

    def pick(value: Any, default: str) -> str:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict) and isinstance(value.get("file"), str) and value["file"].strip():
            return value["file"].strip()
        return default

    glb_rel, blend_rel = "model/character.glb", "model/character.blend"
    if isinstance(render, dict):
        glb_rel = pick(render.get("glb"), glb_rel)
        blend_rel = pick(render.get("blend"), blend_rel)

    def state(path: Path) -> tuple[bool, int]:
        try:
            if path.is_file():
                return True, int(path.stat().st_size)
        except OSError:
            pass
        return False, 0

    glb_exists, glb_bytes = state(_join_base(project, glb_rel, glb_rel))
    blend_exists, blend_bytes = state(_join_base(project, blend_rel, blend_rel))
    reimport = render.get("reimport") if isinstance(render, dict) and isinstance(render.get("reimport"), dict) else None
    def _sha(path: Path) -> str | None:
        try:
            h = hashlib.sha256()
            with path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    h.update(chunk)
            return h.hexdigest()
        except OSError:
            return None

    glb_path = _join_base(project, glb_rel, glb_rel)
    blend_path = _join_base(project, blend_rel, blend_rel)
    glb_actual = _sha(glb_path) if glb_exists else None
    blend_actual = _sha(blend_path) if blend_exists else None
    glb_declared = (render.get("glb") or {}).get("sha256") if isinstance(render, dict) and isinstance(render.get("glb"), dict) else None
    blend_declared = (render.get("blend") or {}).get("sha256") if isinstance(render, dict) and isinstance(render.get("blend"), dict) else None
    glb_sha_match = (glb_actual == glb_declared) if isinstance(glb_declared, str) and glb_declared else None
    blend_sha_match = (blend_actual == blend_declared) if isinstance(blend_declared, str) and blend_declared else None
    structural = (
        isinstance(reimport, dict)
        and _is_number(reimport.get("triangles"))
        and float(reimport.get("triangles")) > 1000
        and isinstance(reimport.get("materials"), list)
        and len(reimport.get("materials")) >= 1
        and isinstance(reimport.get("images"), list)
        and len(reimport.get("images")) >= 1
    )
    ok = bool(
        glb_exists and glb_bytes > 0 and blend_exists and blend_bytes > 0 and structural
        and glb_sha_match is not False and blend_sha_match is not False
    )
    errors: list[str] = []
    if glb_sha_match is False:
        errors.append("glb sha256 differs from render.json (file replaced after render)")
    if blend_sha_match is False:
        errors.append("blend sha256 differs from render.json (file replaced after render)")
    if not structural:
        errors.append("reimport must report triangles>1000, materials>=1, images>=1")
    return {
        "glb_exists": bool(glb_exists),
        "glb_bytes": int(glb_bytes),
        "glb_sha256": glb_actual,
        "glb_sha256_match": glb_sha_match,
        "blend_exists": bool(blend_exists),
        "blend_bytes": int(blend_bytes),
        "blend_sha256": blend_actual,
        "blend_sha256_match": blend_sha_match,
        "reimport": reimport,
        "reimport_ok": bool(structural),
        "errors": errors,
        "ok": ok,
    }


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def compute_metrics(work: Path, project: Path, models_root: str | None) -> dict:
    notes: list[str] = []
    prepare_path = work / "prepare.json"
    if not prepare_path.is_file():
        raise GateError(
            "NOT_PREPARED",
            f"work/prepare.json not found under {work}",
            fix="run prepare/build first so work/prepare.json exists",
            exit_code=2,
        )
    prepare = _read_json_object(prepare_path, "work/prepare.json")
    assert prepare is not None
    render = _read_json_object(work / "render.json", "work/render.json")

    # Fail fast on missing required inputs before spending time on model load.
    ident = prepare.get("identity") if isinstance(prepare.get("identity"), dict) else {}
    anchor_rel = ident.get("anchor_path") if isinstance(ident.get("anchor_path"), str) else "identity/anchor.png"
    anchor_path = _resolve_under(work, anchor_rel, "identity/anchor.png")
    if not anchor_path.is_file():
        raise GateError(
            "MISSING_IMAGE",
            f"identity anchor not found: {anchor_path}",
            fix="run prepare first; work/identity/anchor.png is required",
            exit_code=2,
        )
    for name in REQUIRED_VIEWS:
        raw_path = project / "renders" / "raw" / f"{name}.png"
        if not raw_path.is_file():
            raise GateError(
                "MISSING_IMAGE",
                f"required raw render not found: renders/raw/{name}.png",
                fix="run render first (node lib/character-modeling.mjs render <project>)",
                exit_code=2,
            )
    masks = prepare.get("masks") if isinstance(prepare.get("masks"), dict) else {}
    front_mask_rel = masks.get("front") if isinstance(masks.get("front"), str) else "masks/canonical_front.png"
    front_mask_path = _resolve_under(work, front_mask_rel, "masks/canonical_front.png")
    if not front_mask_path.is_file():
        raise GateError(
            "MISSING_ARTIFACT",
            f"canonical front mask not found: {_rel_posix(front_mask_path, work)}",
            fix="run prepare first; work/masks/canonical_front.png is required for the silhouette IoU",
            exit_code=2,
        )

    model_dir = resolve_model_dir(models_root)
    rt = FaceRuntime.load(model_dir)

    anchor_info, anchor_state = evaluate_anchor(rt, work, prepare)
    ref = evaluate_front_reference(rt, work, project, prepare, notes)
    views, all_faces, raw_alpha, internals = evaluate_views(rt, project, anchor_state)
    silhouette = evaluate_silhouette(work, prepare, raw_alpha, notes)
    texture_width, texture_source = evaluate_texture_width(rt, work, prepare, notes)
    independent = evaluate_independent(ref, internals)
    asset = evaluate_asset(project, render)

    front_info = ref["info"]
    checks_meta = {
        "calibration_version": CALIBRATION_VERSION,
        "baseline": dict(BASELINE),
        "baseline_definition": "reference closeup anchor face vs source front-view face (PRD v0.3.1, pre-registered)",
        "aligned_size": ALIGNED_SIZE,
        "det_size": [DET_SIZE[0], DET_SIZE[1]],
        "face_composite_gray": STUDIO_GRAY,
        "model_pack": "buffalo_l",
        "modules": ["detection", "recognition"],
        "silhouette_normalization": "bbox-crop -> 256x512 INTER_AREA; raw alpha>32 vs canonical mask>127",
        "texture_face_width_source": texture_source,
        "front_reference_kps_source": front_info.get("kps_source"),
        "warnings": notes,
    }
    metrics: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _iso_now(),
        "ok": True,
        "faces_detected": len(all_faces),
        "faces": all_faces,
        "texture_face_width_source": texture_source,
        "anchor": anchor_info,
        "front_reference": front_info,
        "texture_face_width_px": texture_width,
        "views": views,
        "independent": independent,
        "silhouette": silhouette,
        "asset": asset,
        "checks_meta": checks_meta,
    }
    return metrics


# ──────────────────────────────────────────────────────────────── output ────
def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def human_summary(metrics: dict, out_path: Path) -> str:
    a = metrics.get("anchor", {})
    lines = [
        f"face_gate: metrics written to {out_path}",
        f"anchor: source={a.get('source')} face_detected={a.get('face_detected')} "
        f"det={_fmt(a.get('det_score'))} face_width_px={_fmt(a.get('face_width_px'), 2)}",
        "views:",
    ]
    for name, view in (metrics.get("views") or {}).items():
        info = " [informational]" if view.get("informational") else ""
        lines.append(
            f"  {name}{info}: face_detected={view.get('face_detected')} "
            f"cos={_fmt(view.get('arcface_cosine'))} ssim={_fmt(view.get('aligned_ssim'))} "
            f"sharp={_fmt(view.get('sharpness_ratio'))} nrmse={_fmt(view.get('landmark_nrmse'))} "
            f"det={_fmt(view.get('det_score'))}"
        )
    ind = metrics.get("independent", {})
    lines.append(
        f"independent: available={ind.get('available')} face_detected={ind.get('face_detected')} "
        f"cos={_fmt(ind.get('arcface_cosine'))} ssim={_fmt(ind.get('aligned_ssim'))} "
        f"det={_fmt(ind.get('det_score'))} front_ref_det={_fmt(ind.get('front_ref_det_score'))}"
        + (f" [{ind.get('reason')}]" if ind.get("reason") else "")
    )
    sil = metrics.get("silhouette", {})
    lines.append(
        f"silhouette: front_iou={_fmt(sil.get('front_iou'))} side_iou={_fmt(sil.get('side_iou'))} "
        f"back_iou={_fmt(sil.get('back_iou'))}"
    )
    lines.append(
        f"texture_face_width_px={_fmt(metrics.get('texture_face_width_px'), 2)} "
        f"(source={metrics.get('texture_face_width_source')})"
    )
    asset = metrics.get("asset", {})
    lines.append(
        f"asset: ok={asset.get('ok')} glb_exists={asset.get('glb_exists')} glb_bytes={asset.get('glb_bytes')} "
        f"blend_exists={asset.get('blend_exists')} blend_bytes={asset.get('blend_bytes')}"
    )
    lines.append("note: face_gate only measures; pass/fail is decided by the Node gate (applyGate).")
    return "\n".join(lines) + "\n"


def _emit_error(exc: GateError, json_mode: bool, debug: bool, prog: str = "face_gate.py") -> None:
    if debug:
        import traceback

        traceback.print_exc(file=sys.stderr)
    print(f"CM_ERROR {exc.code}: {exc.message}", file=sys.stderr)
    if exc.fix:
        print(f"{prog}: fix: {exc.fix}", file=sys.stderr)
    if json_mode:
        payload = {
            "ok": False,
            "command": "gate",
            "stage": "gate",
            "code": exc.code,
            "message": exc.message,
            "fix": exc.fix,
            "exit_code": exc.exit_code,
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _write_metrics(metrics: dict, out_path: Path) -> None:
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(metrics, ensure_ascii=False, indent=2) + "\n"
        tmp = out_path.with_name(out_path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, out_path)
    except OSError as exc:
        raise GateError(
            "IO_ERROR",
            f"could not write metrics to {out_path}: {type(exc).__name__}: {exc}",
            fix="check that the work directory is writable and retry",
            exit_code=5,
        ) from exc


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgParser(
        prog="face_gate.py",
        description=(
            "Local face-identity + silhouette metrics for character-modeling. "
            "Measures only; the Node gate (applyGate) decides pass/fail."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Inputs: <work>/prepare.json, <work>/identity/anchor.png, optional\n"
            "  <work>/identity/front_reference.png, <project>/renders/raw/*.png,\n"
            "  <work>/masks/canonical_{front,side,back}.png, optional <work>/render.json.\n"
            "Output: work/gate-metrics.json (schema_version 1).\n"
            "Models: <models-root>/insightface/models/buffalo_l loaded as a local directory;\n"
            "  detection + recognition only. No network access.\n"
            "Exit: 0 metrics written (no-face is still ok=true with faces=[]),\n"
            "  2 bad args/input, 3 missing deps/models, 5 runtime/IO.\n"
        ),
    )
    parser.add_argument("--work", help="work directory (default: <project>/work)")
    parser.add_argument("--project", help="project directory (default: parent of --work)")
    parser.add_argument("--models-root", help="models root containing insightface/models/buffalo_l (or the pack dir itself)")
    parser.add_argument("--out", help="metrics JSON path (default: <work>/gate-metrics.json)")
    parser.add_argument("--json", action="store_true", help="print the metrics JSON document to stdout (logs go to stderr)")
    parser.add_argument("--debug", action="store_true", help="print a Python traceback when an error is raised")
    return parser


def run(args: argparse.Namespace) -> tuple[dict, Path]:
    work_arg = getattr(args, "work", None)
    project_arg = getattr(args, "project", None)
    if not work_arg and not project_arg:
        raise GateError(
            "BAD_ARGS",
            "either --work <workdir> or --project <project> is required",
            fix="see: python face_gate.py --help",
            exit_code=2,
        )
    project = Path(project_arg).expanduser().resolve() if project_arg else Path(work_arg).expanduser().resolve().parent
    work = Path(work_arg).expanduser().resolve() if work_arg else project / "work"
    if not project.is_dir():
        raise GateError("BAD_ARGS", f"project directory not found: {project}", exit_code=2)
    if not work.is_dir():
        raise GateError("BAD_ARGS", f"work directory not found: {work}", fix="run prepare first or pass --work", exit_code=2)
    if args.out:
        out_path = Path(args.out).expanduser()
        if not out_path.is_absolute():
            out_path = Path.cwd() / out_path
        out_path = out_path.resolve()
    else:
        out_path = work / "gate-metrics.json"
    metrics = compute_metrics(work=work, project=project, models_root=getattr(args, "models_root", None))
    _write_metrics(metrics, out_path)
    return metrics, out_path


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - non-reconfigurable capture streams
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    json_mode = "--json" in argv
    debug = "--debug" in argv or bool(os.environ.get("CHARACTER_MODELING_DEBUG"))
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        json_mode = bool(args.json)
        debug = bool(args.debug) or debug
    except GateError as exc:
        _emit_error(exc, json_mode, debug)
        return exc.exit_code
    except SystemExit as exc:  # --help
        code = exc.code
        return int(code) if isinstance(code, int) else 0
    try:
        metrics, out_path = run(args)
    except GateError as exc:
        _emit_error(exc, json_mode, debug)
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 - stable machine code, optional traceback
        err = GateError("GATE_METRICS_FAILED", f"unexpected face_gate failure: {type(exc).__name__}: {exc}", exit_code=5)
        _emit_error(err, json_mode, debug)
        return 5
    if json_mode:
        sys.stdout.write(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n")
        sys.stderr.write(f"face_gate: metrics written to {out_path}\n")
    else:
        sys.stdout.write(human_summary(metrics, out_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
