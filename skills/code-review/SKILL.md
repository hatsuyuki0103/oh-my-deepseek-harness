---
name: code-review
description: 全面代码评审：code-reviewer + architect 双独立通道并行评审，严重度评级 + 架构状态（CLEAR/WATCH/BLOCK）+ 确定性合入门禁。用户说「review this code / code review / 帮我审代码」或合入 PR 前使用。
argument-hint: "[diff | 文件列表 | 目录]"
---

# Code Review（代码评审）

> 可选能力：本技能引用的可选工具（DSH 原生 `ralph` 工具、官方团队九工具、`workflow`、`subagent`/`subagent_fork`）可能在当前 profile 未挂载或被预设停用；探测方式与四级降级阶梯见本包根目录 `docs/capability-matrix.md`（技能目录上两级：`../../docs/capability-matrix.md`）。
> 评审通道（按名册实况）：名册含 `spawn_teammate`（**仅 Lead 可调用**；teammate 需先请 Lead 建队）→ 团队双通道（两名 teammate 各担一通道，`wait_agent` 收证据）；否则名册含 `subagent` → 子代理双通道；否则报告 `independent review unavailable`，不批准。

> **DSH 0.2.2-rc.5**：名册含 `subagent` + `team_task_create`/`team_task_list` 即团队面；用 `subagent`/`subagent_fork` 创建 teammate，`send_message`/`list_agents`/`wait_agent` 控制，不再使用 `spawn_teammate`/`TEAM_LEAD_REQUIRED`。

## 何时使用

- 用户说 "review this code" / "code review" / "帮我审"；
- 合入 PR 前；
- 大功能实现后；
- 需要质量评估时。

## 双通道独立评审（DSH 版）

**绝不自我评审兜底**：起草/作者上下文不得兼任评审者。两个通道都用 subagent（prompt = 本插件 `roles/` 对应角色文件全文 + 改动范围 + 明确边界）：

1. **确定改动**：git diff / 指定文件，确定评审范围；
2. **并行双通道**（同批发起两个后台 subagent）：
   - **code-reviewer 通道**（roles/code-reviewer.md）：安全/质量/性能/最佳实践/可维护性发现，按 CRITICAL/HIGH/MEDIUM/LOW 评级，给 APPROVE / REQUEST CHANGES / COMMENT；
   - **architect 通道**（roles/architect.md）：设计/权衡视角的恶魔代言人，给架构状态 CLEAR / WATCH / BLOCK + file:line 证据 + 权衡建议；
   - 任一通道无法发起或没交证据 → 报告 `independent review unavailable`，**不批准、不标合入就绪**；
3. **确定性合入门禁**（综合两通道）：
   - architect = BLOCK → 最终 REQUEST CHANGES；
   - 否则 code-reviewer = REQUEST CHANGES → 最终 REQUEST CHANGES；
   - 否则 architect = WATCH → 最终 COMMENT；
   - 否则最终结论跟随 code-reviewer 通道；
   - 最终报告必须让架构阻塞项不可能被忽略。

## DSH 0.3.0 代码评审页 / PR 回路（可选，不替代双通道）

**先分清两件事**：DSH 自带的「代码评审」页（`@deepseek-ai/dsh-experimental-forge-bundle`「变更请求与工作树」）是**给人用的 PR/MR 评审工作台**——待我评审 / 我创建的 / 与我有关列表、diff、行内评论、提交评审、已审阅、检查、合并。它不是 AI 评审器，官方 README 明确写着「模型目前还没有读取已绑定变更请求的工具」。因此：

- **双通道 AI 评审仍是唯一机器门禁**（APPROVE + CLEAR）；人审点「批准」、PR 合并、评审页评论都不能替代它。
- `@deepseek-ai/dsh-experimental-auto-review`（Auto authorization review）是**工具调用权限**的授权审查，与代码质量评审无关，不得冒充 code review 证据。
- 评审页不可用（`gh`/`glab` 未登录、非 GitHub/GitLab 托管仓库、Forge 套件未启用）时：跳过本回路并在报告记 `Human Review: skipped（原因）`，原双通道门禁照常。

**可选回路 H（PR / 人审回路）** —— 适用于 GitHub/GitLab 远端 + 宿主 `gh`/`glab` 已登录 + Forge 套件已启用：

1. 双通道通过后（或需要人审时）：确保分支已推送（`git push -u origin <branch>`），`gh pr create --fill` 建 PR——forge-session 会绑定 `gh pr create` 与 `gh pr view|edit|checkout` 创建的 PR，会话面板「变更请求」分栏随即显示；也可让用户在「本地变更」行点「创建变更请求」把请求填进输入框。
2. 请用户到左侧 **代码评审** 页，或会话面板「变更请求」卡片 →「变更」页签：逐行评论 / 提交 review（评论·批准·请求更改）/ 标记已审阅 / 检查合并状态；用「添加到输入框」把评论作为引用发回会话，或直接贴回对话。GitHub 评审页需要宿主 `gh auth login --hostname github.com` 已登录（面板会提示并给出命令）；未登录时列表与评审不可用，但本地变更视图仍可用。
3. Agent 读反馈：优先用用户贴回/引用的文本；`gh` 已登录时可用 `gh pr view <n> --comments`、`gh pr diff <n>`、`gh api repos/<owner>/<repo>/pulls/<n>/comments`（先 `gh auth status --hostname github.com` 确认）。
4. 按 rework 规则修改 → push（forge 会立即刷新 PR 状态）→ 重跑双通道评审 → 按需请用户复审。
5. 报告记录 `Human Review: approved / changes-requested / pending / skipped（原因）`；它只是**人审证据**，不改写 AI 双通道结论——AI 通道的 BLOCK / REQUEST CHANGES 不能被人工「批准」覆盖。

**本地变更视图（无需 PR、无需 gh 登录）**：会话 cwd 是 Git 检出且 Forge 套件已启用 → 会话面板 →「本地变更」/「变更」页签：按分支 / 未提交 / 未暂存 / 已暂存查看 diff 并写评论；用户可把评论「添加到输入框」发回。适合无远端或不想开 PR 时的人工复核。

**工作树隔离（可选）**：`enter_worktree` / `exit_worktree`（DSH 0.3.0 内置，Git 检出内可用）可新建/进入独立 worktree；rework 可在独立 worktree 进行，避免污染主检出。注意 `.omx/` 未跟踪状态不会随 worktree 出现（用主检出路径或手工同步）；非 Git 检出不可用。

## 评审类别

安全（硬编码密钥/注入/XSS/CSRF/路径穿越/敏感日志）、代码质量（函数体积/复杂度/嵌套）、性能（算法/N+1/缓存/无界循环）、最佳实践（命名/文档/错误处理）、可维护性（重复/耦合/可测试性）。

## 严重度

CRITICAL（安全漏洞，合入前必修）/ HIGH（缺陷或重大异味，合入前应修）/ MEDIUM（次要，方便时修）/ LOW（风格建议）。

## 架构状态契约

CLEAR（无未决架构阻塞）/ WATCH（非阻塞设计顾虑，必须进入最终综合）/ BLOCK（阻止合入的设计问题）。

## 输出格式

```
CODE REVIEW REPORT
==================

Files Reviewed: N
Total Issues: M
Architectural Status: CLEAR / WATCH / BLOCK
Final Recommendation: APPROVE / REQUEST CHANGES / COMMENT

CRITICAL (n) / HIGH (n) / MEDIUM (n) / LOW (n)
- file:line — 问题 | 风险 | 修复建议

## Architect Addendum
- Antithesis / Tradeoff tension / Synthesis（architect 通道产出）

## Independent Review Evidence
- code-reviewer 通道: <subagent 证据摘要>
- architect 通道: <subagent 证据摘要>

## Human Review (optional, DSH 0.3.0 评审页 / 本地变更 / 人工对话)
- status: approved / changes-requested / pending / skipped（原因）
- source: 代码评审页 / 本地变更视图 / 人工对话（可附 PR 链接）
```

## 与其他流程的关系

- autopilot / ultragoal 的合入闸：干净 = 最终 APPROVE 且架构 CLEAR（独立证据齐）；
- 非干净且属实现修复 → rework（autopilot 状态机）；非干净且暴露计划/需求错误 → 回 ralplan。

## 最终清单

- [ ] 改动范围明确
- [ ] 双通道独立 subagent 证据齐（不齐则报告 unavailable，不批准）
- [ ] 每个问题有 file:line + 修复建议
- [ ] 严重度评级与架构状态符合契约
- [ ] 合入门禁按确定性规则执行，架构阻塞不可忽略
- [ ] （可选，DSH 0.3.0）PR/人审回路：已记录 Human Review 状态；无 gh 登录 / 非托管仓库 / 未启用 Forge 时写明 skipped 原因
- [ ] 未用「评审页点批准」或「自动评审」替代双通道 AI 证据
