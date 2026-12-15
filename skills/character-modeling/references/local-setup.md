# 本地环境与模型（local-setup）

> 本技能**运行时不联网、不需要 API key**。只有一次性 `setup` 下载本地模型权重时会联网；所有图片/渲染只在本机处理。

## 1. 依赖清单

| 组件 | 版本/来源 | 用途 | 是否随包分发 |
|---|---|---|---|
| Node.js | `^22.19.0 \|\| >=24`（仓库要求） | CLI/编排/门禁判定 | 否（DSH 已带） |
| Python | 3.10+（本机 3.14 实测） | prepare/mesh/gate/compose | 否 |
| Blender | 4.5 LTS（4.5.17 实测；4.3+ 理论可用，未全测） | 渲染/导出 GLB/blend | 否（GPL，本地安装） |
| Python 包 | 见 `lib/character-modeling/requirements.txt`（numpy/Pillow/scipy/scikit-image/trimesh/opencv-python-headless/onnxruntime/insightface） | 图像/几何/ONNX/人脸 | 否 |
| u2net_human_seg.onnx | rembg release v0.0.0（U-2-Net Apache-2.0） | 人物分割 | 否，setup 下载 |
| buffalo_l | InsightFace release v0.7（**预训练模型仅非商业研究用途**；代码 MIT） | 人脸检测/对齐/embedding | 否，setup 下载 |

本机开发时环境：Blender 4.5.17 便携版、Python 3.14、模型在 `.tools/models`。**不要把** `models/`、Blender、`.venv` 提交进仓库/npm 包。

## 2. 一次性安装

### 2.1 Python 依赖

```powershell
python -m pip install -r "<仓库>/lib/character-modeling/requirements.txt"
```

若用独立 venv，设置 `CHARACTER_MODELING_PYTHON=<venv>\Scripts\python.exe`。

### 2.2 Blender

- 安装 [Blender 4.5 LTS](https://www.blender.org/download/lts/)（Windows 建议便携 zip 解压到本机工具目录）；
- CLI 自动探测顺序：`--blender` → `$env:CHARACTER_MODELING_BLENDER` → PATH 里的 `blender` → 常见安装路径 → 仓库/当前目录上层 `.tools/blender/**/blender.exe`；
- 无需 Blender 插件/端口/桌面会话；脚本用 `blender --background --factory-startup` 无头运行。

### 2.3 本地模型（唯一联网步骤）

```powershell
node "<仓库>/lib/character-modeling.mjs" setup --accept-model-license
```

- 目标目录：`--models-root` → `$env:CHARACTER_MODELING_MODELS` → 存在则用 `<仓库>/../.tools/models` → 默认 `%USERPROFILE%\.character-modeling\models`；
- 下载：
  - `https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx`
  - `https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip`
- 校验 SHA-256（脚本内置）：
  - `u2net_human_seg.onnx` — 175,997,641 bytes — `01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c`
  - `buffalo_l/det_10g.onnx` — 16,923,827 bytes — `5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91`
  - `buffalo_l/w600k_r50.onnx` — 174,383,860 bytes — `4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43`
- 目录结构：
  ```
  <models-root>/
    u2net_human_seg.onnx
    insightface/models/buffalo_l/{det_10g.onnx,w600k_r50.onnx, ...}
  ```
- `--accept-model-license` 是显式确认；不传会拒绝下载并说明原因。**本技能不内置任何模型/密钥**。
- 离线环境：把上述文件预置到 `<models-root>` 即可；`doctor`/`build` 全程不联网。仅 `setup_models.py` 导入网络库；其余脚本静态审计无网络导入。

### 2.4 许可提醒（请先读）

- **InsightFace**：代码 MIT；官方 `buffalo_l` 预训练模型包在官方模型页/README 标注为**非商业研究用途**。本仓库不转售/不内嵌，仅由用户从官方 release 显式下载并本地运行。商业或对外服务用途请自行向权利方确认许可，或替换为合规的人脸模型（同时需更新 `face_gate.py` 的对齐/embedding 实现与阈值校准）。
- **U-2-Net**：Apache-2.0；`u2net_human_seg.onnx` 来自 rembg 官方 release；`rembg` 代码 MIT。
- **Blender**：GPL，独立程序，不随包分发；调用其 CLI 不改变本包 MIT 许可。
- 详见仓库 `THIRD_PARTY_NOTICES.md`。

## 3. 环境变量

| 变量 | 作用 | 默认 |
|---|---|---|
| `CHARACTER_MODELING_PYTHON` | Python 可执行 | `python`（Windows 再尝试 `py -3`） |
| `CHARACTER_MODELING_BLENDER` | Blender 可执行 | PATH/常见路径/`.tools` 探测 |
| `CHARACTER_MODELING_MODELS` | 模型根目录 | 自动探测/`~/.character-modeling/models` |
| `CHARACTER_MODELING_ENGINE` | 技能文档里 `$ENGINE` 的路径（非 CLI 内部必需） | `<skill>/../../lib/character-modeling.mjs` |

命令都支持 `--models-root` / `--blender` / `--python` 显式覆盖（doctor/build/gate 等）。

## 4. doctor 判读

```powershell
node "<engine>" doctor --json
```

- 输出：`{ok, node, python, blender, models, missing, fixes, networkTouched:false}`；`ok=false` 时退出码 3。
- 不实例化 ONNX 模型、不联网、不改文件；模型校验为存在 + 大小/哈希。
- 常见 fixes：
  - `python-modules` → `python -m pip install -r .../requirements.txt`；
  - `blender` → 设置 `CHARACTER_MODELING_BLENDER`；
  - `model:*` → `node ... setup --models-root <dir> --accept-model-license`。
- 缺 Python 库时 `build`/`prepare` 提前 exit 3，不进入长跑；缺 Blender 时 build 提前 exit 3。

## 5. 性能与资源（本机 16 核 CPU / 无 CUDA 实测）

- prepare ~6–8s（首次加载模型可能 +10s）；mesh ~8s（183k 三角面，4.375mm 体素，约 1–2GB 内存）；render 5 张 ~35–45s（Cycles CPU 24/40 samples + OIDN）；compose/gate ~15–25s；总 build ~1–1.5 分钟。
- 可调：`--samples`（默认 24，hero 自动 40）、`--resolution`（默认 `720x1200`；hero 固定 900×1200）；低配可降 samples（清晰度门禁可能受影响）。

## 6. 常见故障

| 症状 | 原因/处理 |
|---|---|
| `MODELS_MISSING` | 路径不对/哈希不符；doctor 看具体文件；重跑 setup 或设 `--models-root` |
| `FaceAnalysis` 试图下载 | 不应发生：本代码以**本地目录**加载 `buffalo_l`；若你改了代码/路径，检查 `name=` 是否指向包含 `det_10g.onnx` 的目录 |
| `BLENDER_MISSING` | 设 env 或传 `--blender`；确认 `blender --version` 可运行 |
| Blender 报 CUDA/EEVEE | 本项目用 Cycles CPU，不依赖 GPU；确认 4.5 LTS |
| 中文路径读图失败 | 一律用 Pillow/Pathlib 读图（脚本已如此）；不要引入 `cv2.imread(unicode)` |
| 模型放 C 盘占空间大 | 用 `--models-root`/env 指到数据盘；模型约 350MB |
