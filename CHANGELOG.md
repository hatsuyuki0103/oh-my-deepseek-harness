# Changelog

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/) 格式，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [2.6.0] - 2026-12-15

### Added

- **`character-modeling` 技能（第 28 个技能）**：本地身份锁定人物建模——输入单图 / 三视图（姿态图仅登记为 `extras`，仍需另给 `front`），用本地 u2net 分割 + InsightFace 身份锚点/5 点对齐 + 轮廓 SDF 外壳生成人物 3D proxy，经 Blender 4.5 无头渲染输出 hero/front/side/back 展示图（参考 atlas 纯 emission 投影，避免外壳台阶明暗/重影）与无贴图素模 `form_three_quarter`，并导出 `model/character.glb` / `.blend` 与 `report.md`；**纯本地、运行时零网络、不接付费 API**，参考图不出本机。`skills/character-modeling/references/` 含 `input-layout.md` / `identity-gate.md` / `local-setup.md` / `prior-art.md`。
- **本地引擎**：`lib/character-modeling.mjs`（CLI/编排：`doctor` / `init` / `prepare` / `mesh` / `render` / `compose` / `gate` / `review` / `build` / `setup` / `report`，均可加 `--json`；manifest 校验、阈值「只能收紧」、Node 唯一 verdict、report、项目原子锁）与 `lib/character-modeling/{prepare,mesh,render_blender,face_gate,compose,setup_models}.py`；`requirements.txt` 放 `lib/character-modeling/`（不入 `skills/**`，守 TA-07）。`init` 仅在 `--force` 时覆盖已有 `character.json`；`build`/`prepare`/`mesh`/`render`（以及 `compose`/`gate`/`review`/`report`）持 `.character-modeling.lock` 原子锁（存在即 `PROJECT_BUSY`），**无 `--force-unlock`**（等另一 run 结束，确认无进程后手删锁）。
- **人脸双轨门禁**：轨 A 构造一致性——**hero_portrait** 检 ArcFace cos ≥ 0.80、对齐 SSIM ≥ 0.55、sharpness ratio ≥ 0.50（**仅 hero 必检**）、5 点 landmark NRMSE ≤ 0.10、det ≥ 0.60；**front** 检 ArcFace cos ≥ 0.80、对齐 SSIM ≥ 0.55、landmark NRMSE ≤ 0.10、det ≥ 0.60（**front 不检 sharpness**）；轨 B 独立跨视角（front 渲染 vs 正面全身参考脸：cos ≥ 0.60、SSIM ≥ 0.39、det ≥ 0.60）；另加 front 轮廓 IoU ≥ 0.88 与 GLB 资产完整性（triangles / materials / images）。`full` 公式统一为 `mode=multi && closeup anchor && anchor.face_width_px≥128 && texture_face_width_px≥250 && independent pass && fresh visual pass`（且全部自动检查 pass）；缺 closeup / 独立参考 / side+back / 低分辨率 / 目检缺失或过期 → `partial`（`identity_verified="construction-only"`）；自动检查失败或新鲜目检 fail → `failed`（`identity_verified="none"`，exit 4）。`gate`/`build` 每次重算指标，不接受手改缓存；`visual-review.json` 绑定当前渲染 SHA-256，`gate` 不代写 review。
- **范围边界（诚实声明）**：v1 不交付带贴图的 3/4 或自由角度渲染（仅有 0°/90°/180° 三视图时中间角度投影必然重影/拉丝，Phase 0 三种方案实测失败）；`form_three_quarter` 为无贴图素模，仅作几何目检；`unverified_views` 恒含 `side` / `back` / `free-angle`；`front` 必填，`extras` 仅元数据（`UNUSED_EXTRA` warning，不参与几何/身份门禁；v1 不做姿态重建）；单图（`mode=single`）/无 closeup/无独立 front 参考 → `partial`；自由旋转 GLB 是三视图投影的 3D proxy，不是绑骨生产资产。
- **示例 `examples/character-modeling/qingdai/`**：给定 1086×1448 设定图的三视图可复跑样例（`character.json`、最终渲染、`identity-gate.json`、`report.md`、`model/character.glb`）；`examples/character-modeling/single-closeup/` 为单图输入夹具（`mode=single` / `partial` 的保守分支样例）；`examples/` 不进 `package.json files`（不增大 npm 包）。
- **测试**：`test/character-modeling.test.mjs`（Node 纯逻辑：manifest / 阈值收紧 / verdict / 证据等级 / report / doctor 不联网）、`test/python/test_core_math.py`（5 点相似变换、mask 清洗/裁剪/规范化、SDF 有向距离与采样等纯数学；缺依赖显式 SKIP）、`test/e2e/character-modeling.e2e.mjs`（真实 Blender + 模型 + 负例；位于 `test/e2e/`，不被 `npm test` glob 命中，用 `npm run test:character:e2e` 显式运行）。
- **许可与本地依赖**：`THIRD_PARTY_NOTICES.md` 增 InsightFace（代码 MIT；预训练 `buffalo_l` 模型包官方 release 标注仅非商业研究用途）、U-2-Net（Apache-2.0）/ rembg（MIT）/ `u2net_human_seg.onnx`（rembg release v0.0.0）、Blender（GPL，本地安装）声明；模型与 Blender **不内嵌、不随 npm 包分发**，`setup --accept-model-license` 是唯一联网入口（用户显式确认 + SHA-256 校验），运行时不联网。

### Changed

- **技能数 27 → 28 的全契约点同步**：README.md 新建「建模类」分类表行 + 「共 28 技能」+ v2.6.0 亮点（v2.0.1/v2.5.0 历史文案中的旧计数同步去掉）+ 本地依赖指引；README.zh.md 改 28 并补 v2.6.0 句；`docs/awesome-dsh-plugin-entry.yml` `and 18 more` → `and 19 more`、zh「等 28 个技能」并点名 character-modeling；`skills/team/SKILL.md` 与 `skills/team/references/skill-dispatch.md` 调度矩阵 27 → 28 行（两处行体逐字一致）；`test/skills.test.mjs` 的 `CANONICAL_MATRIX` / 硬锁 28 / `STALE_COUNT` 27 / 版本断言 / awesome 计数同步。
- `package.json`：版本 `2.5.0` → `2.6.0`；keywords 增 `character-modeling` / `3d-character` / `local-first`；scripts 增 `test:character:e2e`（`test` glob 不变，不把 e2e 并入 `npm test`）；`files` 不含 `examples`。

### Fixed

- `docs/awesome-dsh-plugin-entry.yml`：en/zh 描述改用双引号标量——原文 `DeepSeek Harness: ...` 未加引号，严格 YAML 解析器报 `mapping values are not allowed here`；修复后 `yaml.safe_load` 可正常读取。

### Notes

- **许可注意**：InsightFace 预训练 `buffalo_l` 模型包按官方 release 仅限非商业研究用途；本项目不内嵌、不转售、不授予任何商用许可，用户需自行向官方确认用途合规。Blender 为 GPL 独立程序、本地安装使用，不随包分发。u2net / rembg 按其上游许可与官方发布说明使用。详见 `THIRD_PARTY_NOTICES.md`。
- `character-modeling` 额外本地依赖（Blender 4.5+、`lib/character-modeling/requirements.txt` 的 Python 依赖、本地 ONNX 模型）不在 npm 包内，安装与离线预置见 `skills/character-modeling/references/local-setup.md`。

[2.6.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v2.6.0

## [2.5.0] - 2026-12-11

### Added

- **DSH 0.3.0 能力适配（可选增强）**：`autopilot` 新增「DSH 0.3.0 可选能力适配」章节——把各阶段映射到 0.3.0 能力：`ultragoal` 可用 `enter_worktree` / `exit_worktree` 做隔离、时间线插件 `dsh-timeline` 做长任务进度、会话续跑 `dsh-session-auto-resume` / 持久终端做可靠性；`deep-interview` / `ralplan` 可用 Connectors 与 `/side`；并明确「未启用按原流程、不降低门禁」的边界。状态文件增可选 `human_review{status, source, url}`。
- **`code-review` 新增「DSH 0.3.0 代码评审页 / PR 回路」**：把官方 Forge 套件（`@deepseek-ai/dsh-experimental-forge-bundle`）的「代码评审」页接入为**可选第三层人审**——`gh pr create` 绑定 PR → 用户在评审页评论 / 提交 review / 「添加到输入框」回灌会话 → rework；无 `gh` 登录时走本地变更视图或记 `Human Review: skipped`。明确：评审页是给人用的 PR 评审工作台，不是 AI 评审器（官方 README：模型没有读取已绑定变更请求的工具），双通道 APPROVE + CLEAR 仍是唯一机器门禁；`auto-review` 是工具授权审查，不是 code review。
- `docs/capability-matrix.md` 增 §8「DSH 0.3.0 新能力矩阵」：Forge 套件 / 评审页 PR 回路 / 时间线 / 会话续跑 / 会话搜索 / 持久终端 / 连接器 / `/side` / `session_send_message` / auto-review / inspector 的启用方式、已启用行为、未启用降级与判别陷阱。
- `package.json`：`dshWorkshop.compatibility.dshVersions` 增 `0.3.0-rc.2`；版本 `2.4.0` → `2.5.0`。
- `test/skills.test.mjs`：版本与 CHANGELOG 断言更新到 `2.5.0`；新增 0.3.0 适配 token 锁（含非空洞自测）。

### Changed

- `autopilot` / `code-review` 最终清单各增可选项：记录 `Human Review` 状态（或 skipped 理由）；未把人审 / auto-review 当作 AI 评审证据。
- `autopilot` 的 code-review 阶段补一句：双通道干净后可按 code-review 技能的评审页 / PR 回路请人复核；人审不替代 APPROVE + CLEAR。

[2.5.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v2.5.0

## [2.4.0] - 2026-12-11

### Added

- **`novel-forge-18x` 技能（第 27 个技能）**：成人向（18+）分支——复用 `novel-forge` 的 `.omx/novel/<slug>/` 状态账本与同一 `lib/novel-lint.mjs` 引擎，新增 L1–L4 尺度档（默认 L4）、`explicitProfile` 配置与尺度门禁 SEX-001..006；含情色场景编排参考与红线（全部参与者 ≥18 岁且为虚构人物），红线细化、年龄登记与强迫题材的叙事处理见 `references/boundaries.md`。
- **`novel-forge` 技能升级（规则 62 → 77）**：新增衣橱连续性 / 时间线 / 重复句 / 尺度维章节与「工具调用纪律」「每 5 章审计闸」；`references/logic-rules.md` 与 `RULES` 双向等值扩展到 77 条，新增 `references/tool-discipline.md`。
- **引擎 `lib/novel-lint.mjs` 1.1.0**：新增 15 条规则（WARD-001..006 / SEX-001..006 / TIME-008 / VOICE-012..013）与两个新维度 `wardrobe` / `explicit`；新增子命令 `wardrobe` / `timeline` / `export`；`init` 新增 `--explicit 0..4`（并创建空 `bible/wardrobe.jsonl`）；`stats` / `status` 扩展衣橱、重复句、时间线与尺度字段；`rules` 输出 62 → 77 条。

### Changed

- 版本 `2.3.0` → `2.4.0`；引擎 `VERSION` `1.0.0` → `1.1.0`（`SCHEMA_VERSION` 保持 `novel-forge/v1`）。
- **技能数 26 → 27 的全契约点同步**：README.md 创作类表行 + 「共 27 技能」+「23 个技能/角色文件」；README.zh.md 改 27；`docs/awesome-dsh-plugin-entry.yml` `and 17 more` → `and 18 more`、zh「等 27 个技能」；`skills/team/SKILL.md` 与 `skills/team/references/skill-dispatch.md` 调度矩阵 26 → 27 行（两处行体逐字一致）。
- `package.json`：版本 `2.3.0` → `2.4.0`；keywords 增 `novel-forge-18x` / `adult-fiction`。

### Fixed

- `prose` 规则面冻结为 14 条（DOC-005 / DOC-006 / VOICE-001..012）；VOICE-013 与 SEX-* 只在项目 `lint` 生效；`rules` 规则目录标题与引擎注释同步 77 条。
- 成人向章节以独占一行的 `***` 分隔场景并与 frontmatter `scenes` 对齐（映射失败由 SEX-005 报告）；旧项目（无 `wardrobe.jsonl` / 无 `explicitProfile`）保持零新 findings。

[2.4.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v2.4.0

## [2.3.0] - 2026-11-24

### Added

- **`novel-forge` 技能**：长篇小说工坊——立意 → 世界观/人物/大纲 → 逐章成稿；用 `.omx/novel/<slug>/` 状态账本（世界硬规则 / 人物 / 地点图 / 事实 / 伏笔 / 章节 frontmatter）把**可机器判定的**跨章矛盾变成门禁证据，用**六维逻辑闸**（台词 / 空间 / 物理 / 时间 / 人物 / 因果伏笔）+ **反 AI 腔体检**作为章门禁：不过闸不进下一章。正文与标注是否一致、人物声音、动机等语义层由技能内的语义审校 rubric 与「反向抽取复核」（每 5 章 / 每卷用独立上下文从正文反抽场景元信息，与 frontmatter 比对）承接，不承诺「保证不犯硬伤」。引擎不可用时降级为人工规则校验并留痕 `reports/gate-degraded.md`。
- **确定性校验引擎 `lib/novel-lint.mjs`**：零依赖 Node ESM（无网络、无 npm 依赖），62 条规则（结构 8 / 空间 5 / 时间 7 / 物理 7 / 台词 3 / 人物 6 / 事实 4 / 伏笔 6 / 大纲 5 / 反 AI 腔 11），把设定与正文的硬矛盾变成带 `rule id`、严重度（BLOCKER/MAJOR/MINOR/NIT/INFO）与修复路由（prose/bible/outline/config）的发现；子命令 `init` / `lint` / `status` / `context` / `prose` / `rules`，退出码 0/1/2；`init --force` 只补缺失文件、绝不覆盖已写稿件；`lint` 默认落盘 `reports/last.json` + `reports/last.md`，**写盘失败退出码 2**（不静默 PASS）；`--chapter` 作用域 = 本章 + 全部全局（`bible/**`、`outline/**`、`project.json`）级发现；`context` 用于「下一章写前上下文包」，**不要求章节文件已存在**。
- **反 AI 腔评分**：强信号词（权重 1.0）+ 弱信号词（0.25）+ 句式模板 + 句长节奏 CV + 段落均匀度 + 对话标签单一度 + 情绪直给 + 翻译腔 + 段末升华合成 0-100 体检分（`weightedHitsPer1000` 可复核），VOICE-002/011 为 MAJOR 阻塞项；默认阈值 `maxWeightedClichesPer1000: 1.5`（面向中文长篇常见密度，可按文体调整），配「≥2 段真实人类写作」负控流程与「调阈值 → 定点豁免 → 用户裁定」三步出口。**真实人类语料基线校准登记为 v1.1 follow-up**，本版不宣称零误判。
- **契约测试 `test/novel-lint.test.mjs`**：NF-01…NF-23（含 YAML-lite 正反例、逐维故障夹具、公式自洽、豁免语义、`init --force` 丢稿回归、规则覆盖台账），并新增静态契约：`RULES` 与 `references/logic-rules.md` 双向集合等值、SKILL.md 关键 token。

### Changed

- **技能数 25 → 26 的全契约点同步**：README.md 新增「创作类」表行 + 「共 26 技能」+「22 个技能/角色文件」+「无需改代码」限定 + v2.3.0 亮点段；README.zh.md 改 26 并补 v2.3.0 句；`docs/awesome-dsh-plugin-entry.yml` en 显式清单 8→9（`and 17 more` 不变）与 zh「等 26 个技能」；`skills/team/SKILL.md` 与 `skills/team/references/skill-dispatch.md` 调度矩阵 25→26 行（三处行体逐字一致）。
- `test/skills.test.mjs`：`SKILL_PTR_FILES` 增 `novel-forge`（22 文件）、`CANONICAL_MATRIX` 增冻结行、版本断言 2.3.0、README/awesome 计数同步、计数残留锁改名为 `STALE_COUNT` 并把值前移为 `'25'`（锁上一代计数），并新增 novel-forge 静态契约测试（`RULES`↔`references/logic-rules.md` 双向等值 + SKILL.md token +「62 条 / CHAR-006 / ≥2 段」防漂移断言）。
- `package.json`：版本 `2.2.0` → `2.3.0`（新增技能属向后兼容的 minor）；keywords 增 `novel-forge` / `novel-writing`。
- **DSH 0.2.2-rc.5 Agent Teams 适配**：rc.5 已移除 `spawn_teammate` / `TEAM_LEAD_REQUIRED`，Team 模式改用标准 `subagent` / `subagent_fork` + `send_message` / `list_agents` / `wait_agent` + `team_task_*`。`autopilot` / `team` / `code-review` / `ultraqa` / `ralplan` / `ultragoal` 增加 rc.5 权威适配说明，能力矩阵新增 rc.5 小节；`package.json` 的 `dshWorkshop.compatibility.dshVersions` 增补 `0.2.2-rc.5`。旧 profile 若仍停用 `tool-subagent-control` / `tool-subagent` / `tool-subagent-fork`，需先恢复（否则 rc.5 下没有任何委派面）。

### Fixed

- **独立 code-review 双通道（code-reviewer + architect）修复轮**：
  - `context --chapter N` 不再要求 `chapters/ch-NNN.md` 已存在（此前每章开工第一步必失败；`context` 只校验正整数 + 大纲卡，修 H1/C1）。
  - `--chapter N` 门禁作用域补全：findings = 本章 + 全部全局（`bible/**`、`outline/**`、`project.json`）级发现；此前坏 `hooks.jsonl` 时全量 `lint` FAIL 而章门禁 PASS（修 H2）。
  - 报告写盘失败不再静默：默认 `reports/last.*` 或 `--report` 写失败 → stderr + 退出码 2（此前 exit 0/PASS 且无报告文件，修 H3/C2）。
  - `prose` 改为委托 `lintChapterText`：补齐空正文 `DOC-006 BLOCKER`，产出集显式限定为 `DOC-005/006 + VOICE-001…011`（不含 `DOC-007`）（修 M1）。
  - `OUT-004` 改为集合比较（顺序无关，此前调换场景顺序会误报 MAJOR）（修 M2）。
  - `DOC-004` 连续缺口聚合为单条 finding（此前 `ch-999` 手误产生 997 条 finding / 356KB 报告）（修 M5）。
  - 删除无消费者的 `emotionGuides` 死代码；`emotionPer1000` 口径不变（修 M3）。
  - 反 AI 腔默认阈值 `maxWeightedClichesPer1000` 由 `1.0` 调整为 `1.5`（降低中文叙事高频弱信号词的误杀面；真实语料校准仍为 v1.1 follow-up）（修 C3 阈值项）。
  - 文档回填：SKILL.md「62 条规则 / CHAR-006 / 人类负控 ≥2 段」、`logic-rules.md`「49→48 条、VOICE-011 级别 MAJOR」、参考手册命令统一 `$NOVEL_LINT`（修 M4/M6/C5/C9）。
  - **计划型断言与章门禁解耦**（B2-F1）：`OUT-003`（大纲已建计划、章节未写）与 `FACT-004`（伏笔回收/事实揭示指向计划章）不再并入 `--chapter` 章门禁——「先建大纲、再逐章写」时第一关门禁不再必然失败；全量 `lint` 仍照常报这两条（草稿期属预期，写完即消）。其余全局级 findings 仍拦章门禁。
  - **反 AI 腔 fail-closed**（B2-F2）：体检内部异常时按 `score = 0` 处理并产出 `VOICE-011 MAJOR`，不再出现「分析失败 = 满分放行」。
  - `prose` 的 `DOC-005` message 补行号信息（与 `line` 一致，修 A2-N1）；`renderReport` 对 markdown 表格特殊字符转义（修 B2-F4）。

[2.3.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v2.3.0

## [2.2.0] - 2026-10-12

### Changed

- **`canslim-trader` 的 `ptrade` 依赖改为公开可安装**：模拟盘 `ptrade` 拆分为独立仓库 [hatsuyuki0103/ptrade](https://github.com/hatsuyuki0103/ptrade) 单独发布（Python 包，自己的 release 与 wheel），技能内的口径真源从本机路径 `D:\Ai投资\INTERFACES.md` 改为该仓库的 `INTERFACES.md`。
  - **前置检查**补 `ptrade` 安装指引：`pip install git+https://github.com/hatsuyuki0103/ptrade`，或从其 Releases 取 wheel；离线夹具用 `python tools/fetch-fixtures.py` 获取。
  - **数据根**说明同步为三级解析（`--root` → `PTRADE_HOME` → 源码检出根 → `~/.ptrade`），删掉「默认 `D:\Ai投资`」这一只对本机成立的硬编码。
  - **为什么改**：此前技能假设 `ptrade` 存在于某个本机路径，外部用户即使装了插件也无法使用 —— 技能不可独立运行。拆仓后「模拟盘是 Python 工具、插件是 Node 包」各自按自己的机制分发，受众也不再绑定。
- `README.md` / `README.zh.md` 的相关段落同步指向 ptrade 公开仓库。

[2.2.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v2.2.0

## [2.1.0] - 2026-10-10

### Added

- **`canslim-trader` 技能**：CANSLIM 七因子（C/A/N/S/L/I/M）打分排序 → 买入 / 卖出 / 融券做空信号，并在 A 股 T+1 与两融约束下用 `ptrade` 模拟盘 CLI 走完「`init` → `sync` → `scan`/`recommend` → `plan` → `order` → `settle` → `risk` → `close` → `ledger`」闭环。口径真源为 `D:\Ai投资\INTERFACES.md` §2（阈值）/ §6.1（七因子）/ §6.2（信号顺序）/ §7（CLI）与 `ptrade/strategy.py`；正文含做多/做空分流、T+1（当日买入次日才可卖、卖出资金 T+1 到账）、两融（仅两融标的可融券、保证金比例、130% 平仓线）、输出契约与免责声明。
- `test/skills.test.mjs`：`SKILL_PTR_FILES` 与 `CANONICAL_MATRIX` 同步新增 `canslim-trader` 行（逐字降级指针 + 25 行矩阵锚定）。

### Changed

- **技能数 24 → 25 的全契约点同步**：README.md 技能表新增「交易类」行并改「共 25 技能」；README.zh.md 改为 25；`docs/awesome-dsh-plugin-entry.yml` 技能清单补 `canslim-trader` 并改「等 25 个技能」；`skills/team/SKILL.md` 与 `skills/team/references/skill-dispatch.md` 调度矩阵 24 → 25 行（三处行体逐字一致）。
- `package.json`：版本 `2.0.1` → `2.1.0`（新增技能属向后兼容的 minor）。
- 降级指针面：`skills/canslim-trader/SKILL.md` 内联 `PTR_SKILL` 逐字指针（H1 后第 2 行），可选能力降级真源仍为 `docs/capability-matrix.md`。

[2.1.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v2.1.0

## [2.0.1] - 2026-09-29

### Removed

- **媒体生成技能整体移除（破坏性变更）**：`aliyun-media`（阿里云 Token Plan 生图 / 生视频 / 视频编辑）与 `tencent-media`（腾讯云 TokenHub 生图 / 生视频）两个技能目录（含 `scripts/*.mjs`、技能内 README）与专属测试 `test/aliyun-media.test.mjs` / `test/tencent-media.test.mjs` 全部删除；README 技能表与计数、`docs/awesome-dsh-plugin-entry.yml`、`skills/team` 调度矩阵同步收敛为 24 技能，删除锁定由契约断言 TA-07 守卫。
- **恢复指引**：需要媒体技能时从 git 历史取回——**最便捷恢复源**是删除前的提交 `cc4605f`（`cc4605f` 之前的提交仍同时含 `aliyun-media` 与 `tencent-media`，可一次取回两技能）；若按单个技能回溯，则 `e868005` 为 `aliyun-media`、`f9e0304` 为 `tencent-media`（`f9e0304` 同时已含 `aliyun-media`）。恢复后必须同时补回 README 表行与计数、调度矩阵行与测试文件，否则契约测试即红。

### Changed

- **`autopilot` 默认组队**：新增「团队协作默认策略（Agent Teams 优先）」小节——进入 ultragoal 前做名册自检，名册含 `spawn_teammate` / `wait_agent` / `team_task_*` 即**默认组队**（共享任务板为唯一台账），仅在「故事确实不可并行」或「团队面未挂载」时不组队且必须显式记录理由；`ultragoal` 同步为「默认组队时」口径。
- **README（中 / 英）与元数据刷新到 v2.0.1**：技能表 26 → 24 行并去掉媒体品类；新增 v2.0.1 亮点段（媒体技能移除 + 恢复指引 / `autopilot` 默认组队 / 能力矩阵 / 调度矩阵 / 版本）；README.zh.md 补 v2.0.1 亮点句与能力矩阵指针（仍不重写全表，follow-up）；`docs/awesome-dsh-plugin-entry.yml` 计数 `and 19 more` → `and 17 more`、`等 26 个技能` → `等 24 个技能`，描述补「autopilot 默认组队（Agent Teams）」。
- **版本跳跃说明**：`1.5.0` → `2.0.1`——整体移除两个公开技能属破坏性变更，按语义化版本将主版本号跳到 2；发布形态为 GitHub Release `v2.0.1`（tarball 指向 `releases/latest/download/oh-my-deepseek-harness.tgz`）。

[2.0.1]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v2.0.1

## [1.5.0] - 2026-09-29

### Added

- **官方智能体团队原生化**：`team` 技能以团队九工具（`spawn_teammate` / `send_message` / `list_agents` / `wait_agent` / `interrupt_agent` / `team_task_create` / `team_task_list` / `team_task_get` / `team_task_update`）为首选通道；团队任务板（`team_task_*`，CAS `expected_revision`）是唯一任务台账，`.omx/**` 任务文件降为只读审计留档。四级降级阶梯 = 官方团队九工具 → `workflow` → `subagent`/`subagent_fork` → 会话内串行。新增 `skills/team/references/skill-dispatch.md`：26/26 技能调度矩阵（建议角色 / 并行性 / 写入范围策略 / 证据要求）。
- `docs/capability-matrix.md`（R3）：每类可选能力的探测方式 / 已挂载时 / 未挂载时降级 / 判别陷阱（含 `send_message.target` 团队版 vs 旧全局 `agent_id`）。17 个技能与 3 个角色提示词（`roles/planner.md`、`roles/oracle.md`、`roles/momus.md`）加逐字「可选能力」降级指针；`code-review`/`ultraqa`/`ralplan`/`plan` 另加 `COND_REVIEW` 评审通道条件行。
- `doctor` 第 5 体检面「可选能力探测（--capabilities）」（团队九工具 / `ralph` / `subagent` 系 / `workflow` / 动态插件 API `cordis_inspect_self`+`cordis_stop` / codex 系）+ `Capabilities:` 输出行；`cancel` 任务板只读收尾（`team_task_list` 未完成项 + `interrupt_agent`，不删任务、不写不删外部 runner 布局）；`ultragoal` 三层分工（goal 工具 = 目标状态、团队任务板 = 执行任务、`.omx/ultragoal/**` = 审计证据）。
- `test/skills.test.mjs` 契约断言 TA-01…TA-06：团队九工具 + 四级降级次序、26/26 调度矩阵行锚定、能力矩阵 token、20 文件指针 + 同句降级规则、doctor/cancel/ultragoal 桥接、元数据与文档一致性；`test/provider.test.mjs` 技能集合改为目录派生 + 精确相等（新增技能不同步 README/矩阵即红）。

### Changed

- `package.json`：版本 1.4.0 → 1.5.0；`files` 增 `test` / `CHANGELOG.md` / `docs`；`dshWorkshop.compatibility.dshVersions` 追加 `0.2.0-rc.1`（保留 `0.1.0-rc.6`）；`capability.expected` 增团队见证句（九工具名册 + `skill` 工具加载 + `spawn_teammate`）。
- README.md / README.zh.md 增团队调度与能力矩阵降级说明（技能表 26 项与「共 26 技能」计数不变）；`docs/awesome-dsh-plugin-entry.yml` 计数同步（`and 18 more` → `and 19 more`；`等 25 个技能` → `等 26 个技能`）。
- **README.zh.md 本版本仍豁免全量同步**（承接 `[1.4.0]` 先例）：只把陈旧的「v0.1.0 pilot」句替换为「26 技能已交付 + 以 `README.md` 表格为准 + `docs/capability-matrix.md` 指针」，双语全表刷新仍登记为 follow-up（`test/skills.test.mjs` 只校验 README.md 技能表）。
- **预设覆盖的升级注意事项（K2）**：`cordis.patch.yml` 的 `preset-cordis` 是**整份 `config` 覆盖**，会**遮蔽 DSH 升级新增的预设行**（升级带来的新插件 / 新工具行不会出现，可能静默缺失团队工具）。因此 DSH 升级后**必须复跑 `dsh --profile web --dump-config`**，与升级后的官方预设逐行 diff 并同步覆盖层后重启才生效。

[1.5.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v1.5.0

## [1.4.0] - 2026-09-07

### Added

- **`aliyun-media` 技能**：阿里云 Token Plan 生图 / 生视频 / 视频编辑。`detect` 三值检测（env → `~/.dsh/.credentials.yaml` 的 `refs:` → settings 意图，fail-closed）；云端走异步任务（轮询 + 即时下载 + Base64 本地图内联 + 超单段时长自动分段/尾帧衔接/ffmpeg 拼接 + 水印恒关闭）；未配置时先给配置配方、再探针回退本机 stable-diffusion-webui / ComfyUI / ffmpeg。零依赖 node 脚本 `skills/aliyun-media/scripts/aliyun-media.mjs`（detect/scan/constants/image/edit/video t2v|i2v|r2v|edit|stitch/sd-txt2img/comfy-run），模型与 endpoint 常量单点于脚本（`constants` 输出含降级链）。
- `test/aliyun-media.test.mjs`：U1-U9 单元（mask/mime/dataUri+上限/参数+水印恒 false/结果 URL 提取+轮询守卫/dry-run 脱敏/detect 三值 fixture/常量单点 grep 门禁/分段规划）。

### Changed

- README 技能表新增 `aliyun-media` 行、计数 24 → 25；docs/awesome-dsh-plugin-entry.yml 计数同步（17 more → 18 more / 24 → 25）；版本号 1.3.0 → 1.4.0。
- **README.zh.md 本版本显式豁免全量同步**：该文件仍为 v0.1.0 试点陈旧表且无 CI 门禁覆盖（`test/skills.test.mjs` 只校验 README.md）；整体刷新登记为 follow-up，避免本 PR 混入无关大改。

[1.4.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v1.4.0

## [1.3.0] - 2026-09-01

### Removed

- **Hindsight daemon 守护移除**：`lib/watchdog.mjs`、`test/watchdog.test.mjs`、`index.mjs` 中的 watchdog 调用与 `enableHindsightWatchdog`/`daemonStartPath` 配置全部删除。用户于 2026-09-01 决定完全卸载 Hindsight（自动 hook 烧 token 根因修复后仍选择移除）；daemon 与 pg0 已停、启动脚本已删，记忆数据保留在 `~/.pg0/instances/hindsight-embed-coding-agent` 与 `~/.hindsight`（导出备份见工作区 `.omx/notepad.md`）。

### Changed

- `note`：移除 `hindsight_ingest_document` 落点与「Correction 纠错记忆」，只写 `.omx/notepad.md`（追加式：时间戳 + 标题 + 要点）；「会话结束自动入库」纪律同步删除。
- `doctor`：移除记忆体检面（`hindsight_diagnose` / `--memory`），四体检面（harness / skills / plugins / env）。
- README / README.zh 技能表同步；版本号 1.2.0 → 1.3.0。

[1.3.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v1.3.0

## [1.2.0] - 2026-08-28

### Added

- **视觉技能 `visual-ralph`**：按已批准的视觉参考（静态图或仓库截图脚本产出的 URL 基线）实现/重构前端 UI 的视觉 Ralph 编排——DSH 视觉模型 + `read_image` 结构化判分（score / verdict / category_match / differences[] / suggestions[] / reasoning 六键，阈值 90）、可选 pixelmatch 像素差次级证据、可复用设计系统沉淀；参考源 oh-my-codex 的 OMX 专有机制（imagegen / 内部 vision 工具 / notify-hook / web-clone 调用）全部改写为 DSH 原生能力。
- `test/skills.test.mjs`：技能目录卫生契约测试（SKILL.md 完整性、frontmatter 契约、README 技能表与计数一致性、无「无视觉」过时声明、新技能无 OMX 残留且裁决 JSON 六键齐全、提供方注册挂接）。

### Changed

- `design` / `ai-slop-cleaner`：移除「DSH 无视觉」过时假设，改为视觉模型已可用（可用 `read_image` 盘点/判分；无参考图时保留用户视觉确认兜底）。
- README / README.zh：视觉声明与技能表同步；README 技能计数 23 → 24；`docs/awesome-dsh-plugin-entry.yml` 市场条目同步（24 技能、含视觉）。
- 版本号 1.1.2 → 1.2.0。

[1.2.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v1.2.0

## [1.1.2] - 2026-08-17

### Fixed

- **登录小黑窗（uv.exe 黑色控制台）的根治**：根因是 Win11 默认终端为 Windows Terminal 时，CUI（控制台子系统）进程链在"父进程无控制台"时新建的**可见**控制台会被 WT 拉出窗口。两条罪魁链都已封死：
  - **API daemon 自拉链**（黑窗主犯）：hindsight-embed 在本地无 hindsight-api 二进制时回退 `uvx hindsight-api@… --daemon`，且用 `DETACHED_PROCESS` spawn → uvx/uv 全程无控制台 → **uv 新建可见控制台（窗口标题 = uv.exe）**。修复：daemon_embed_manager.py 本地补丁改用 `powershell -WindowStyle Hidden` 包装（powershell 自建并隐藏控制台，uvx→uv→python 全链继承这一个隐藏控制台；stdout/stderr 句柄保留，daemon 日志捕获不丢）。
  - **守护拉起链**（daemon-start.js）：`windowsHide:true`（CREATE_NO_WINDOW）同样导致 uv 新建可见控制台。修复：win32 + daemon.start 时改经 `wscript.exe hindsight-daemon.vbs wait`（SW_HIDE 隐藏控制台 + 同步退出码）。
  - 顶层登录链统一为：Startup shim VBS → `~/.dsh/autostart/hindsight-daemon.vbs`（唯一真源，支持 wait 参数）→ `hindsight-daemon-launch.ps1`（隐藏控制台 + `exit $LASTEXITCODE` + `%TEMP%\hindsight-daemon-autostart.log`）。
- **编码连环坑的根治（替代 1.1.1 的 PYTHONUTF8 方案）**：真正的数据源污染是 hindsight-embed 的 profile env 模板与 `coding-agent.env` 里 5 处 UTF-8 em dash `—`（15 个非 ASCII 字节）——Python 默认 GBK 读取必然崩溃；而 `PYTHONUTF8=1` 只是压住了读文件这一头，反而把 daemon stop 的 netstat 输出（GBK）强制按 UTF-8 解码弄崩（`AttributeError: 'NoneType' object has no attribute 'splitlines'`）。修复：
  - uv 缓存中 `env.example` 模板与 `~/.hindsight/profiles/coding-agent.env` 全部 ASCII 化（em dash → 连字符）；
  - 守护 spawn 不再注入 `PYTHONUTF8`/`PYTHONIOENCODING`（用户环境持久化项亦已移除）；
  - 结论：GBK 读取崩溃的源头是数据文件而非代码，数据源干净后默认编码即可。

### Notes

- 补丁矩阵（升级会被覆盖，重打 SOP 见 .omx 上下文快照）：`dist/daemon-start.js`（wscript 路由）、`hindsight_embed/daemon_embed_manager.py`（powershell 隐藏包装）、`dist/dsh.js`（自动拉起补丁，v1.1.0 起）。
- 若日后重新安装/升级 hindsight-embed，需重打模板 ASCII 化补丁。

[1.1.2]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v1.1.2

## [1.1.1] - 2026-08-17

### Fixed

- **中文 Windows 上 daemon 自动拉起失败的编码根因**：hindsight-embed 的 profile env 模板含 UTF-8 中文注释，Python 默认 GBK 读取时 `UnicodeDecodeError` 崩溃，导致 VBS/插件补丁/守护全部启动路径静默失败（此前手动启动成功是因为手工加了 PYTHONUTF8=1）。修复：守护 spawn 显式注入 `PYTHONUTF8=1` + `PYTHONIOENCODING=utf-8`；用户环境亦已持久化（重启/登录路径同样覆盖）。

[1.1.1]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v1.1.1

## [1.1.0] - 2026-08-17

### Added

- **Hindsight 本地 daemon 守护**（升级免疫兜底）：插件 apply 时检查 `~/.hindsight/coding-agent.json`（daemon 模式才守护）→ 探活 9077 `/health` → 未健康则静默拉起 `node <hindsight>/dist/daemon-start.js --harness dsh`（detached + windowsHide + NO_PROXY/HF_ENDPOINT 环境）。与 Hindsight 插件自身的自动拉起补丁同一条启动链，幂等由 daemon-start.js 健康自守卫背书。
- `lib/watchdog.mjs`：三态决策纯函数（shouldWatch / isDaemonHealthy / resolveDaemonStartPath / makeSpawnDaemon / runWatchdog），可通过 cordis 行配置关闭（`enableHindsightWatchdog: false`）或指定 `daemonStartPath`。
- 契约测试：`test/watchdog.test.mjs`（5 项：配置判定、健康探活、路径解析、spawn 形状、三态端到端）。

### Notes

- Hindsight 插件 dsh 适配器不自动拉起 daemon 的根因侧补丁（dist/dsh.js 本地补丁：重加被 tree-shake 的 startDaemonDetached + apply 时 daemon 模式健康检查后启动），补丁重打说明见 .omx 上下文快照。

[1.1.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v1.1.0

## [1.0.0] - 2026-08-17

首个公开发布版本：OMX 风格工作流技能集，移植自 oh-my-codex（MIT，v0.20.5），全部重写为 DeepSeek Harness 原生机制；不含视觉技能。

### Added

**规划类（4）**

- `deep-interview` — Socratic 深度访谈：逐轮提问 + 歧义评分，收敛为可执行规格
- `plan` — 战略规划：访谈 / 直接 / 共识 / 评审四种模式
- `ralplan` — 共识规划：Planner→Architect→Critic 顺序审查 + RALPLAN-DR 审议 + ADR
- `prometheus-strict` — 严格规划：Metis 澄清 → Momus 挑战 → Oracle 综合自检

**执行类（6）**

- `ralph` — 持久执行闭环（原生 ralph 工具 / 会话内纪律 + 独立架构复核）
- `autopilot` — 严格自主交付循环：deep-interview → ralplan → ultragoal → code-review → ultraqa
- `team` — 协调并行团队（workflow 工具编排 + 共享任务清单 + 验证通道）
- `ultrawork` — 并行执行引擎（验收标准先行 + 双通道 + 轻量验证）
- `ultragoal` — 持久多目标执行（goal 工具聚合目标 + .omx/ultragoal 台账）
- `ultraqa` — 对抗式动态 e2e QA（9 类恶意场景矩阵 + 循环修复）

**质量类（8）**

- `code-review` — 双独立通道评审 + 确定性合入门禁
- `security-review` — 密钥/依赖/注入/认证/配置/网络七面体检
- `analyze` — 只读深度分析（证据/推断/未知三分类）
- `build-fix` — 构建修复（复现 → 根因 → 最小修 → 复验）
- `tdd` — 测试先行（Red-Green-Refactor）
- `ai-slop-cleaner` — 反冗余清理（先锁测试 + 逐气味 + 兜底分类）
- `git-master` — Git 专家（原子提交 / 变基 / 分支管理）
- `design` — DESIGN.md 设计源工作流（文本化）

**运维与自举（5）**

- `cancel` — 停止工作流并清理状态（保留可续）
- `doctor` — DSH 环境诊断（harness/技能/插件/记忆/环境五面）
- `note` — 会话笔记（.omx/notepad.md + 记忆库）
- `skill-authoring` — DSH 技能创作指南（契约/注册/打包/发布）
- `ecomode` — 省 token 纪律

**角色提示词（roles/，10 个，供 subagent 复用）**

planner / architect / critic / analyst(Metis) / momus / oracle / executor / verifier / code-reviewer / test-engineer

**基础设施**

- 包内嵌入式技能提供方（`ctx.skills.registerProvider`，kebab 命名、惰性加载、身份校验）
- 契约测试套件（node --test，23 技能断言，8/8 通过）
- cordis bundle 挂载（`cordis.patch.yml`）+ dshWorkshop 市场元数据
- MIT 许可 + oh-my-codex 署名（NOTICE / THIRD_PARTY_NOTICES.md）

### 已知取舍

- 无视觉模型 → 不含 visual-ralph / visual-verdict / frontend-ui-ux / hud / vision；
- 无 agent_type 角色路由 → 角色 = roles/ 提示词 + subagent 隔离上下文；
- 无 omx CLI / tmux → 状态用 .omx/ 文件约定，团队编排用 workflow 工具。

[1.0.0]: https://github.com/hatsuyuki0103/oh-my-deepseek-harness/releases/tag/v1.0.0
