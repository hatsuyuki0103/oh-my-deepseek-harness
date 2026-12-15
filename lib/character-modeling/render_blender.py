"""character-modeling stage 4 — Blender 4.5 LTS headless render + export.

Run (Blender 4.5, no GUI, fully offline; local files only):

    blender --background --factory-startup --python render_blender.py -- \\
        --work <workdir> --project <projectdir> \\
        [--samples 24] [--resolution 720x1200] \\
        [--views hero_portrait,front,side,back,form_three_quarter]

Inputs (read-only, all under ``--work``):
    mesh.npz      vertices / faces / uvs / material_ids /
                  uv_front / uv_back / uv_side_left / uv_side_right
    atlas_front.png, atlas_back.png, atlas_side.png
    prepare.json  -> world.height_m (camera framing)

Outputs (all under ``--project``):
    renders/raw/<view>.png         RGBA, transparent film (8-bit PNG)
    model/character.glb            default per-face-normal atlas mapping,
                                   3 materials (CM_front/CM_back/CM_side) + 3 images
    model/character.blend          clean scene: default mapping, 3 materials,
                                   one UV layer, no colour attributes
    work/render.json               GLB/blend bytes + reimport stats + views +
                                   engine/samples/blender + validation facts
                                   (existing render.json keys are preserved)

Default views: hero_portrait, front, side, back, form_three_quarter.

Scope boundary (PRD v0.3 §4.2/§16): v1 does NOT deliver a textured 3/4 or
free-angle render. With only front/side/back references, intermediate angles
show double images / stretched strips (verified in Phase 0). ``three_quarter``
is therefore rejected as an unknown view. ``form_three_quarter`` is an
untextured neutral-grey clay render used as geometry evidence only.

Per-view projective texturing: the same 3D mesh is rendered with the atlas of
the view being rendered (hero/front -> front atlas, back -> back atlas,
side -> side atlas with the camera on +X). The exported GLB always uses the
default per-face-normal atlas mapping from ``mesh.npz`` (``uvs`` /
``material_ids``), restored and verified before export.

Failure contract: a readable single line at the start of stderr

    CM_ERROR <CODE>: <message>

(followed by an optional ``fix: ...`` line), exit code 1, no fake/finished
artifacts committed. Error codes emitted by this script:
BAD_ARGS, UNKNOWN_VIEW, MISSING_INPUT, BAD_INPUT, IO_ERROR, RENDER_FAILED,
EXPORT_FAILED, GLB_INVALID, BLENDER_INTERNAL.

Tested with Blender 4.5.17 LTS / Cycles CPU / OpenImageDenoise.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import math
import os
import re
import shutil
import struct
import sys
import time
import traceback
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

# Blender's embedded Python on Windows may inherit a legacy console code page.
# Emit UTF-8 so Node (and log files) can read Chinese messages; never crash on
# an unencodable character.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except Exception:  # pragma: no cover - non-TextIO stdout in embedded hosts
        pass


# --------------------------------------------------------------------------- #
# Frozen constants (match the Phase 0 prototype / PRD framing)
# --------------------------------------------------------------------------- #
DEFAULT_VIEWS = ("hero_portrait", "front", "side", "back", "form_three_quarter")
LEGACY_VIEWS = ("three_quarter",)  # never rendered in v1; only removed if stale
TEXTURED_VIEWS = ("hero_portrait", "front", "side", "back")
CLAY_VIEWS = ("form_three_quarter",)

MATERIAL_NAMES = ("CM_front", "CM_back", "CM_side")
ATLAS_NAMES = ("front", "back", "side")
MATERIAL_TO_IMAGE = {
    "CM_front": "atlas_front",
    "CM_back": "atlas_back",
    "CM_side": "atlas_side",
}

DEFAULT_RESOLUTION = "720x1200"
DEFAULT_SAMPLES = 24
HERO_RESOLUTION = (900, 1200)
HERO_MIN_SAMPLES = 40
HERO_ORTHO_PER_M = 0.48 / 1.68  # prototype: 0.48 ortho span at 1.68 m
FULL_BODY_ORTHO_FACTOR = 1.10
FORM_THREE_QUARTER_AZIMUTH_DEG = 20.0
CAMERA_DISTANCE = 4.0
CLAY_SLOT = 3  # temporary 4th material slot, removed before export/save

MIN_RESOLUTION = 16
MAX_RESOLUTION = 4096
MAX_SAMPLES = 4096

REQUIRED_MESH_KEYS = (
    "vertices",
    "faces",
    "uvs",
    "material_ids",
    "uv_front",
    "uv_back",
    "uv_side_left",
    "uv_side_right",
)

GLB_MAGIC = b"glTF"
GLB_JSON_CHUNK = 0x4E4F534A
GLB_BIN_CHUNK = 0x004E4942
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
GLB_BBOX_TOLERANCE_M = 2e-3
RAW_ALPHA_COVERAGE_RANGE = (0.02, 0.98)

STAGE_DIR_NAME = ".render_blender_tmp"
TMP_GLB_NAME = "character.render-tmp.glb"
TMP_BLEND_NAME = "character.render-tmp.blend"
TMP_JSON_NAME = ".render.json.tmp"


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #
class RenderError(Exception):
    """A readable, user-facing render-stage failure with a stable code."""

    def __init__(self, code: str, message: str, fix: str = ""):
        super().__init__(message)
        self.code = code
        self.message = " ".join(str(message).split())
        self.fix = " ".join(str(fix).split()) if fix else ""


def fail(code: str, message: str, fix: str = ""):
    raise RenderError(code, message, fix)


def _emit_error(code: str, message: str, fix: str = "") -> None:
    """First stderr line is exactly `CM_ERROR <CODE>: <message>` (single line)."""
    text = " ".join(str(message).split())
    sys.stderr.write(f"CM_ERROR {code}: {text}\n")
    if fix:
        sys.stderr.write(f"fix: {' '.join(str(fix).split())}\n")
    sys.stderr.flush()


def _log(message: str) -> None:
    sys.stdout.write(f"[render] {message}\n")
    sys.stdout.flush()


# --------------------------------------------------------------------------- #
# Small pure helpers
# --------------------------------------------------------------------------- #
def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_png_info(path: Path) -> dict:
    """Parse the PNG signature + IHDR (no image decoding needed)."""
    with open(path, "rb") as fh:
        head = fh.read(33)
    if len(head) < 33 or head[:8] != PNG_MAGIC:
        raise ValueError("不是有效的 PNG 文件（文件头不匹配）")
    chunk_len, chunk_type = struct.unpack(">I4s", head[8:16])
    if chunk_type != b"IHDR" or chunk_len != 13:
        raise ValueError("PNG IHDR 块缺失或损坏")
    width, height, bit_depth, color_type, compression, filter_method, interlace = struct.unpack(
        ">IIBBBBB", head[16:29]
    )
    if width <= 0 or height <= 0:
        raise ValueError("PNG 尺寸无效")
    return {
        "width": int(width),
        "height": int(height),
        "bit_depth": int(bit_depth),
        "color_type": int(color_type),
        "interlace": int(interlace),
    }


def _norm_image_name(name: object) -> str:
    base = str(name or "").strip()
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        if base.lower().endswith(ext):
            base = base[: -len(ext)]
            break
    return base


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _round_list(values, digits: int = 4) -> list:
    return [round(float(v), digits) for v in values]


def _unlink_quiet(path: Path) -> None:
    try:
        if path.is_file() or path.is_symlink():
            path.unlink()
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
_USAGE = (
    "blender --background --factory-startup --python render_blender.py -- "
    "--work <workdir> --project <projectdir> "
    "[--samples N] [--resolution WxH] [--views a,b,c]"
)


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):  # noqa: D401 - argparse hook
        raise RenderError("BAD_ARGS", f"参数错误: {message}", fix=f"用法: {_USAGE}")


def _cli_argv() -> list:
    """Only arguments after the `--` separator belong to this script."""
    argv = sys.argv
    if "--" in argv:
        return argv[argv.index("--") + 1:]
    return []


def parse_args(argv: list) -> argparse.Namespace:
    parser = _ArgumentParser(
        prog="render_blender.py",
        description="character-modeling: Blender render/export stage (v1, no textured 3/4).",
        add_help=True,
    )
    parser.add_argument("--work", required=True, help="work dir with mesh.npz / atlases / prepare.json")
    parser.add_argument("--project", required=True, help="project dir; outputs go under it")
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES, help="Cycles samples (default 24; hero >= 40)")
    parser.add_argument("--resolution", default=DEFAULT_RESOLUTION, help="WxH for front/side/back/form (default 720x1200)")
    parser.add_argument("--views", default=",".join(DEFAULT_VIEWS), help="comma-separated views")
    return parser.parse_args(argv)


def _parse_resolution(text: str) -> tuple:
    match = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", str(text))
    if not match:
        fail("BAD_ARGS", f"--resolution 必须是 WxH 形式（例如 720x1200），收到 {text!r}", fix=f"用法: {_USAGE}")
    width, height = int(match.group(1)), int(match.group(2))
    if not (MIN_RESOLUTION <= width <= MAX_RESOLUTION) or not (MIN_RESOLUTION <= height <= MAX_RESOLUTION):
        fail(
            "BAD_ARGS",
            f"--resolution 超出范围 [{MIN_RESOLUTION}, {MAX_RESOLUTION}]: {width}x{height}",
            fix=f"用法: {_USAGE}",
        )
    return width, height


def _parse_views(text: str) -> list:
    raw = str(text).split(",")
    views = [item.strip() for item in raw if item.strip()]
    if not views:
        fail("BAD_ARGS", "--views 不能为空", fix=f"支持的视图: {', '.join(DEFAULT_VIEWS)}")
    ordered: list = []
    for view in views:
        if view not in DEFAULT_VIEWS:
            if view in LEGACY_VIEWS:
                fail(
                    "UNKNOWN_VIEW",
                    f"v1 不交付带贴图 3/4 或自由角度渲染，不支持视图 '{view}'；"
                    f"支持: {', '.join(DEFAULT_VIEWS)}",
                    fix="使用默认 views（hero_portrait,front,side,back,form_three_quarter）；"
                    "form_three_quarter 是无贴图中性灰素模，仅作几何证据。",
                )
            fail(
                "UNKNOWN_VIEW",
                f"不支持的视图 '{view}'；支持: {', '.join(DEFAULT_VIEWS)}",
                fix=f"用法: {_USAGE}",
            )
        if view not in ordered:
            ordered.append(view)
    return ordered


def _validate_samples(samples: int) -> int:
    if not (1 <= int(samples) <= MAX_SAMPLES):
        fail("BAD_ARGS", f"--samples 必须在 [1, {MAX_SAMPLES}] 范围内，收到 {samples}", fix=f"用法: {_USAGE}")
    return int(samples)


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #
def load_inputs(work: Path) -> dict:
    """Read + validate mesh.npz / atlases / prepare.json before touching Blender."""
    prep_path = work / "prepare.json"
    if not prep_path.is_file():
        fail("MISSING_INPUT", "缺少 work/prepare.json（先运行 prepare 阶段）", fix="node lib/character-modeling.mjs prepare <project>")
    try:
        prep = json.loads(prep_path.read_text(encoding="utf-8"))
    except Exception as exc:
        fail("BAD_INPUT", f"work/prepare.json 不是有效 JSON: {type(exc).__name__}: {exc}")
    world = prep.get("world") if isinstance(prep, dict) else None
    if not isinstance(world, dict) or "height_m" not in world:
        fail("BAD_INPUT", "work/prepare.json 缺少 world.height_m")
    try:
        height_m = float(world["height_m"])
    except (TypeError, ValueError):
        fail("BAD_INPUT", f"prepare.json world.height_m 不是数值: {world.get('height_m')!r}")
    if not math.isfinite(height_m) or not (0.1 <= height_m <= 4.0):
        fail("BAD_INPUT", f"prepare.json world.height_m 超出合理范围 [0.1, 4.0] m: {height_m!r}")
    hero_focus = prep.get("hero_focus") if isinstance(prep, dict) else None
    if not isinstance(hero_focus, dict):
        hero_focus = None
    else:
        try:
            hf_z = float(hero_focus["center_z"])
            hf_o = float(hero_focus["ortho_scale"])
            if not (math.isfinite(hf_z) and math.isfinite(hf_o) and 0.1 <= hf_o <= 4.5):
                hero_focus = None
            else:
                hero_focus = {"center_z": hf_z, "ortho_scale": hf_o, "source": hero_focus.get("source", "prepare")}
        except (KeyError, TypeError, ValueError):
            hero_focus = None

    mesh_path = work / "mesh.npz"
    if not mesh_path.is_file():
        fail("MISSING_INPUT", "缺少 work/mesh.npz（先运行 mesh 阶段）", fix="node lib/character-modeling.mjs mesh <project>")
    if mesh_path.stat().st_size == 0:
        fail("BAD_INPUT", "work/mesh.npz 是空文件")

    try:
        archive = np.load(mesh_path, allow_pickle=False)
    except Exception as exc:
        fail("BAD_INPUT", f"无法读取 work/mesh.npz: {type(exc).__name__}: {exc}")

    try:
        available = set(archive.files)
        missing = [key for key in REQUIRED_MESH_KEYS if key not in available]
        if missing:
            fail("BAD_INPUT", f"work/mesh.npz 缺少字段: {', '.join(missing)}")

        raw_vertices = archive["vertices"]
        if raw_vertices.dtype.kind not in "fiu":
            fail("BAD_INPUT", "mesh.npz vertices 必须是数值数组")
        vertices = np.asarray(raw_vertices, dtype=np.float32)
        if vertices.ndim != 2 or vertices.shape[1] != 3:
            fail("BAD_INPUT", f"mesh.npz vertices 形状应为 (N,3)，实际 {tuple(vertices.shape)}")
        if len(vertices) < 3:
            fail("BAD_INPUT", f"mesh.npz vertices 数量过少: {len(vertices)}")
        if not np.isfinite(vertices).all():
            fail("BAD_INPUT", "mesh.npz vertices 含 NaN/Inf")

        raw_faces = archive["faces"]
        if raw_faces.dtype.kind not in "iu":
            fail("BAD_INPUT", "mesh.npz faces 必须是整数数组")
        faces64 = np.asarray(raw_faces, dtype=np.int64)
        if faces64.ndim != 2 or faces64.shape[1] != 3:
            fail("BAD_INPUT", f"mesh.npz faces 形状应为 (M,3)，实际 {tuple(faces64.shape)}")
        tri_count = int(len(faces64))
        if tri_count < 1:
            fail("BAD_INPUT", "mesh.npz faces 为空")
        if int(faces64.min()) < 0 or int(faces64.max()) >= len(vertices):
            fail("BAD_INPUT", f"mesh.npz faces 顶点索引越界（范围 0..{len(vertices) - 1}）")
        faces = faces64.astype(np.int32)

        raw_uvs = archive["uvs"]
        if raw_uvs.dtype.kind not in "fiu":
            fail("BAD_INPUT", "mesh.npz uvs 必须是数值数组")
        uvs = np.asarray(raw_uvs, dtype=np.float32)
        if uvs.shape != (tri_count, 3, 2):
            fail("BAD_INPUT", f"mesh.npz uvs 形状应为 ({tri_count},3,2)，实际 {tuple(uvs.shape)}")
        if not np.isfinite(uvs).all():
            fail("BAD_INPUT", "mesh.npz uvs 含 NaN/Inf")

        raw_mids = archive["material_ids"]
        if raw_mids.dtype.kind not in "iu":
            fail("BAD_INPUT", "mesh.npz material_ids 必须是整数数组")
        mids64 = np.asarray(raw_mids, dtype=np.int64)
        if mids64.shape != (tri_count,):
            fail("BAD_INPUT", f"mesh.npz material_ids 形状应为 ({tri_count},)，实际 {tuple(mids64.shape)}")
        if int(mids64.min()) < 0 or int(mids64.max()) > 2:
            fail("BAD_INPUT", f"mesh.npz material_ids 只能取 0/1/2，实际范围 [{int(mids64.min())}, {int(mids64.max())}]")
        mids = mids64.astype(np.int32)
        material_counts = [int((mids == index).sum()) for index in range(3)]
        if any(count == 0 for count in material_counts):
            fail(
                "BAD_INPUT",
                f"mesh.npz material_ids 未覆盖全部 3 个材质（front/back/side 面数 {material_counts}）；"
                "GLB 必须含 3 个材质",
            )

        uv_views = {}
        for view_key in ("front", "back", "side_left", "side_right"):
            raw_uv = archive[f"uv_{view_key}"]
            if raw_uv.dtype.kind not in "fiu":
                fail("BAD_INPUT", f"mesh.npz uv_{view_key} 必须是数值数组")
            arr = np.asarray(raw_uv, dtype=np.float32)
            if arr.shape != (tri_count, 3, 2):
                fail("BAD_INPUT", f"mesh.npz uv_{view_key} 形状应为 ({tri_count},3,2)，实际 {tuple(arr.shape)}")
            if not np.isfinite(arr).all():
                fail("BAD_INPUT", f"mesh.npz uv_{view_key} 含 NaN/Inf")
            uv_views[view_key] = arr
    except RenderError:
        raise
    except Exception as exc:
        fail("BAD_INPUT", f"work/mesh.npz 内容无效: {type(exc).__name__}: {exc}")
    finally:
        archive.close()

    bbox_min = [float(v) for v in vertices.min(axis=0)]
    bbox_max = [float(v) for v in vertices.max(axis=0)]
    extent = [bbox_max[i] - bbox_min[i] for i in range(3)]
    if min(extent) <= 1e-6:
        fail("BAD_INPUT", f"mesh 包围盒退化: min={_round_list(bbox_min)} max={_round_list(bbox_max)}")
    # Single-view / wide portrait inputs are aspect-fitted and centered in the
    # 768-px canonical frame (a 3:4 or 1:1 bust occupies less than half the
    # frame), so the mesh may legitimately be shorter than 0.5*height_m.
    if not (0.15 * height_m <= extent[2] <= 1.25 * height_m):
        fail(
            "BAD_INPUT",
            f"mesh 高度 {extent[2]:.3f}m 与 prepare.json world.height_m={height_m:g}m 不一致"
            "（相机取景以 height_m 为准，请检查 prepare/mesh 阶段产物）",
        )

    atlas_paths = {}
    atlas_headers = {}
    for name in ATLAS_NAMES:
        atlas_path = work / f"atlas_{name}.png"
        if not atlas_path.is_file():
            fail("MISSING_INPUT", f"缺少 work/atlas_{name}.png（先运行 prepare 阶段）", fix="node lib/character-modeling.mjs prepare <project>")
        if atlas_path.stat().st_size == 0:
            fail("BAD_INPUT", f"work/atlas_{name}.png 是空文件")
        try:
            header = _read_png_info(atlas_path)
        except ValueError as exc:
            fail("BAD_INPUT", f"work/atlas_{name}.png 不是有效 PNG: {exc}")
        if header["width"] < 16 or header["height"] < 16:
            fail("BAD_INPUT", f"work/atlas_{name}.png 尺寸过小: {header['width']}x{header['height']}")
        atlas_paths[name] = atlas_path
        atlas_headers[name] = header

    return {
        "height_m": height_m,
        "hero_focus": hero_focus,
        "vertices": vertices,
        "faces": faces,
        "uvs": uvs,
        "material_ids": mids,
        "uv_views": uv_views,
        "material_counts": material_counts,
        "triangles": tri_count,
        "bbox_min": bbox_min,
        "bbox_max": bbox_max,
        "atlas_paths": atlas_paths,
        "atlas_headers": atlas_headers,
        "mesh_sha256": _sha256_file(mesh_path),
        "atlas_sha256": {name: _sha256_file(atlas_paths[name]) for name in ATLAS_NAMES},
    }


# --------------------------------------------------------------------------- #
# Blender scene construction
# --------------------------------------------------------------------------- #
def make_material(name: str, image) -> "bpy.types.Material":
    """Principled atlas material — parameters kept identical to the frozen prototype."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = image
    tex.interpolation = "Cubic"
    tex.extension = "EXTEND"
    # Keep the atlas linked to BOTH baseColor (for portable GLB viewers) and
    # emissiveTexture; textured views are rendered emission-only by the render
    # loop (lights/world off, emission strength 1.0 set temporarily there).
    links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.62
    bsdf.inputs["Metallic"].default_value = 0.0
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.28
    if "Sheen Weight" in bsdf.inputs:
        bsdf.inputs["Sheen Weight"].default_value = 0.12
    # Default emission is a tiny export-time lift; the render loop raises it to
    # 1.0 for textured views, then restores it before GLB export.
    if "Emission Color" in bsdf.inputs:
        links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 0.02
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def set_textured_emission(mesh, strength: float) -> None:
    """Temporarily set emission strength on the three atlas materials."""
    for mat in mesh.materials:
        if mat is None or not str(mat.name).startswith("CM_") or mat.name == "CM_clay":
            continue
        if not mat.use_nodes:
            continue
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None and "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = float(strength)


def set_basecolor_texture(mesh, enabled: bool) -> None:
    """Connect/disconnect the atlas Base Color link for pure-emission renders.

    Even with lights off, an emission-1.0 character can light its own recessed
    diffuse surfaces by indirect bounces. Disconnecting Base Color during
    textured renders makes them an exact atlas projection; the link is restored
    before GLB export so baseColorTexture stays portable.
    """
    for mat in mesh.materials:
        if mat is None or not str(mat.name).startswith("CM_") or mat.name == "CM_clay":
            continue
        if not mat.use_nodes:
            continue
        nodes = mat.node_tree.nodes
        links = mat.node_tree.links
        bsdf = nodes.get("Principled BSDF")
        tex = next((n for n in nodes if n.bl_idname == "ShaderNodeTexImage"), None)
        if bsdf is None:
            continue
        if enabled:
            if tex is not None and not any(l.from_node == tex and l.to_node == bsdf and l.to_socket.name == "Base Color" for l in links):
                try:
                    links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
                except Exception:
                    pass
            bsdf.inputs["Base Color"].default_value = (0.8, 0.8, 0.8, 1.0)
        else:
            for l in list(links):
                if l.to_node == bsdf and l.to_socket.name == "Base Color":
                    links.remove(l)
            bsdf.inputs["Base Color"].default_value = (0.0, 0.0, 0.0, 1.0)


def make_clay_material() -> "bpy.types.Material":
    """Neutral grey clay for form_three_quarter — temporary, never exported."""
    mat = bpy.data.materials.new("CM_clay")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.62, 0.62, 0.65, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.58
    bsdf.inputs["Metallic"].default_value = 0.0
    try:
        bsdf.inputs["Emission Color"].default_value = (0.62, 0.62, 0.65, 1.0)
        bsdf.inputs["Emission Strength"].default_value = 0.28
    except Exception:
        pass
    return mat


def _load_atlas_image(path: Path, label: str):
    try:
        image = bpy.data.images.load(str(path), check_existing=False)
    except Exception as exc:
        fail("BAD_INPUT", f"无法加载贴图 atlas_{label}.png: {type(exc).__name__}: {exc}")
    try:
        image.colorspace_settings.name = "sRGB"
    except Exception:
        pass
    if not image.has_data and image.size[0] <= 0:
        fail("BAD_INPUT", f"贴图 atlas_{label}.png 无法解码（size=0）")
    if image.size[0] <= 0 or image.size[1] <= 0:
        fail("BAD_INPUT", f"贴图 atlas_{label}.png 无法解码（size={tuple(image.size)}）")
    return image


def build_character(inputs: dict) -> tuple:
    """Create the single Character mesh with 3 atlas materials + 1 UV layer."""
    vertices = inputs["vertices"]
    faces = inputs["faces"]
    uvs = inputs["uvs"]
    mids = inputs["material_ids"]

    mesh = bpy.data.meshes.new("CharacterMesh")
    mesh.from_pydata(vertices.tolist(), [], faces.tolist())
    mesh.update()
    mesh.validate(verbose=False)
    if len(mesh.vertices) != len(vertices) or len(mesh.polygons) != len(faces):
        fail(
            "BAD_INPUT",
            f"mesh.validate 改变了拓扑: vertices {len(vertices)}->{len(mesh.vertices)}, "
            f"faces {len(faces)}->{len(mesh.polygons)}（输入 mesh.npz 有无效几何）",
        )
    obj = bpy.data.objects.new("Character", mesh)
    bpy.context.scene.collection.objects.link(obj)

    for name in ATLAS_NAMES:
        image = _load_atlas_image(inputs["atlas_paths"][name], name)
        mesh.materials.append(make_material(f"CM_{name}", image))

    uv_layer = mesh.uv_layers.new(name="UVMap")
    uv_layer.data.foreach_set("uv", np.ascontiguousarray(uvs, dtype=np.float32).reshape(-1))
    mesh.uv_layers.active_index = 0
    mesh.polygons.foreach_set("material_index", np.ascontiguousarray(mids, dtype=np.int32))
    mesh.polygons.foreach_set("use_smooth", np.ones(len(mesh.polygons), dtype=bool))
    mesh.update()
    return obj, mesh


def setup_world() -> None:
    scene = bpy.context.scene
    world = bpy.data.worlds.new("StudioWorld")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes.get("Background")
    background.inputs["Color"].default_value = (0.78, 0.78, 0.81, 1.0)
    background.inputs["Strength"].default_value = 0.15


def _add_area(name: str, loc, target, energy: float, size: float, color=(1, 1, 1)):
    light_data = bpy.data.lights.new(name, "AREA")
    light_data.energy = energy
    light_data.shape = "DISK"
    light_data.size = size
    light_data.color = color
    obj = bpy.data.objects.new(name, light_data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc
    direction = Vector(target) - Vector(loc)
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return obj


def setup_lights(height: float) -> None:
    """Studio three-point setup, identical to the calibrated prototype."""
    _add_area("Key", (-1.7, -2.5, height * 1.25), (0, 0, height * 0.72), 10, 2.4, (1.0, 0.96, 0.92))
    _add_area("Fill", (2.1, -1.7, height * 0.85), (0, 0, height * 0.58), 3, 2.2, (0.92, 0.95, 1.0))
    _add_area("Rim", (0.8, 2.1, height * 1.28), (0, 0, height * 0.72), 6, 1.8, (1.0, 0.97, 0.94))


def configure_scene(samples: int) -> None:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = int(samples)
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.transparent_max_bounces = 4
    scene.cycles.seed = 0
    scene.cycles.use_animated_seed = False
    scene.render.film_transparent = True
    scene.render.threads_mode = "AUTO"
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"


def plan_views(views: list, res_w: int, res_h: int, samples: int, height: float, hero_focus: dict | None = None) -> list:
    """Resolve per-view camera framing / resolution / samples.

    hero_portrait is always 900x1200 with >= 40 samples (PRD §4.2); the
    remaining views use ``--resolution`` and ``--samples``.
    """
    plans = []
    for view in views:
        if view == "hero_portrait":
            target_z = float(hero_focus["center_z"]) if hero_focus else height * 0.905
            hero_ortho = float(hero_focus["ortho_scale"]) if hero_focus else height * HERO_ORTHO_PER_M
            camera = {
                "name": "Cam_hero",
                "location": (0.0, -CAMERA_DISTANCE, target_z),
                "target": (0.0, 0.0, target_z),
                "ortho_scale": hero_ortho,
            }
            width, height_px = HERO_RESOLUTION
            view_samples = max(int(samples), HERO_MIN_SAMPLES)
        elif view == "front":
            target_z = height * 0.5
            camera = {
                "name": "Cam_front",
                "location": (0.0, -CAMERA_DISTANCE, target_z),
                "target": (0.0, 0.0, target_z),
                "ortho_scale": height * FULL_BODY_ORTHO_FACTOR,
            }
            width, height_px = res_w, res_h
            view_samples = int(samples)
        elif view == "side":
            # Camera on +X: character faces image-left (frozen Phase 0 fix).
            target_z = height * 0.5
            camera = {
                "name": "Cam_side",
                "location": (CAMERA_DISTANCE, 0.0, target_z),
                "target": (0.0, 0.0, target_z),
                "ortho_scale": height * FULL_BODY_ORTHO_FACTOR,
            }
            width, height_px = res_w, res_h
            view_samples = int(samples)
        elif view == "back":
            target_z = height * 0.5
            camera = {
                "name": "Cam_back",
                "location": (0.0, CAMERA_DISTANCE, target_z),
                "target": (0.0, 0.0, target_z),
                "ortho_scale": height * FULL_BODY_ORTHO_FACTOR,
            }
            width, height_px = res_w, res_h
            view_samples = int(samples)
        elif view == "form_three_quarter":
            azimuth = math.radians(FORM_THREE_QUARTER_AZIMUTH_DEG)
            target_z = height * 0.5
            camera = {
                "name": "Cam_form3q",
                "location": (
                    math.sin(azimuth) * CAMERA_DISTANCE,
                    -math.cos(azimuth) * CAMERA_DISTANCE,
                    target_z,
                ),
                "target": (0.0, 0.0, target_z),
                "ortho_scale": height * FULL_BODY_ORTHO_FACTOR,
            }
            width, height_px = res_w, res_h
            view_samples = int(samples)
        else:  # guarded by _parse_views; keep the planner total
            fail("UNKNOWN_VIEW", f"不支持的视图 '{view}'")
        plans.append(
            {
                "view": view,
                "width": int(width),
                "height": int(height_px),
                "samples": int(view_samples),
                "camera": camera,
            }
        )
    return plans


def make_camera(camera_spec: dict, height: float):
    camera_data = bpy.data.cameras.new(camera_spec["name"])
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = float(camera_spec["ortho_scale"])
    camera_data.lens = 70
    camera_data.clip_start = 0.05
    camera_data.clip_end = max(20.0, height * 4.0)
    obj = bpy.data.objects.new(camera_spec["name"], camera_data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = camera_spec["location"]
    direction = Vector(camera_spec["target"]) - Vector(camera_spec["location"])
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return obj


def apply_view_mapping(mesh, view: str, inputs: dict) -> None:
    """Projective texturing for one view on the shared 3D mesh.

    Only the single UVMap layer is rewritten per view; no extra UV layers or
    colour attributes are ever created. ``mids`` is used unchanged for the
    default (GLB) mapping and is restored afterwards.
    """
    mids = inputs["material_ids"]
    uvs = inputs["uvs"]
    uv_views = inputs["uv_views"]
    tri_count = len(mids)
    if view in ("hero_portrait", "front"):
        uv = uv_views["front"]
        indices = np.zeros(tri_count, dtype=np.int32)
    elif view == "back":
        uv = uv_views["back"]
        indices = np.ones(tri_count, dtype=np.int32)
    elif view == "side":
        uv = uv_views["side_left"]
        indices = np.full(tri_count, 2, dtype=np.int32)
    elif view == "form_three_quarter":
        uv = uvs
        indices = np.full(tri_count, CLAY_SLOT, dtype=np.int32)
    else:
        fail("UNKNOWN_VIEW", f"不支持的视图 '{view}'")
    mesh.polygons.foreach_set("material_index", indices)
    mesh.uv_layers["UVMap"].data.foreach_set(
        "uv", np.ascontiguousarray(uv, dtype=np.float32).reshape(-1)
    )
    mesh.update()


def restore_default_mapping(mesh, inputs: dict, clay_material) -> None:
    """Restore UVMap=uvs, material_index=mids, drop the temporary clay slot."""
    mids = np.ascontiguousarray(inputs["material_ids"], dtype=np.int32)
    uvs = np.ascontiguousarray(inputs["uvs"], dtype=np.float32)
    mesh.polygons.foreach_set("material_index", mids)
    mesh.uv_layers["UVMap"].data.foreach_set("uv", uvs.reshape(-1))
    while len(mesh.materials) > len(MATERIAL_NAMES):
        mesh.materials.pop(index=len(mesh.materials) - 1)
    mesh.update()
    if clay_material is not None:
        try:
            bpy.data.materials.remove(clay_material)
        except Exception:
            pass


def assert_clean_export_state(obj, inputs: dict) -> None:
    """Hard invariant check: the mesh handed to glTF export is the default mapping."""
    mesh = obj.data
    problems = []
    slot_names = [m.name if m else None for m in mesh.materials]
    if slot_names != list(MATERIAL_NAMES):
        problems.append(f"materials={slot_names} expected={list(MATERIAL_NAMES)}")
    uv_names = [layer.name for layer in mesh.uv_layers]
    if uv_names != ["UVMap"]:
        problems.append(f"uv_layers={uv_names} expected=['UVMap']")
    if len(mesh.color_attributes) != 0:
        problems.append(f"color_attributes={[a.name for a in mesh.color_attributes]}")
    tri_count = inputs["triangles"]
    if len(mesh.polygons) != tri_count:
        problems.append(f"polygons={len(mesh.polygons)} expected={tri_count}")
    else:
        got_indices = np.empty(tri_count, dtype=np.int32)
        mesh.polygons.foreach_get("material_index", got_indices)
        if not np.array_equal(got_indices, inputs["material_ids"]):
            problems.append("material_index != mesh.npz material_ids")
        got_uvs = np.empty(tri_count * 3 * 2, dtype=np.float32)
        mesh.uv_layers["UVMap"].data.foreach_get("uv", got_uvs)
        if not np.allclose(got_uvs.reshape(tri_count, 3, 2), inputs["uvs"], atol=1e-6):
            problems.append("UVMap != mesh.npz uvs")
    if problems:
        fail("BLENDER_INTERNAL", "导出前 mesh 未恢复默认映射: " + "; ".join(problems))


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def render_view(camera, out_path: Path, width: int, height: int, samples: int, view: str) -> None:
    scene = bpy.context.scene
    scene.camera = camera
    scene.render.resolution_x = int(width)
    scene.render.resolution_y = int(height)
    scene.render.resolution_percentage = 100
    scene.render.filepath = str(out_path)
    scene.cycles.samples = int(samples)
    try:
        result = bpy.ops.render.render(write_still=True)
    except Exception as exc:
        fail("RENDER_FAILED", f"视图 {view} Cycles 渲染失败: {type(exc).__name__}: {exc}")
    if "FINISHED" not in result:
        fail("RENDER_FAILED", f"视图 {view} Cycles 渲染未完成: {sorted(result)}")
    if not out_path.is_file() or out_path.stat().st_size == 0:
        fail("RENDER_FAILED", f"视图 {view} 未写出渲染文件")


def inspect_raw_png(path: Path, view: str, width: int, height: int) -> dict:
    """Validate one raw PNG: 8-bit RGBA, expected size, non-empty alpha coverage."""
    if not path.is_file():
        fail("RENDER_FAILED", f"视图 {view} 的 raw 输出不存在")
    size_bytes = path.stat().st_size
    if size_bytes <= 0:
        fail("RENDER_FAILED", f"视图 {view} 的 raw 输出为空文件")
    try:
        info = _read_png_info(path)
    except ValueError as exc:
        fail("RENDER_FAILED", f"视图 {view} 的 raw 输出不是有效 PNG: {exc}")
    if info["bit_depth"] != 8 or info["color_type"] != 6:
        fail(
            "RENDER_FAILED",
            f"视图 {view} 的 raw 输出不是 8-bit RGBA PNG（bit_depth={info['bit_depth']}, color_type={info['color_type']}）",
        )
    if (info["width"], info["height"]) != (width, height):
        fail(
            "RENDER_FAILED",
            f"视图 {view} 的 raw 输出尺寸 {info['width']}x{info['height']} != 预期 {width}x{height}",
        )

    # Alpha coverage sanity check: an empty/black frame or a fully opaque frame
    # is a failed render, not an artifact. Read pixels through Blender (Blender's
    # Python has no PIL); the temporary image datablock is removed immediately.
    image = None
    try:
        image = bpy.data.images.load(str(path), check_existing=False)
        if tuple(image.size) != (width, height):
            fail("RENDER_FAILED", f"视图 {view} 的 raw 输出无法按 {width}x{height} 解码")
        pixels = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        alpha = pixels[3::4]
        coverage = float((alpha > 0.02).mean())
    finally:
        if image is not None:
            try:
                bpy.data.images.remove(image)
            except Exception:
                pass
    low, high = RAW_ALPHA_COVERAGE_RANGE
    if not (low <= coverage <= high):
        fail(
            "RENDER_FAILED",
            f"视图 {view} 渲染结果异常：透明覆盖率 {coverage:.2%} 不在 [{low:.0%}, {high:.0%}]（空白或整幅不透明）",
            fix="检查 mesh.npz / 相机取景 / Blender 渲染日志后重跑 render。",
        )
    return {
        "bytes": int(size_bytes),
        "sha256": _sha256_file(path),
        "alpha_coverage": round(coverage, 4),
    }


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #
def export_glb(obj, glb_path: Path) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    try:
        result = bpy.ops.export_scene.gltf(
            filepath=str(glb_path),
            export_format="GLB",
            use_selection=True,
            export_apply=True,
            export_yup=True,
            export_materials="EXPORT",
            export_image_format="AUTO",
            export_texcoords=True,
            export_normals=True,
            export_tangents=False,
            # Never emit vertex colours or extra generic attributes; the asset
            # is a plain textured mesh (no blend weights / clay colours).
            export_vertex_color="NONE",
            export_all_vertex_colors=False,
            export_active_vertex_color_when_no_material=False,
            export_attributes=False,
            export_extras=False,
            export_cameras=False,
            export_lights=False,
            export_animations=False,
            export_skins=False,
            export_morph=False,
        )
    except Exception as exc:
        fail("EXPORT_FAILED", f"GLB 导出失败: {type(exc).__name__}: {exc}")
    if "FINISHED" not in result:
        fail("EXPORT_FAILED", f"GLB 导出未完成: {sorted(result)}")
    if not glb_path.is_file() or glb_path.stat().st_size == 0:
        fail("EXPORT_FAILED", "GLB 导出后文件不存在或为空")


def save_blend(blend_path: Path, plans: list, cameras: dict) -> None:
    """Save the clean scene (default mapping, 3 materials, no clay) as .blend.

    Saved directly into project/model/ under a temporary basename so relative
    image paths (//../work/atlas_*.png) stay valid after the atomic rename.
    """
    scene = bpy.context.scene
    by_view = {plan["view"]: plan for plan in plans}
    preferred = "front" if "front" in by_view else plans[0]["view"]
    preferred_plan = by_view[preferred]
    scene.camera = cameras[preferred]
    scene.render.resolution_x = preferred_plan["width"]
    scene.render.resolution_y = preferred_plan["height"]
    scene.cycles.samples = preferred_plan["samples"]
    scene.render.filepath = f"//../renders/raw/{preferred}.png"
    try:
        bpy.context.preferences.filepaths.save_version = 0  # no .blend1 backups
    except Exception:
        pass
    try:
        result = bpy.ops.wm.save_as_mainfile(
            filepath=str(blend_path), check_existing=False, relative_remap=True
        )
    except Exception as exc:
        fail("EXPORT_FAILED", f".blend 保存失败: {type(exc).__name__}: {exc}")
    if "FINISHED" not in result:
        fail("EXPORT_FAILED", f".blend 保存未完成: {sorted(result)}")
    if not blend_path.is_file() or blend_path.stat().st_size == 0:
        fail("EXPORT_FAILED", ".blend 保存后文件不存在或为空")


# --------------------------------------------------------------------------- #
# GLB structural inspection + clean-scene reimport validation
# --------------------------------------------------------------------------- #
def _check_factory(problems: list, checks: dict | None = None):
    if checks is None:
        checks = {}

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks[name] = bool(ok)
        if not ok:
            problems.append(name + (f" ({detail})" if detail else ""))

    return checks, check


def inspect_glb(glb_path: Path, inputs: dict, expected_image_dims: dict) -> tuple:
    """Parse the GLB binary directly: exactly 3 materials, 3 images, TEXCOORD_0 only."""
    problems: list = []
    checks: dict = {}
    raw = glb_path.read_bytes()
    if len(raw) < 20:
        fail("GLB_INVALID", f"GLB 文件过小: {len(raw)} bytes")
    magic, version, declared_length = struct.unpack_from("<4sII", raw, 0)
    if magic != GLB_MAGIC or version != 2 or declared_length != len(raw):
        fail(
            "GLB_INVALID",
            f"GLB 头部无效: magic={magic!r} version={version} declared={declared_length} actual={len(raw)}",
        )
    offset = 12
    chunks = []
    while offset + 8 <= len(raw):
        chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
        offset += 8
        if offset + chunk_len > len(raw):
            fail("GLB_INVALID", "GLB chunk 越界")
        chunks.append((chunk_type, raw[offset : offset + chunk_len]))
        offset += chunk_len
    if offset != len(raw) or not chunks or chunks[0][0] != GLB_JSON_CHUNK:
        fail("GLB_INVALID", "GLB 缺少合法的 JSON chunk")
    try:
        doc = json.loads(chunks[0][1].decode("utf-8").rstrip("\x00 "))
    except Exception as exc:
        fail("GLB_INVALID", f"GLB JSON chunk 无法解析: {type(exc).__name__}: {exc}")
    bin_chunk = b""
    for chunk_type, payload in chunks[1:]:
        if chunk_type == GLB_BIN_CHUNK:
            bin_chunk = payload
            break
    if not bin_chunk:
        fail("GLB_INVALID", "GLB 缺少 BIN chunk")

    checks, check = _check_factory(problems)
    accessors = doc.get("accessors") or []
    buffer_views = doc.get("bufferViews") or []
    materials = doc.get("materials") or []
    material_names = [m.get("name") for m in materials]
    textures = doc.get("textures") or []
    images = doc.get("images") or []
    meshes = doc.get("meshes") or []
    nodes = doc.get("nodes") or []
    node_names = [n.get("name") for n in nodes]

    check(
        "glb_materials_exact_3",
        len(materials) == 3 and sorted(n or "" for n in material_names) == sorted(MATERIAL_NAMES),
        f"materials={material_names}",
    )
    check(
        "glb_no_clay_or_blend_material",
        not any(("clay" in (n or "").lower() or "blend" in (n or "").lower()) for n in material_names),
        f"materials={material_names}",
    )

    image_info = []
    for image in images:
        name = _norm_image_name(image.get("name"))
        width = height = None
        byte_len = 0
        view_index = image.get("bufferView")
        if isinstance(view_index, int) and 0 <= view_index < len(buffer_views):
            view = buffer_views[view_index]
            start = int(view.get("byteOffset", 0))
            length = int(view.get("byteLength", 0))
            if start >= 0 and length > 0:
                blob = bin_chunk[start : start + length]
                byte_len = len(blob)
                if len(blob) >= 33 and blob[:8] == PNG_MAGIC:
                    png_w, png_h = struct.unpack(">II", blob[16:24])
                    width, height = int(png_w), int(png_h)
        image_info.append(
            {
                "name": name,
                "mime_type": image.get("mimeType"),
                "bytes": byte_len,
                "width": width,
                "height": height,
            }
        )
    check(
        "glb_images_exact_3",
        len(images) == 3 and sorted(i["name"] for i in image_info) == sorted(expected_image_dims.keys()),
        f"images={[i['name'] for i in image_info]}",
    )
    images_ok = True
    image_problems = []
    for info in image_info:
        expected = expected_image_dims.get(info["name"])
        if (
            expected is None
            or (info["width"], info["height"]) != expected
            or info["bytes"] <= 0
            or info.get("mime_type") != "image/png"
        ):
            images_ok = False
            image_problems.append(f"{info['name']}={info['width']}x{info['height']}/{info['bytes']}B")
    check("glb_images_are_expected_pngs", images_ok, ", ".join(image_problems))

    def resolve_texture_image(tex_ref) -> str:
        if not isinstance(tex_ref, dict):
            return ""
        tex_index = tex_ref.get("index")
        if not isinstance(tex_index, int) or not (0 <= tex_index < len(textures)):
            return ""
        source = (textures[tex_index] or {}).get("source")
        if not isinstance(source, int) or not (0 <= source < len(images)):
            return ""
        return _norm_image_name(images[source].get("name"))

    textured_ok = True
    texture_problems = []
    for material in materials:
        name = material.get("name")
        expected_img = MATERIAL_TO_IMAGE.get(name)
        pbr = material.get("pbrMetallicRoughness") or {}
        base_img = resolve_texture_image(pbr.get("baseColorTexture"))
        emissive_img = resolve_texture_image(material.get("emissiveTexture"))
        if not expected_img or base_img != expected_img:
            textured_ok = False
            texture_problems.append(f"{name}.baseColor->{base_img!r}")
        if emissive_img != expected_img:
            textured_ok = False
            texture_problems.append(f"{name}.emissive->{emissive_img!r}")
    check("glb_materials_textured_with_correct_atlas", textured_ok, ", ".join(texture_problems))

    check("glb_one_mesh", len(meshes) == 1, f"meshes={len(meshes)}")
    primitives = (meshes[0].get("primitives") or []) if meshes else []
    check("glb_three_primitives", len(primitives) == 3, f"primitives={len(primitives)}")
    allowed_attributes = ("NORMAL", "POSITION", "TEXCOORD_0")
    attr_sets = [tuple(sorted((p.get("attributes") or {}).keys())) for p in primitives]
    check(
        "glb_only_position_normal_texcoord0",
        len(attr_sets) == 3 and all(attrs == allowed_attributes for attrs in attr_sets),
        f"attributes={attr_sets}",
    )
    extra_uv = any(
        key.startswith("TEXCOORD_") and key != "TEXCOORD_0"
        for p in primitives
        for key in (p.get("attributes") or {})
    )
    color_attrs = any(
        key.startswith("COLOR_") for p in primitives for key in (p.get("attributes") or {})
    )
    tangents = any("TANGENT" in (p.get("attributes") or {}) for p in primitives)
    check("glb_no_extra_uv_layers", not extra_uv, f"attributes={attr_sets}")
    check("glb_no_color_attributes", not color_attrs and not tangents, f"attributes={attr_sets}")

    triangles_by_material: dict = {}
    total_triangles = 0
    prim_ok = True
    prim_problems = []
    for primitive in primitives:
        material_index = primitive.get("material")
        index_accessor = primitive.get("indices")
        if (
            not isinstance(material_index, int)
            or not (0 <= material_index < len(materials))
            or not isinstance(index_accessor, int)
            or not (0 <= index_accessor < len(accessors))
        ):
            prim_ok = False
            prim_problems.append("primitive 缺少 material/indices")
            continue
        count = int(accessors[index_accessor].get("count", 0))
        if count % 3 != 0 or count <= 0:
            prim_ok = False
            prim_problems.append(f"indices count={count}")
            continue
        tris = count // 3
        total_triangles += tris
        material_name = materials[material_index].get("name") or f"material_{material_index}"
        triangles_by_material[material_name] = triangles_by_material.get(material_name, 0) + tris
    expected_by_material = {
        MATERIAL_NAMES[i]: int(inputs["material_counts"][i]) for i in range(3)
    }
    check(
        "glb_triangles_match_mesh",
        prim_ok and total_triangles == inputs["triangles"],
        f"glb={total_triangles} mesh={inputs['triangles']} {prim_problems}",
    )
    check(
        "glb_triangles_gt_1000",
        total_triangles > 1000,
        f"triangles={total_triangles}",
    )
    check(
        "glb_triangles_by_material_match_default_mapping",
        triangles_by_material == expected_by_material,
        f"glb={triangles_by_material} expected={expected_by_material}",
    )
    check(
        "glb_single_character_node",
        len(nodes) == 1
        and nodes[0].get("mesh") == 0
        and not nodes[0].get("camera")
        and not nodes[0].get("children"),
        f"nodes={node_names}",
    )
    scenes = doc.get("scenes") or []
    check(
        "glb_single_scene_references_node",
        len(scenes) == 1 and scenes[0].get("nodes") == [0],
        f"scenes={scenes}",
    )
    lights_ext = (doc.get("extensions") or {}).get("KHR_lights_punctual")
    check(
        "glb_no_cameras_or_lights",
        not doc.get("cameras") and not lights_ext,
        f"cameras={len(doc.get('cameras') or [])} lights_ext={bool(lights_ext)}",
    )
    check(
        "glb_no_animations_or_skins",
        not doc.get("animations") and not doc.get("skins"),
        f"animations={len(doc.get('animations') or [])} skins={len(doc.get('skins') or [])}",
    )

    inspect = {
        "bytes": len(raw),
        "sha256": _sha256_file(glb_path),
        "gltf_version": (doc.get("asset") or {}).get("version"),
        "generator": (doc.get("asset") or {}).get("generator"),
        "nodes": node_names,
        "meshes": len(meshes),
        "primitives": len(primitives),
        "attributes": sorted({k for p in primitives for k in (p.get("attributes") or {})}),
        "materials": material_names,
        "images": image_info,
        "textures": len(textures),
        "triangles": total_triangles,
        "triangles_by_material": triangles_by_material,
        "extensions_used": doc.get("extensionsUsed") or [],
        "has_extra_uv_layers": bool(extra_uv),
        "has_color_attributes": bool(color_attrs or tangents),
        "has_blend_or_clay_material": any(
            "clay" in (n or "").lower() or "blend" in (n or "").lower() for n in material_names
        ),
    }
    return inspect, checks, problems


def reimport_and_validate(
    glb_path: Path,
    inputs: dict,
    expected_image_dims: dict,
    checks: dict,
    problems: list,
) -> tuple:
    """Re-import the GLB into a factory-empty scene and cross-check all facts."""
    _, check = _check_factory(problems, checks)
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        import_result = bpy.ops.import_scene.gltf(filepath=str(glb_path))
    except Exception as exc:
        fail("GLB_INVALID", f"GLB 无法重导入 Blender: {type(exc).__name__}: {exc}")
    if "FINISHED" not in import_result:
        fail("GLB_INVALID", f"GLB 重导入未完成: {sorted(import_result)}")

    scene = bpy.context.scene
    mesh_objects = [o for o in scene.objects if o.type == "MESH"]
    other_objects = [o for o in scene.objects if o.type != "MESH"]
    check(
        "reimport_single_mesh_object",
        len(mesh_objects) == 1 and len(other_objects) == 0,
        f"meshes={len(mesh_objects)} others={[o.name for o in other_objects]}",
    )
    if len(mesh_objects) != 1:
        fail("GLB_INVALID", f"GLB 重导入后应恰有 1 个 mesh 对象，实际 {len(mesh_objects)}")

    obj = mesh_objects[0]
    mesh = obj.data
    triangles = int(sum(len(p.vertices) - 2 for p in mesh.polygons))
    material_names = sorted({m.name for o in mesh_objects for m in o.data.materials if m})
    image_names = sorted(
        {i.name for i in bpy.data.images if i.users > 0 and i.source == "FILE"}
    )
    uv_layers = [layer.name for layer in mesh.uv_layers]
    color_attributes = [attr.name for attr in mesh.color_attributes]

    check(
        "reimport_triangles_match_mesh_and_gt_1000",
        triangles == inputs["triangles"] and triangles > 1000,
        f"reimport={triangles} mesh={inputs['triangles']}",
    )
    check(
        "reimport_materials_exact_3",
        material_names == sorted(MATERIAL_NAMES),
        f"materials={material_names}",
    )
    check(
        "reimport_images_exact_3",
        len(image_names) == 3
        and sorted(_norm_image_name(n) for n in image_names) == sorted(expected_image_dims.keys()),
        f"images={image_names}",
    )
    check(
        "reimport_single_uv_layer",
        uv_layers == ["UVMap"],
        f"uv_layers={uv_layers}",
    )
    check(
        "reimport_no_color_attributes",
        len(color_attributes) == 0,
        f"color_attributes={color_attributes}",
    )

    slot_names = [m.name if m else None for m in mesh.materials]
    material_faces: dict = {}
    for polygon in mesh.polygons:
        index = polygon.material_index
        name = slot_names[index] if 0 <= index < len(slot_names) else None
        material_faces[name] = material_faces.get(name, 0) + 1
    expected_by_material = {
        MATERIAL_NAMES[i]: int(inputs["material_counts"][i]) for i in range(3)
    }
    check(
        "reimport_default_material_mapping_matches",
        material_faces == expected_by_material,
        f"reimport={material_faces} expected={expected_by_material}",
    )

    image_dims_ok = True
    image_dims_problems = []
    for image in bpy.data.images:
        if image.users > 0 and image.source == "FILE":
            name = _norm_image_name(image.name)
            expected = expected_image_dims.get(name)
            if expected is None or tuple(int(v) for v in image.size) != expected:
                image_dims_ok = False
                image_dims_problems.append(f"{image.name}={tuple(image.size)}")
    check(
        "reimport_image_dimensions_match_atlases",
        image_dims_ok,
        ", ".join(image_dims_problems),
    )

    textures_ok = True
    texture_problems = []
    for material in bpy.data.materials:
        if material.name not in MATERIAL_NAMES:
            continue
        node_images = []
        if material.use_nodes and material.node_tree is not None:
            for node in material.node_tree.nodes:
                if node.bl_idname == "ShaderNodeTexImage" and node.image is not None:
                    node_images.append(_norm_image_name(node.image.name))
        expected_img = MATERIAL_TO_IMAGE[material.name]
        if not node_images or set(node_images) != {expected_img}:
            textures_ok = False
            texture_problems.append(f"{material.name}->{node_images}")
    check(
        "reimport_materials_use_correct_texture",
        textures_ok,
        ", ".join(texture_problems),
    )

    corners = []
    for o in mesh_objects:
        for corner in o.bound_box:
            corners.append(tuple(o.matrix_world @ Vector(corner)))
    if not corners:
        fail("GLB_INVALID", "GLB 重导入后无法计算包围盒")
    mins = [min(p[i] for p in corners) for i in range(3)]
    maxs = [max(p[i] for p in corners) for i in range(3)]
    delta_min = [float(mins[i] - inputs["bbox_min"][i]) for i in range(3)]
    delta_max = [float(maxs[i] - inputs["bbox_max"][i]) for i in range(3)]
    bbox_match = all(abs(d) <= GLB_BBOX_TOLERANCE_M for d in delta_min + delta_max)
    check(
        "reimport_bbox_matches_mesh",
        bbox_match,
        f"delta_min={_round_list(delta_min, 6)} delta_max={_round_list(delta_max, 6)}",
    )
    height_m = inputs["height_m"]
    extents = [float(maxs[i] - mins[i]) for i in range(3)]
    bbox_reasonable = (
        min(extents) > 1e-4
        and 0.15 * height_m <= extents[2] <= 1.25 * height_m
        and mins[2] >= -0.05 * height_m
        and maxs[2] <= 1.25 * height_m
    )
    check(
        "reimport_bbox_reasonable",
        bbox_reasonable,
        f"extents={_round_list(extents)}, z=[{mins[2]:.4f},{maxs[2]:.4f}], height_m={height_m}",
    )

    reimport = {
        "meshes": len(mesh_objects),
        "triangles": triangles,
        "materials": material_names,
        "images": image_names,
        "bbox_min": _round_list(mins, 4),
        "bbox_max": _round_list(maxs, 4),
    }
    details = {
        "mesh_object": obj.name,
        "uv_layers": uv_layers,
        "color_attributes": color_attributes,
        "material_faces": material_faces,
        "bbox_delta": {"min": _round_list(delta_min, 6), "max": _round_list(delta_max, 6)},
    }
    return reimport, details


# --------------------------------------------------------------------------- #
# render.json merge + staged commit
# --------------------------------------------------------------------------- #
def _load_existing_render_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        _log(f"warning: 现有 work/render.json 无法解析，将覆盖（{type(exc).__name__}: {exc}）")
        return {}
    if not isinstance(data, dict):
        _log("warning: 现有 work/render.json 不是 JSON 对象，将覆盖")
        return {}
    return data


def _write_json_temp(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())


def _cleanup(stage_parent: Path, tmp_files: list) -> None:
    for path in tmp_files:
        _unlink_quiet(path)
    shutil.rmtree(stage_parent, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Main orchestration
# --------------------------------------------------------------------------- #
def run(started: float) -> None:
    args = parse_args(_cli_argv())
    work = Path(args.work).expanduser().resolve()
    project = Path(args.project).expanduser().resolve()
    if not work.is_dir():
        fail("MISSING_INPUT", f"--work 目录不存在: {work}", fix=f"用法: {_USAGE}")
    if not project.is_dir():
        fail("MISSING_INPUT", f"--project 目录不存在: {project}", fix="先创建/初始化 project（node lib/character-modeling.mjs init ...）再运行 render。")
    samples = _validate_samples(args.samples)
    res_w, res_h = _parse_resolution(args.resolution)
    views = _parse_views(args.views)

    inputs = load_inputs(work)
    height = inputs["height_m"]
    _log(
        f"start views={','.join(views)} samples={samples} resolution={res_w}x{res_h} "
        f"height_m={height:g} triangles={inputs['triangles']}"
    )

    work_dir = project / "work"
    model_dir = project / "model"
    final_raw_dir = project / "renders" / "raw"
    render_json_path = work_dir / "render.json"
    stage_parent = work_dir / STAGE_DIR_NAME
    raw_stage_dir = stage_parent / "raw"
    tmp_glb = model_dir / TMP_GLB_NAME
    tmp_blend = model_dir / TMP_BLEND_NAME
    tmp_blend_backup = model_dir / (TMP_BLEND_NAME + "1")
    tmp_json = work_dir / TMP_JSON_NAME

    try:
        work_dir.mkdir(parents=True, exist_ok=True)
        model_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        fail("IO_ERROR", f"无法创建输出目录: {exc}")
    tmp_files = [tmp_glb, tmp_blend, tmp_blend_backup, tmp_json]
    # Remove leftovers from an interrupted previous run (never touches finals).
    _cleanup(stage_parent, tmp_files)
    try:
        raw_stage_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        fail("IO_ERROR", f"无法创建临时渲染目录: {exc}")

    try:
        # --------------------------------------------------------------- scene
        bpy.ops.wm.read_factory_settings(use_empty=True)
        configure_scene(samples)
        setup_world()
        obj, mesh = build_character(inputs)
        setup_lights(height)
        light_energy = {light.name: float(light.energy) for light in bpy.data.lights}
        world_bg = bpy.context.scene.world.node_tree.nodes.get("Background")
        world_bg_strength = float(world_bg.inputs["Strength"].default_value) if world_bg is not None else 0.0
        bounces = {
            "max_bounces": int(bpy.context.scene.cycles.max_bounces),
            "diffuse_bounces": int(bpy.context.scene.cycles.diffuse_bounces),
            "glossy_bounces": int(bpy.context.scene.cycles.glossy_bounces),
        }
        plans = plan_views(views, res_w, res_h, samples, height, inputs.get("hero_focus"))
        cameras = {plan["view"]: make_camera(plan["camera"], height) for plan in plans}

        clay_material = make_clay_material() if "form_three_quarter" in views else None
        if clay_material is not None:
            mesh.materials.append(clay_material)  # slot CLAY_SLOT == 3

        # -------------------------------------------------------------- render
        view_meta: dict = {}
        for plan in plans:
            view = plan["view"]
            out_path = raw_stage_dir / f"{view}.png"
            apply_view_mapping(mesh, view, inputs)
            # Textured views are a pure emission projection of the reference
            # atlas: no diffuse lights and no shadows, so visual-hull shelves
            # (hand-over-skirt rectangle, knee creases) cannot show through as
            # shading seams. The clay form view keeps full studio lighting.
            textured = view != "form_three_quarter"
            try:
                obj.visible_shadow = not textured
            except Exception:
                pass
            if textured:
                set_basecolor_texture(mesh, False)
                set_textured_emission(mesh, 1.0)
                for light in bpy.data.lights:
                    light.energy = 0.0
                if world_bg is not None:
                    world_bg.inputs["Strength"].default_value = 0.0
                bpy.context.scene.cycles.max_bounces = 0
                bpy.context.scene.cycles.diffuse_bounces = 0
                bpy.context.scene.cycles.glossy_bounces = 0
            else:
                set_basecolor_texture(mesh, True)
                set_textured_emission(mesh, 0.02)
                for light in bpy.data.lights:
                    if light.name in light_energy:
                        light.energy = light_energy[light.name]
                if world_bg is not None:
                    world_bg.inputs["Strength"].default_value = world_bg_strength
                bpy.context.scene.cycles.max_bounces = bounces["max_bounces"]
                bpy.context.scene.cycles.diffuse_bounces = bounces["diffuse_bounces"]
                bpy.context.scene.cycles.glossy_bounces = bounces["glossy_bounces"]
            view_started = time.perf_counter()
            render_view(cameras[view], out_path, plan["width"], plan["height"], plan["samples"], view)
            render_ms = int(round((time.perf_counter() - view_started) * 1000))
            info = inspect_raw_png(out_path, view, plan["width"], plan["height"])
            info["render_ms"] = render_ms
            info["samples"] = plan["samples"]
            info["width"] = plan["width"]
            info["height"] = plan["height"]
            view_meta[view] = info
            _log(
                f"view {view} {plan['width']}x{plan['height']} spp={plan['samples']} "
                f"-> renders/raw/{view}.png ({info['bytes']} bytes, alpha {info['alpha_coverage']:.1%}, {render_ms} ms)"
            )

        # ------------------------------------------------- restore default state
        set_basecolor_texture(mesh, True)
        set_textured_emission(mesh, 0.02)
        for light in bpy.data.lights:
            if light.name in light_energy:
                light.energy = light_energy[light.name]
        if world_bg is not None:
            world_bg.inputs["Strength"].default_value = world_bg_strength
        bpy.context.scene.cycles.max_bounces = bounces["max_bounces"]
        bpy.context.scene.cycles.diffuse_bounces = bounces["diffuse_bounces"]
        bpy.context.scene.cycles.glossy_bounces = bounces["glossy_bounces"]
        try:
            obj.visible_shadow = True
        except Exception:
            pass
        restore_default_mapping(mesh, inputs, clay_material)
        if clay_material is not None:
            clay_material = None
        try:
            bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
        except Exception as exc:  # non-fatal cleanup only
            _log(f"warning: orphans_purge 跳过（{type(exc).__name__}: {exc}）")
        assert_clean_export_state(obj, inputs)

        # -------------------------------------------------------------- export
        export_glb(obj, tmp_glb)
        save_blend(tmp_blend, plans, cameras)
        glb_bytes = tmp_glb.stat().st_size
        blend_bytes = tmp_blend.stat().st_size
        glb_sha = _sha256_file(tmp_glb)
        blend_sha = _sha256_file(tmp_blend)
        _log(f"exported model/character.glb ({glb_bytes} bytes) + model/character.blend ({blend_bytes} bytes)")

        # --------------------------------------------------- inspect + reimport
        expected_image_dims = {
            f"atlas_{name}": (inputs["atlas_headers"][name]["width"], inputs["atlas_headers"][name]["height"])
            for name in ATLAS_NAMES
        }
        glb_inspect, checks, problems = inspect_glb(tmp_glb, inputs, expected_image_dims)
        reimport, reimport_details = reimport_and_validate(
            tmp_glb, inputs, expected_image_dims, checks, problems
        )
        if problems:
            fail(
                "GLB_INVALID",
                "GLB 资产校验失败: " + "; ".join(problems),
                fix="保留 mesh.npz / atlas_*.png，确认未手工修改后重跑 render；若仍失败请报告 Blender 版本与输入哈希。",
            )
        _log(
            "reimport OK meshes=%d triangles=%d materials=%s images=%s bbox=%s..%s"
            % (
                reimport["meshes"],
                reimport["triangles"],
                ",".join(reimport["materials"]),
                ",".join(reimport["images"]),
                reimport["bbox_min"],
                reimport["bbox_max"],
            )
        )

        # ---------------------------------------------------------- render.json
        views_meta = []
        for plan in plans:
            view = plan["view"]
            info = view_meta[view]
            views_meta.append(
                {
                    "view": view,
                    "file": f"renders/raw/{view}.png",
                    "width": plan["width"],
                    "height": plan["height"],
                    "samples": plan["samples"],
                    "bytes": info["bytes"],
                    "sha256": info["sha256"],
                    "alpha_coverage": info["alpha_coverage"],
                    "render_ms": info["render_ms"],
                }
            )
        render_fields = {
            "ok": True,
            "stage": "render",
            "generated_at": _utc_now_iso(),
            "elapsed_ms": int(round((time.perf_counter() - started) * 1000)),
            "glb": {"file": "model/character.glb", "bytes": int(glb_bytes), "sha256": glb_sha},
            "blend": {"file": "model/character.blend", "bytes": int(blend_bytes), "sha256": blend_sha},
            "reimport": reimport,
            "views": views_meta,
            "engine": "CYCLES-CPU",
            "denoiser": "OPENIMAGEDENOISE",
            "resolution": f"{res_w}x{res_h}",
            "samples": int(samples),
            "hero_resolution": {"width": HERO_RESOLUTION[0], "height": HERO_RESOLUTION[1]},
            "blender": bpy.app.version_string,
            "scope": {
                "textured_views": list(TEXTURED_VIEWS),
                "clay_views": list(CLAY_VIEWS),
                "textured_three_quarter": False,
                "free_angle": False,
                "note": (
                    "v1 只交付 hero_portrait/front/side/back 的贴图渲染与 form_three_quarter 中性灰素模；"
                    "不交付带贴图 3/4 或自由角度渲染（仅三视图参考时中间角度会出现重影/拉伸）。"
                ),
            },
            "render_inputs": {
                "height_m": height,
                "vertices": int(len(inputs["vertices"])),
                "triangles": int(inputs["triangles"]),
                "bbox_min": _round_list(inputs["bbox_min"]),
                "bbox_max": _round_list(inputs["bbox_max"]),
                "material_faces": {
                    MATERIAL_NAMES[i]: int(inputs["material_counts"][i]) for i in range(3)
                },
                "mesh_sha256": inputs["mesh_sha256"],
                "atlas_sha256": inputs["atlas_sha256"],
            },
            "glb_inspect": glb_inspect,
            "validation": {
                "passed": True,
                "checks": checks,
                "reimport_details": reimport_details,
            },
        }
        existing = _load_existing_render_json(render_json_path)
        meta = dict(existing)
        meta.update(render_fields)
        json_text = json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
        try:
            _write_json_temp(tmp_json, json_text)
        except OSError as exc:
            fail("IO_ERROR", f"无法写入 work/render.json 临时文件: {exc}")

        # -------------------------------------------------------------- commit
        try:
            final_raw_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            fail("IO_ERROR", f"无法创建 renders/raw 目录: {exc}")
        for plan in plans:
            view = plan["view"]
            src = raw_stage_dir / f"{view}.png"
            dst = final_raw_dir / f"{view}.png"
            if not src.is_file():
                fail("IO_ERROR", f"临时渲染文件缺失: renders/raw/{view}.png")
            os.replace(src, dst)
        removed_stale = []
        for stale_name in list(DEFAULT_VIEWS) + list(LEGACY_VIEWS):
            if stale_name in views:
                continue
            stale_path = final_raw_dir / f"{stale_name}.png"
            if stale_path.is_file():
                stale_path.unlink()
                removed_stale.append(f"renders/raw/{stale_name}.png")
        if removed_stale:
            _log("removed stale raw outputs: " + ", ".join(removed_stale))
        final_blend = model_dir / "character.blend"
        final_glb = model_dir / "character.glb"
        _unlink_quiet(model_dir / "character.blend1")  # legacy Blender backup, not an artifact
        os.replace(tmp_glb, final_glb)
        os.replace(tmp_blend, final_blend)
        if final_glb.stat().st_size != glb_bytes or final_blend.stat().st_size != blend_bytes:
            fail("IO_ERROR", "提交后的 model 文件大小与校验时不一致")
        os.replace(tmp_json, render_json_path)
        _log(
            f"wrote work/render.json (views={len(views_meta)}, "
            f"generated_at={render_fields['generated_at']}, elapsed_ms={render_fields['elapsed_ms']})"
        )
        _log("done")
    finally:
        _cleanup(stage_parent, tmp_files)


def main() -> None:
    started = time.perf_counter()
    try:
        run(started)
    except RenderError as exc:
        _emit_error(exc.code, exc.message, exc.fix)
        sys.exit(1)
    except KeyboardInterrupt:
        _emit_error("RENDER_FAILED", "渲染被中断（KeyboardInterrupt）")
        sys.exit(1)
    except OSError as exc:
        _emit_error("IO_ERROR", f"文件读写失败: {type(exc).__name__}: {exc}")
        sys.exit(1)
    except Exception as exc:  # unexpected: readable first line + traceback for diagnosis
        _emit_error(
            "BLENDER_INTERNAL",
            f"{type(exc).__name__}: {exc}",
            "Blender 内部/脚本未预期错误；请保留日志、mesh.npz 与 atlas 后重试。",
        )
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
