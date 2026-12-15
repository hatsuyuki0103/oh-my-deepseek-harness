# 输入布局与 manifest（input-layout）

## 1. 项目目录

```
<project>/
  character.json      # 唯一输入 manifest（agent 用 read_image 看后写）
  refs/…              # 参考图（init 会复制；也可引用外部只读路径）
  work/               # prepare/mesh/gate 中间产物
  renders/            # raw/ + 最终图 + 拼图 + 对照图
  model/              # character.glb / character.blend
  identity-gate.json  # Node verdict（最终门禁事实源）
  visual-review.json  # review 命令写入的具名目检 + SHA 绑定
  report.md
```

所有输出只写 project 下；参考图允许在 project 外（相对 manifest 目录的 `../…` 或绝对路径，只读）。

## 2. 最小字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `views.front` | object | **必填**。最正面、最中性的全身或肖像图；单图时可为整图。 |
| `views.closeup` | object | 可选但强烈推荐：高分辨率脸/上胸特写。`full` 证据必须有它（特写脸源宽度足够）。 |
| `views.side` | object | 可选：侧面全身，用于侧向轮廓与 side atlas；`facing: "left"`（默认，人物朝画面左）或 `"right"`。 |
| `views.back` | object | 可选：背面全身。 |
| `extras` | array | 可选：额外姿态/动作图；**v1 仅登记并产生 `UNUSED_EXTRA` warning，不参与几何**。 |
| `height_cm` | number | 120–230，默认 168。仅用于世界尺度与相机取景。 |
| `slug` / `name` / `notes` | string | 可选元数据；不改几何。 |
| `gate` | object | 可选阈值覆盖；**只能收紧**（见 `identity-gate.md`）。 |

每个 view：

```json
{ "image": "refs/reference.png", "box": [x0, y0, x1, y1], "clip": [[x,y], ...], "facing": "left" }
```

- `image`：必填；相对 manifest 所在目录解析，或绝对路径；png/jpeg/webp。
- `box`：可选，`[x0,y0,x1,y1]` **原图像素**；省略=整图。`x1>x0, y1>y0`；越界会被 clamp，但建议直接写准。
- `clip`：可选，原图像素坐标多边形（≥3 点）。两个面板在画面上相邻/重叠（例：特写衣摆压住正面腿）时必须用 clip 切开；没有 clip 时 box 内的相邻内容会被误算进当前视图。
- `facing`：仅 side 使用；默认 `left`。

## 3. 怎么选框（给 Agent 的操作法）

1. 用 `read_image` 看整张图；记下：
   - 分辨率与坐标（可在脑中按 50px/100px 网格定位；必要时用本地小脚本画网格）；
   - 特写脸框（尽量包含完整头发轮廓与耳饰，不要切下巴/颅顶）；closeup 框可以比脸大，但不要把相邻视图的人/字表带进来（用 clip 或紧框）。
   - front：从头顶发丝到鞋底；不要把相邻特写肩/侧视手臂带进来；有相邻重叠时用 clip 多边形沿分界线切。
   - side：朝左/朝右，整身（头顶→鞋底），包含前后轮廓；不要让背面手臂/相邻图入框。
   - back：后脑发髻到鞋跟；不要把倒影/地面阴影带入底部（鞋底以下 1–3px 即可）。
2. 若特写与正面在同一张设定图：closeup 与 front 的 `clip` 边界要沿两者可见分界走（可以互相重叠几像素——各自 mask 取各自区域）。
3. 不确定框时：先写 manifest → `build` → 看 `work/masks/source_*.png` 与 `renders/`；框错通常会 `NO_FIGURE`/轮廓异常/门禁失败。修框后重跑。
4. 背景复杂/多人：先用本技能内置的人物分割（u2net human seg）。分割只看「人」；若图里还有别人，必须把 box/clip 收紧到主角，否则 mask 会带进旁人导致轮廓/融合错误。

### 预设图（本仓库示例）

`examples/character-modeling/qingdai/character.json` 是给 `0bb397…png` 写好的完整 manifest：
- closeup `box [0,0,540,830]` + clip（让开正面手臂）；
- front `box [495,8,700,816]` + clip（让开特写衣摆）；
- side `box [690,8,890,806]`（朝左）；
- back `box [890,8,1085,817]`。

## 4. 三种输入策略

### A. 三视图 + 特写（推荐；可拿 `full`）

- 必须：front + side + back + closeup（清晰正脸，源脸宽 ≥250px 更好）；front 中也要检出正面脸，用来生成**独立正面参考** `identity/front_reference.png`。
- 效果：头部 mask+贴图由特写约束（身份）；身体用 front/side/back 轮廓做视觉外壳，各自视图用对应 atlas 投影。
- 若 closeup 与 front 不是同一人/方向差太大 → 5 点残差大 → `OVERLAY_MISALIGNED` 或轨 B 失败；不要硬过。

### B. 只有一张图

- 用 `init <project> --image <path>`；默认 `views.front` = 整图。
- 模式：`single`；写 `evidence_level=partial`、`identity_verified="construction-only"`。
- 若图是**正面肖像/近景**（脸够大、清晰）：正面脸仍能通过轨 A 构造一致性与清晰度；仍无独立跨视角/侧后轮廓，只能 partial。
- 若图是**全身小脸**：anchor 源脸很小 → 常见 `LOW_RES_FACE`/`LOW_RES_ANCHOR` 或 sharpness 失败；请让用户补一张脸更大的图/特写，而不是降阈值。
- 侧面/背面贴图在单视图下是保守椭圆深度先验+正面居中裁切近似，**不是真实侧背**；报告必须说明。

### C. 姿态/动作图、非标准视角

- v1 **不做姿态重建/动作重定向**。`extras` 仅登记参考图（warning），不进入几何或身份门禁。
- 需要给用户明确选择：
  1. 若姿态图里有可用正面全身/近景，选它作 `front`，按单视图或（若另有 side/back）多视图处理；
  2. 只有大幅动作/遮挡、没有中性视图：不要假装 `full`；建议补一张中性三视图/特写后再建模；
  3. 侧脸/背影不能作 anchor（ArcFace/5 点不可靠）→ `FACE_NOT_DETECTED` 或门禁失败。

## 5. 可调项（只在有证据时）

- **阈值覆盖**：`gate` 只能更严；例如 `{"construction_arcface_cosine":0.90}`。不能把 0.80 改成 0.60。
- **分辨率/采样**：`build --samples 32`（默认 hero 40，其余 24）；`--resolution 900x1500` 可提高全身图尺寸（更慢）。
- **排除/重拍**：图不清、脸被头发遮挡、强光过曝 → 先换图；不要靠调参掩盖。

## 6. 校验与报错（Node + Python 双重）

- 缺 front → `NO_FRONT_VIEW`；box 非法 → `BAD_BOX`；clip 非法/未知 view → `BAD_MANIFEST`；图不存在/空 → `MISSING_IMAGE`；坏图 → `IMAGE_DECODE`；图 <128px → `INPUT_TOO_SMALL`；框内无前景 → `NO_FIGURE`。
- 相对路径以 `character.json` 所在目录为准（不是 cwd）；project 参数可相对 cwd。
- 项目锁：`.character-modeling.lock`；并发时 `PROJECT_BUSY`（exit 2）。
