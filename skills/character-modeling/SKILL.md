---
name: character-modeling
description: 本地人物建模：从一张人物图或三视图在本机生成可渲染的 3D 人物（.glb/.blend + 多视角渲染）；姿态图只能作为 extras 登记，仍需另给 front 正脸/正视图。以参考图人脸为身份锚点，用双轨人脸/轮廓门禁验收，纯本地、不调用付费 API、参考图不出本机。用户说「人物建模 / 角色建模 / 把这张图做成 3D 人物 / 三视图建模 / 渲染人脸要像参考图 / 本地人物建模」时使用。
argument-hint: "<project-dir> [build|gate|review|doctor|init] [--json]"
---

# Character Modeling（本地身份锁定人物建模）

## 目的

把人物参考图（单视角、三视图；额外姿态图仅登记为 `extras`，仍需另给 `front`）变成**本机可打开的 3D 资产**：真实网格、多视角渲染、`.glb` / `.blend`，并且把「渲染出来的人脸像不像参考图」做成**可复算的硬门禁**，而不是一句口号。

- **纯本地**：不接 Meshy / Tripo / Rodin / TokenHub 等付费 API；`build` / `gate` 不联网、不读 `.credentials.yaml`、不上传图片；参考图只在本机处理。
- **先锚定脸，再建模**：特写（或最清晰正脸）是唯一身份锚；高分辨率特写投影进 front atlas，再驱动 3D 几何与渲染。没有可用人脸 → 明确失败，不生成「通用脸」交差。
- **双轨验收**：
   - 轨 A `construction_consistency`：hero/front 渲染脸 vs 特写锚点（ArcFace cosine、对齐 SSIM、5 点几何、检出分；**清晰度比只对 hero 必检，front 小脸不检 sharpness**）；
  - 轨 B `independent_cross_view`：front 渲染脸 vs **正面全身参考里的脸**（不是特写），防「自己考自己」；
  - 另加 front 轮廓 IoU、贴图脸宽、GLB 重导入校验、具名独立目检。
- **不过门禁不交差**：`GATE_FAILED` 时非零退出、`identity-gate.json` 记失败码与修复方向；阈值只能收紧不能放宽。
- **诚实边界**：不交付带贴图的 3/4 或自由角度渲染、不做绑骨/动画、不是生产级拓扑；side/back/free-angle 不在人脸相似度验证范围内。

## 何时用

- 用户给一张/多张人物图，要「建模 / 3D 人物 / 三视图 / 能渲染的人设 / 人脸要像参考图」；
- 已有 `character.json`（区域框）想本地重建并拿到可打开的 `.glb` / `.blend` + 渲染 + 可复跑验收；
- 想审计「某个 3D 人物渲染是否真的接近参考图的人脸」，需要指标而不是目测自述。

## 何时不用

- 只要 2D 立绘/角色卡/人格设定：不要用本技能（那是角色卡/生图工作流）；
- 只要绑骨、动作重定向、表情口型、游戏级拓扑：v1 不做；
- 想调用付费云 3D 或生图 API：本技能明确禁止；没有 API key 路径；
- 图里是多人合照无法确定主角、强遮挡/极低清/只剩大侧脸：先补图；引擎会失败或降级，不会假装还原。

## 十条铁律

1. **先 doctor，再动手**：本地依赖（Blender 4.5 LTS、Python 依赖、ONNX 模型）没齐时不要假装能跑；按 doctor 的 fixes 修。模型只能由 `setup --accept-model-license` 显式下载。
2. **零付费 API / 运行时零网络**：不得改写脚本去请求云端；不得把参考图/渲染上传；不得读取或要求 API key。
3. **身份唯一源**：`closeup` 区域（没有则最清晰正脸）是 anchor；不得换脸、不得用通用脸、不得用他人脸。
4. **人脸不过门禁不交付**：`gate` 非 0 或 `passed=false` 时只允许修实现/换更清晰参考/补视图；**禁止调低阈值、伪造 metrics、手改 `identity-gate.json`/`visual-review.json`**。
5. **阈值只能收紧**：`character.json.gate` 覆盖只接受更严的值（越高越好的指标只能调高；`landmark_nrmse` 只能调低）；想放宽 → 拒绝并说明。
6. **证据分级**：只有 multi 视图 + closeup anchor + 独立正面参考 + 全部自动检查 + 新鲜具名目检 = `full`；缺任一项只能是 `partial`（construction-only），不得口头升级为 full。
7. **目检必须真的看**：`review` 只应在用 `read_image` 看过全部 5 张最终渲染后执行；reviewer 写真实执行者/见证者名字，notes 写差异；不得脚本自动填 pass。
8. **不交付带贴图 3/4 / 自由角度**：三视图没有中间角度贴图源，v1 明确不做；`form_three_quarter` 是灰模形体证据，不能当脸部证据。
9. **单视角/姿态图诚实降级**：只有 front → `mode=single`、`partial`；无 closeup → 不写 full；`extras` 姿态图仅登记不参与几何，v1 不做姿态重建。
10. **人工目检不是机器认证**：`identity-gate.json` 是工程验收；截图与 `report.md` 的限制必须一起交付，不夸大。

## 前置检查（30 秒）

1. **引擎定位**（三级，同仓库 `novel-forge` 约定）：
   - `$env:CHARACTER_MODELING_ENGINE`；
   - `<技能目录>/../../lib/character-modeling.mjs`；
   - 当前目录 `./lib/character-modeling.mjs`。
   下文用 `$ENGINE` 代指（PowerShell：`$ENGINE = "<技能目录>\..\..\lib\character-modeling.mjs"`）。
2. **doctor**：
   ```powershell
   node "$ENGINE" doctor --json
   ```
   `ok=true` 才继续；缺 Blender / Python 模块 / 模型时按 `fixes` 修。常见 env：`CHARACTER_MODELING_BLENDER`、`CHARACTER_MODELING_PYTHON`、`CHARACTER_MODELING_MODELS`（也支持 `--models-root`）。
3. **本地依赖**（一次性，不随 npm 包分发）：
   - Python：`python -m pip install -r "<仓库>/lib/character-modeling/requirements.txt"`；
   - Blender 4.5 LTS（或 4.5.x 便携版）本机可执行文件；
   - 模型：`node "$ENGINE" setup --accept-model-license`（唯一联网步骤；校验 SHA-256）。
   详见 `references/local-setup.md`。
4. **参考图签名**：用 `read_image` 实际看图（不要只看文件名）；确认图片可解码、主角清晰、无多人争抢；否则先问用户/换图。

## 工作流

### Step 1 — 建项目与 manifest

- 单张图（最简单）：
  ```powershell
  node "$ENGINE" init .omx/character/<slug> --image "<参考图绝对或相对路径>" --name "<名称>"
  ```
  会复制图到 `refs/` 并生成 `views.front` = 整图的最小 `character.json`。这只走单视图分支（`mode=single`，最多 `partial`）。
- 三视图/多视图（推荐，要 `full` 必须）：**先看参考图，标出 closeup/front/side/back 的像素区域框**，写 `<project>/character.json`：
  ```json
  {
    "version": 1, "slug": "qingdai", "name": "青黛", "height_cm": 168,
    "views": {
      "closeup": { "image": "refs/reference.png", "box": [0, 0, 540, 830],
                   "clip": [[0,0],[500,0],[500,550],[540,550],[540,830],[0,830]] },
      "front":   { "image": "refs/reference.png", "box": [495, 8, 700, 816],
                   "clip": [[495,0],[700,0],[700,816],[540,816],[540,550],[495,550]] },
      "side":    { "image": "refs/reference.png", "box": [690, 8, 890, 806], "facing": "left" },
      "back":    { "image": "refs/reference.png", "box": [890, 8, 1085, 817] }
    }
  }
  ```
  - `box = [x0,y0,x1,y1]` 是**原图像素坐标**（不是归一化）；`clip` 是可选多边形（原图像素坐标），用于两个面板重叠/相邻时切干净（例如特写衣摆与正面腿重叠）。没有 `clip` 就按 box 裁。
  - `side.facing`：参考图侧面人物朝画面左 → `"left"`（默认）；朝右 → `"right"`（自动翻转对齐）。
  - `extras: [{image, role}]` 可登记额外姿态/动作图，但 v1 仅记录、不参与几何（会出 `UNUSED_EXTRA` warning）；不要把姿态图冒充 `side/back`。
  - 完整字段/怎么选框/单图+姿态策略见 `references/input-layout.md`。
  - **没有 closeup 时**：可只写 front/side/back，anchor 从 front 自动检脸，但 `evidence_level=partial`（没有独立跨视角证据）；**没有 side/back 时**走单视图或 front-side 近似（`partial`）。

### Step 2 — 构建（prepare → mesh → render → compose → gate）

```powershell
node "$ENGINE" build "<project>" --json
```

- 全程本地，通常 1–3 分钟（16 核 CPU 实测 5 张渲染 ~40s；首次加载模型略慢）。
- 产出：
  - `work/prepare.json`、`work/masks/*`、`work/atlas_front|side|back.png`（5× 高分辨率 front atlas 1280×3840）、`work/identity/anchor.png`、`work/identity/front_reference.png`；
  - `work/mesh.npz` / `mesh.ply` / `mesh.json`（真实 3D 网格；水密、带投影 UV）；
  - `renders/raw/*.png`（RGBA）→ `renders/hero_portrait.png`、`front.png`、`side.png`、`back.png`、`form_three_quarter.png`、`turnaround_sheet.png`、`compare_reference.png`；
  - `model/character.glb`、`model/character.blend`；
  - `work/gate-metrics.json`、`identity-gate.json`、`report.md`。
- 退出码：0 成功（含 partial）；2 用法/manifest；3 缺本地依赖；4 门禁失败；5 运行失败。`--json` 时 stdout 只有一个 JSON；人类日志/阶段输出走 stderr。
- 只想单独重跑某阶段：`prepare|mesh|render|compose <project>`（调试用；正式验收以 `build`/`gate` 为准）。

### Step 3 — 看门禁结论

```powershell
node "$ENGINE" gate "<project>" --json
```

- `gate` **每次从当前渲染重新计算 metrics + verdict**，不信任旧 `gate-metrics.json` / `identity-gate.json`；只接受当前证据。
- 读 `identity-gate.json`：`passed`、`evidence_level`（`full|partial|failed`）、`identity_verified`、`failure_codes`、`partial_reasons`、`checks`、`thresholds`。
- 主要指标与阈值（预注册，详见 `references/identity-gate.md`）：
  | 轨/指标 | 默认门槛 | 说明 |
  |---|---|---|
  | hero ArcFace cosine | ≥ 0.80 | 特写贴回构造一致性（非独立身份） |
  | hero aligned SSIM | ≥ 0.55 | 112×112 对齐灰度 |
  | hero sharpness ratio | ≥ 0.50 | 防「糊脸过门」 |
  | hero/front landmark NRMSE | ≤ 0.10 | 5 点 bbox 归一化几何 |
  | front ArcFace / SSIM | ≥ 0.80 / 0.55 | 同轨 A |
  | independent front vs front_ref cosine | ≥ 0.60 | 轨 B；参考特写 vs 正面脸基线 0.658 |
  | independent SSIM | ≥ 0.39 | 基线 0.435 |
  | front silhouette IoU | ≥ 0.88 | 轮廓几何 |
  | texture face width | ≥ 250 px | front atlas 5× 特写脸宽 |
  | face det score | ≥ 0.60 | 每条脸 |

### Step 4 — 目检 + 具名 review（full 必需）

1. 用 `read_image` **实际看** `renders/hero_portrait.png`、`renders/front.png`、`renders/side.png`、`renders/back.png`、`renders/form_three_quarter.png`，并与 `renders/compare_reference.png` / 原参考图对照（rubric 见 `references/identity-gate.md`）。
2. 只在这些图都达标后写 review（**必须带 non-empty notes 与真实 reviewer**）：
   ```powershell
   node "$ENGINE" review "<project>" --reviewer "<你的名字或 QA 见证者>" --status pass --notes "hero/front 五官与妆造一致；side/back 朝向与服装一致；素模见真实厚度；未发现重影/破洞。"
   ```
   如发现问题 → `--status fail --notes "..."`，先修，不要硬写 pass。
3. **再跑一次 `gate`**：`review` 把当前 5 张最终渲染的 SHA-256 绑定进 `visual-review.json`；hash 变了/图被改过 → `VISUAL_REVIEW_STALE`（partial）；status=fail → failed。`gate` 不会替你写 review。

### Step 5 — 交付

- 给用户：`renders/turnaround_sheet.png` / `hero_portrait.png`、`model/character.glb`、`model/character.blend`、`identity-gate.json`、`report.md`；用一两句话给出 `evidence_level` 与真实限制。
- 若 `failed`：按失败码修复后回到 build；**禁止**改低阈值。
- 若 `partial`：明白告诉用户缺什么（closeup / side+back / 独立参考 / 目检）以及不能宣称 full。

## 常见失败码与修复

| 代码 | 含义 | 处理 |
|---|---|---|
| `MODELS_MISSING` / `BLENDER_MISSING` / `PYTHON_DEPS_MISSING` | 本地依赖缺失或哈希不符 | 按 `doctor` 的 fixes：`setup --accept-model-license`、装 requirements、设置 env |
| `NO_FRONT_VIEW` / `BAD_BOX` / `NO_FIGURE` | manifest 缺 front / 框错 | 看 `references/input-layout.md`，用 `read_image` 重新选框 |
| `FACE_NOT_DETECTED` | 参考找不到可用脸 | 提供清晰正脸/特写；不要把侧脸当 anchor；不要用通用脸 |
| `OVERLAY_MISALIGNED` | 特写→正面 5 点残差过大（>8px@768） | 检查 closeup/front 是否同一人/同方向；重选框；必要时不融合只用 front（会降级） |
| `ARCFACE_LOW` / `SSIM_LOW` / `SHARPNESS_LOW` / `LANDMARK_HIGH` | 轨 A 未过 | 看 `compare_reference.png`；确认特写覆盖对、清晰；不要先动阈值 |
| `INDEPENDENT_ARCFACE_LOW` / `INDEPENDENT_SSIM_LOW` | 轨 B 未过（渲染脸与正面参考不像） | 说明跨视角不一致；检查正面脸是否被特写过度扭曲；重新对齐/换清晰图；诚实报告 |
| `SILHOUETTE_LOW` | 轮廓与 front mask 差太多 | 检查框/切分多边形、遮挡/姿态；不要用侧视当 front |
| `LOW_RES_FACE` / `LOW_RES_ANCHOR` | 脸像素不足（full 需特写 ≥250px atlas 脸宽） | 提供分辨率更高的特写；单图小脸只能 partial/失败 |
| `VISUAL_REVIEW_MISSING/STALE` | 尚未目检 / 图改过未重审 | 重新 `read_image` → `review` → `gate` |
| `VISUAL_REVIEW_FAIL` | 目检判 fail | 修渲染/模型后重来；不可绕过 |
| `PROJECT_BUSY` | 项目锁被占用 | 等另一 run 结束；确认无进程后删 `.character-modeling.lock` |
| `GATE_FAILED` | 门禁未通过 | 看 `report.md` / `identity-gate.json` failure_codes；不要手改 verdict |

## 边界（必须向用户说明）

- **这版是「三视图约束的 3D proxy」**：正面/侧面/背面渲染与参考对应视图高度接近；**贴图视图是参考 atlas 的纯投影（Emission，无漫反射明暗/无自阴影）**，以免 SDF 轮廓外壳的折痕/台阶在脸上和衣服上产生重影/矩形明暗；真实几何厚度与灯光形体由 `form_three_quarter` 素模证明。**带贴图的 3/4、任意自由角度不交付**（三视图无中间贴图源，Phase 0 实测会重影/拉丝）；GLB 可旋转，但非基准角度会看到投影接缝。已知残留：特写发丝外缘仍有轻微灰晕、头顶被参考特写裁平、花簪在 hero/front 不完整、back 双手缺失（参考背面可见手，外壳投影未保留）；这些在 `report.md`/visual-review notes 如实记录。
- **不是生产资产**：无绑骨/表情/UV 手工精修/4K PBR；网格来自体素轮廓 SDF + marching cubes（约 18 万三角面），适合展示/预览/下一步精修起点。
- **不验证的东西**：side/back 身份（ArcFace 侧脸不可靠，实测 cos≈0.26–0.33）、遮挡区域真实形状、动作姿态重建（`extras` 仅登记）。`unverified_views = ["side","back","free-angle"]`。
- **单视图**：仅 `partial`；几何是保守深度先验，不是真实侧面；正面脸仍走同一门禁。无 closeup 的多视图也 `partial`。
- **模型许可**：不内嵌权重；`setup` 从官方 release 下载并校验 SHA；InsightFace 预训练模型包标注非商业研究用途；商业用途需自行确认或替换。详见 `references/local-setup.md` 与仓库 `THIRD_PARTY_NOTICES.md`。
- **门禁不是身份认证**：ArcFace/SSIM 只在「参考特写→渲染」与「正面参考→渲染」两轨上做工程一致性；不能证明真实世界身份，也不能替代人工目检。目检是具名见证，不是机器认证。

## 最终清单

- [ ] 已运行 `doctor` 且 `ok=true`；没有任何付费 API/运行时联网/上传参考图
- [ ] 已用 `read_image` 看参考图并写对 `character.json`（含 clip；single/partial 情况已注明）
- [ ] `build` 完成；`identity-gate.json` 存在，`passed` / `evidence_level` 已读
- [ ] 如 `failed`：按 failure_codes 修复并重跑；未改低任何阈值/未手改 verdict
- [ ] 已实际看 5 张最终渲染并写 `review`（reviewer/notes 真实）；`gate` 复跑确认
- [ ] 交付 `report.md`、`identity-gate.json`、`renders/`、`model/character.glb`、`model/character.blend`
- [ ] 已向用户说明 evidence_level、unverified_views（side/back/free-angle）与范围限制
- [ ] 单视图/无 closeup/姿态 extras 未被冒充成 full
- [ ] `npm test`（仓库层）与 `test/e2e` 证据齐（开发本仓库时）

## 参考文件

- `references/input-layout.md` — manifest 字段、像素框/裁剪多边形、特写/三视图/单图/姿态选择策略。
- `references/identity-gate.md` — 双轨指标定义、阈值与基线、证据等级、目检 rubric、负例与迭代。
- `references/local-setup.md` — Blender/Python/模型安装、env、离线、许可、SHA。
- `references/prior-art.md` — 调研到的 npm/GitHub/Gitee 先例与本技能差异。
