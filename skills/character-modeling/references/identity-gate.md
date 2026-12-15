# 身份门禁（identity-gate）

> 目标：让「像不像参考图里的脸」变成可复算、可拒绝、不可静默放宽的证据；同时明确它**不是**身份认证。

## 1. 双轨设计（为什么不能只看一个 cosine）

参考图里存在两种「同一个人」：

- **特写**（大脸，约 300px 宽）→ 它被投影进 front atlas，所以「hero 渲染 vs 特写 anchor」本质是**构造一致性**（贴图有没有糊、有没有错位）。它分数天然高，**不能证明跨视角像**。
- **正面全身脸**（约 60px 宽）→ 独立于特写。把「front 渲染脸 vs front 参考脸」作为**独立跨视角轨**，才检验「渲染出的正面脸是否仍是参考图里的那个人」。

实测基线（参考图 0bb397…）：

- 参考特写 vs 参考正面脸：ArcFace cosine **0.6579**，对齐 SSIM **0.435**（同一人不同视角/妆容的基线）；
- 参考特写 vs 参考侧脸：cosine ≈ **0.26–0.33** → 侧脸不能做 ArcFace 凭据；
- 未融合特写的 front 渲染（仅正面 60px 小脸）：cosine ≈ 0.67、SSIM ≈ 0.48–0.50 → 过不了轨 A（这是有意：小脸不够「很接近」）。

## 2. 指标定义（`face_gate.py` → `work/gate-metrics.json`）

- **ArcFace cosine**：InsightFace `buffalo_l`（`w600k_r50`）512-d embedding 余弦相似度。
- **aligned SSIM**：5 点对齐到 112×112 的灰度图，`skimage.metrics.structural_similarity`。
- **sharpness_ratio**：hero 对齐脸 Laplacian variance ÷ anchor 对齐脸 Laplacian variance（只用于 hero；防「把原图糊掉也能过」）。实测：未 unsharp 0.415（拒），温和 unsharp + Cubic 采样后 0.594（过）。
- **landmark_nrmse**：每张脸 5 点 `(x,y)` 各自用检测框归一化 `(kps-bbox_min)/[bbox_w,bbox_h]`，再算 10 坐标的 RMSE（**不是**平均 L2；越小越好）。
- **silhouette front_iou**：raw front alpha 与 canonical front mask 各自裁剪 bbox、缩放到 256×512 后 IoU（实测 0.9258；side 0.967、back 0.893 仅 informational）。
- **texture_face_width_px**：特写脸在 5× front atlas 上的宽度（示例 276.4px；anchor 源脸宽 293.4px）。`prepare.identity_overlay.face_width_px` 优先；缺失时回退 atlas_front 检测（记录 source）。
- **independent**：`front` 渲染脸 vs `identity/front_reference.png`（prepare 存的原正面检脸 bbox/kps + recognition 对齐；不是 crop 重检）。若 anchor 本身就是 front 或没有 front 脸 → `available:false`。
- **asset**：`render.json` 的 GLB/blend 存在非零、重导入 triangles/materials/images/bbox；`face_gate.py` 只报事实，阈值/判定在 Node。

## 3. 预注册阈值（**不得事后调低**；manifest 只能收紧）

| 轨 / 指标 | 默认 | 方向 | 证据 |
|---|---|---:|---|
| construction_arcface_cosine | 0.80 | ≥ | hero 0.9443 / front 0.9281 |
| construction_aligned_ssim | 0.55 | ≥ | hero 0.6803 / front 0.6486 |
| sharpness_ratio | 0.50 | ≥ | hero 0.594（Cubic+unsharp；早期 0.702） |
| landmark_nrmse | 0.10 | ≤ | hero 0.0299 / front 0.0331 / 独立 0.0596 |
| face_det_score | 0.60 | ≥ | hero 0.807 / front 0.866 |
| independent_arcface_cosine | 0.60 | ≥ | front render vs front_ref 0.6590；基线 0.6579 |
| independent_aligned_ssim | 0.39 | ≥ | 0.4428；基线 0.435 |
| silhouette_front_iou | 0.88 | ≥ | 0.9258 |
| texture_face_width_px | 250 | ≥ | 276.4 |

校准锁：`calibration_version` 当前 `v0.3.1`；Phase 0 证据冻结在 `.omx/evidence/phase0-freeze/`（开发期），最终 E2E 见 `examples/character-modeling/qingdai/identity-gate.json`。若换了参考图/模型版本导致指标平移，先报告并在 PRD/测试调整阈值政策；不能临门降阈值。

### manifest 收紧示例

```json
{ "gate": { "construction_arcface_cosine": 0.90, "landmark_nrmse": 0.05, "texture_face_width_px": 320 } }
```

- 放宽（如 cos 0.70 / nrmse 0.20）→ `BAD_GATE_OVERRIDE`，exit 2；未知键/NaN/负数同样拒绝。
- 不能关闭任何必需项；`face_detected` 永远必需；没有 `--metrics-only` 验收逃逸。

## 4. 证据等级（`identity-gate.json`）

- `full`（`identity_verified="full"`）**同时**满足：
  1. `mode=="multi"`（front+side+back）；
  2. manifest 有 closeup，anchor 来源 = closeup，源脸宽 ≥128px；
  3. `texture_face_width_px ≥ 250`；
  4. 轨 A、轨 B、轮廓、贴图、资产、anchor 全部 pass；
  5. `visual-review.json` 存在、`status=pass`、且 5 张最终渲染的 `views_sha256` 与当前文件全部一致；
  6. reviewer / reviewed_at / rubric_version 合法。
- `partial`（`identity_verified="construction-only"`）：自动检查 pass，但缺 closeup / 独立参考 / side+back / 低分辨率 / 目检缺失或过期等；`partial_reasons` 列出原因。`passed=true` 可 exit 0，但**不得宣称完整身份验证**。
- `failed`（`identity_verified="none"`）：任一必需自动检查失败，或新鲜目检 status=fail；exit 4。

`unverified_views` 恒含 `["side","back","free-angle"]`。`verified_views` 列出通过构造一致性检查的渲染视图。

## 5. 目检 rubric（review；不是机器认证）

用 `read_image` 看最终图后，至少逐项记录：

1. **身份/五官**（hero + front）：眼型/眉眼距/瞳色/卧蚕、鼻梁鼻头、唇形唇色、下颌/脸型、额发/发际线；是否与参考特写同一人（不是「都是美女」）。
2. **妆造/发型/配饰**（hero/front/side/back）：发髻/发饰、耳坠、服装暗纹、领口斜襟、鞋履；左右/前后是否大体一致。
3. **结构/伪影**：3/4 只允许无贴图素模；检查 `form_three_quarter` 是否有真实厚度/破洞/大片崩溃；side/back 朝向/轮廓是否对应参考；有无重影/拉伸条带/黑块/错位。
4. **不是 2D 冒充**：GLB 可重导入、有非零厚度/多角度差异；`renders/side.png`、`back.png` 是真实 3D 网格渲染（不是原图裁剪）。
5. **诚实性**：报告是否写了范围边界（无带贴图 3/4/自由角度、side/back 非身份验证、单图/无 closeup 的 partial）。

review 写入（必须在看过之后）：

```powershell
node "$ENGINE" review "<project>" --reviewer "qa-name" --status pass --notes "..."
```

它会计算当前 `renders/{hero_portrait,front,side,back,form_three_quarter}.png` 的 SHA-256 并写 `visual-review.json`。之后：

- 图被修改/重渲染 → `gate` 报 `VISUAL_REVIEW_STALE`（partial）；
- review 缺/格式坏 → `VISUAL_REVIEW_MISSING`/`STALE`（partial）；
- 新鲜且 status=fail → `VISUAL_REVIEW_FAIL`（failed）；
- `gate` 绝不改/覆盖 visual-review；它只校验与重算 verdict。

## 6. 负例与迭代

- **不同人物脸**：把另一人的 public-domain/CC0 肖像或另一 anchor 用作参考，真实同一渲染应 `ARCFACE_LOW` / 独立轨失败（exit 4）。fixture 记录来源/许可/哈希，不引入私人数据。
- **错视角**：用参考图侧脸作 anchor，与正脸渲染 cos≈0.33 → 失败；说明门禁能区分「脸不同」。
- **糊脸**：人为降低 hero 清晰度，sharpness_ratio <0.5 → `SHARPNESS_LOW`，即使 cos/SSIM 仍高也拒。
- **改图/旧 review**：改任意最终渲染 → stale → partial；手改 `identity-gate.json` 重跑 `gate` → 被重新计算覆盖。
- **不允许**：放宽阈值、手写 `passed:true`、用旧 metrics、自动写 review pass、把 partial 写成 full。

## 7. 已知误判/局限

- ArcFace 对侧脸、强遮挡、夸张表情、浓妆/换装敏感；所以 side/back 不做 identity gate，只做目检与轮廓信息。
- 轨 B 的正面参考脸只有 ~60px（如果原图全身脸很小），本身有量化噪声；阈值按该基线预注册（0.60/0.39），只表示「跨视角一致性不显著差于参考自身」。
- `visual-review.json` 的哈希绑定防「旧 review 复用/图改了没重审」，不防「有人没看图就写 pass」；后者靠 reviewer 具名、独立 QA 纪律与人工复核。
- 本门禁不证明真实身份、不用于生物识别/法律用途。
