# 先例调研与差异（prior-art）

> 调研时间：2026-12-15。对照用户分享的 `.omx/research/share-content.md`（DeepSeek 分享对话）并**实际读取 npm 包元数据/包内容、GitHub/Gitee 页面或检索结果**。未找到「纯本地 + 人脸身份双轨门禁 + 三视图人物建模」的现成 DSH 技能可复用；以下为最近邻。

## 1. 直接相关

| 项目 | 形态/出处 | 它做了什么 | 与本技能的差异 |
|---|---|---|---|
| `dsh-gen3d` v0.3.0（npm） | DSH 3D 角色生成插件；包内 `lib/providers/*` | 直连 Meshy / 腾讯混元 3D / Tripo3D / Rodin 官方 API；用户自配 key，未配时 mock；多视图/图生 3D/绑骨/预览 | 依赖付费云 API（用户明确不付费/弃用旧 key）；不解决「脸像不像」门禁；本技能零 API、本地视觉外壳+身份投影+双轨门禁 |
| `dsh-blender` v0.2.4（npm / GitHub `CheshireJCat/blender`；Gitee 有教学向 WIP 条目） | DSH Blender 插件 + 29 skills；13 工具 / 26 helpers | 完整 Blender 生产/重建/验证/导出编排（建模、灯光、相机、检修、验证工具链） | 工具面重、需要装插件；references 里有 reference-to-3d/轮廓/贴图等 helper，但没有本技能的「特写→正面 atlas 身份融合 + 双轨 ArcFace/SSIM/sharpness 门禁」；本技能是可独立安装的轻量 skill + CLI |
| `img2threejs` v0.2.0（npm） | Agent skill（安装到 Hermes/Claude Code/Codex 等） | 给一张参考图，让 agent 写 Three.js 程序化模型代码（primitives/shaders/geometry），可动画 | 生成的是代码模型、通用物体/角色；不产出带参考照片脸纹理的 3D mesh；没有身份门禁；本技能输出真实 .glb/.blend + 多视角渲染 + 人脸指标 |
| `Deepseek-Continuity` / `dsh-continuity`（GitHub `linxuhao/Deepseek-Continuity`；PyPI 0.1.1） | DSH 本地图像/语音生成插件与 `create_character` 机制 | 用一次 `create_character`「钉住」角色，后续 `subject_image` 保持同一角色；2D 图像一致性 | 解决 2D 角色一致性与记忆；不产出 3D 几何/多视图；本技能用 3D 轮廓+投影+双轨脸门禁，目标不同 |
| `sleepy-character-lab`（GitHub `sleepy-zone/sleepy-character-lab`） | DSH 本地优先角色设计工作台 | 角色卡 + 发型/服装/鞋履/姿势素材库 + 角色渲染（2D/设计资产） | 角色设计资产库，不是 3D 重建；本技能不管理素材库，专注 image→3D proxy + gate |
| `dsh-assistant-photographer` v0.1.2（npm） | DSH 摄影/角色一致性插件（ComfyUI） | 「面部/发型/体型/配饰/负向词」四层角色档案，换装换景保持人物；需 ComfyUI | 2D 摄影一致性；不是 3D；本技能的四层档案是不必要的，改用显式 anchor/atlas/轨 A+B |

## 2. 查询到但未作为依赖

- **Gitee `dsh-blender`**（通过搜索索引命中的 WIP 条目：通过 DeepSeek Harness 控制 Blender 自动建模/动画，教学向）— 未取到稳定独立源码，不作为基线；功能上仍是 Blender 编排而非身份门禁。
- **Gitee `blender-nl-design`**（自然语言控制 Blender 的独立 Agent 系统）— 自然语言→bpy，不是参考图身份锁定；未采用。
- **社区角色卡/人格类 skill**（`deepseek-harness-card-skills`、`persona-prompt-designer`、`dsh-roleplay` 等）— 文本角色建模，不是 3D 外观；明确不在本技能范围。

> 说明：分享对话中的部分项目名/链接在本次实际检索中未全部复现（如个别 PyPI 包名/`dsh-continuity` 的存储形态），以上只列**本次读到源码/包内容或官方页面**的条目；未核实的名称不作为实现依据。调研笔记在开发工作区 `.omx/research/`（不随 npm 包发布）。

## 3. 从先例吸收的原则

1. **身份必须显式钉住**（`Deepseek-Continuity`）：本技能用 `identity/anchor.png` + `front_reference.png` 两步锚定，不靠提示词重述外貌。
2. **四层档案 → 机器可验字段**（`dsh-assistant-photographer` 经验）：本技能拆成 anchor/atlas/UV/门禁 metrics；脸优先于风格/完整度。
3. **Blender 无头编排**（`dsh-blender`）：采用其无头调用/预览/重导入校验思路，但不引入其重型插件/工具依赖；本技能只依赖 Blender 可执行文件，并按视角投影贴图。
4. **不要做云 API 包装**（`dsh-gen3d` 的限制 + 用户约束）：全部本地，零付费 API；本地模型也显式下载、校验、不自动联网。

## 4. 本技能的差异化承诺

- **唯一把「参考特写像素」直接变成 front atlas + 高分辨率贴图脸宽门禁 + 独立正面跨视角轨 + 清晰度门**的 DSH 人物建模 skill；
- **可拒绝**：换脸/错视角/糊脸/无脸/坏框/坏图/缺依赖都有明确失败码与非零退出，不是「跑完就给图」；
- **诚实范围**：三视图→基准视角高保真 3D proxy；明确不交付带贴图 3/4/自由角度；不夸大成游戏级/绑骨资产；
- **可复跑**：版本化阈值、校准记录、具名目检哈希绑定、E2E 示例与测试。

## 5. 参考链接

- npm: https://www.npmjs.com/package/dsh-gen3d · https://www.npmjs.com/package/dsh-blender · https://www.npmjs.com/package/img2threejs · https://www.npmjs.com/package/dsh-assistant-photographer
- GitHub: https://github.com/CheshireJCat/blender · https://github.com/linxuhao/Deepseek-Continuity · https://github.com/sleepy-zone/sleepy-character-lab
- Gitee 检索：https://gitee.com/ （关键词 dsh-blender / blender-nl-design；本次只通过搜索索引命中，未拉取源码）
- 用户分享对话：https://chat.deepseek.com/share/raa42ruf0li2cjf5vj
