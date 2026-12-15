# Third-Party Notices

## oh-my-codex

- Project: https://github.com/Yeachan-Heo/oh-my-codex
- License: MIT
- Version at port time: v0.20.5
- Usage: workflow designs and skill structure of the `skills/` directory
  (deep-interview, ralplan, ralph, plan, autopilot, team, code-review, ...)
  adapted and rewritten for DeepSeek Harness.

MIT License (as published in the oh-my-codex repository):

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## character-modeling: local model weights and external tools

`character-modeling` runs entirely on the local machine, but its full pipeline needs
third-party tools and model weights that are **not** bundled in this npm package and are
not redistributed by this repository. No model files and no Blender binaries are shipped
in the repository or the npm tarball. `node lib/character-modeling.mjs setup
--accept-model-license` is the only optional network step: it requires explicit user
confirmation and verifies SHA-256 checksums. Read each upstream license before use —
this project does not grant any commercial-use permission for third-party weights.

### InsightFace / buffalo_l

- Project: https://github.com/deepinsight/insightface
- Release (buffalo_l model pack): https://github.com/deepinsight/insightface/releases/tag/v0.7
- Code license: MIT
- Model weights: the upstream InsightFace project releases its pre-trained model packs
  (including `buffalo_l`) **for non-commercial research purposes only**; consult the
  upstream README and release notes for the exact terms. This pipeline loads only the local
  `det_10g.onnx` and `w600k_r50.onnx` weight files from the user's `buffalo_l` directory.
- Usage in this repository: no InsightFace code or weights are vendored. The user installs
  the `insightface` Python package (MIT) and explicitly downloads the `buffalo_l` pack from
  the official release via `setup --accept-model-license`. This repository does not embed,
  redistribute, resell, or sublicense the model pack, and grants no commercial-use rights.
  Users are responsible for confirming that their intended use complies with upstream terms.

### U-2-Net / rembg / u2net_human_seg.onnx

- U-2-Net: https://github.com/xuebinqin/U-2-Net — Apache License 2.0
- rembg: https://github.com/danielgatis/rembg — MIT License
- Model file: `u2net_human_seg.onnx`, published in the rembg `v0.0.0` release assets:
  https://github.com/danielgatis/rembg/releases/tag/v0.0.0
- Usage in this repository: the foreground segmentation model is not bundled. It is
  downloaded only by the explicit `setup` step from the official rembg release and loaded
  locally at runtime. The model is used under the upstream project's terms and the release's
  own terms; consult those sources for details. No additional license is granted by this
  repository.

### Blender

- Project: https://www.blender.org/ — source: https://projects.blender.org/blender/blender
- License: GNU General Public License (GPL), as published by the Blender Foundation.
- Usage in this repository: Blender is **not** bundled or distributed with this package.
  The skill invokes a separately installed local Blender (4.5+) executable as an external
  tool (`CHARACTER_MODELING_BLENDER` or PATH / common install locations). Install and use
  Blender under its own GPL license; nothing in this package changes or supersedes that
  license.

### Python dependencies

`lib/character-modeling/requirements.txt` lists the Python packages the pipeline needs
(`numpy`, `pillow`, `scipy`, `scikit-image`, `trimesh`, `opencv-python-headless`,
`onnxruntime`, `insightface`). They are not vendored; install them locally with pip under
each package's own license. `setup_models.py` only downloads the model files listed above
after explicit `--accept-model-license` confirmation and verifies their SHA-256 checksums.
