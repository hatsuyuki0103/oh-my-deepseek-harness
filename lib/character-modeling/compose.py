#!/usr/bin/env python
"""character-modeling / studio composition (compose.py).

Turns the five raw RGBA renders into finished light-gray studio images and two
review sheets.  Local only (Pillow + numpy); PIL decodes/encodes every image so
Unicode paths are safe.  No network modules are imported.

CLI
    python compose.py --project <project> [--work <workdir>] [--json]
                      [--out-dir <dir>] [--debug]

Inputs (read-only)
    <project>/renders/raw/{hero_portrait,front,side,back,form_three_quarter}.png
    reference, first available of:
        <work>/identity/anchor.png                 (preferred; clean gate anchor)
        <project>/character.json views.closeup     (box crop fallback)
        <work>/identity/front_reference.png        (last-resort fallback)
    <work>/gate-metrics.json   (optional, snapshot for the annotated sheet only)

Outputs (default <project>/renders/, override with --out-dir)
    hero_portrait.png          900x1200 raw size preserved, studio composite
    front.png                  raw size preserved, studio composite
    side.png                   raw size preserved, studio composite
    back.png                   raw size preserved, studio composite
    form_three_quarter.png     raw size preserved, studio composite
    turnaround_sheet.png       2200 px wide sheet: hero + front + side + back + clay
    compare_reference.png      reference anchor / closeup  vs  rendered hero
    compare_reference_annotated.png
                               optional: only when work/gate-metrics.json is
                               NEWER than the raw renders (i.e. compose was run
                               after gate); otherwise the stale copy is removed.
                               Metrics on it are an informational snapshot;
                               identity-gate.json / report.md stay authoritative.

Studio look
    * vertical light-gray photographic gradient (242 -> 216) with a soft key
      glow behind the subject and a gentle floor/vignette falloff;
    * soft ambient shadow derived from the render alpha plus an elliptical
      contact shadow under grounded figures (feet above the bottom edge);
    * the raw RGBA pixel grid, framing and dimensions are preserved (nothing is
      cropped); straight alpha is composited over the generated background.

Legacy cleanup
    `renders/three_quarter.png` and (only for the default output directory)
    `renders/raw/three_quarter.png` are removed: v1 never delivers a textured
    3/4 view.  Nothing else is deleted (form_three_quarter and the five raws
    are kept).

Exit codes / error codes (stderr carries `CM_ERROR <CODE>: <message>`):
    0  success
    2  BAD_ARGS / MISSING_IMAGE / IMAGE_DECODE
    3  PYTHON_DEPS_MISSING
    5  IO_ERROR / COMPOSE_FAILED
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, UnidentifiedImageError

    _DEP_IMPORT_ERROR: Exception | None = None
except Exception as _exc:  # pragma: no cover - only in broken environments
    np = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFilter = None  # type: ignore[assignment]
    ImageFont = None  # type: ignore[assignment]
    UnidentifiedImageError = Exception  # type: ignore[assignment,misc]
    _DEP_IMPORT_ERROR = _exc


RAW_VIEWS = ("hero_portrait", "front", "side", "back", "form_three_quarter")
SHEET_VIEWS = ("hero_portrait", "front", "side", "back", "form_three_quarter")
SHEET_WIDTH = 2200

# Studio palette (light gray, neutral, low contrast).
INK = (34, 37, 42)
SUB = (96, 102, 110)
FAINT = (128, 134, 142)
ACCENT = (54, 66, 82)
RULE = (204, 208, 213)
CARD_BG = (251, 252, 253)
CARD_EDGE = (211, 215, 220)
IMG_EDGE = (203, 207, 213)
STUDIO_TOP = 242.0
STUDIO_BOTTOM = 216.0

SHEET_MAIN = {
    "hero_portrait": "HERO PORTRAIT",
    "front": "FRONT",
    "side": "SIDE",
    "back": "BACK",
    "form_three_quarter": "CLAY FORM",
}
SHEET_SUB = {
    "hero_portrait": "closeup identity target",
    "front": "independent cross-view target",
    "side": "informational only - not verified",
    "back": "informational only - not verified",
    "form_three_quarter": "untextured geometry evidence only",
}
REF_LABEL = {
    "anchor": "REFERENCE ANCHOR",
    "closeup": "REFERENCE CLOSEUP",
    "front_reference": "REFERENCE FRONT FACE",
    "placeholder": "REFERENCE UNAVAILABLE",
}
REF_SUB = {
    "anchor": "closeup reference anchor used by the identity gate",
    "closeup": "reference closeup crop from character.json",
    "front_reference": "front-view reference face (fallback)",
    "placeholder": "no reference image available",
}


# ────────────────────────────────────────────────────────────── errors ──────
class ComposeError(RuntimeError):
    def __init__(self, code: str, message: str, *, fix: str = "", exit_code: int = 5) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.fix = fix
        self.exit_code = exit_code


class _ArgParser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise ComposeError("BAD_ARGS", message, fix="see: python compose.py --help", exit_code=2)


# ─────────────────────────────────────────────────────────────── helpers ────
def _rel_posix(path: Path, base: Path) -> str:
    try:
        rel = os.path.relpath(str(path), str(base))
    except ValueError:
        return path.as_posix()
    return Path(rel).as_posix()


def _load_png_rgba(path: Path, label: str) -> "Image.Image":
    if _DEP_IMPORT_ERROR is not None:
        raise ComposeError(
            "PYTHON_DEPS_MISSING",
            f"Python dependency import failed: {type(_DEP_IMPORT_ERROR).__name__}: {_DEP_IMPORT_ERROR}",
            fix="pip install -r lib/character-modeling/requirements.txt",
            exit_code=3,
        )
    try:
        with Image.open(path) as im:
            im.load()
            return im.convert("RGBA")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ComposeError(
            "IMAGE_DECODE",
            f"{label} could not be decoded by PIL: {path} ({type(exc).__name__}: {exc})",
            fix="re-render the raw view; the PNG is corrupt or truncated",
            exit_code=2,
        ) from exc


def _load_rgb(path: Path, label: str) -> "Image.Image":
    try:
        with Image.open(path) as im:
            im.load()
            return im.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ComposeError(
            "IMAGE_DECODE",
            f"{label} could not be decoded by PIL: {path} ({type(exc).__name__}: {exc})",
            exit_code=2,
        ) from exc


def _parse_box(box: Any, width: int, height: int) -> tuple[int, int, int, int] | None:
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        vals = [float(v) for v in box]
    except (TypeError, ValueError):
        return None
    if any(not math.isfinite(v) for v in vals):
        return None
    x0 = max(0, min(width - 1, int(round(vals[0]))))
    y0 = max(0, min(height - 1, int(round(vals[1]))))
    x1 = max(0, min(width, int(round(vals[2]))))
    y1 = max(0, min(height, int(round(vals[3]))))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    return x0, y0, x1, y1


def resolve_reference(project: Path, work: Path, notes: list[str]) -> dict | None:
    """Pick the cleanest reference image for the side-by-side compare sheet.

    Preferred: work/identity/anchor.png - the gate's exact reference anchor
    (a clean closeup crop, no sheet text or neighbouring view bleed).  Then the
    character.json views.closeup box crop, then the front-view reference face.
    """
    anchor = work / "identity" / "anchor.png"
    if anchor.is_file():
        try:
            return {"image": _load_rgb(anchor, "identity anchor"), "kind": "anchor", "path": _rel_posix(anchor, project), "box": None}
        except ComposeError as exc:
            notes.append(f"anchor reference unreadable ({exc.code}); trying character.json closeup")

    manifest = project / "character.json"
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            notes.append(f"character.json unreadable ({type(exc).__name__}); trying other references")
            data = None
        views = data.get("views") if isinstance(data, dict) and isinstance(data.get("views"), dict) else {}
        closeup = views.get("closeup") if isinstance(views.get("closeup"), dict) else None
        if isinstance(closeup, dict) and isinstance(closeup.get("image"), str) and closeup["image"].strip():
            raw_path = Path(closeup["image"].strip()).expanduser()
            img_path = raw_path if raw_path.is_absolute() else (project / raw_path)
            if img_path.is_file():
                try:
                    full = _load_rgb(img_path, "closeup reference")
                    box = _parse_box(closeup.get("box"), full.width, full.height)
                    crop = full.crop(box) if box is not None else full
                    if crop.width >= 16 and crop.height >= 16:
                        return {
                            "image": crop,
                            "kind": "closeup",
                            "path": _rel_posix(img_path, project),
                            "box": list(box) if box is not None else None,
                        }
                    notes.append("character.json closeup box is too small; trying other references")
                except ComposeError as exc:
                    notes.append(f"closeup reference unreadable ({exc.code}); trying other references")
            else:
                notes.append("character.json closeup image missing; trying other references")

    front_ref = work / "identity" / "front_reference.png"
    if front_ref.is_file():
        try:
            return {"image": _load_rgb(front_ref, "front_reference"), "kind": "front_reference", "path": _rel_posix(front_ref, project), "box": None}
        except ComposeError as exc:
            notes.append(f"front_reference unreadable ({exc.code})")

    notes.append("no reference image available (anchor, closeup and front_reference all missing)")
    return None


def _gray_rgb(arr: "np.ndarray") -> "Image.Image":
    """2D float background -> RGB image (Pillow needs an explicit L -> RGB conversion)."""
    return Image.fromarray(np.clip(arr, 0.0, 255.0).astype(np.uint8), "L").convert("RGB")


def _placeholder(width: int, height: int, title: str, sub: str) -> "Image.Image":
    bg = _paper_bg(width, height)
    img = _gray_rgb(bg)
    draw = ImageDraw.Draw(img)
    _draw_text(draw, width / 2.0, height / 2.0 - 26, title, _load_font(24, True), SUB, "center")
    _draw_text(draw, width / 2.0, height / 2.0 + 12, sub, _load_font(14), FAINT, "center")
    return img


# ───────────────────────────────────────────────────────────── fonts/text ───
_FONT_CACHE: dict[tuple[int, bool], Any] = {}
_FONT_CANDIDATES = {
    True: (
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/segoeuisl.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ),
    False: (
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/segoeuisl.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/msyh.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ),
}


def _load_font(size: int, bold: bool = False):
    key = (int(size), bool(bold))
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    font = None
    for cand in _FONT_CANDIDATES[bool(bold)]:
        try:
            if os.path.isfile(cand):
                font = ImageFont.truetype(cand, int(size))
                break
        except Exception:  # noqa: BLE001 - broken font files: try the next one
            continue
    if font is None:
        try:
            font = ImageFont.load_default(size=int(size))
        except Exception:  # noqa: BLE001 - very old Pillow without scalable default
            try:
                font = ImageFont.load_default()
            except Exception:  # noqa: BLE001
                font = None
    _FONT_CACHE[key] = font
    return font


def _draw_text(draw: "ImageDraw.ImageDraw", x: float, y: float, text: str, font: Any, fill: tuple[int, int, int], align: str = "left") -> tuple[float, float]:
    """Draw text with its ink top-left at (x, y); align left|center|right around x."""
    if font is None:
        return 0.0, 0.0
    try:
        bbox = draw.textbbox((0, 0), text, font=font)
    except Exception:  # noqa: BLE001
        bbox = (0, 0, 1, 1)
    width = float(bbox[2] - bbox[0])
    height = float(bbox[3] - bbox[1])
    left = x
    if align == "center":
        left = x - width / 2.0
    elif align == "right":
        left = x - width
    try:
        draw.text((left - bbox[0], y - bbox[1]), text, font=font, fill=fill)
    except Exception:  # noqa: BLE001 - a font without ASCII glyphs should not abort compose
        try:
            fallback = ImageFont.load_default()
            draw.text((left, y), text, font=fallback, fill=fill)
        except Exception:  # noqa: BLE001
            pass
    return width, height


# ────────────────────────────────────────────────────── studio backgrounds ──
def _studio_bg(width: int, height: int) -> "np.ndarray":
    """Light-gray photographic gradient with a soft key glow and gentle vignette."""
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
    base = STUDIO_TOP + (STUDIO_BOTTOM - STUDIO_TOP) * np.power(yy, 1.15)
    glow = 10.0 * np.exp(-(((xx - 0.0) / 0.62) ** 2 + ((yy - 0.40) / 0.44) ** 2))
    vignette = -5.0 * np.clip((np.abs(xx) - 0.35) / 0.65, 0.0, 1.0) ** 2
    floor = -5.0 * np.clip((yy - 0.80) / 0.20, 0.0, 1.0) ** 1.5
    return np.clip(base + glow + vignette + floor, 0.0, 255.0).astype(np.float32)


def _paper_bg(width: int, height: int) -> "np.ndarray":
    """Slightly brighter sheet background for the presentation boards."""
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
    base = 246.0 + (228.0 - 246.0) * np.power(yy, 1.10)
    glow = 7.0 * np.exp(-((xx / 0.72) ** 2 + ((yy - 0.04) / 0.38) ** 2))
    edge = -3.0 * (np.abs(xx) ** 2)
    return np.clip(base + glow + edge, 0.0, 255.0).astype(np.float32)


def _blur_mask(arr: "np.ndarray", radius: float) -> "np.ndarray":
    clipped = np.clip(arr, 0.0, 1.0)
    im = Image.fromarray((clipped * 255.0 + 0.5).astype(np.uint8), "L")
    im = im.filter(ImageFilter.GaussianBlur(radius=float(radius)))
    return np.asarray(im, dtype=np.float32) / 255.0


def _shift_mask(arr: "np.ndarray", dx: int, dy: int) -> "np.ndarray":
    out = np.zeros_like(arr)
    h, w = arr.shape
    x_src0, x_src1 = max(0, -dx), min(w, w - dx)
    y_src0, y_src1 = max(0, -dy), min(h, h - dy)
    if x_src1 > x_src0 and y_src1 > y_src0:
        out[y_src0 + dy:y_src1 + dy, x_src0 + dx:x_src1 + dx] = arr[y_src0:y_src1, x_src0:x_src1]
    return out


def _apply_studio_shadow(bg: "np.ndarray", alpha: "np.ndarray") -> "np.ndarray":
    """Darken the background with soft shadows derived from the render alpha."""
    h, w = alpha.shape
    # 1) ambient shadow: the silhouette shifted slightly down/right, blurred twice.
    soft = _blur_mask(
        _shift_mask(alpha, int(round(w * 0.010)), int(round(h * 0.012))),
        max(8.0, h * 0.024),
    )
    tight = _blur_mask(
        _shift_mask(alpha, int(round(w * 0.006)), int(round(h * 0.008))),
        max(4.0, h * 0.010),
    )
    out = bg * (1.0 - (0.13 * soft + 0.08 * tight))

    # 2) ground contact shadow for figures whose feet sit inside the frame.
    ys, xs = np.nonzero(alpha > 0.02)
    if len(ys) > 0:
        y1 = int(ys.max())
        gap = (h - 1) - y1
        if gap >= int(h * 0.018):
            band_top = max(0, y1 - int(h * 0.045))
            band = alpha[band_top:y1 + 1]
            cols = np.nonzero(band.max(axis=0) > 0.18)[0]
            if len(cols) > 0:
                bx0, bx1 = int(cols.min()), int(cols.max())
                cx = 0.5 * (bx0 + bx1)
                half = max(0.5 * (bx1 - bx0), w * 0.055)
            else:
                x0, x1 = int(xs.min()), int(xs.max())
                cx = 0.5 * (x0 + x1)
                half = max(0.5 * (x1 - x0), w * 0.055)
            cy = float(y1) + 0.004 * h
            ygrid = np.arange(h, dtype=np.float32)[:, None]
            xgrid = np.arange(w, dtype=np.float32)[None, :]
            core = np.exp(-(((xgrid - cx) / (half * 1.28)) ** 2 + ((ygrid - cy) / (h * 0.013)) ** 2))
            penumbra = np.exp(-(((xgrid - cx) / (half * 2.15)) ** 2 + ((ygrid - cy) / (h * 0.030)) ** 2))
            contact = 0.42 * _blur_mask(core, max(3.0, h * 0.006)) + 0.20 * _blur_mask(penumbra, max(6.0, h * 0.012))
            out = out * (1.0 - np.clip(contact, 0.0, 0.72))
    return np.clip(out, 0.0, 255.0)


def compose_studio(rgba: "Image.Image") -> "Image.Image":
    """Composite one RGBA raw render over the studio background + shadows."""
    if rgba.mode != "RGBA":
        rgba = rgba.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8)
    h, w = int(arr.shape[0]), int(arr.shape[1])
    rgb = arr[..., :3].astype(np.float32)
    alpha = arr[..., 3].astype(np.float32) / 255.0
    bg = _apply_studio_shadow(_studio_bg(w, h), alpha)[..., None]
    out = rgb * alpha[..., None] + bg * (1.0 - alpha[..., None])
    return Image.fromarray(np.clip(out, 0.0, 255.0).astype(np.uint8), "RGB")


# ─────────────────────────────────────────────────────── cards / layout ─────
def _draw_cards(bg: "np.ndarray", cards: list[dict], *, radius: int = 10,
                shadow_offset: int = 8, shadow_blur: float = 16.0, shadow_strength: float = 0.17) -> "Image.Image":
    """Draw white-matte cards with soft drop shadows, then paste images inside."""
    h, w = bg.shape
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    for c in cards:
        x, y = int(c["x"]), int(c["y"])
        cw, ch = int(c["w"]) + 2 * int(c["pad"]), int(c["h"]) + 2 * int(c["pad"])
        md.rounded_rectangle([x + 2, y + shadow_offset, x + cw - 3, y + ch + shadow_offset - 1], radius=radius, fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=shadow_blur))
    m = np.asarray(mask, dtype=np.float32) / 255.0
    bg2 = np.clip(bg * (1.0 - shadow_strength * m), 0.0, 255.0)
    out = _gray_rgb(bg2)
    draw = ImageDraw.Draw(out)
    for c in cards:
        x, y = int(c["x"]), int(c["y"])
        cw, ch = int(c["w"]) + 2 * int(c["pad"]), int(c["h"]) + 2 * int(c["pad"])
        pad = int(c["pad"])
        draw.rounded_rectangle([x, y, x + cw - 1, y + ch - 1], radius=radius, fill=CARD_BG, outline=CARD_EDGE, width=1)
        img = c["img"]
        if img.size != (int(c["w"]), int(c["h"])):
            img = img.resize((int(c["w"]), int(c["h"])), Image.Resampling.LANCZOS)
        out.paste(img, (x + pad, y + pad))
        draw.rectangle([x + pad - 1, y + pad - 1, x + pad + int(c["w"]), y + pad + int(c["h"])], outline=IMG_EDGE, width=1)
    return out


def _draw_header(canvas: "Image.Image", width: int, margin: int, title: str, subtitle: str, right_top: str, right_bottom: str = "") -> None:
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([margin, 34, margin + 6, 72], radius=3, fill=ACCENT)
    _draw_text(draw, margin + 20, 30, title, _load_font(30, True), INK)
    _draw_text(draw, margin + 20, 70, subtitle, _load_font(16), SUB)
    _draw_text(draw, width - margin, 38, right_top, _load_font(14, True), FAINT, "right")
    if right_bottom:
        _draw_text(draw, width - margin, 60, right_bottom, _load_font(13), FAINT, "right")


def _draw_footer(canvas: "Image.Image", width: int, margin: int, sep_y: int, text: str) -> None:
    draw = ImageDraw.Draw(canvas)
    draw.line([(margin, sep_y), (width - margin, sep_y)], fill=RULE, width=1)
    _draw_text(draw, width / 2.0, sep_y + 14, text, _load_font(13), FAINT, "center")


# ────────────────────────────────────────────────────────────── sheet ───────
def build_sheet(composed: dict[str, "Image.Image"]) -> "Image.Image":
    """2200-wide presentation sheet: hero + front + side + back + clay form."""
    width = SHEET_WIDTH
    margin_max = 34
    gap = 18
    pad = 8
    panel_h = 628

    aspects = {name: composed[name].width / float(composed[name].height) for name in SHEET_VIEWS}
    raw_w = {name: int(round(panel_h * aspects[name])) for name in SHEET_VIEWS}
    total = sum(raw_w[n] + 2 * pad for n in SHEET_VIEWS) + gap * (len(SHEET_VIEWS) - 1)
    if total > width - 2 * margin_max:
        scale = (width - 2 * margin_max - gap * (len(SHEET_VIEWS) - 1) - 2 * pad * len(SHEET_VIEWS)) / sum(raw_w.values())
        panel_h = int(panel_h * scale)
        raw_w = {name: int(round(panel_h * aspects[name])) for name in SHEET_VIEWS}
        total = sum(raw_w[n] + 2 * pad for n in SHEET_VIEWS) + gap * (len(SHEET_VIEWS) - 1)
    x0 = max(margin_max, (width - total) // 2)

    y_cards = 118
    card_h = panel_h + 2 * pad
    main_y = y_cards + card_h + 16
    sub_y = main_y + 28
    sep_y = sub_y + 32
    footer_y = sep_y + 14
    height = footer_y + 18 + 24

    bg = _paper_bg(width, height)
    cards: list[dict] = []
    cursor = x0
    for name in SHEET_VIEWS:
        cards.append({"img": composed[name], "x": cursor, "y": y_cards, "w": raw_w[name], "h": panel_h, "pad": pad})
        cursor += raw_w[name] + 2 * pad + gap
    canvas = _draw_cards(bg, cards, radius=10, shadow_offset=8, shadow_blur=16.0, shadow_strength=0.17)
    draw = ImageDraw.Draw(canvas)

    _draw_header(
        canvas,
        width,
        x0,
        "CHARACTER MODELING  /  TURNAROUND SHEET",
        "Local identity-locked 3D character study  -  hero, front, side, back and clay form rendered from one proxy mesh",
        "STUDIO COMPOSITE  /  5 VIEWS",
        "v1  -  no free-angle or textured 3/4 render delivered",
    )
    for c, name in zip(cards, SHEET_VIEWS):
        cx = c["x"] + (c["w"] + 2 * c["pad"]) / 2.0
        _draw_text(draw, cx, main_y, SHEET_MAIN[name], _load_font(21, True), INK, "center")
        _draw_text(draw, cx, sub_y, SHEET_SUB[name], _load_font(13), FAINT, "center")
    _draw_footer(
        canvas,
        width,
        x0,
        sep_y,
        "Identity gate covers hero_portrait + front (ArcFace, aligned SSIM, sharpness, landmark NRMSE, silhouette IoU). "
        "Side, back and free-angle are unverified. Verdict: identity-gate.json / report.md.",
    )
    return canvas


# ────────────────────────────────────────────────────────────── compare ────
def _num(value: Any, digits: int = 3) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)):
        return f"{float(value):.{digits}f}"
    return "-"


def _metric_lines(metrics: dict) -> list[str]:
    views = metrics.get("views") if isinstance(metrics.get("views"), dict) else {}
    hero = views.get("hero_portrait") if isinstance(views.get("hero_portrait"), dict) else {}
    ind = metrics.get("independent") if isinstance(metrics.get("independent"), dict) else {}
    sil = metrics.get("silhouette") if isinstance(metrics.get("silhouette"), dict) else {}
    anchor = metrics.get("anchor") if isinstance(metrics.get("anchor"), dict) else {}
    return [
        "hero vs anchor:  ArcFace cosine " + _num(hero.get("arcface_cosine"))
        + "   |   aligned SSIM " + _num(hero.get("aligned_ssim"))
        + "   |   sharpness ratio " + _num(hero.get("sharpness_ratio"))
        + "   |   landmark NRMSE " + _num(hero.get("landmark_nrmse"))
        + "   |   det " + _num(hero.get("det_score")),
        "independent (front render vs front reference):  ArcFace cosine " + _num(ind.get("arcface_cosine"))
        + "   |   aligned SSIM " + _num(ind.get("aligned_ssim"))
        + "   |   det " + _num(ind.get("det_score")),
        "silhouette front IoU " + _num(sil.get("front_iou"))
        + "   |   anchor face width " + _num(anchor.get("face_width_px"), 1) + " px"
        + "   |   texture face width " + _num(metrics.get("texture_face_width_px"), 1) + " px"
        + "   |   informational snapshot only - Node verdict is authoritative",
    ]


def build_compare(ref: dict | None, hero: "Image.Image", metrics: dict | None, *, annotated: bool) -> "Image.Image":
    """Reference (anchor / closeup) vs rendered hero side by side."""
    width = 1600
    margin = 64
    gap = 28
    pad = 10
    panel_h = 820

    if ref is None or not isinstance(ref.get("image"), Image.Image):
        ref_img = _placeholder(600, 820, "REFERENCE", "no reference image available")
        ref_kind = "placeholder"
        ref_path = None
    else:
        ref_img = ref["image"]
        ref_kind = ref.get("kind") if ref.get("kind") in REF_LABEL else "anchor"
        ref_path = ref.get("path")
    hero_img = hero
    ref_aspect = ref_img.width / float(ref_img.height)
    hero_aspect = hero_img.width / float(hero_img.height)
    max_images = width - 2 * margin - 2 * gap - 4 * pad
    rw = int(round(panel_h * ref_aspect))
    hw = int(round(panel_h * hero_aspect))
    if rw + hw > max_images:
        panel_h = int(panel_h * max_images / float(rw + hw))
        rw = int(round(panel_h * ref_aspect))
        hw = int(round(panel_h * hero_aspect))
    card_ref_w = rw + 2 * pad
    card_hero_w = hw + 2 * pad
    total = card_ref_w + gap + card_hero_w
    x0 = (width - total) // 2
    y_cards = 126
    cards_bottom = y_cards + panel_h + 2 * pad
    main_y = cards_bottom + 20
    sub_y = main_y + 28
    sep_y = sub_y + 32
    footer_y = sep_y + 14
    metrics_top = None
    if annotated and metrics is not None:
        metrics_top = footer_y + 40
        footer_y = metrics_top + 112 + 14
    height = footer_y + 18 + 24

    bg = _paper_bg(width, height)
    cards = [
        {"img": ref_img, "x": x0, "y": y_cards, "w": rw, "h": panel_h, "pad": pad},
        {"img": hero_img, "x": x0 + card_ref_w + gap, "y": y_cards, "w": hw, "h": panel_h, "pad": pad},
    ]
    canvas = _draw_cards(bg, cards, radius=10, shadow_offset=8, shadow_blur=16.0, shadow_strength=0.17)
    draw = ImageDraw.Draw(canvas)

    if ref_kind == "placeholder":
        subtitle = "no reference image available  -  rendered hero shown on the right; see report.md"
    else:
        subtitle = f"left: {ref_kind} reference ({ref_path or 'reference'})   |   right: composed hero render (renders/hero_portrait.png)"
    _draw_header(canvas, width, margin, "REFERENCE vs RENDERED HERO", subtitle, "IDENTITY EVIDENCE", "studio composite  -  hero_portrait")

    _draw_text(draw, cards[0]["x"] + card_ref_w / 2.0, main_y, REF_LABEL[ref_kind], _load_font(21, True), INK, "center")
    _draw_text(draw, cards[0]["x"] + card_ref_w / 2.0, sub_y, REF_SUB[ref_kind], _load_font(13), FAINT, "center")
    _draw_text(draw, cards[1]["x"] + card_hero_w / 2.0, main_y, "RENDERED HERO", _load_font(21, True), INK, "center")
    _draw_text(draw, cards[1]["x"] + card_hero_w / 2.0, sub_y, "final studio composite  -  renders/hero_portrait.png", _load_font(13), FAINT, "center")

    if metrics_top is not None and metrics is not None:
        bx0, bx1 = margin, width - margin
        draw.rounded_rectangle([bx0, metrics_top, bx1, metrics_top + 112], radius=10, fill=(250, 251, 252), outline=RULE, width=1)
        _draw_text(draw, bx0 + 20, metrics_top + 14, "METRICS SNAPSHOT  -  work/gate-metrics.json (informational; Node verdict is authoritative)", _load_font(12, True), FAINT)
        for i, line in enumerate(_metric_lines(metrics)):
            _draw_text(draw, bx0 + 20, metrics_top + 38 + i * 24, line, _load_font(14), SUB)

    _draw_footer(
        canvas,
        width,
        margin,
        sep_y,
        "Machine metrics are measured by face_gate.py; pass/fail verdict, rubric and visual review live in identity-gate.json / report.md. "
        "This gate is reference consistency, not biometric certification.",
    )
    return canvas


# ────────────────────────────────────────────────────────────── pipeline ───
def _load_metrics(work: Path, newest_raw_mtime: float, notes: list[str]) -> dict | None:
    path = work / "gate-metrics.json"
    if not path.is_file():
        notes.append(
            "compare_reference_annotated skipped: work/gate-metrics.json not found "
            "(compose normally runs before gate; run compose again after gate for an annotated copy)"
        )
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or int(data.get("schema_version", 0)) != 1 or not isinstance(data.get("views"), dict):
            raise ValueError("unexpected gate-metrics schema")
    except (OSError, ValueError) as exc:
        notes.append(f"compare_reference_annotated skipped: work/gate-metrics.json unreadable ({type(exc).__name__})")
        return None
    try:
        metrics_mtime = path.stat().st_mtime
    except OSError:
        return None
    if metrics_mtime + 1.0 < newest_raw_mtime:
        notes.append(
            "compare_reference_annotated skipped: work/gate-metrics.json is older than the raw renders "
            "(stale snapshot; rerun compose after gate)"
        )
        return None
    return data


def _save_png(img: "Image.Image", path: Path) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        img.save(tmp, format="PNG")
        os.replace(tmp, path)
    except OSError as exc:
        raise ComposeError(
            "IO_ERROR",
            f"could not write {path}: {type(exc).__name__}: {exc}",
            fix="check that the project directory is writable and retry",
            exit_code=5,
        ) from exc


def _cleanup_legacy(project: Path, out_dir: Path, default_out: bool, keep_annotated: bool) -> list[str]:
    """Remove only known v0 leftovers; never touch form_three_quarter or the five raws."""
    removed: list[str] = []
    targets = [out_dir / "three_quarter.png"]
    if default_out:
        targets.append(project / "renders" / "raw" / "three_quarter.png")
    if not keep_annotated:
        targets.append(out_dir / "compare_reference_annotated.png")
    for path in targets:
        try:
            if path.is_file():
                path.unlink()
                removed.append(_rel_posix(path, project))
        except OSError:
            continue
    return removed


def run(args: argparse.Namespace) -> dict:
    if _DEP_IMPORT_ERROR is not None:
        raise ComposeError(
            "PYTHON_DEPS_MISSING",
            f"Python dependency import failed: {type(_DEP_IMPORT_ERROR).__name__}: {_DEP_IMPORT_ERROR}",
            fix="pip install -r lib/character-modeling/requirements.txt",
            exit_code=3,
        )
    project = Path(args.project).expanduser().resolve()
    if not project.is_dir():
        raise ComposeError("BAD_ARGS", f"project directory not found: {project}", fix="pass --project <dir>", exit_code=2)
    work = Path(args.work).expanduser().resolve() if args.work else (project / "work")
    if args.work and not work.is_dir():
        raise ComposeError("BAD_ARGS", f"work directory not found: {work}", fix="pass --work <project>/work", exit_code=2)
    default_out = not bool(args.out_dir)
    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else (project / "renders")
    raw_dir = project / "renders" / "raw"

    missing = [f"renders/raw/{name}.png" for name in RAW_VIEWS if not (raw_dir / f"{name}.png").is_file()]
    if missing:
        raise ComposeError(
            "MISSING_IMAGE",
            "raw render(s) missing: " + ", ".join(missing),
            fix="run render first (node lib/character-modeling.mjs render <project>)",
            exit_code=2,
        )

    notes: list[str] = []
    raws: dict[str, "Image.Image"] = {}
    newest_raw_mtime = 0.0
    for name in RAW_VIEWS:
        path = raw_dir / f"{name}.png"
        raws[name] = _load_png_rgba(path, f"renders/raw/{name}.png")
        try:
            newest_raw_mtime = max(newest_raw_mtime, path.stat().st_mtime)
        except OSError:
            pass
        if raws[name].width < 16 or raws[name].height < 16:
            raise ComposeError("IMAGE_DECODE", f"renders/raw/{name}.png has an unusable size {raws[name].size}", exit_code=2)

    if raws["hero_portrait"].size != (900, 1200):
        notes.append(f"hero_portrait raw is {raws['hero_portrait'].width}x{raws['hero_portrait'].height}; kept as-is (default render is 900x1200)")

    ref = resolve_reference(project, work, notes)
    composed = {name: compose_studio(raws[name]) for name in RAW_VIEWS}
    sheet = build_sheet(composed)
    metrics = _load_metrics(work, newest_raw_mtime, notes)
    compare = build_compare(ref, composed["hero_portrait"], None, annotated=False)
    compare_annotated = build_compare(ref, composed["hero_portrait"], metrics, annotated=True) if metrics is not None else None

    default_dir = (project / "renders").resolve()
    outputs: list[str] = []

    def label(path: Path) -> str:
        if out_dir == default_dir:
            return _rel_posix(path, project)
        return _rel_posix(path, out_dir)

    for name in RAW_VIEWS:
        path = out_dir / f"{name}.png"
        _save_png(composed[name], path)
        outputs.append(label(path))
    _save_png(sheet, out_dir / "turnaround_sheet.png")
    outputs.append(label(out_dir / "turnaround_sheet.png"))
    _save_png(compare, out_dir / "compare_reference.png")
    outputs.append(label(out_dir / "compare_reference.png"))
    if compare_annotated is not None:
        _save_png(compare_annotated, out_dir / "compare_reference_annotated.png")
        outputs.append(label(out_dir / "compare_reference_annotated.png"))

    # Legacy raw 3/4 cleanup only happens when writing into the real renders dir
    # (default output or an explicit --out-dir pointing there); custom out-dirs
    # never touch the project's raw renders.
    removed = _cleanup_legacy(project, out_dir, out_dir == default_dir, compare_annotated is not None)

    sizes = {name: [composed[name].width, composed[name].height] for name in RAW_VIEWS}
    sizes["turnaround_sheet"] = [sheet.width, sheet.height]
    sizes["compare_reference"] = [compare.width, compare.height]
    if compare_annotated is not None:
        sizes["compare_reference_annotated"] = [compare_annotated.width, compare_annotated.height]

    result = {
        "ok": True,
        "command": "compose",
        "project": project.name,
        "out_dir": "renders" if out_dir == default_dir else _rel_posix(out_dir, project),
        "reference": {
            "kind": ref["kind"] if ref else "placeholder",
            "path": ref.get("path") if ref else None,
            "box": ref.get("box") if ref else None,
        },
        "outputs": outputs,
        "annotated": compare_annotated is not None,
        "removed_legacy": removed,
        "sizes": sizes,
        "warnings": notes,
    }
    return result


def human_summary(result: dict) -> str:
    lines = [
        f"compose: wrote {len(result.get('outputs') or [])} image(s) to {result.get('out_dir')}",
    ]
    for out in result.get("outputs") or []:
        lines.append(f"  - {out}")
    ref = result.get("reference") or {}
    lines.append(f"reference: {ref.get('kind')} ({ref.get('path')})")
    lines.append(f"annotated compare: {result.get('annotated')}")
    if result.get("removed_legacy"):
        lines.append("removed legacy: " + ", ".join(result["removed_legacy"]))
    for warning in result.get("warnings") or []:
        lines.append(f"warning: {warning}")
    return "\n".join(lines) + "\n"


def _emit_error(exc: ComposeError, json_mode: bool, debug: bool) -> None:
    if debug:
        import traceback

        traceback.print_exc(file=sys.stderr)
    print(f"CM_ERROR {exc.code}: {exc.message}", file=sys.stderr)
    if exc.fix:
        print(f"compose.py: fix: {exc.fix}", file=sys.stderr)
    if json_mode:
        payload = {
            "ok": False,
            "command": "compose",
            "stage": "compose",
            "code": exc.code,
            "message": exc.message,
            "fix": exc.fix,
            "exit_code": exc.exit_code,
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgParser(
        prog="compose.py",
        description=(
            "Studio composition for character-modeling: light-gray gradient + alpha-derived contact shadows, "
            "turnaround sheet and reference-vs-hero comparison."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Reads: <project>/renders/raw/{hero_portrait,front,side,back,form_three_quarter}.png,\n"
            "  reference anchor/closeup, optional <work>/gate-metrics.json for the annotated sheet.\n"
            "Writes: <project>/renders/{hero_portrait,front,side,back,form_three_quarter,\n"
            "  turnaround_sheet,compare_reference[,compare_reference_annotated]}.png.\n"
            "v1 never produces a textured 3/4 view; old three_quarter.png files are removed.\n"
        ),
    )
    parser.add_argument("--project", required=True, help="project directory (contains character.json, renders/, work/)")
    parser.add_argument("--work", help="work directory (default: <project>/work)")
    parser.add_argument("--out-dir", help="output directory (default: <project>/renders); for dry runs/evidence only")
    parser.add_argument("--json", action="store_true", help="print a single JSON result object to stdout")
    parser.add_argument("--debug", action="store_true", help="print a Python traceback when an error is raised")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    json_mode = "--json" in argv
    debug = "--debug" in argv or bool(os.environ.get("CHARACTER_MODELING_DEBUG"))
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        json_mode = bool(args.json)
        debug = bool(args.debug) or debug
    except ComposeError as exc:
        _emit_error(exc, json_mode, debug)
        return exc.exit_code
    except SystemExit as exc:  # --help
        code = exc.code
        return int(code) if isinstance(code, int) else 0
    try:
        result = run(args)
    except ComposeError as exc:
        _emit_error(exc, json_mode, debug)
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 - stable machine code, optional traceback
        err = ComposeError("COMPOSE_FAILED", f"unexpected compose failure: {type(exc).__name__}: {exc}", exit_code=5)
        _emit_error(err, json_mode, debug)
        return 5
    if json_mode:
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        sys.stderr.write(f"compose: {len(result.get('outputs') or [])} image(s) -> {result.get('out_dir')}\n")
    else:
        sys.stdout.write(human_summary(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
