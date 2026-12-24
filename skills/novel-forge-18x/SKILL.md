---
name: novel-forge-18x
description: 成人向（18+）长篇小说工坊：novel-forge 的成人向分支，默认 L4 极限尺度，复用同一状态账本与逻辑/衣橱/尺度门禁（SEX-*），全部角色成年虚构。写露骨成人情节时使用。
argument-hint: "[write|audit|repair|export] [--project <dir>] [--chapter <n>]"
---

# 小说工坊 · 成人向分支（novel-forge-18x）

> 可选能力：本技能引用的可选工具（DSH 原生 `ralph` 工具、官方团队九工具、`workflow`、`subagent`/`subagent_fork`）可能在当前 profile 未挂载或被预设停用；探测方式与四级降级阶梯见本包根目录 `docs/capability-matrix.md`（技能目录上两级：`../../docs/capability-matrix.md`）。

## 目的

本技能是 **novel-forge** 的成人向增量层：不重写流水线，只在同一套状态账本、同一台引擎（`lib/novel-lint.mjs`）、同一道章门禁之上，追加三件东西：

1. **尺度档位 L1–L4（默认 L4）**：把「露到什么程度」写进 `project.json.explicitProfile`，由引擎档位表判定；
2. **尺度维门禁 SEX-001..006**：把「密度不够/全在委婉/没有高潮/场景太短」变成带 rule id 的 findings；
3. **情色场景技法层**：节奏、脱衣、感官、高潮句法、余韵、AI 味——**可执行规则**，非个人偏好模板库。

**加载顺序：先 `novel-forge`（流程/账本/六维闸/引擎命令以它为准），再本技能。** 本技能只写增量，不复制基础技能全文。

## 何时用

- 写**成人向长篇**（都市情色、黑暗言情等），要求「每章尺度明确、可机器判定」；
- 已有 non-adult 稿要**升级为成人向**：补 `explicitProfile`、补 scene 级 `intimate`、按档位定点加写；
- 稿子「该露的地方总是差一口气」：密度/委婉语/叫床行数/幕长可量化，修复位置可定位；
- 需要**可审计的边界**：参与者成年虚构、强迫题材有叙事后果（见 `references/boundaries.md`）。
- 写**雌堕 / 堕落 / 调教 / 权力不对等**题材：允许「抗拒 → 动摇 → 沉沦/接受」弧线（含过程性快感与最终沉溺），但须保留非自愿起点、阶段、代价与后果（见 `references/boundaries.md` §6A）。

## 何时不用

- 非成人向作品：直接用 `novel-forge`，不要开 `explicitProfile`（level 0 = 关闭）；
- 只想要「更黄一点」但不愿建账本/跑门禁：尺度是**门禁驱动**的，没有 `explicitProfile` 等于未启用；
- 想要「纯器官拼贴、无剧情」：本技能明确禁止（红线 5）；
- 需要现实性安全/医学指导或出版合规审查：本技能是虚构写作工坊，**不是现实指南**。

## 红线（不可绕过）

违反任一条 = 该章不合格，不得以「艺术表达」「题材需要」为由豁免；`SEX-004` 一旦命中是 BLOCKER，必须清零。

1. **成年原则**：全部性描写参与者 **≥18 岁**且为虚构角色。`bible/characters.jsonl` 每人必须有合法 `age`；缺 `age`、`age` 非法、`age < 18` 一律 BLOCKER（`SEX-004`，fail-closed：`explicitProfile.level ≥ 1` 时一律启用）。年龄不明 = 不写。
2. **虚构原则**：性描写对象必须是虚构人物；**不写真实人物**（现实公众人物、可识别的真人、真实关系人）。
3. **禁未成年性化**：任何年龄暗示低于 18（学生身份 + 校服 + 「刚成年」擦边）的角色**不得进入情色场景**；不作年龄模糊化处理。
4. **禁兽交与恋童**：不写人兽性行为、不写儿童性化。二者无题材豁免、无「黑暗题材」通道。
5. **尺度不等于器官拼贴**：每场性事结束后必须留下**可核查的叙事后果**（关系/权力/信息/身体痕迹至少变化一项）；只堆生理描写按未完成处理。
6. **强迫/胁迫/雌堕可写，但按黑暗题材规范**：交代角色立场与代价、必须有后果、不得写成**现实指南**；**雌堕 / 堕落 / 调教弧线允许「抗拒 → 动摇 → 沉沦/接受」**（可以逐渐产生快感并最终享受/沉溺），但必须保留非自愿起点、阶段拉扯与代价，不得抹平强迫事实，不得把施害写成正义或浪漫，也不得写成「从第一句就完全自愿」（见 `references/boundaries.md` §6 / §6A）。
7. **正文零元信息**：不得出现写作说明、prompt 痕迹、装饰性 `**`（场景分隔统一用独占一行的 `***`）。参考语料 33 章中 7 章有生产说明，属 P0 缺陷。

## 尺度档位表（默认 L4）

数值与引擎内置档位表一致（全部**在情色场景/幕内**测量；`level` 在 `project.json` 里是整数 0–4，0 = 关闭）。完整键名、词库与改写对照见 [`references/explicit-scale.md`](references/explicit-scale.md)。

| 键 | L1 微显级 | L2 情欲级 | L3 显式级 | **L4 极限级（默认）** |
|---|---|---|---|---|
| `minSceneCount`（**非机器门禁**：软指标） | 1 | 1 | 1 | **1** |
| `minSceneWords` | 400 | 600 | 900 | **1500** |
| `minDensityPer1000`（严格显式词/千字） | 4 | 6 | 14 | **55** |
| `euphemismRatio`（上限，越小越直白） | 1.0 | 1.0 | 0.70 | **0.35** |
| `anatomyTermsRequired`（不同直呼器官词种数） | 0 | 1 | 2 | **5** |
| `requireVocal` / `minSceneQuoteLines` / `minSoundPer1000` | false / 0 / 0 | true / 6 / 2 | true / 24 / 10 | **true / 45 / 20** |
| `requireClimax` | false | false | true | **true** |
| `requireFluid` | false | false | false | **true** |
| `requireOnomatopoeia` | false | false | false | **true** |
| `maxColdCharRatio`（冷段稀释上限） | 0.96 | 0.90 | 0.72 | **0.45** |
| `recommendedVulgarHits`（**非机器门禁**：软指标，不进硬门禁） | 0 | 0 | 1 | **2** |

编辑口径：

- **L1**：停在「事件已发生」的门口，环境位移 + 衣物 + 呼吸 + 省略号收束；不出现器官名与体液名，也不写叫床。
- **L2**：写清「在做什么」，器官仍以委婉语为主（腿间/入口/深处/内壁/那里），允许 1 个半直呼词；至少 6 句叫床。
- **L3**：完整一场性爱（前戏→进入→抽送→高潮→余韵），动作显式，器官可直呼 2 种，体液点一笔。
- **L4**：直呼器官 ≥5 种、体液可见可感、拟声入文、叫床成句成弧并穿插淫语，高潮落到身体反应；**不留白、不靠升华**，靠密度与节奏撑住整幕。

## 与基础技能的 9 处差异

| # | 维度 | 基础技能 `novel-forge` | 本技能 `novel-forge-18x` |
|---|---|---|---|
| 1 | `explicitProfile` | 无，SEX 规则关闭 | `{"level": 4}` 必填；覆盖项见下；**缺失 = 未启用门禁 = 未完成** |
| 2 | frontmatter 字段 | scene 时间/地点/在场/知识/道具/伏笔 | 追加 scene 级 `intimate: true`、`climax: true`、`nudity: partial\|full`、`outfit_ops[]`、`outfit[]`（**写 `[]` = 显式真空/裸**，与「未声明」不同）；正文用独占一行 `***` 分隔场景且段数 = `scenes` 数 |
| 3 | SEX 门禁 | 无 | `SEX-001/002/003/005/006`（MAJOR/MINOR，prose）+ `SEX-004`（BLOCKER，bible，fail-closed） |
| 4 | 场景预算 | 章字数容差 + 场景推进主线 | 每章 ≥1 个 `intimate: true` 场景；L4 单幕 ≥1500 字、占章 25–45%；幕内冷段 ≤45% |
| 5 | 尺度体检 | 无 | 同一份 `lint` 的 `stats.explicit{level, scenes, sceneWords, density, euphemismRatio, anatomyHits, vocalLines}`，交付贴**改前/改后**值 |
| 6 | 反 AI 腔口径 | 套话/节奏/情绪直给/段末升华 | 同口径；**生理词不算套话、不扣分**，但 `VOICE-012/013`、段末升华、「她能感觉到」照查 |
| 7 | 输出契约 | 11 项（以基础技能为准） | 追加 3 项：尺度证据（`stats.explicit` 前后 + SEX 计数 + 幕字数/密度）、红线自检、可见导出路径 |
| 8 | 审计节奏 | 每 5 章全量 `lint` + 反向抽取复核 | 同节奏 + **尺度回扫**：近 5 章 SEX 是否清零、幕密度趋势、跨章重复句 |
| 9 | 导出 | `exports/manuscript.md`（去 frontmatter 合并） | 追加 `export --chapter N --visible <dir>`；拒绝写 `chapters/`/`bible/`/`outline/`（exit 2） |

## 写章闭环（成人向 10 步，缺一不算写完）

1. **上下文包**：`node "$NOVEL_LINT" context "<项目>" --chapter <N> --json`；写前只读 ≤5 个文件（`project.json` + 本章大纲卡 + 上一章摘要 + cast 人物卡 + 相关 bible 片段），并读 context 包的三组增量摘要：`wardrobeSummary{canWear, lost, wornLatest}`、`timelineSummary{lastDay, lastClock, storyClock, gapNeeded}`、`explicit`（上章幕密度与 SEX 计数）。
2. **章节计划**：声明本章档位（慢/中/快）、要推进的伏笔、**情色场景计划**（场景类型、`intimate` 场景编号、目标幕字数与密度、衣物与 `nudity` 走向）。快档章后接慢/中档缓冲。
3. **草稿**：只写**一章**；正文纯净；场景之间用独占一行的 `***` 分隔；每个角色只用「此刻已知」的信息说话。
4. **frontmatter 落账**：写全 scene 元信息（时间/地点/在场/actions/uses/knowledge/items/resources/injuries/facts/hooks），成人向场景**必须**写 `intimate: true`、`climax: true`、`nudity`、`outfit_ops`，可选 `outfit` 快照。**没写 `intimate` 的场景不会被 SEX 规则度量**。
5. **八维闸**（六维 + 衣橱 + 尺度，一条命令）：
   `node "$NOVEL_LINT" lint "<项目>" --chapter <N> --json --report "<项目>/reports/gate-ch-<N>.md"`
6. **尺度体检与定点补写**：读 `stats.explicit` 与 SEX findings，按修复路由**定点加写**，不整章重写。
7. **反 AI 腔**：同一报告 `stats.aiVoice.score`；不达标定点改写（动作外化/删解释/改节奏）→ 重扫。**改尺度不许改成模板句**（禁「彻底/完全/每一次」堆叠与跨章复读）。
8. **门禁判定**：退出码 0 才算过；BLOCKER/MAJOR 清零，MINOR 记录（`--strict` 时也阻塞）。同章最多 3 轮，不过则报告用户并停。
9. **重复句与说话人自检**：`VOICE-012`（同章 ≥8 字句重复 ≥2 次，行号指向**后一次出现**；**无跨章排除**）与 `VOICE-013`（跨章重复，≥10 字句累计 ≥5 次）清零；`SEX-002` 的对白要能**遮住标签判定说话人**（叫床台词与指令台词分开归属）。
10. **可见导出 + 摘要**：`node "$NOVEL_LINT" export "<项目>" --chapter <N> --visible "<可见目录>"`；`summaries.md` 追加 3 句摘要；报「过闸证据 + 尺度前后值 + 下一章钩子」。

## 尺度门禁解读与修复路由

规则元数据冻结（severity/fixRoute 不可改）：

| 规则 | 严重度 | 路由 | 判定 | 修复动作（定点，不整章重写） |
|---|---|---|---|---|
| `SEX-001` | MAJOR | prose | `intimate` 场景严格显式词密度 < 档位 `minDensityPer1000` | 找 2–3 个**冷段**（环境/心理长段）改为身体段（接触点→形变→位移→结果），每 100 字加 3–5 处显式词 |
| `SEX-002` | MAJOR | prose | `requireVocal` 时，幕内引号对白行 < `minSceneQuoteLines` 或声音词 < `minSoundPer1000` | 补叫床三层（单字+省略号 : 短句求饶/指令 : 淫语长句 ≈ 6:3:1）；每 3–4 行叫床配 1 行动作 |
| `SEX-003` | MINOR | prose | 委婉语 /（委婉语 + 直呼）> `euphemismRatio` 上限 | 按「委婉→直呼」对照表替换；同一句最多留 1 个委婉语 |
| `SEX-004` | **BLOCKER** | bible | `intimate` 场景 cast 中 `age` 缺失/非法/`< 18` | 改 `bible/characters.jsonl` 补合法 `age`；角色设定本就 <18 → **换人/删场景**；**豁免列表不得消除该 finding（dismissed 不计数）** |
| `SEX-005` | MAJOR | prose | 幕字数 < `minSceneWords`；或 `***` 段数与 `scenes` 数不匹配、无法定位场景文本 | 按五相位扩幕（1:1.5:1.2:2:1.2）；或先修 `***` 分隔与 frontmatter 段数 |
| `SEX-006` | MAJOR | prose | 尺度要素聚合缺失：`anatomyTermsRequired`/`requireClimax`/`requireFluid`/`requireOnomatopoeia`/`maxColdCharRatio` | 逐项补：直呼词到档位数 → 高潮落点 → 体液 1–2 处 → 拟声 1–3 处 → 砍/并冷段 |

**三步调参出口（只用于误报，按序，必须留痕）**：

1. 调 `project.json.explicitProfile` 的**可选覆盖项**（`minSceneWords`/`minDensityPer1000`/`euphemismRatio`/`anatomyTermsRequired`/`requireVocal`/`requireClimax`/`requireFluid`/`requireOnomatopoeia`/`maxColdCharRatio` 等，全表见 `references/explicit-scale.md`），记录原因与前后值；
2. 用 `reports/exemptions.json` 定点豁免（**必填 `reason`**；`--strict` 下 BLOCKER/MAJOR 不可豁免）；
3. 仍误报 → 报告用户裁定；**禁止**静默改引擎档位表或词表。

**硬提醒**：
- `SEX-004` 是 BLOCKER 且路由到 `bible`，**硬不可豁免**：`reports/exemptions.json` 不能消除该 finding（dismissed 不计数）；年龄不明确的角色不进情色场景。
- 成人向项目**没有 `explicitProfile` = SEX 规则全部不生效 = 尺度未受控**。这不是「宽松模式」，是「未完成」。

## 情色场景编排要点（详见 references）

1. **五相位配比** 1 : 1.5 : 1.2 : 2 : 1.2，另加 ≤100 字余波；高潮段句长明显短于前戏（L4 目标 6–9 字）。
2. **连续性与感官**：衣物按「障碍物→触点」序剥，`outfit_ops` 与正文对得上；触/温/湿/压/声/味六级，一场覆盖 ≥4 级（触+温必备）。
3. **高潮与余韵**：短句 + 破折号 + 拟声 + 断裂台词四件套；生理反应三连必须**不同质**；余韵只写残留物理量，**禁止升华与章节总结**。
4. **雌堕 / 堕落弧线**：写「抗拒 → 被安排 → 羞耻 → 动摇 → 接受/沉沦」至少 3 个阶段，每阶段有拉扯与代价；给一个不可逆节点（第一次穿上/改口/主动/承认快感）；快感与不情愿可并存，但叙述要保留非自愿起点与强制痕迹（详见 `references/boundaries.md` §6A 与 `references/explicit-craft.md` 场景类型 ⑦）。

细节（节奏/脱衣/感官/句法/余韵/AI 味塌陷点/L4 骨架/自检表）见 [`references/explicit-craft.md`](references/explicit-craft.md)。

## 写作纪律（防 AI 味 / 空洞 / 委婉语堆叠）

- **不重复**：跨章模板句一次都不许出现（参考语料里同一句模板句横跨 6 章）；每场高潮段必须重建句式。`VOICE-012` 只看同章、行号指向后一次出现；跨章重复归 `VOICE-013`。
- **不升华**：动词句后面优先接身体事实，不接比喻；「彻底/完全/每一次/最深」合计每场 ≤3。
- **不委婉堆叠**：一句最多 1 个委婉语；「最敏感的地方」这类复合委婉语禁止连用。
- **不心理替代身体**：禁用「她能感觉到自己……」中介句（每场 ≤1 次），直接陈述身体。
- **不快进不拼贴**：入场要有具体接触点；每场性事改变至少一项状态，只爽不推进按未完成处理。
- **不撤销起点**：雌堕弧线可以写到享受与沉沦，但不得用「其实早就愿意 / 天生如此」抹掉前面的非自愿事实与代价；沉沦是弧线终点，不是对起点的撤销。

## 上下文预算

- **写前 ≤5 个文件**（同基础技能）+ context 包的 `wardrobeSummary`/`timelineSummary`/`explicit` 摘要；不读全库。
- 情色场景需要的「上幕密度、上章末衣物、角色年龄」必须从摘要/账本取，不靠记忆。
- 长篇（>20 章）每 5 章做一次审计批：全量 `lint` + 反向抽取复核 + 尺度回扫，写入 `reports/audit-ch-NNN.md`。
- `wardrobe --json` 的 `conflicts:[{ruleId, item, chapter, message}]`：`item` = 衣物 id（不是场景 locator）、`chapter` = 章号；`outfit: []` = 显式真空/裸（参与 replay 与 WARD-004/005）。

## 命令速查

```sh
# 0) 引擎自检（77 条；仍为 62 条 = 旧引擎，尺度门禁不可用）
node "$NOVEL_LINT" rules --json

# 1) 建成人向项目（--explicit 写 explicitProfile + 建空 wardrobe.jsonl）
node "$NOVEL_LINT" init "<项目目录>" --title "<标题>" --explicit 4

# 2) 每章门禁（六维 + 衣橱 + 尺度）
node "$NOVEL_LINT" lint "<项目目录>" --chapter 3 --json --report "<项目目录>/reports/gate-ch-3.md"

# 3) 写前上下文
node "$NOVEL_LINT" status "<项目目录>" --json
node "$NOVEL_LINT" wardrobe "<项目目录>" --json
node "$NOVEL_LINT" timeline "<项目目录>" --json
node "$NOVEL_LINT" context "<项目目录>" --chapter 4 --json

# 4) 导出（合并稿 / 逐章可见交付）
node "$NOVEL_LINT" export "<项目目录>"
node "$NOVEL_LINT" export "<项目目录>" --chapter 3 --visible "<可见目录>"

# 5) 独立正文体检（不需要项目结构）
node "$NOVEL_LINT" prose "<项目目录>/chapters/ch-003.md" --json
```

退出码：`0` 过｜`1` 未过｜`2` 用法/IO 错误。`init --explicit`、`wardrobe`、`timeline`、`export` 需引擎 1.1.0（77 条）；旧引擎（62 条）下这些命令不存在 → 按基础技能「引擎不可用」降级口径写 `reports/gate-degraded.md`，并明确告知用户**尺度门禁未启用**。

## 输出契约（成人向追加 3 项）

在基础技能 **11 项输出契约**之上追加 3 项（不得省略）：

1. **尺度证据**：`stats.explicit` 的**改前/改后**值（`level`/`scenes`/`sceneWords`/`density`/`euphemismRatio`/`anatomyHits`/`vocalLines`）+ 本章 SEX 计数（按 rule id）+ 每个 `intimate` 场景的字数与密度；
2. **红线自检**：参与角色 `age` 来源、虚构声明、真实人物/未成年/兽交风险 = 无、强迫/雌堕题材的叙事后果在哪一段、弧线阶段与不可逆节点（若写雌堕）落在哪几段；
3. **可见导出路径**：`export --chapter N --visible` 的实际输出文件路径。

修复必须报「改了哪几行、为什么改」，禁止口述「已加料」。

## 最终清单

- [ ] `explicitProfile.level` ∈ 1–4（默认 L4）；本项目成人向已与用户确认
- [ ] 进入情色场景的角色在 `characters.jsonl` 有合法 `age`（≥18），无真实原型
- [ ] 情色场景已标 `intimate: true`（含高潮标 `climax: true`），`***` 段数 = scenes 数
- [ ] `outfit_ops`/`nudity` 与正文逐场景一致，无自创衣物
- [ ] `lint --chapter N` 退出码 0；`SEX-004` = 0；其余 SEX 已清零或按调参出口留痕
- [ ] `stats.explicit` 达标（L4：幕 ≥1500 字、密度 ≥55/千字、委婉语占比 ≤0.35、直呼 ≥5 种）
- [ ] 反 AI 腔 `score ≥ minVoiceScore` 且 `strongHits = 0`；`VOICE-012/013` 清零
- [ ] 每场性事至少改变一项可核查状态（关系/权力/信息/身体痕迹）
- [ ] 红线复查：未成年性化 = 无；真实人物 = 无；兽交 = 无；现实指南式指导 = 无
- [ ] 强迫 / 雌堕：非自愿起点、立场与代价、≥3 阶段弧线、不可逆节点、后果可核查；未用「其实早就愿意 / 天生如此」抹平强迫事实
- [ ] 交付含命令 + 退出码 + 计数 + `stats.explicit` 前后值 + 下一章钩子

## 参考文档导航

| 你想… | 读 |
|---|---|
| L1–L4 阈值、词库分层、委婉→直呼改写、`explicitProfile` 用法 | [`references/explicit-scale.md`](references/explicit-scale.md) |
| 写情色场景：节奏/脱衣/感官/高潮/余韵/AI 味/L4 骨架 | [`references/explicit-craft.md`](references/explicit-craft.md) |
| 红线细化、年龄登记、黑暗题材规范（含雌堕/调教弧线 §6A）、自查清单 | [`references/boundaries.md`](references/boundaries.md) |
| 基础流程、六维闸、衣橱/时间线规则、引擎命令 | 加载 `novel-forge` 技能（本技能不重复） |
| 可选能力（团队/子代理）降级 | 本包 `docs/capability-matrix.md` |
