#!/usr/bin/env python
"""Explicit local model download for character-modeling (the ONLY network step).

Downloads official release weights for:
  * u2net_human_seg.onnx — rembg release v0.0.0 (upstream U-2-Net, Apache-2.0)
  * buffalo_l.zip         — InsightFace release v0.7 (models: non-commercial research)

No API key is used. Files are verified by SHA-256. Run only via
`node lib/character-modeling.mjs setup --accept-model-license`.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

U2NET_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx"
BUFFALO_URL = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"
U2NET_SHA = "01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c"
DET_SHA = "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91"
REC_SHA = "4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"[setup] downloading {url}", file=sys.stderr, flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "character-modeling-setup/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                pct = done * 100 // total
                if pct % 10 == 0:
                    print(f"[setup]   {dest.name}: {pct}% ({done}/{total})", file=sys.stderr, flush=True)
    tmp.replace(dest)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models-root", required=True)
    args = ap.parse_args()
    root = Path(args.models_root).resolve()
    root.mkdir(parents=True, exist_ok=True)

    u2net = root / "u2net_human_seg.onnx"
    if not (u2net.is_file() and sha256(u2net) == U2NET_SHA):
        download(U2NET_URL, u2net)
        got = sha256(u2net)
        if got != U2NET_SHA:
            raise RuntimeError(f"u2net sha256 mismatch: got {got}")
        print("[setup] u2net_human_seg.onnx verified", file=sys.stderr)
    else:
        print("[setup] u2net_human_seg.onnx already present (verified)", file=sys.stderr)

    bdir = root / "insightface" / "models" / "buffalo_l"
    det = bdir / "det_10g.onnx"
    rec = bdir / "w600k_r50.onnx"
    if det.is_file() and rec.is_file() and sha256(det) == DET_SHA and sha256(rec) == REC_SHA:
        print("[setup] buffalo_l models already present (verified)", file=sys.stderr)
        return 0
    bdir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="buffalo_l_") as td:
        zpath = Path(td) / "buffalo_l.zip"
        download(BUFFALO_URL, zpath)
        with zipfile.ZipFile(zpath) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".onnx")]
            if not names:
                raise RuntimeError("buffalo_l.zip has no .onnx files")
            for n in names:
                # Keep only the flat basename inside our models/buffalo_l dir.
                if "/" in n and ".." in n:
                    continue
                target = bdir / Path(n).name
                with z.open(n) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    if sha256(det) != DET_SHA:
        raise RuntimeError("buffalo_l det_10g.onnx sha256 mismatch")
    if sha256(rec) != REC_SHA:
        raise RuntimeError("buffalo_l w600k_r50.onnx sha256 mismatch")
    print("[setup] buffalo_l models verified (det_10g + w600k_r50; unused files may remain)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001
        print(f"CM_ERROR SETUP_FAILED: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
