---
name: novel-forge
description: 长篇小说工坊：立意 → 世界观/人物/大纲 → 逐章成稿，用状态账本 + 六维逻辑闸（台词/空间/物理/时间/人物/因果伏笔）+ 反 AI 腔体检兜住长篇一致性，每章过闸才进下一章；也能对既有稿件做逻辑审计与去 AI 味。写小说、续写章节、搭世界观人物、查小说逻辑硬伤、去 AI 味时使用。
argument-hint: "[new|write|audit|repair|export] [--project <dir>] [--chapter <n>] [--strict]"
---

# 小说工坊（novel-forge）

> 可选能力：本技能引用的可选工具（DSH 原生 `ralph` 工具、官方团队九工具、`workflow`、`subagent`/`subagent_fork`）可能在当前 profile 未挂载或被预设停用；探测方式与四级降级阶梯见本包根目录 `docs/capability-matrix.md`（技能目录上两级：`../../docs/capability-matrix.md`）。

## 目的

把长篇写作当成**可校验的工程**：

- **状态账本**（`.omx/novel/<slug>/`）记住世界规则、人物、空间、时间、知识、道具、**衣橱（`bible/wardrobe.jsonl` + 场景 `outfit_ops`）**、伏笔——跨章一致性靠账本，不靠记忆；
- **77 条确定性规则**（`lib/novel-lint.mjs`）把台词越界/空间瞬移/物理不守恒/时间倒退/死者复活/伏笔乱序/**衣物自创**/**重复句**变成带 rule id 与严重度的发现，不是让模型自述「我检查过了」；
- **衣橱与时间线可机器判定**：`wardrobe`/`timeline` 命令按 `outfit_ops` replay 与 `day`/`clock` 派生，直接回答「她穿什么」「现在周几」；
- **反 AI 腔体检分** + `VOICE-012`/`VOICE-013` 重复句检测，不靠人眼；
- **每 5 章审计闸** + **可见导出**：`export --chapter N --visible <dir>` 给出用户能打开的正文；
- **章门禁**：不过闸不得进下一章，每章交付附命令与退出码。

## 何时用

- 从零写长篇/连载，需要世界观、人物、大纲到逐章成稿的流水线；
- 续写已有项目，怕几十章后设定漂移、时间线打架、衣物穿帮；
- 审计既有稿件（「他第 2 章知道的事第 5 章才被告知」这类），或稿子通顺但读起来像 AI；
- 连载后期出现「衣服乱穿、时间对不上、句子复读、说话人分不清」——要变成可复跑的 finding；
- 短篇可走轻模式（正文 → `prose` 体检 → 人工复核），不建账本。

## 何时不用

- 只要梗概/点子、写剧本分镜、出版排版（EPUB/DOCX/封面）、纯错别字校对：不适用；
- 期待「一键生成 100 万字」：本技能是纪律层 + 校验层，正文质量取决于会话模型；
- 它不承诺「保证不犯硬伤」：机器能判的维度可复跑，语义层（正文与标注一致性、人物声音、动机）仍需语义审校与人工复核。

## 前置检查（开工前 30 秒）

1. **引擎定位**（三级解析）：环境变量 `NOVEL_LINT` → `<技能目录>/../../lib/novel-lint.mjs` → 当前目录 `./lib/novel-lint.mjs`；验证：`node "<引擎路径>" rules --json` 输出 **77 条**规则。
2. **Node 版本**：`^22.19.0 || >=24.0.0`（与包 `engines` 一致），低版本报告并降级。
3. **项目定位**：项目根 = `<小说目录>/.omx/novel/<slug>/`（相对 cwd）；所有命令显式传项目目录；不在插件包检出内 `init`。
4. **参考图签名校验**：`read_image` 前确认扩展名与内容一致（PNG `89504E47` / JPEG `FFD8FF` / WebP `RIFF....WEBP`）；不符先转码或换文件，**不得静默跳过**；参考图路径登记进 `bible/wardrobe.jsonl` 的 `ref`。
5. **工具调用纪律**：`pwsh` 每次必带 `description` + `command`；中文正文不内联进 shell；`edit` 先读目标行、复制 ≥8 字唯一锚点；详见 [`references/tool-discipline.md`](references/tool-discipline.md)。
6. **降级口径（引擎不可用）**：不得假装跑过门禁——写 `reports/gate-degraded.md` 列出检查路径/Node 版本/人工覆盖的维度，按 [`references/logic-rules.md`](references/logic-rules.md) 逐条核对并在交付里声明「降级结论」。

```sh
# 推荐把引擎路径固定成变量（路径按实际加载结果替换）
NOVEL_LINT="<技能目录>/../../lib/novel-lint.mjs"
node "$NOVEL_LINT" rules --json | head -c 200
# PowerShell：$NOVEL_LINT = "<技能目录>/../../lib/novel-lint.mjs"; node $NOVEL_LINT rules --json
```

## 铁律（10 条铁律，任何情况下不绕过）

1. **状态先于正文**：世界/人物/空间/事实没进 `bible/` 不许在正文自创；场景时间/地点/在场/知识/道具没进 frontmatter 不算写完。
2. **一章一交付**：一次只写一章，禁止连写；写完必须过闸。
3. **门禁不过不进下一章**：`lint` 退出码非 0（存在 BLOCKER/MAJOR）时唯一合法动作是修本章。
4. **正文零元信息**：`[说明]`、`（注：）`、`TODO`、`作者按`、角色定位标注出现即 P0 重写（`VOICE-001`）。
5. **反 AI 腔不达标不交稿**：体检分低于阈值即 MAJOR；例外只走三步调参出口并留痕。
6. **改设定三处同步**：`project.json`/`bible/*` + `outline/outline.json` + 受影响章节 frontmatter，只改一处必引入矛盾。
7. **衣物零自创**：只能穿台账 `owned` 的衣物；新衣先登记（`ref`+`source`）；`lost`/`lent`/`unbought`/`consumed` 不得复活；穿脱/丢失/借出/归还写成场景 `outfit_ops`。
8. **时间线先于正文**：首场景先声明 `day`/`clock`；跨档用 `gap: "原因"` 或 `flashback: true`；同日换装必须 `outfit_ops`。
9. **重复句零容忍**：`VOICE-012` 命中必须改到清零；`VOICE-013` 记入审计批；**没有「刻意重复」元数据豁免**。
10. **每 5 章审计闸**：全量 `lint` + 反向抽取复核 + `wardrobe`/`timeline` 对照，报告落 `reports/audit-ch-NNN.md`；`status.nextAuditDue` 到期未审计不得继续写。

## 项目布局与事实源优先级

```
.omx/novel/<slug>/
  project.json            # 配置 + 硬规则 + explicitProfile/timeline/wardrobe/auditEveryChapters
  bible/world.md          # 世界观散文（人读）
  bible/characters.jsonl  # 人物卡（voice/appellations/abilities/limits；成人向必须登记 age）
  bible/space.json        # 地点图（places + edges 通行分钟数）
  bible/facts.jsonl       # 事实注册表（public/truth/revealAt）
  bible/hooks.jsonl       # 伏笔注册表（断言层）
  bible/wardrobe.jsonl    # 衣橱台账（可选；文件存在 = 启用衣橱规则；空文件 = 0 findings）
  outline/outline.json    # 章节 → 场景卡（goal/conflict/outcome/cast/place/hooks）
  chapters/ch-001.md      # 章节 = YAML-lite frontmatter + 正文
  summaries.md            # 每章 1-3 句摘要（上下文打包用）
  style/style.md          # 文风指南（人读；阈值在 project.json）
  reports/last.json|md    # 最近一次门禁报告
  reports/gate-ch-N.md    # 逐章门禁报告
  reports/audit-ch-NNN.md # 每 5 章全量审计批报告
  reports/exemptions.json # 豁免（可选，reason 必填）
  exports/manuscript.md   # 合并稿（裸 export）
  exports/ch-NNN.md       # 逐章导出（export --all）
  <可见目录>/<title>_第NNN章_<章标题>.md  # export --chapter N --visible <dir>
```

**事实源优先级**：① 章节 frontmatter（含场景级 `outfit`/`outfit_ops`/`day`/`clock`/`gap`）= 唯一事实源；② `bible/wardrobe.jsonl` = 衣物白名单与初始状态（实际穿着由 `outfit_ops` replay 决定）；③ `bible/hooks.jsonl` 与 `outline/outline.json` = 断言（计划），不一致提示改计划；④ `bible/` 世界层注册表 = 引用白名单，正文只能引用不能自创。

## 工作流

1. **立项**：确认五要素（读者/题材基线/核心禁区/自动化等级/目标规模）；落 `project.json` + `hardRules` ≥3 条且可判定；`init` 会创建空 `bible/wardrobe.jsonl`（18x 项目加 `--explicit 0..4`）。
2. **建世界**：写 `world.md` + 编号硬规则（可判定，不写「文风要高级」）；特殊环境写 `envRules`。
3. **建人物**：`characters.jsonl` 每卡含 `goal`/`fear`/`voice`/`appellations`/`abilities`/`limits`/`resources`；成人向项目必须登记合法 `age`。
4. **大纲与场景卡**：每章 1-4 张卡，必含 `goal`/`conflict`/`outcome`；只写计划不写正文。
5. **写章闭环**：见下节（10 步）。
6. **审校既有稿**：从正文反抽场景元信息（地点/时间/在场/知识/道具/**穿着与时间断档**）写入 frontmatter，再 `lint`；报告按「六维 + 衣橱（+ 尺度）」分组。
7. **修复**：按 `fixRoute` 分流（`prose` 改正文 / `bible` 改账本 / `outline` 改大纲 / `config` 改配置），只改被点名位置；修完重跑 `lint` 直到退出码 0。
8. **导出**：裸 `export` → `exports/manuscript.md`；`--all` → `exports/ch-NNN.md`；**`export --chapter N --visible <dir>`** → 用户可打开的逐章正文。去 frontmatter、UTF-8 无 BOM、覆盖前打印目标路径；拒绝写项目 `chapters/`/`bible/`/`outline/`；**不因 lint 未干净而失败**（只警告，过闸仍以退出码为准）。
9. **审计（每 5 章）**：全量 `lint` + `wardrobe`/`timeline` 对照 + 反向抽取复核，结论写 `reports/audit-ch-NNN.md`（命令/退出码/计数/逐条裁定）。

## 写章闭环（10 步，缺一不算写完）

1. **上下文包**：`context --chapter N --json` → 大纲卡 + 上章摘要 + cast 卡 + 未回收伏笔 + 索引，外加两个摘要键：**`wardrobeSummary{canWear,lost,wornLatest}`**（本章可穿/丢失/上章末 worn）与 **`timelineSummary{lastDay,lastClock,storyClock,gapNeeded}`**（上章末时刻、叙事时钟、是否需要 `gap`）；写前只读 ≤5 文件 + 2 摘要，禁止读全库。
2. **章节计划**：声明档位/目标/推进或回收的伏笔/必须发生的状态变化；先核对衣橱与时间线——首场景 day/clock 接不接得上、要不要 `gap`、当天是否换装（换装就预排 `outfit_ops`）。
3. **草稿**：只写一章；正文纯净；每个角色只用「此刻已知」说话。
4. **frontmatter 落账**：场景元信息写全（时间/地点/在场/actions/uses/knowledge/items/resources/injuries/facts/hooks）+ `outfit_ops`/`outfit`/`nudity`；成人向还必须写 `intimate`/`climax` 并用独占一行的 `***` 分隔场景。
5. **八维逻辑闸**：`lint --chapter N`（六维 + 衣橱 + 尺度〔仅 18x〕），逐条修复。
6. **反 AI 腔**：读 `stats.aiVoice.score` + `stats.repetition`；不达标定点改写 → 重扫；改事实必须回写 frontmatter 并重跑门禁。
7. **门禁判定**：退出码 0 才算过；BLOCKER/MAJOR 清零，MINOR 记录（`--strict` 时 MINOR 也阻塞）。
8. **摘要与移交**：`summaries.md` 追加 3 句摘要，更新 `outline` 状态与本章衣物状态。
9. **重复句与说话人自检**：`VOICE-012` 清零（`sameChapterHits = 0`）；遮住叙述读引号句，确认每句判得出谁在说。
10. **可见导出 + 交付摘要**：`export --chapter N --visible <目录>` 产出用户可打开的正文，报告「过闸证据 + 导出路径 + 衣橱/时间线变更 + 下一章钩子」。

## 六维逻辑闸（+ 衣橱/尺度两个专项维）

每条都分两层：**机器已判**（`lint`，可复跑）+ **语义还要查**（LLM）；修复路由决定改哪处。完整条款/判例见 [`references/logic-rules.md`](references/logic-rules.md)。

### 1 台词逻辑（dialogue）
- **机器**：`DLG-001` 知识越界、`DLG-002` 说话人未注册、`DLG-003` 称谓越界；`SPACE-005` 说话人不在场。
- **语义**：意图-回应对不对得上；说话指纹（句长/用词/口癖）能否区分；有没有「为讲设定而对话」。
- **路由**：改文；「他确实该知道」→ 补前序 `knowledge` 场景，不是删台词。
- **交叉**：谁在说/几点/穿什么，要与 `cast`/`clock`/`outfit` 自洽。

### 2 空间逻辑（space）
- **机器**：`SPACE-001` 未注册地点、`SPACE-002` 无通路、`SPACE-003` 通行时间不足、`SPACE-004` 同刻两地、`SPACE-005` 不在场却动作。
- **语义**：视线/听觉可达性、门/楼层/掩体自洽、转场方向感。
- **路由**：改文补转场；地点不存在 → 改 `space.json`（三处同步）。
- **交叉**：换地点常伴随换装，空间转场与 `outfit_ops` 要同时交代；遮挡要和 `nudity` 一致。

### 3 物理逻辑（physics）
- **机器**：`PHYS-001` 重伤高强度动作、`PHYS-002` 已毁/丢失道具重现、`PHYS-003` 转手来源不符、`PHYS-004` 无主道具使用、`PHYS-005` 资源为负、`PHYS-006` 环境缺装备、`PHYS-007` 硬规则违反无 justification。
- **语义**：时间/体力/伤害/弹药/金钱守恒；伤势持续后果；环境对身体影响。
- **路由**：改文补过程/降强度/加损耗；账本错 → 改 `bible` + 回写 frontmatter。
- **交叉**：衣物湿/脏/破损/丢失要有 `outfit_ops` 交代；`lost`/`lent` 不得再穿（`WARD-002`）。

### 4 时间逻辑（time）
- **机器**：`TIME-001/002` 同章/跨章时间倒退、`TIME-003` 场景重叠、`TIME-004` 天色矛盾、`TIME-005` 年龄不符、`TIME-006` 章节 day 不一致、`TIME-007` 倒叙未标记、`TIME-008` 跨章断档未声明（Δ≥`timeline.maxSilentDayGap`，默认 2）。
- **语义**：因果顺序、同时性、季节/天色推进、倒叙边界。
- **路由**：改文；倒叙标 `flashback: true` 并给读者信号；跨档补 `gap`。
- **交叉**：同日换装无 `outfit_ops` → `WARD-004`；先跑 `timeline` 看两章 day/clock。

### 5 人物逻辑（character）
- **机器**：`CHAR-001` 未注册角色、`CHAR-002` 死者/失踪者复活（除 flashback）、`CHAR-003` 能力越界、`CHAR-004` 人物卡缺 goal/voice、`CHAR-005` 状态非法、`CHAR-006` 正文出现死者姓名但 `mentions` 未登记。
- **语义**：动机-行为一致、底线是否被遵守、弧光变化、关系变化有无铺垫。
- **路由**：改文；人设矛盾 → 改 `characters.jsonl` 并检查前序章节。
- **交叉**：受伤/失衣/借出/归还同步 `outfit_ops` 与账本；死者衣物仍在账本，不得因死亡更名或被复活穿着。

### 6 因果与伏笔（causality & hooks）
- **机器**：`HOOK-001` 回收早于埋设、`HOOK-002` 超期未回收、`HOOK-003` 已作废却回收、`HOOK-004` 回收未注册、`HOOK-005` 场景卡缺因果三元组、`HOOK-006` 计划与派生不一致；`FACT-001..004` 事实冲突/未注册/章节不存在。
- **语义**：结果是否「挣来的」、伏笔是否有人记得、有无 deus ex machina、章末悬念是否具体。
- **路由**：改大纲补铺垫或改文补因果链；作废伏笔改 `hooks.jsonl` 状态。
- **交叉**：伏笔回收常伴随道具/衣物状态变化，改 `outfit_ops` 时检查是否动了已埋线索。

### 7 衣橱连续性（wardrobe，所有项目可用）
- **机器**：`WARD-001` 引用未登记 id 或非法 `op`（BLOCKER）、`WARD-002` 穿 `lost`/`lent`/`unbought`/`consumed`（BLOCKER，按场景末状态）、`WARD-003` 正文自创衣物（MINOR，需 `wardrobe.proseCheck: true`）、`WARD-004` 相邻场景 worn 变化无 `outfit_ops`（MAJOR，不豁免任何 kind）、`WARD-005` `nudity: full` 与快照/replay worn 冲突（MAJOR）、`WARD-006` 缺 `source`/`ref`（MINOR，`ref` 仅 outer/sleepwear 必填）。
- **门控**：没有 `bible/wardrobe.jsonl` 的旧项目 WARD 不产 finding；空台账 + 无 ops = 0 findings；`wardrobe --chapter N` 看本章 worn 时间线与冲突。
- **语义**：湿/脏/破损/借出/丢失是否写出来；同章「脱了又穿」有无过渡；同日多场景是否无交代换装；「真空」是否把外衣也登记成穿着。
- **路由**：`bible` 补登记/改状态优先，`prose` 补 ops/改文其次；不得删场景绕过；`lost` 复活必须人工改账本并写 `notes`。

### 8 尺度维（explicit，仅 novel-forge-18x）
- **门控**：只度量 `intimate: true` 场景；`explicitProfile.level` 缺省 0 = 关闭；`init --explicit 4` 写 L4 默认档。
- **机器**：`SEX-001` 显式密度低于档位、`SEX-002` 缺声音/台词、`SEX-003` 委婉语比例超上限（MINOR）、`SEX-004` 情色场景含 `age<18`/age 缺失（BLOCKER，fail-closed 且**不可豁免**）、`SEX-005` 场景字数不足或无法定位场景文本、`SEX-006` 尺度要素缺失（聚合一条）。
- **前置**：成人向章节正文用独占一行的 `***`（或 `* * *`）分隔场景，段数 = `scenes` 数；映射失败 → 先修分隔。
- **语义**：尺度不是器官拼贴——每场至少改变一个可核查状态；进场阻力/身体几何/余韵残留要写；红线 = 全部参与者 ≥18 岁且虚构，不写真实人物/未成年性化/兽交。
- **路由**：`prose` 定点加写/改写，改后重跑 `lint --chapter N` 并贴 `stats.explicit` 前后值；技法见 `novel-forge-18x` 技能。

## 语义审校（LLM 层，机器判不了的部分，9 条语义审校）

`lint` 只保证「可判定的那半」。每章过闸后按下列 rubric 审读，结论写 `reports/semantic-ch-<N>.md`：

1. **意图-回应**：每段对话在推进什么/回避什么，答不上来就是废对话；
2. **信息边界**：谁还不知道什么，有没有角色「未卜先知」；
3. **show vs tell**：情绪是否被直接命名而不是被行为外化；
4. **场景因果**：场景结束状态与开始不同吗（能写成 frontmatter 变化）；
5. **声音区分**：遮住名字能否靠用词/句长认出是谁；
6. **视角一致**：POV 角色感知不到的信息有没有漏进叙述；
7. **节奏**：本章档位是否成立，A/B/C 配额是否超 1 项；
8. **引号句归属可判定**：遮住叙述只读引号句，能否判断谁在说；`她答`/`他说` 与实际说话人是否一致；
9. **衣物/时间连续性人工核对**：逐场景列 `outfit` 变化与 `day`/`clock`，对照正文——湿衣/脏衣处理、丢失/借出是否复活、同日是否无交代换装、跨章首场接不接得上。

**反向抽取复核（长篇硬性，每 5 章一次）**：独立上下文（`spawn_teammate`/`subagent`，无则本会话另起一轮并标注「非独立」）**只读正文**反抽「场景 id/地点/时间/在场/知识/道具/**穿着与衣物变化**」，与 frontmatter 对比；差异人工裁定，与全量 `lint`、`wardrobe`/`timeline` 对照一起写进 `reports/audit-ch-NNN.md`。目的：防止「填表自洽」掩盖正文真实矛盾。

## 反 AI 腔（不能让人一眼看出是 AI 写的）

### 体检分与阈值

`lint`/`prose` 输出 `stats.aiVoice`：`score` / `weightedHitsPer1000` / `hitsPer1000` / `strongHits` / `weakHits` / `templateHits` / `rhythmCV` / `paragraphCV` / `tagRatio` / `emotionPer1000` / `translationese` / `summaryEndings` / `lineRefs`。默认阈值在 `project.json.style.thresholds`（`minVoiceScore: 60`、`maxWeightedClichesPer1000: 1.5`、`minSentenceLengthCV: 0.35`、`maxDialogueTagRatio: 0.7`、`maxEmotionPer1000: 1.2`、`maxTemplateHits: 3`）；全表/公式见 [`references/anti-ai-voice.md`](references/anti-ai-voice.md)。

- 规则：`VOICE-002` 词密度、`VOICE-003` 句式模板、`VOICE-004/005` 节奏/段落过匀、`VOICE-006` 标签单一、`VOICE-007` 情绪直给、`VOICE-008` 段末升华、`VOICE-009` 翻译腔、`VOICE-010` POV 越界、`VOICE-011` 综合分、`VOICE-012` 同章重复句、`VOICE-013` 全书高频重复句。
- **fail-closed**：分析异常按 `score = 0` 产出 `VOICE-011 MAJOR`，不存在「分析失败 = 满分放行」。
- **prose 单文件边界**：`prose` 只读单文件、不做跨章统计——同章重复以 `VOICE-012` finding 返回；跨章高频只在项目 `lint` 的 `VOICE-013`/`stats.repetition`。报告不要写「prose 未发现跨章重复」。
- 英文项目：强/弱/模板词表可用，但 `VOICE-006/007/008/009` 英文词表不完整，建议以人类负控 + 语义审校为主。

### 重复句（VOICE-012/013）

- `VOICE-012`（MAJOR，同章）：同一句 **≥8 个 CJK 字**在本章出现 **≥2 次** → 拦门禁，**必须改到 0**；行号指向**后一次出现**，**无跨章排除**。
- `VOICE-013`（MINOR，全书）：同一句 **≥10 字**跨章累计 **≥5 次** → 并入章门禁（`file` = 首次命中章），记入审计批。
- **不设元数据豁免**：只按长度/句式启发式排除 ≤4 字短语、单字重复、`「不……不……」` 类短促重复。
- 读法：`stats.repetition.sameChapterHits`（本章命中数，必须 0）与 `topRepeated`（≤10 条，`{text,count,chapters}`）。
- 修复协议（定点，不整章重写）：判断复制残留/刻意回环 → 删重复句或把第二次改成信息增量 → 重扫确认 `sameChapterHits` 归零 → 报告贴改前/改后句数与行号。

### 语义层还要查（7 查）

翻译腔残留、过度解释、情绪直给、对话同质、万能过渡、模板结尾、叙述视角滑动。改写协议：只改 `lineRefs` 点名行（一次 3-5 处），**锁事实**（人物/时间/因果/信息量不变），三种手法（动作外化/删解释/改节奏），改完重扫留证。

### 人类负控（防误杀，必做一次）

拿 **≥2 段公认的人类写作**（不同作者/文体，各 ≥500 字）跑 `prose`：每段 `score ≥ 70` 且 `strongHits = 0` 才算阈值安全。不达标 → 报告并给调参建议；负控必须是真实人类写作（已出版/公版/用户旧稿），不得现场仿写。

### 三步调参出口（误报时按序）

① 调 `project.json.style.thresholds`（记录原因与前后值）→ ② `reports/exemptions.json` 定点豁免（`reason` 必填；`--strict` 下 BLOCKER/MAJOR 不可豁免，**SEX-004 硬不可豁免**）→ ③ 仍误报交用户裁定；**禁止**静默改引擎默认词表。

### 成人向（H 模式）边界

露骨生理词不属于套话词表、**不因尺度扣分**；但重复句/套话/段末升华照查（一场戏「升华/比喻」≤2，「彻底/完全/每一次」合计 ≤3）；尺度有独立门禁（`SEX-*`），分高 ≠ 尺度达标。红线不变：全部参与者 ≥18 岁且虚构。

## 严重度与门禁

| 级别 | 含义 | 门禁 |
|---|---|---|
| `BLOCKER` | 硬矛盾（空间/时间/物理/知识/死者/元信息） | 必须清零 |
| `MAJOR` | 逻辑弱化或体验硬伤（伏笔超期/字数偏离/AI 腔超标/重复句） | 必须清零 |
| `MINOR` | 局部问题（称谓/节奏/章级不一致） | 记录，`--strict` 时清零 |
| `NIT` / `INFO` | 风格建议 / 提示 | 记录 |

**门禁判定 = 命令 + 退出码 + 报告文件，三者缺一不算过**：

```sh
node "$NOVEL_LINT" lint "<项目>" --chapter <N> --json --report "<项目>/reports/gate-ch-<N>.md"
echo "exit=$?"   # 0 = 过闸；1 = 未过；2 = 用法/IO 错误
```

- **`--chapter N` 作用域**：本章文件 findings ∪ 全部非章节文件（`bible/**`、`outline/**`、`project.json`）的全局发现，账本级 BLOCKER 同样拦章门禁；例外是计划型断言 `OUT-003`/`FACT-004`（全量 `lint` 仍报，写完即消）。
- **新规则的 `finding.file`**：`WARD-006` = `bible/wardrobe.jsonl`、`SEX-004` = `bible/characters.jsonl`（全局拦）；`VOICE-013` = 首次命中章文件（不得写 `chapters/`）；`VOICE-012`/`WARD-001..005`/`TIME-008`/`SEX-001/002/003/005/006` = 相关章文件。
- **报告最小内容**：命令 + 退出码 + 各级别计数 + 规则 id 与行号 + 修复点；只有一句「全 PASS」视为未交付。
- 报告写盘失败 → 退出码 2 + stderr（不得静默 PASS）；退出码 1 → 按 `fixRoute` 修复重跑（同一章最多 3 轮，3 轮不过报告用户并停）；`--strict` 用于终稿全量体检。

## 上下文预算

- **写前 ≤5 文件 + 2 摘要**：`project.json`、本章大纲卡、上一章摘要、cast 人物卡、相关 bible 片段，外加 `context` 的 **`wardrobeSummary`**（`canWear`/`lost`/`wornLatest`）与 **`timelineSummary`**（`lastDay`/`lastClock`/`storyClock`/`gapNeeded`）；不要读全库。
- 摘要缺失或过期 → 用 `wardrobe --chapter N` / `timeline` 补齐，不要回读全部 `chapters/`。
- 每 10 章压缩一次摘要；长篇（>20 章）建议用 goal 工具建聚合目标每章 checkpoint，或按 `team` 技能派独立 verifier。

## 命令速查

```sh
# 0) 引擎规则表（自检）
node "$NOVEL_LINT" rules --json

# 1) 建项目（所有 init 创建空 bible/wardrobe.jsonl；18x 加 --explicit 0..4）
node "$NOVEL_LINT" init "<项目目录>" --title "雨停之前" --genre 悬疑
node "$NOVEL_LINT" init "<项目目录>" --title "雨停之前" --explicit 4

# 2) 门禁（每章必跑；默认写 <项目>/reports/last.json + last.md）
node "$NOVEL_LINT" lint "<项目目录>" --chapter 3 --json --report "<项目目录>/reports/gate-ch-3.md"
node "$NOVEL_LINT" lint "<项目目录>" --strict

# 3) 状态 / 下一章上下文包（含 wardrobeSummary/timelineSummary）
node "$NOVEL_LINT" status "<项目目录>" --json
node "$NOVEL_LINT" context "<项目目录>" --chapter 4 --json

# 4) 衣橱台账 / 叙事时间线（只读）
node "$NOVEL_LINT" wardrobe "<项目目录>" --chapter 3 --json
node "$NOVEL_LINT" timeline "<项目目录>" --json

# 5) 导出（--chapter 必须配 --visible；裸命令写合并稿）
node "$NOVEL_LINT" export "<项目目录>" --chapter 3 --visible "<可见目录>"
node "$NOVEL_LINT" export "<项目目录>" --all

# 6) 独立正文体检（单文件；不含跨章统计）
node "$NOVEL_LINT" prose "<项目目录>/chapters/ch-003.md" --json
```

退出码：`0` 过（无 BLOCKER/MAJOR；`--strict` 时也无 MINOR）｜`1` 未过｜`2` 用法/IO 错误。`wardrobe`/`timeline` 只读成功即 0；`export` 成功 0、用法/IO 2（lint 脏只警告）；`init --explicit` 非法值 → 2 零写入。

## 输出契约

每次交付必须包含：

1. **本章交付**：章节路径 + 字数 + 档位 + 推进/回收的伏笔；
2. **门禁证据**：命令、退出码、`reports/gate-ch-<N>.md`、各级别计数；
3. **发现清单**：按「六维 + 衣橱（+ 尺度）」分组，每条给 `rule id + 位置 + 人话说明 + 修复路由`；
4. **反 AI 腔**：`score` 改前/改后、命中词条（带行号）、重复句 `sameChapterHits` 改前/改后、改了哪几行；
5. **衣橱与时间线变更**：worn 变化（`outfit_ops`）、丢失/借出/归还、首场景 `day`/`clock` 与 `gap`；
6. **重复句修复前后**：`VOICE-012` 命中句数从几到几、改了哪几句（贴行号）；`VOICE-013` 累计变化；
7. **可见导出路径**：`export --chapter N --visible` 产出的文件路径；
8. **审计节奏证据**：本次第几章、上次审计章、`nextAuditDue` 是否到期；已做审计批给 `reports/audit-ch-NNN.md`；
9. **账本变更**：fact/hook/人物/衣物状态变化；
10. **下一章钩子**：一句悬念 + 场景卡草案；
11. **降级声明**（若发生）：引擎不可用/人工校验/未覆盖维度。

## 最终清单

- [ ] 前置检查通过（引擎/node/项目定位），或已按降级口径留痕
- [ ] 五要素与 `hardRules` ≥3 条已落 `project.json`；人物卡 field 完整（成人向含 age）
- [ ] 大纲卡含 goal/conflict/outcome；衣橱/时间线状态已核对（day/clock、gap、换装 ops）
- [ ] 只写一章；正文无元信息；角色只用「此刻已知」
- [ ] frontmatter 完整（含 `outfit_ops`/`outfit`/`nudity`；成人向含 `intimate`/`climax` + `***` 分隔）
- [ ] 衣物零自创、`lost`/`lent` 未复活、worn 变化都有 ops；时间线接得上、跨档有声明
- [ ] `lint --chapter N` 退出码 0；报告有实质内容；BLOCKER/MAJOR 清零
- [ ] 反 AI 腔 `score ≥ minVoiceScore` 且 `strongHits = 0`；人类负控（**≥2 段**）已验证过（首次）
- [ ] `VOICE-012` 清零；`VOICE-013` 已记入审计批
- [ ] 语义审校 9 条已过；每 5 章审计闸留痕 `reports/audit-ch-NNN.md`
- [ ] `export --chapter N --visible` 已产出并给出路径；`summaries.md` 与账本已更新
- [ ] 交付含命令 + 退出码 + 计数 + 导出路径 + 下一章钩子
- [ ] 工具调用纪律：`pwsh` 均带 description+command；`edit` 锚点唯一；参考图先验签名

## 参考文档导航

| 你想… | 读 |
|---|---|
| 查某条规则的判定/修复路由/判例（77 条全表） | [`references/logic-rules.md`](references/logic-rules.md) |
| 填 frontmatter / 建 bible / 衣橱与时间线 schema / 三命令输出 | [`references/story-state-schema.md`](references/story-state-schema.md) |
| 去 AI 味 / 词表 / 评分公式 / 改写样例 / 重复句口径 | [`references/anti-ai-voice.md`](references/anti-ai-voice.md) |
| 结构模板 / 场景卡 / 伏笔 / 对话 / 衣橱与时间线台账维护法 | [`references/craft-patterns.md`](references/craft-patterns.md) |
| 工具调用纪律（pwsh / edit 锚点 / read_image 签名） | [`references/tool-discipline.md`](references/tool-discipline.md) |
| 成人向尺度档位与技法 | `novel-forge-18x` 技能的 references |
| 可选能力（团队/子代理）降级 | 本包 `docs/capability-matrix.md` |
