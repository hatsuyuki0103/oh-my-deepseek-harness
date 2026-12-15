# Character Modelling Report — 青黛

- project: `qingdai`
- mode: `multi`
- evidence_level: **full**
- identity_verified: **full**
- passed: **true**
- calibration: `v0.3.1`
- generated_at: 2026-12-15T09:45:36.382Z

## 结论

自动双轨门禁通过，且当前 5 张最终渲染有新鲜、具名的独立目检见证。**正面可见脸的身份证据为 full**；side/back/free-angle 仍不在人脸相似度验证范围内。

## 双轨门禁指标（construction_consistency + independent_cross_view）

| 轨 | 指标 | 实测 | 阈值 | 判定 |
|---|---|---:|---:|---|
| A 构造一致性 | hero ArcFace cosine | 0.9750 | ≥ 0.8 | PASS |
| A 构造一致性 | hero aligned SSIM | 0.6714 | ≥ 0.55 | PASS |
| A 构造一致性 | hero sharpness ratio | 1.093 | ≥ 0.5 | PASS |
| A 构造一致性 | hero landmark NRMSE | 0.0285 | ≤ 0.1 | PASS |
| A 构造一致性 | front ArcFace cosine | 0.9650 | ≥ 0.8 | PASS |
| A 构造一致性 | front aligned SSIM | 0.7787 | ≥ 0.55 | PASS |
| A 构造一致性 | front landmark NRMSE | 0.0381 | ≤ 0.1 | PASS |
| B 独立跨视角 | front vs front-reference cosine | 0.6572 | ≥ 0.6 | PASS |
| B 独立跨视角 | front vs front-reference SSIM | 0.4609 | ≥ 0.39 | PASS |
| 轮廓 | front silhouette IoU | 0.9184 | ≥ 0.88 | PASS |
| 贴图 | texture face width | 276.4 px | ≥ 250 px | PASS |
| 资产 | GLB / blend / reimport | ok | required | PASS |
| 目检 | visual-review witness | pass (qa-independent-1) | fresh pass | PASS |

参考基线（同一参考图内）：特写 vs 正面全身脸 ArcFace cosine = 0.6579，SSIM = 0.435。轨 A 是「特写贴回」的构造一致性，轨 B 才是独立跨视角证据；两者都不能替代人工目检。

## 产物

- `character.json`
- `work/prepare.json`
- `work/mesh.json`
- `work/mesh.npz`
- `work/mesh.ply`
- `work/render.json`
- `work/gate-metrics.json`
- `identity-gate.json`
- `visual-review.json`
- `report.md`
- `renders/hero_portrait.png`
- `renders/front.png`
- `renders/side.png`
- `renders/back.png`
- `renders/form_three_quarter.png`
- `renders/turnaround_sheet.png`
- `renders/compare_reference.png`
- `renders/raw/hero_portrait.png`
- `renders/raw/front.png`
- `renders/raw/side.png`
- `renders/raw/back.png`
- `renders/raw/form_three_quarter.png`
- `model/character.glb`
- `model/character.blend`

## GLB 重导入校验

```json
{
  "meshes": 1,
  "triangles": 180220,
  "materials": [
    "CM_back",
    "CM_front",
    "CM_side"
  ],
  "images": [
    "atlas_back",
    "atlas_front",
    "atlas_side"
  ],
  "bbox_min": [
    -0.1812,
    -0.1728,
    0.0144
  ],
  "bbox_max": [
    0.1823,
    0.1698,
    1.6635
  ]
}
```

## 限制与诚实边界

- 这是**多视图图像约束的 3D proxy**：几何来自 front/side/back 轮廓 SDF 交集，遮挡区域不可见；hero/front/side/back 的贴图视图是**参考 atlas 的纯 emission 投影**（无漫反射明暗/无自阴影，避免 SDF 外壳折痕/台阶产生重影或矩形明暗）；真实几何厚度与灯光形体由 `form_three_quarter` 无贴图素模证明。
- **不交付带贴图的 3/4 或自由角度渲染**（三视图没有中间角度贴图源，Phase 0 已证明会重影/拉丝）；`form_three_quarter` 是无贴图素模，仅证明真实厚度/形体，不作为身份证据。自由旋转 GLB 在非基准角度会出现投影接缝。
- side/back 的 face 指标不用于 ArcFace/SSIM 身份验收（侧脸 vs 正面 anchor cos 实测约 0.36–0.41，远低于 0.60）；`unverified_views = side, back, free-angle`。
- 单视图/无 closeup/无 side+back 时仅能给 `partial`（construction-only）；不会写 full。
- 需要 Blender 4.5 LTS、Python 依赖与本地 ONNX 模型（不随包分发）；运行时不联网。InsightFace 预训练模型包为官方 release 的非商业研究用途；商业用途请自行确认许可或替换。
- 已知残留：特写发丝外缘有轻微灰晕、头顶被参考特写裁平、花簪在 hero/front 不完整、back 双手缺失（参考背面可见手，外壳投影未保留）；素模可见轻微 voxel 横纹/手臂粘连。不是生产级拓扑/绑骨资产。
- 门禁是参考一致性/工程验收指标，不是身份认证或法律/生物识别结论。visual review 是具名 QA 见证，不是机器认证。

## 复跑

```sh
node "<engine>/character-modeling.mjs" build "<project>"   # prepare → mesh → render → compose → gate
node "<engine>/character-modeling.mjs" gate "<project>"    # 重算 metrics/verdict（不信任旧缓存）
node "<engine>/character-modeling.mjs" review "<project>" --reviewer "<name>" --status pass --notes "<notes>"
```
