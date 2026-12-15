#!/usr/bin/env python
"""character-modeling / mesh stage.

3-view silhouette SDF visual hull -> marching cubes -> per-view UV mesh data.
Local only; deterministic for a fixed work directory.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image
from scipy import ndimage as ndi
from skimage import measure


class CMError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def load_mask(path: Path) -> np.ndarray:
    a = np.asarray(Image.open(path).convert("L"), dtype=np.float32) / 255.0
    m = a > 0.5
    lab, n = ndi.label(m)
    if n > 1:
        sizes = ndi.sum(m, lab, range(1, n + 1))
        order = np.argsort(sizes)[::-1]
        keep = order[0] + 1
        m = lab == keep
    m = ndi.binary_fill_holes(m)
    return m


def signed_distance_2d(mask: np.ndarray, px_world: float) -> np.ndarray:
    """Signed distance (world meters), positive inside."""
    inside = ndi.distance_transform_edt(mask)
    outside = ndi.distance_transform_edt(~mask)
    sd = (inside - outside) * px_world
    return sd.astype(np.float32)


def sample_sd(sd: np.ndarray, horiz: np.ndarray, zs: np.ndarray, h_min: float, h_max: float, z_min: float, z_max: float) -> np.ndarray:
    """Bilinear sample a 2D view SDF on a (horiz, z) grid.

    For front/back, horiz is world x; for side, horiz is world y (depth).
    Returns shape (len(horiz), len(zs)).
    """
    h, w = sd.shape
    u = (np.asarray(horiz, dtype=np.float32) - h_min) / (h_max - h_min) * w - 0.5
    v = (z_max - np.asarray(zs, dtype=np.float32)) / (z_max - z_min) * h - 0.5
    U, V = np.meshgrid(u, v, indexing="ij")
    # Treat samples outside the view as outside the silhouette. Keeping the
    # domain boundary strictly outside is what makes the marching-cubes hull
    # watertight (nearest-clamping at the edge opens the surface instead).
    out = ndi.map_coordinates(sd, [V, U], order=1, mode="constant", cval=-0.5)
    return out.astype(np.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    args = ap.parse_args()
    work = Path(args.work).resolve()
    prep = json.loads((work / "prepare.json").read_text(encoding="utf-8"))
    w = prep["world"]
    x_min, x_max = float(w["x_min"]), float(w["x_max"])
    y_min, y_max = float(w["y_min"]), float(w["y_max"])
    z_min, z_max = float(w["z_min"]), float(w["z_max"])
    H = float(w["height_m"])
    px_world = H / float(w["atlas_h"])

    # Voxel grid: constant ~4.375mm isotropic voxels for H=1.68m.
    dx = dy = dz = H / 384.0
    nx = int(round((x_max - x_min) / dx)) + 1
    ny = int(round((y_max - y_min) / dy)) + 1
    nz = int(round((z_max - z_min) / dz)) + 1
    xs = x_min + np.arange(nx) * dx
    ys = y_min + np.arange(ny) * dy
    zs = z_min + np.arange(nz) * dz

    masks = {}
    sdfs = {}
    for name in ("front", "side", "back"):
        m = load_mask(work / prep["masks"][name])
        masks[name] = m
        sdfs[name] = signed_distance_2d(m, px_world)
        print(f"[sdf] {name}: mask {m.shape}, inside mean {sdfs[name][m].mean():.4f}m")

    # front: samples at (x,z) -> (nx,nz); back: x mirrored; side: (y,z) -> (ny,nz).
    front_xz = sample_sd(sdfs["front"], xs, zs, x_min, x_max, z_min, z_max)
    back_xz = sample_sd(sdfs["back"], -xs, zs, x_min, x_max, z_min, z_max)
    side_yz = sample_sd(sdfs["side"], ys, zs, y_min, y_max, z_min, z_max)

    print(f"[grid] nx={nx} ny={ny} nz={nz} voxel={dx*1000:.2f}mm")
    vol = np.minimum(np.minimum(front_xz[:, None, :], back_xz[:, None, :]), side_yz[None, :, :])
    # The silhouette SDF is quantised at canonical mask resolution; a slightly
    # stronger blur removes horizontal voxel/ledge creases (hands over skirt,
    # knees) that otherwise read as seams in the front render, while preserving
    # the watertight intersection hull.
    vol = ndi.gaussian_filter(vol, sigma=(1.75, 1.75, 1.75))
    inside = vol > 0
    print(f"[vol] inside voxels={int(inside.sum())} frac={inside.mean():.4f}")
    if inside.sum() < 100:
        raise CMError("EMPTY_HULL", "no overlapping silhouette volume; check view boxes/alignment")

    verts, faces, normals, values = measure.marching_cubes(vol, level=0.0, spacing=(dx, dy, dz), allow_degenerate=False)
    verts = verts + np.array([x_min, y_min, z_min])
    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
    # Keep largest connected component
    comps = trimesh.graph.connected_components(mesh.face_adjacency, nodes=np.arange(len(mesh.faces)), min_len=1)
    comps = sorted(comps, key=len, reverse=True)
    if len(comps) > 1:
        print(f"[mesh] components={len(comps)}; keeping largest ({len(comps[0])} faces)")
        mesh = mesh.submesh([comps[0]], append=True)
    mesh.remove_unreferenced_vertices()
    mesh.fix_normals()
    if mesh.volume < 0:
        mesh.invert()
    print(f"[mesh] verts={len(mesh.vertices)} faces={len(mesh.faces)} volume={mesh.volume:.4f} watertight={mesh.is_watertight} bounds={mesh.bounds.round(3).tolist()}")

    # Build shared-vertex mesh arrays + per-face UV and material ids.
    V = np.asarray(mesh.vertices, dtype=np.float32)
    F = np.asarray(mesh.faces, dtype=np.int32)
    tri = V[F]  # (M,3,3)
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(fn, axis=1)
    fn = fn / np.maximum(ln[:, None], 1e-12)
    centers = tri.mean(axis=1)

    # Material selection: keep the front atlas on the whole front hemisphere
    # (cheeks/face stay clean); use side atlas only for near-lateral faces.
    nyv = fn[:, 1]
    nzv = fn[:, 2]
    material_ids = np.zeros(len(F), dtype=np.int32)
    is_side_f = (np.abs(nyv) <= 0.15) & ~((nzv > 0.45))
    material_ids[is_side_f] = 2
    material_ids[(nyv > 0.15) | ((nzv > 0.45) & (nyv > 0.0))] = 1

    # Per-corner UVs: project each vertex through the material's view plane.
    # (Using a per-face constant UV would facet the texture on every triangle.)
    vx = tri[:, :, 0]
    vy = tri[:, :, 1]
    vz = tri[:, :, 2]
    v_corner = np.clip((vz - z_min) / (z_max - z_min), 0.0, 1.0)
    uv_front = np.zeros((len(F), 3, 2), dtype=np.float32)
    u_front = np.clip((vx - x_min) / (x_max - x_min), 0.0, 1.0)
    uv_front[:, :, 0] = u_front
    uv_front[:, :, 1] = v_corner
    u_back_c = np.clip((-vx - x_min) / (x_max - x_min), 0.0, 1.0)
    uv_back = np.zeros((len(F), 3, 2), dtype=np.float32)
    uv_back[:, :, 0] = u_back_c
    uv_back[:, :, 1] = v_corner
    uy_c = np.clip((vy - y_min) / (y_max - y_min), 0.0, 1.0)
    uv_side_left = np.zeros((len(F), 3, 2), dtype=np.float32)
    uv_side_left[:, :, 0] = uy_c
    uv_side_left[:, :, 1] = v_corner
    uv_side_right = np.zeros((len(F), 3, 2), dtype=np.float32)
    uv_side_right[:, :, 0] = 1.0 - uy_c
    uv_side_right[:, :, 1] = v_corner
    # Default GLB mapping: per-face normal-selected atlas.
    is_back = (material_ids == 1)[:, None, None]
    is_side = (material_ids == 2)[:, None, None]
    # Camera for side renders sits on +X, where image-left is the front (-Y):
    # faces with +X normals use u = norm_y; faces with -X normals use its mirror.
    left = (fn[:, 0] > 0)[:, None, None]
    UV = np.where(is_side, np.where(left, uv_side_left, uv_side_right), np.where(is_back, uv_back, uv_front)).astype(np.float32)

    np.savez_compressed(
        work / "mesh.npz",
        vertices=V, faces=F, uvs=UV, material_ids=material_ids,
        uv_front=uv_front, uv_back=uv_back,
        uv_side_left=uv_side_left, uv_side_right=uv_side_right,
    )
    # PLY with sampled vertex colors from front atlas for quick inspection (optional).
    try:
        out_mesh = trimesh.Trimesh(vertices=V, faces=F, process=False)
        out_mesh.export(work / "mesh.ply")
    except Exception as e:
        print("[warn] ply export:", e)

    stats = {
        "grid": {"nx": nx, "ny": ny, "nz": nz, "voxel_mm": round(dx * 1000, 3)},
        "vertices": int(len(V)),
        "triangles": int(len(F)),
        "bbox": {"min": mesh.bounds[0].round(4).tolist(), "max": mesh.bounds[1].round(4).tolist()},
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "volume_m3": round(float(mesh.volume), 5),
        "area_m2": round(float(mesh.area), 4),
        "material_faces": {"front": int((material_ids == 0).sum()), "back": int((material_ids == 1).sum()), "side": int((material_ids == 2).sum())},
        "materials": ["front", "back", "side"],
    }
    (work / "mesh.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except CMError as e:
        print(f"CM_ERROR {e.code}: {e.message}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:  # noqa: BLE001 - stable machine code for Node
        print(f"CM_ERROR MESH_FAILED: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
